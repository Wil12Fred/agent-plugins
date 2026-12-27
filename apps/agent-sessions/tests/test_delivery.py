"""Queue, grace, drain, failure notices and ensure on start, over a fake runtime."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import ALERT_TEXT, ALERTS, CONTROL, QA, TS, TS2, World, reply, route_toml, top

from agent_sessions import engine_limit
from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeChannel, FakeWorker, make_core

OK = Outcome("inject", "ours, in mode")
BUSY = Outcome("busy", "mid-turn")


def test_an_alert_is_handed_to_its_worker_with_its_spec(world: World) -> None:
    world.deliver(top(ALERT_TEXT))
    [(name, prompt)] = world.worker.prompts
    assert name == "support-worker" and "ABC-123" in prompt
    assert world.core.store.pending("support-worker") == []


def test_a_busy_worker_queues_and_the_drainer_delivers_everything_in_order(world: World) -> None:
    """Rule: what cannot be delivered now waits, survives a restart and goes out as one."""
    world.worker.outcome = BUSY
    world.deliver(top(ALERT_TEXT))
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert world.prompts == [] and len(world.core.store.pending("support-worker")) == 2
    assert world.core.delivery.drain() == {"support-worker": "queued"}
    world.worker.outcome = OK
    assert world.restart().core.delivery.drain() == {"support-worker": "inject"}
    [prompt] = world.prompts
    first, second = f"{ALERTS}:{TS}", f"{ALERTS}:{TS2}"
    assert prompt.startswith("[alerta Chat] 2 mensajes pendientes, en orden:\n\n1. ")
    assert prompt.index(first) < prompt.index("\n\n2. ") < prompt.index(second)
    assert world.core.store.pending("support-worker") == []


def test_the_grace_after_a_launch_reaches_the_runtime_and_ends(world: World) -> None:
    """Rule: a worker just launched may not be listed yet; a second alert must not start two."""
    world.worker.outcome = Outcome("launch", launched=True, record={"sid": "s1"})
    world.deliver(top(ALERT_TEXT))
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert world.worker.calls == [("deliver", False), ("deliver", True)]
    assert len(world.core.store.pending("support-worker")) == 1
    world.clock.mono += 21
    world.clock.now += 21  # the launch is also on file, by the wall clock, for other processes
    assert world.core.delivery.drain() == {"support-worker": "launch"}
    assert world.core.store.worker_record("support-worker") == {"sid": "s1"}


def test_a_launch_by_another_process_is_in_its_grace_here(world: World) -> None:
    """Rule: a worker a command just started (``workers start``) may not be listed yet either.
    The service must see that launch, or it takes the fresh worker for a dead or foreign one.
    Found in review: the grace lived only in the service's memory."""
    world.restart()  # a new process: nothing launched in its own memory
    world.core.store.remember_launch("support-worker")  # what the command records
    world.deliver(top(ALERT_TEXT))
    assert world.worker.calls[-1] == ("deliver", True)
    world.clock.now += 21  # control: once the grace is over, it is an ordinary hand-over
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert world.worker.calls[-1] == ("deliver", False)


def test_a_worker_another_process_is_starting_is_left_queued(world: World) -> None:
    """Rule: while a command holds the worker (starting or restarting it), the service hands
    nothing over and does not wait either: the prompt stays queued for the next drain."""
    other = world.core.store.worker_lock("support-worker")
    other.__enter__()
    try:
        world.deliver(top(ALERT_TEXT))
        assert world.worker.calls == [] and len(world.core.store.pending("support-worker")) == 1
    finally:
        other.__exit__(None, None, None)
    # Control: released, the next drain hands it over.
    assert world.core.delivery.drain() == {"support-worker": "inject"}
    assert world.worker.calls == [("deliver", False)]


def test_only_the_drainer_passes_over_a_worker_no_route_names(world: World) -> None:
    """Rule: prompts of a removed route are kept, not dropped."""
    world.core.store.enqueue("gone", {"key": "C:1", "prompt": "x"})
    assert world.core.delivery.drain() == {}
    assert len(world.core.store.pending("gone")) == 1


@pytest.mark.parametrize("advice", ["mirar el panel", ""])
def test_a_conflict_keeps_the_queue_and_is_told(world: World, advice: str) -> None:
    """Rule: nothing was typed, so nothing is lost: it waits, somebody is told once, and it is
    delivered by itself when the conflict is over."""
    world.worker.outcome = Outcome("conflict", "not ours", advice=advice)
    world.deliver(top(ALERT_TEXT))
    assert world.core.delivery.drain() == {"support-worker": "queued"}
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "dispatched"
    [post] = world.chat.posts
    assert "En cola (1)" in post["text"] and "not ours" in post["text"]
    world.worker.outcome = OK
    assert world.restart().core.delivery.drain() == {"support-worker": "inject"}
    assert len(world.prompts) == 1


