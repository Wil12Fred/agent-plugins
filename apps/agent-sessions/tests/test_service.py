"""Serving: what refuses to start, what runs beside the channels, and the watchdog."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from conftest import ALERT_TEXT, ALERTS, CONTROL, HUMAN, World, route_toml, top
from opscore.errors import ConfigError

from agent_sessions import service
from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeChannel, FakeEngine, FakeWorker, make_core
from agent_sessions.watchdog import Watchdog


def test_with_nothing_installed_it_names_everything_missing() -> None:
    with pytest.raises(ConfigError) as caught:
        service.check(make_core())
    for group in ("agent_sessions.channels", "agent_sessions.engines", "agent_sessions.workers"):
        assert group in caught.value.message and group in (caught.value.detail or "")


@pytest.mark.parametrize(
    ("kw", "missing"),
    [
        ({"engines": [FakeEngine()]}, "agent_sessions.channels"),
        ({"channels": [FakeChannel()]}, "agent_sessions.engines, agent_sessions.workers"),
    ],
)
def test_what_is_missing_is_named_and_no_more(kw: dict[str, Any], missing: str) -> None:
    with pytest.raises(ConfigError, match=f"no plugin for {missing}$"):
        service.check(make_core(**kw))


@pytest.mark.parametrize("kw", [{"engines": [FakeEngine()]}, {"workers": [FakeWorker()]}])
def test_a_channel_with_an_engine_or_a_worker_can_serve(kw: dict[str, Any]) -> None:
    core = make_core(channels=[FakeChannel()], options={"control_channels": CONTROL}, **kw)
    assert any("allowed_users is empty" in w for w in service.check(core))


def test_a_channel_without_a_control_channel_is_refused() -> None:
    """Rule: without it a message from anywhere would open a session."""
    with pytest.raises(ConfigError, match="no control channel for 'chat'"):
        service.check(make_core(channels=[FakeChannel()], engines=[FakeEngine()]))


def need(program: str, level: str = "required", satisfied: bool = False) -> dict[str, Any]:
    return {
        "program": program,
        "level": level,
        "satisfied": satisfied,
        "purpose": "p",
        "install": "i",
    }


def test_it_refuses_only_when_no_engine_can_run(tmp_path: Path) -> None:
    """Rule: a required program missing refuses, naming every one; with another engine that
    runs, and for an optional program, it starts and says so."""
    one, two = FakeEngine("one"), FakeEngine("two")
    one.needs = [need("cli-one"), need("extra", "degraded")]
    two.needs = [need("cli-two")]
    world = World(tmp_path, engines=[one, two])
    with pytest.raises(ConfigError, match="cannot start: cli-one, cli-two") as caught:
        service.check(world.core)
    assert "optional: extra" in (caught.value.detail or "")
    two.needs = [need("cli-two", satisfied=True)]
    warnings = service.check(world.core)
    assert [w for w in warnings if w.startswith("cli-one is not installed")]


@pytest.mark.parametrize("start_workers", [True, False])
def test_on_start_catch_up_runs_even_with_separate_worker_startup(
    tmp_path: Path, project: Path, start_workers: bool
) -> None:
    """Rule: a separate startup unit owns the worker sweep; catch-up still delivers."""
    world = World(tmp_path, route_toml(project))
    world.chat.past[ALERTS] = [top(ALERT_TEXT)]
    service.start_up(world.core, start_workers=start_workers)
    expected = [("ensure", False)] if start_workers else []
    assert world.worker.calls == [*expected, ("deliver", False)]


def test_the_drainer_outlives_a_bad_pass(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    import logging

    monkeypatch.setattr(world.core.delivery, "drain", lambda: 1 / 0)
    service.drain_once(world.core, logging.getLogger("t"))


class Stop(BaseException):
    pass


def test_serving_runs_everything_and_hands_messages_over(world: World) -> None:
    """The whole service over fakes: start notice, queue from before, a message answered."""
    world.worker.outcome = Outcome("busy")
    world.deliver(top(ALERT_TEXT))
    world.worker.outcome = Outcome("inject")
    started: list[str] = []

    def start(work: Any, name: str) -> None:
        started.append(name)
        if name in ("agent-sessions-watchdog", "agent-sessions-drainer"):
            with pytest.raises(Stop):
                work()
        else:
            work()

    def sleep(seconds: float) -> None:
        raise Stop

    seams = type(world.core.seams)(
        world.core.seams.points, start, world.clock.time, world.clock.monotonic, sleep
    )
    object.__setattr__(world.core, "seams", seams)
    world.chat.inbox = [top("hola", channel=CONTROL, user=HUMAN)]
    world.engines[0].answer = "listo"
    service.serve(world.core)
    assert started[:3] == [
        "agent-sessions-watchdog",
        "agent-sessions-catch-up",
        "agent-sessions-drainer",
    ]
    texts = [p["text"] for p in world.chat.posts]
    assert texts[0] == "🟢 Listener iniciado — Agent operativo." and texts[-1].endswith("listo")
    assert len(world.prompts) == 1


def test_without_routes_nothing_drains_or_catches_up(tmp_path: Path) -> None:
    world = World(tmp_path, engines=[FakeEngine(sid="s")])
    started: list[str] = []
    seams = type(world.core.seams)(world.core.seams.points, lambda w, n: started.append(n))
    object.__setattr__(world.core, "seams", seams)
    service.serve(world.core)
    assert started == ["agent-sessions-watchdog"]


def test_when_one_of_several_channels_ends_the_service_ends() -> None:
    """Rule: half a service looks alive to whoever restarts it."""
    forever = threading.Event()

    class Quiet(FakeChannel):
        def serve(self, handler: Any) -> None:
            forever.wait(30)

    class Broken(FakeChannel):
        def serve(self, handler: Any) -> None:
            raise OSError("socket closed")

    def start(work: Any, name: str) -> None:
        threading.Thread(target=work, daemon=True).start()

    core = make_core(
        channels=[Quiet("quiet"), Broken("broken")],
        engines=[FakeEngine()],
        options={"control_channels": "C1"},
        start=start,
    )
    try:
        with pytest.raises(OSError, match="socket closed"):
            service.listen(core, core.registry.channels())
    finally:
        forever.set()


# --- the watchdog -----------------------------------------------------------------
def test_the_watchdog_reports_changes_of_the_default_engine_only(tmp_path: Path) -> None:
    main, other = FakeEngine("main"), FakeEngine("other", wake_word="other")
    other.ok = False
    said: list[str] = []
    dog = Watchdog(World(tmp_path, engines=[main, other]).core.sessions, said.append)
    dog.begin()
    for ok in (True, False, False, True):
        main.ok = ok
        dog.step()
    assert said == [
        "🟢 Listener iniciado — Main operativo.",
        "⚠️ *Watchdog*: el CLI de Main no responde (¿deslogueado o caído tras suspensión?). "
        "Revisa `/login`.",
        "🟢 *Watchdog*: Main responde de nuevo.",
    ]


def test_the_start_notice_is_an_observation(tmp_path: Path) -> None:
    down = FakeEngine("main")
    down.ok = False
    for engines, words in (([down], "Main no responde"), ([], "sin ningún agente")):
        said: list[str] = []
        Watchdog(World(tmp_path, engines=engines).core.sessions, said.append).begin()
        assert words in said[0]


def test_a_notice_that_cannot_be_posted_does_not_stop_the_probe(tmp_path: Path) -> None:
    def broken(text: str) -> None:
        raise OSError("down")

    Watchdog(World(tmp_path, engines=[FakeEngine()]).core.sessions, broken).begin()