@pytest.mark.parametrize("outcome", [Outcome("error", "x", advice="y"), Outcome("error", "x")])
def test_a_failed_hand_over_is_announced_recorded_and_dropped(
    world: World, outcome: Outcome
) -> None:
    """Rule: an alert nobody received says so where somebody looks, and in the ledger."""
    world.worker.outcome = outcome
    world.deliver(top(ALERT_TEXT))
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "dispatch-error"
    assert entry["note"] == outcome.reason and entry["history"][-1]["by"] == "bridge"
    assert world.core.store.pending("support-worker") == []
    [post] = world.chat.posts
    link = f"<https://chat.example.com/{ALERTS}/{TS}|{ALERTS}:{TS}>"
    advice = outcome.advice or (
        "revisar el log del servicio; si no se recupera, `agent-sessions worker restart`."
    )
    assert post["channel"] == CONTROL and post["text"] == (
        f":warning: No se pudo responder el mensaje/thread {link} porque el agente "
        f"`support-worker` no está disponible.\nMotivo: {outcome.reason}\nAcción: {advice}"
    )


def test_a_runtime_that_raises_keeps_the_queue_and_is_asked_again_later(world: World) -> None:
    """Rule: an exception is not an answer, so nothing is dropped: it is said, and offered again
    at growing intervals so it cannot flood. Control: what the runtime itself calls an error
    still drops (the next test but one)."""
    world.worker.raises = OSError("no program")
    world.deliver(top(ALERT_TEXT))
    [post] = world.chat.posts
    assert "worker failed: no program" in post["text"] and "En cola (1)" in post["text"]
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "dispatched"
    asked = []
    for _ in range(400):  # an hour and a half of drains
        world.clock.mono += 15
        world.core.delivery.drain()
        asked.append(len(world.worker.calls))
    assert 5 <= asked[-1] <= 14, "growing intervals, up to a quarter of an hour"
    assert len(world.chat.posts) == 1
    world.worker.raises = None
    world.clock.mono += 901
    assert world.core.delivery.drain() == {"support-worker": "inject"}
    assert len(world.prompts) == 1 and world.core.store.pending("support-worker") == []
    world.deliver(top(ALERT_TEXT, ts=TS2))  # and it is asked at once again
    assert len(world.prompts) == 2
    world.worker.raises = OSError("again")  # another fault starts from the first interval
    world.deliver(top(ALERT_TEXT, ts="1795564601.1"))
    world.worker.raises = None
    world.clock.mono += 31
    assert world.core.delivery.drain() == {"support-worker": "inject"}


def test_one_runtime_that_raises_does_not_hold_the_other_workers(
    tmp_path: Path, project: Path
) -> None:
    class Moody(FakeWorker):
        def deliver(self, spec: Any, record: Any, prompt: str, *, recent: bool) -> Outcome:
            if spec.session == "bad":
                raise RuntimeError("boom")
            return super().deliver(spec, record, prompt, recent=recent)

    routes = route_toml(project, name="a", session="bad") + route_toml(
        project, name="b", channels=["C0B"], channel_triggers=None
    )
    world = World(tmp_path, routes, worker=Moody())
    world.deliver(top(ALERT_TEXT))
    world.deliver(top(ALERT_TEXT, channel="C0B", ts=TS2))
    assert world.core.delivery.drain() == {"bad": "queued"}
    assert [name for name, _ in world.worker.prompts] == ["support-worker"]


def test_a_failed_reply_is_not_written_over_the_item(world: World) -> None:
    """Rule: only the item's own hand-over marks it; a reply's failure must not close it."""
    world.deliver(top(ALERT_TEXT))
    world.core.ledger.set_status(f"{ALERTS}:{TS}", "in-progress", by="worker")
    world.worker.outcome = Outcome("error", "x")
    world.deliver(reply("más"))
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "in-progress"


def test_the_same_failure_is_not_repeated_within_the_cooldown(world: World) -> None:
    """Rule: per worker and cause; another cause is news, and so is the same one later."""
    for n, why in enumerate(["a", "a", "b"]):
        world.worker.outcome = Outcome("error", why)
        world.deliver(top(ALERT_TEXT, ts=f"179556450{n}.0"))
    assert len(world.chat.posts) == 2
    world.clock.mono += 301
    world.worker.outcome = Outcome("error", "a")
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert len(world.chat.posts) == 3


def test_a_notice_that_did_not_arrive_does_not_silence_the_next(world: World) -> None:
    world.worker.outcome = Outcome("error", "a")
    world.chat.broken = True
    world.deliver(top(ALERT_TEXT))
    world.chat.broken = False
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert len(world.chat.posts) == 1


def test_a_notice_names_five_items_and_counts_the_rest(world: World) -> None:
    world.worker.outcome = BUSY
    for n in range(7):
        world.deliver(top(ALERT_TEXT, ts=f"179556450{n}.0"))
    world.worker.outcome = Outcome("error", "x")
    world.core.delivery.drain()
    text = world.chat.posts[0]["text"]
    assert "(+2 más)" in text and f"|{ALERTS}:1795564504.0>" in text
    assert "1795564505.0" not in text


# --- on start -----------------------------------------------------------------
def test_on_start_every_worker_is_ensured_once(tmp_path: Path, project: Path) -> None:
    toml = route_toml(project) + route_toml(
        project, name="b", channels=["C0B"], channel_triggers={}
    )
    world = World(tmp_path, toml)
    world.worker.ensured = Outcome("launch", "absent", record={"sid": "s"}, launched=True)
    assert world.core.delivery.ensure() == {"support-worker": "launch"}
    assert world.worker.calls == [("ensure", False)]
    assert world.core.store.worker_record("support-worker") == {"sid": "s"}
    assert world.core.delivery.recent("support-worker") and world.chat.posts == []


def test_ensure_uses_the_plan_when_stopped_but_keeps_whichever_engine_is_running(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a stopped worker follows the current plan, while a live old-engine worker is
    reused; this prevents two conversations when usage moves back and forth."""
    text = f'''
[profile.p]
cwd = "{project}"
engine = "claude"
mode = "strict"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"

[profile.p.codex]
mode = "auto"
'''

    def make(choice: str) -> tuple[Any, Any, Any]:
        claude, codex = FakeWorker("claude"), FakeWorker("codex")
        folder = tmp_path / f"{choice}-{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        monkeypatch.setattr(
            engine_limit,
            "choices",
            lambda profiles, command: {"p": engine_limit.Choice(choice, "test plan")},
        )
        route_file = folder / "routes.toml"
        route_file.write_text(text)
        core = make_core(
            workers=[claude, codex],
            channels=[FakeChannel()],
            options={
                "routes_file": str(route_file),
                "state_file": str(folder / "alerts.json"),
                "ledger_file": str(folder / "items.json"),
                "control_channels": CONTROL,
            },
        )
        return core, claude, codex

    over, claude, codex = make("codex")
    over.store.remember_worker("p", {"sid": "claude-sid"}, "claude")
    codex.outcome = Outcome("relaunch", "absent")
    claude.outcome = Outcome("inject", "live and idle")
    planned = over.routes.workers(over.store.instances())["p"]
    assert over.delivery._running_route(planned).runtime is claude
    assert over.delivery.ensure()["p"] == "idle"
    assert ("ensure", False) not in codex.calls and ("ensure", False) in claude.calls

    stopped, claude, codex = make("claude")
    stopped.store.remember_worker("p", {"sid": "codex-old"}, "codex")
    claude.outcome = Outcome("relaunch", "absent")
    codex.outcome = Outcome("relaunch", "absent")
    assert stopped.delivery.ensure()["p"] == "idle"
    assert ("ensure", False) in claude.calls and ("ensure", False) not in codex.calls

    back, claude, codex = make("claude")
    back.store.remember_worker("p", {"sid": "codex-sid"}, "codex")
    claude.outcome = Outcome("relaunch", "absent")
    codex.outcome = Outcome("inject", "live and idle")
    assert back.delivery.ensure()["p"] == "idle"
    assert ("ensure", False) not in claude.calls and ("ensure", False) in codex.calls


def test_a_worker_that_cannot_be_used_is_announced_on_start_once(world: World) -> None:
    """Rule: as a log line only, the first notice came eight hours later, with a lost alert."""
    world.worker.ensured = Outcome("conflict", "runs something else", advice="mirar")
    for _ in range(2):
        assert world.core.delivery.ensure() == {"support-worker": "conflict"}
    [post] = world.chat.posts
    assert post["text"] == (
        ":warning: El agente `support-worker` no está disponible.\n"
        "Motivo: runs something else\nAcción: mirar"
    )


# --- files and channels -------------------------------------------------------
def test_a_state_file_from_before_is_read_as_it_is(world: World) -> None:
    """Rule: same file, same shape; an oldest worker record was the bare session id, and an
    entry queued before several channels existed names none."""
    (world.tmp / "old.json").write_text(
        json.dumps(
            {
                "session_id": "dropped",
                "alerts": {TS: {"ticket": "ABC-1"}},
                "workers": {"support-worker": "sid-old", "w2": {"sid": "b", "tmux": "w2"}},
                "pending": {"support-worker": [{"key": f"{QA}:{TS}", "prompt": "viejo"}]},
            }
        )
    )
    core = world.restart("old.json").core
    assert core.store.worker_record("support-worker") == {"sid": "sid-old"}
    assert core.store.worker_record("w2") == {"sid": "b", "tmux": "w2"}
    assert core.delivery.drain() == {"support-worker": "inject"}
    assert world.prompts == ["viejo"]
    saved = json.loads((world.tmp / "old.json").read_text())
    assert set(saved) == {"alerts", "workers", "pending"}
    assert saved["workers"]["w2"] == {"sid": "b", "tmux": "w2"}


def test_a_notice_goes_to_the_channel_the_message_came_through(
    tmp_path: Path, project: Path
) -> None:
    """Rule: with two services, the operator of one is not told about the other's message."""
    worker = FakeWorker(outcome=Outcome("error", "x"))
    one, two = FakeChannel("one"), FakeChannel("two")
    file = tmp_path / "routes.toml"
    file.write_text(route_toml(project))
    core = make_core(
        workers=[worker],
        channels=[one, two],
        options={
            "routes_file": str(file),
            "state_file": str(tmp_path / "a.json"),
            "ledger_file": str(tmp_path / "i.json"),
            "control_channels": ["one=C1", "two=C2"],
        },
    )
    from agent_sessions.conversation import handle

    handle(top(ALERT_TEXT), two, core)
    assert one.posts == [] and [p["channel"] for p in two.posts] == ["C2"]


def test_a_notice_of_a_disabled_channels_item_goes_to_no_other(world: World) -> None:
    """Rule: ids and links of one service mean nothing in another: it is logged. Control: an
    entry from before sources were recorded is told through the first channel, as always."""
    entry = {"key": "C:1", "kind": "ALERT", "prompt": "p", "ticket": None}
    world.worker.outcome = Outcome("error", "x")
    for source, told in ((("gone"), 0), ("", 1)):
        world.core.store.enqueue("support-worker", {**entry, "source": source})
        world.core.delivery.drain()
        assert len(world.chat.posts) == told


def test_an_ordinary_turn_between_two_dialogs_ends_the_episode(world: World) -> None:
    """Rule: one notice per episode, whatever time passes; another episode is told at once."""
    dialog = Outcome("busy", "dialog", advice="answer it")
    world.worker.outcome = dialog
    world.deliver(top(ALERT_TEXT))
    for _ in range(50):
        world.clock.mono += 600
        world.core.delivery.drain()
    assert len(world.chat.posts) == 1
    world.worker.outcome = BUSY
    world.core.delivery.drain()
    world.worker.outcome = dialog
    world.core.delivery.drain()
    assert len(world.chat.posts) == 2


def test_more_queued_behind_the_same_dialog_is_told_with_back_off(world: World) -> None:
    """Rule: new items are news, and a busy channel must not turn them into a flood."""
    world.worker.outcome = Outcome("busy", "dialog", advice="answer it")
    times = []
    for i in range(60):  # an item a minute
        before = len(world.chat.posts)
        world.deliver(top(f"{ALERT_TEXT} {i}", ts=f"17955{i:05d}.1"))
        if len(world.chat.posts) > before:
            times.append(i)
        world.clock.mono += 60
    assert times == [0, 5, 15, 35]
    assert "En cola (36)" in world.chat.posts[-1]["text"]


def test_a_waiting_notice_that_did_not_arrive_is_tried_again(world: World) -> None:
    world.worker.outcome = Outcome("busy", "dialog", advice="answer it")
    world.chat.broken = True
    world.deliver(top(ALERT_TEXT))
    world.chat.broken = False
    world.core.delivery.drain()
    assert len(world.chat.posts) == 1


def test_a_worker_that_works_again_makes_its_next_failure_news(world: World) -> None:
    bad, good = Outcome("error", "x"), OK
    for i, outcome in enumerate((bad, bad, good, bad)):
        world.worker.outcome = outcome
        world.deliver(top(ALERT_TEXT, ts=f"179556{i}000.1"))
    assert len(world.chat.posts) == 2
