"""Every command: one envelope, guarded writes, and answers with nothing installed."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALERT_TEXT, ALERTS, CONTROL, QA, TS, TS2, World, route_toml, top
from opscore.cli import run

from agent_sessions import cli, cli_common, cli_routes, engine_limit
from agent_sessions.core import Seams
from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeEngine, FakeWorker, Point, points
from agent_sessions.watchdog import Watchdog

Invoke = Callable[..., tuple[int, dict[str, Any]]]


@pytest.fixture
def invoke(capsys: pytest.CaptureFixture[str]) -> Invoke:
    def call(*argv: str) -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_:
            run(cli.app, list(argv))
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out  # exactly one envelope
        return int(exit_.value.code or 0), json.loads(out[0])

    return call


def install(monkeypatch: pytest.MonkeyPatch, **kw: Any) -> None:
    monkeypatch.setattr(cli_common, "seams", Seams(points=points(**kw)))


@pytest.fixture
def stack(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """The commands over the world's own plugins and files."""
    world.engines[0]._rows = [{"engine": "agent", "sid": "0a1b2c3d-x", "pid": 4, "title": "t"}]
    install(monkeypatch, engines=world.engines, workers=[world.worker], channels=[world.chat])
    for name, value in {
        "ROUTES_FILE": world.tmp / "routes.toml",
        "STATE_FILE": world.tmp / "alerts.json",
        "LEDGER_FILE": world.tmp / "items.json",
        "CONTROL_CHANNELS": CONTROL,
    }.items():
        monkeypatch.setenv(f"AGENT_SESSIONS_{name}", str(value))
    return world


# --- nothing installed ------------------------------------------------------------
def test_everything_that_reads_answers_with_nothing_installed(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch)
    for argv in (
        ["plugins"],
        ["engines"],
        ["sessions", "list"],
        ["items", "list"],
        ["workers", "status"],
        ["models"],
    ):
        assert invoke("--json", *argv) == (0, {"ok": True, "command": " ".join(argv), "data": []})
    code, env = invoke("--json", "health")
    assert code == 0 and env["data"] == {"live": 0, "requirements": [], "can_start": False}


def test_serve_with_nothing_installed_says_what_is_missing(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch, project: Path, tmp_path: Path
) -> None:
    """Rule: the missing plugins, even when a routes file would be refused first."""
    install(monkeypatch)
    file = tmp_path / "r.toml"
    file.write_text(route_toml(project))
    monkeypatch.setenv("AGENT_SESSIONS_ROUTES_FILE", str(file))
    code, env = invoke("--json", "serve", "--confirm-prod-write")
    assert (
        code == 2
        and "agent_sessions.channels, agent_sessions.engines, agent_sessions.workers"
        in env["message"]
    )


def test_plugins_say_why_one_is_not_in_use(invoke: Invoke, monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, engines=[FakeEngine("fine"), Point("bad", ImportError("boom"))])
    _, env = invoke("--json", "plugins")
    assert {r["name"]: r["status"] for r in env["data"]} == {
        "fine": "loaded",
        "bad": "does not load: boom",
    }
    monkeypatch.setenv("AGENT_SESSIONS_ENGINES", "fine")
    _, env = invoke("--json", "plugins")
    assert {r["name"]: r["status"] for r in env["data"]} == {"fine": "loaded", "bad": "disabled"}


# --- sessions -----------------------------------------------------------------------
def test_sessions_list_last_and_unknown(stack: World, invoke: Invoke) -> None:
    _, env = invoke("--json", "sessions", "list", "--live")
    assert [r["sid"] for r in env["data"]] == ["0a1b2c3d-x"]
    _, env = invoke("--json", "sessions", "last", "0a1b2c3d")
    assert env["data"] == {"engine": "agent", "sid": "0a1b2c3d-x", "response": "última"}
    assert invoke("--json", "sessions", "last", "ffff0000")[0] == 4
    code, env = invoke("--json", "sessions", "list", "--engine", "nope")
    assert code == 7 and "installed: agent" in env["message"]


def test_the_history_is_printed_or_the_engine_cannot_tell(stack: World, invoke: Invoke) -> None:
    code, env = invoke("--json", "sessions", "history", "0a1b2c3d")
    assert code == 7 and "cannot say" in env["message"]
    said = [{"role": "user", "content": "hola"}, {"role": "assistant", "content": "qué tal"}]
    stack.engines[0].history = lambda sid: said  # type: ignore[attr-defined]
    assert invoke("--json", "sessions", "history", "0a1b2c3d")[1]["data"]["messages"] == said
    last = invoke("--json", "sessions", "history", "0a1b2c3d", "--limit", "1")[1]["data"]
    assert last["messages"] == said[1:]
    assert invoke("--json", "sessions", "history", "ffff0000")[0] == 4


def test_watch_prints_each_change_once_and_a_busy_row_says_its_last_step(
    stack: World,
    invoke: Invoke,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule: a stream of one object per line, nothing repeated while nothing changes."""
    assert invoke("--json", "sessions", "watch", "0a1b2c3d", "--for", "0.1")[0] == 7
    step = {"kind": "tool", "name": "Bash", "text": "make check", "state": "running", "at": "t"}
    one = {"running": True, "since": "t", "steps": [step]}
    looks = [one, one, {**one, "running": False}]
    engine = stack.engines[0]
    engine.activity = lambda sid: looks.pop(0) if len(looks) > 1 else looks[0]  # type: ignore[attr-defined]
    row = {"engine": engine.key, "sid": "0a1b2c3d-x"}
    engine._rows = [{**row, "status": "busy"}, {**row, "status": "idle"}]
    listed = invoke("--json", "sessions", "list")[1]["data"]
    assert [r["doing"] for r in listed] == ["make check", ""]
    looks[:] = [one, one, {**one, "running": False}]
    capsys.readouterr()
    with pytest.raises(SystemExit):
        run(cli.app, ["--json", "sessions", "watch", "0a1b2c3d", "--for", "0.5", "--every", "0.1"])
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines == [one, {**one, "running": False}]
    assert invoke("--json", "sessions", "watch", "ffff0000", "--for", "0.1")[0] == 4


def test_inside_lists_and_looks_or_the_engine_cannot_tell(stack: World, invoke: Invoke) -> None:
    assert invoke("--json", "sessions", "inside", "0a1b2c3d")[0] == 7
    row = {"id": "t1", "kind": "command", "name": "n", "about": "", "state": "done", "at": 1.0}
    engine = stack.engines[0]
    engine.inside = lambda sid: [row]  # type: ignore[attr-defined]
    engine.look = lambda sid, key: {**row, "output": "ok"} if key == "t1" else None  # type: ignore[attr-defined]
    assert invoke("--json", "sessions", "inside", "0a1b2c3d")[1]["data"] == [row]
    assert invoke("--json", "sessions", "inside", "0a1b2c3d", "t1")[1]["data"]["output"] == "ok"
    assert invoke("--json", "sessions", "inside", "0a1b2c3d", "t2")[0] == 4
    assert invoke("--json", "sessions", "inside", "ffff0000")[0] == 4


WRITES = [
    ["sessions", "send", "0a1b2c3d", "sigue"],
    ["sessions", "stop", "0a1b2c3d"],
    ["sessions", "close", "0a1b2c3d"],
    ["sessions", "archive", "0a1b2c3d"],
    ["sessions", "new", "hola"],
    ["sessions", "open", "s1"],
    ["sessions", "approve", "0a1b2c3d", "--id", "t1", "--allow"],
    ["workers", "restart"],
    ["workers", "start"],
    ["serve"],
]


@pytest.mark.parametrize("argv", WRITES, ids=lambda a: " ".join(a[:2]))
def test_a_write_refuses_unconfirmed_and_rehearses(
    stack: World, invoke: Invoke, argv: list[str]
) -> None:
    """Rule: no flag refuses, ``--dry-run`` answers without acting."""
    code, env = invoke("--json", *argv)
    assert code == 5 and env["error"] == "GuardError"
    code, env = invoke("--json", *argv, "--dry-run")
    assert code == 0 and env["data"]["dry_run"] and env["data"]["would"]
    assert stack.engines[0].sent == [] and stack.engines[0].acted == []
    assert stack.chat.posts == []


def test_confirmed_writes_act(stack: World, invoke: Invoke) -> None:
    stack.engines[0].pid = 4
    ok = "--confirm-prod-write"
    assert invoke("--json", "sessions", "send", "0a1b2c3d", "sigue", ok)[1]["data"] == {
        "sid": "0a1b2c3d",
        "response": "agent: sigue",
    }
    invoke("--json", "sessions", "stop", "0a1b2c3d", ok)
    invoke("--json", "sessions", "close", "0a1b2c3d", ok)
    assert stack.engines[0].acted == ["interrupt 4", "close 4"]
    _, env = invoke("--json", "sessions", "new", "hola", "--terminal", "none", ok)
    assert env["data"]["sid"] == "0a1b2c3d-x" and stack.engines[0].started[0]["terminal"] == "none"


def test_approve_allows_or_refuses_the_call_asked(stack: World, invoke: Invoke) -> None:
    """Rule: ``--allow`` and ``--deny`` reach the engine as they were given, for the call named."""
    given: list[Any] = []
    stack.engines[0].answer_permission = lambda *a: (given.append(a), (True, "ok"))[1]  # type: ignore[attr-defined]
    ok = "--confirm-prod-write"
    for flag in ("--allow", "--deny"):
        code, env = invoke("--json", "sessions", "approve", "0a1b2c3d", "--id", "t1", flag, ok)
        assert code == 0 and env["data"]["done"] is True
    assert [a[1:] for a in given] == [("t1", True), ("t1", False)]


def test_archive_refuses_a_workers_session(stack: World, invoke: Invoke) -> None:
    ok = "--confirm-prod-write"
    _, env = invoke("--json", "sessions", "archive", "0a1b2c3d", ok)
    assert env["data"]["result"] == "archivada"  # control
    stack.core.store.remember_worker("support-worker", {"sid": "0a1b2c3d-x"})
    _, env = invoke("--json", "sessions", "archive", "0a1b2c3d", ok)
    assert "worker `support-worker`" in env["data"]["result"]


def test_a_listing_does_not_need_valid_routes(stack: World, invoke: Invoke) -> None:
    """Rule: a routes file that is refused must not stop reading sessions; archiving reads it,
    and refuses rather than guess."""
    (stack.tmp / "routes.toml").write_text("route = 3")
    assert invoke("--json", "sessions", "list")[0] == 0
    argv = ["sessions", "archive", "0a1b2c3d", "--confirm-prod-write"]
    assert invoke("--json", *argv)[0] == 2


# --- items ------------------------------------------------------------------------------
@pytest.fixture
def seeded(stack: World) -> World:
    stack.deliver(top(ALERT_TEXT))
    stack.deliver(top("duda", channel=QA, ts=TS2))
    return stack


def test_items_list_get_and_set(seeded: World, invoke: Invoke) -> None:
    key = f"{ALERTS}:{TS}"
    _, env = invoke("items", "list", "--json")  # also after the subcommand
    assert [r["key"] for r in env["data"]] == [key, f"{QA}:{TS2}"]
    _, env = invoke("--json", "items", "list", "--kind", "question")
    assert [r["key"] for r in env["data"]] == [f"{QA}:{TS2}"]
    _, env = invoke("--json", "items", "get", seeded.chat.link(ALERTS, TS))
    assert env["data"]["ticket"] == "ABC-123"
    invoke("--json", "items", "set", key, "--status", "QA", "--note", "n", "--by", "triage")
    invoke("--json", "items", "set", key, "--handler", "agent-1")
    entry = seeded.core.ledger.get(key)
    assert entry is not None and (entry["note"], entry["handler"]) == ("n", "agent-1")
    assert [h["status"] for h in entry["history"]] == ["dispatched", "QA", "QA"]


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["get", f"{QA}:1.000001"], 4),
        (["set", f"{QA}:1.000001", "--status", "done"], 4),
        (["set", f"{QA}:{TS2}", "--status", "QA - Done"], 7),
        (["set", f"{QA}:{TS2}"], 7),
        (["set", f"{QA}:{TS2}", "--handler", " "], 7),
        (["list", "--kind", "x"], 7),
    ],
)
def test_items_refusals_change_nothing(
    seeded: World, invoke: Invoke, argv: list[str], code: int
) -> None:
    assert invoke("--json", "items", *argv)[0] == code
    entry = seeded.core.ledger.get(f"{QA}:{TS2}")
    assert entry is not None and entry["status"] == "dispatched"


# --- routes and workers -------------------------------------------------------------------
def test_routes_check_shows_and_refuses(
    stack: World, invoke: Invoke, project: Path, tmp_path: Path
) -> None:
    code, env = invoke("--json", "routes", "check")
    assert code == 0 and env["data"]["routes"][0]["mode"] == "auto"
    stack.core.store.remember_worker("support-worker", {"sid": "s"})
    _, env = invoke("--json", "routes", "check", "--workers")
    assert env["data"]["routes"][0]["worker"] == {"sid": "s", "next": "inject", "reason": ""}
    bad = tmp_path / "bad.toml"
    bad.write_text(route_toml(project, mode="yolo"))
    assert invoke("--json", "routes", "check", "--file", str(bad))[0] == 2


def test_routes_example_names_the_installed_runtimes_keys(stack: World, invoke: Invoke) -> None:
    _, env = invoke("--json", "routes", "example")
    assert "[[route]]" in env["data"]["example"] and "runtime: mode" in env["data"]["example"]


def test_workers_status_restart_and_doctor(stack: World, invoke: Invoke) -> None:
    stack.core.store.enqueue("support-worker", {"key": "k", "prompt": "p"})
    _, env = invoke("--json", "workers", "status")
    assert env["data"] == [
        {
            "worker": "support-worker",
            "profile": "support-worker",
            "enabled": True,
            "runtime": "worker",
            "pending": 1,
            "next": "inject",
            "reason": "",
        },
    ]
    stack.worker.restarted = Outcome("relaunch", record={"sid": "n"}, steps=("stop",))
    ok = "--confirm-prod-write"
    _, env = invoke("--json", "workers", "restart", ok)
    assert env["data"]["sid"] == "n" and env["data"]["steps"] == ["stop"]
    saved = json.loads((stack.tmp / "alerts.json").read_text())
    assert saved["workers"] == {"support-worker": {"sid": "n"}}
    assert len(saved["pending"]["support-worker"]) == 1
    stack.worker.restarted = Outcome("error", "mid-turn")
    code, env = invoke("--json", "workers", "restart", ok)
    assert code == 1 and not env["ok"] and env["message"] == "mid-turn"
    assert invoke("--json", "workers", "restart", "--session", "x", ok)[0] == 7
    code, env = invoke("--json", "workers", "restart", "--fresh", ok)
    assert code == 7 and "--fresh" in env["message"]
    asked: list[dict[str, Any]] = []
    stack.worker.restarts_fresh = True  # type: ignore[attr-defined]

    def fresh(*_: Any, **how: Any) -> Outcome:
        asked.append(how)
        return Outcome("relaunch")

    stack.worker.restart = fresh  # type: ignore[method-assign]
    assert invoke("--json", "workers", "restart", "--fresh", ok)[0] == 0
    assert asked == [{"wait": 0.0, "fresh": True}]
    assert invoke("--json", "workers", "doctor")[1]["data"]["ok"]
    stack.worker.doctor = lambda specs: {"ok": False}  # type: ignore[method-assign]
    assert invoke("--json", "workers", "doctor")[0] == 1


def test_workers_start_brings_up_what_is_not_running_from_the_routes(
    stack: World, invoke: Invoke
) -> None:
    """Rule: the session manager starts workers from its own configuration, through each one's
    runtime, and records what was started. A worker that cannot be started fails the command;
    one already running is left alone (control)."""
    ok = "--confirm-prod-write"
    stack.worker.ensured = Outcome("launch", "not running", record={"sid": "s1"}, launched=True)
    code, env = invoke("--json", "workers", "start", ok)
    assert code == 0 and env["data"]["workers"][0]["action"] == "launch"
    assert json.loads((stack.tmp / "alerts.json").read_text())["workers"] == {
        "support-worker": {"sid": "s1"}
    }
    assert stack.worker.calls == [("ensure", False)]
    stack.worker.ensured = Outcome("idle", "already running", warnings=("a namesake runs",))
    assert invoke("--json", "workers", "start", "--session", "support-worker", ok)[0] == 0
    # The launch is on file: a start moments later is told so, as the service would be.
    assert stack.worker.calls[-1] == ("ensure", True)
    stack.worker.ensured = Outcome("conflict", "a namesake runs", advice="close it")
    code, env = invoke("--json", "workers", "start", ok)
    assert code == 1 and env["data"]["workers"][0]["advice"] == "close it"
    assert invoke("--json", "workers", "start", "--session", "nobody", ok)[0] == 7


def test_cli_keeps_a_live_real_runtime_on_its_engine_and_switches_only_when_closed(
    stack: World, invoke: Invoke, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: CLI operations use runtime liveness before limits; closed workers may switch and
    switch back. The real runtime objects are installed; their tmux seams are tested separately.
    """
    from claude_sessions.runtime import RUNTIME as CLAUDE
    from codex_sessions.runtime import RUNTIME as CODEX

    live = {"claude": True, "codex": False}
    calls: list[tuple[str, str]] = []
    records: list[tuple[str, dict[str, Any]]] = []

    def plan(engine: str) -> dict[str, engine_limit.Choice]:
        return {"tech": engine_limit.Choice(engine, f"plan: {engine}")}

    monkeypatch.setattr(cli_routes.engine_limit, "choices", lambda *a, **k: plan("codex"))
    monkeypatch.setattr(CLAUDE, "live", lambda spec, record: live["claude"])
    monkeypatch.setattr(CODEX, "live", lambda spec, record: live["codex"])
    monkeypatch.setattr(CLAUDE, "inspect", lambda spec, record: Outcome("inject", "idle"))
    monkeypatch.setattr(CODEX, "inspect", lambda spec, record: Outcome("launch", "closed"))

    def ensure(engine: str, action: str) -> Any:
        def run(spec: Any, record: Any, *, recent: bool) -> Outcome:
            calls.append((engine, "ensure"))
            records.append((engine, dict(record)))
            return Outcome(action, record={"sid": engine})

        return run

    monkeypatch.setattr(CLAUDE, "ensure", ensure("claude", "idle"))
    monkeypatch.setattr(CODEX, "ensure", ensure("codex", "launch"))
    monkeypatch.setattr(
        CLAUDE,
        "restart",
        lambda spec, record, *, wait, fresh=False: (
            calls.append(("claude", "restart")) or Outcome("relaunch", record={"sid": "claude"})
        ),
    )
    text = (
        f"[profile.tech]\nengine = \"claude\"\ncwd = \"{project}\"\nlimit = 80\ninstances = 1\n"
        "[profile.tech.alternative]\nengine = \"codex\"\nmodel = \"test-model\"\n"
        "[profile.tech.codex]\nsandbox = \"danger-full-access\"\n"
    )
    text += route_toml(project, session=None, cwd=None, worker_profile="tech")
    (stack.tmp / "routes.toml").write_text(text)
    install(monkeypatch, engines=[], workers=[CLAUDE, CODEX], channels=[stack.chat])

    _, env = invoke("--json", "workers", "status")
    assert env["data"][0]["runtime"] == "claude"
    assert "next start would choose codex" in env["data"][0]["engine_reason"]
    assert invoke("--json", "workers", "start", "--confirm-prod-write")[0] == 0
    assert calls[-1] == ("claude", "ensure")
    assert records[-1] == ("claude", {})
    assert invoke("--json", "workers", "restart", "--confirm-prod-write")[0] == 0
    assert calls[-1] == ("claude", "restart")

    live["claude"] = False
    assert invoke("--json", "workers", "start", "--confirm-prod-write")[0] == 0
    assert calls[-1] == ("codex", "ensure")
    assert records[-1] == ("codex", {})
    monkeypatch.setattr(cli_routes.engine_limit, "choices", lambda *a, **k: plan("claude"))
    assert invoke("--json", "workers", "start", "--confirm-prod-write")[0] == 0
    assert calls[-1] == ("claude", "ensure")
    assert records[-1] == ("claude", {"sid": "claude"})

    # A Claude conflict also counts as live, but the pane belongs to Codex.
    live.update(claude=True, codex=True)
    monkeypatch.setattr(CLAUDE, "inspect", lambda spec, record: Outcome("conflict", "foreign pane"))
    monkeypatch.setattr(CODEX, "inspect", lambda spec, record: Outcome("inject", "idle"))
    monkeypatch.setattr(CODEX, "ensure", ensure("codex", "idle"))
    assert invoke("--json", "workers", "start", "--confirm-prod-write")[0] == 0
    assert calls[-1] == ("codex", "ensure")


# --- the service and the configuration ---------------------------------------------------
def test_serve_confirmed_serves(
    stack: World, invoke: Invoke, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[int] = []
    stack.chat.serve = lambda handler: served.append(1)  # type: ignore[method-assign]
    monkeypatch.delenv("AGENT_SESSIONS_ROUTES_FILE")  # no routes: nothing to ensure or drain
    monkeypatch.setattr(Watchdog, "run", lambda self, interval, sleep: None)
    with pytest.raises(AssertionError):  # it emits no envelope: it is a service
        invoke("--json", "serve", "--confirm-prod-write")
    assert served == [1]


def test_engines_and_health_show_requirements(stack: World, invoke: Invoke) -> None:
    stack.engines[0].needs = [
        {"program": "p", "level": "required", "satisfied": False, "purpose": "x", "install": "i"}
    ]
    _, env = invoke("--json", "engines")
    assert env["data"][0]["key"] == "agent" and env["data"][0]["requirements"][0]["program"] == "p"
    _, env = invoke("--json", "health")
    assert env["data"]["agent_ok"] and env["data"]["can_start"] is False


def test_config_show_and_example(stack: World, invoke: Invoke) -> None:
    _, env = invoke("--json", "config", "show")
    rows = {r["key"]: r for r in env["data"]}
    assert rows["state_file"]["source"] == "env AGENT_SESSIONS_STATE_FILE"
    assert rows["wait"]["source"] == "default"
    _, env = invoke("--json", "config", "example")
    assert "AGENT_SESSIONS_CONTROL_CHANNELS" in env["data"]["example"]


def test_a_usage_error_is_an_envelope_too(invoke: Invoke) -> None:
    code, env = invoke("--json", "sessions", "fly")
    assert code == 2 and not env["ok"]


def test_a_link_no_channel_recognises_is_refused(stack: World, invoke: Invoke) -> None:
    assert invoke("--json", "items", "get", "https://elsewhere.example.com/C1/2.0")[0] == 7


MANUAL = """
[profile.tech]
cwd = "{project}"
instances = 2
enabled = false
"""


def test_a_disabled_profile_starts_only_by_name_up_to_its_instances(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Rule: a disabled profile is not started with the rest; its sessions are started by name,
    each remembered as its, and no more of them run than it may have."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    _, env = invoke("--json", "workers", "start", "--confirm-prod-write")
    assert [r["worker"] for r in env["data"]["workers"]] == ["support-worker"]
    for name in ("tech-T-1", "tech-T-2"):
        code, env = invoke(
            "--json",
            "workers",
            "start",
            "--profile",
            "tech",
            "--session",
            name,
            "--confirm-prod-write",
        )
        assert code == 0 and [r["worker"] for r in env["data"]["workers"]] == [name]
    _, env = invoke("--json", "workers", "status")
    rows = {r["worker"]: (r["profile"], r["enabled"]) for r in env["data"]}
    assert rows == {
        "support-worker": ("support-worker", True),
        "tech-T-1": ("tech", False),
        "tech-T-2": ("tech", False),
    }
    third = ("--json", "workers", "start", "--profile", "tech", "--session", "tech-T-3")
    code, env = invoke(*third, "--confirm-prod-write")
    assert code != 0 and "already has 2 session(s) running" in env["message"]
    stack.worker.outcome = Outcome("launch")  # neither is running any more: room again
    assert invoke(*third, "--confirm-prod-write")[0] == 0


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (("--profile", "tech", "--session", "other-1"), "cannot be a session of profile 'tech'"),
        (("--profile", "tech"), "has several sessions: name this one"),
        (("--profile", "nope", "--session", "nope-1"), "'nope' is not a profile"),
        (("--session", "tech-T-9"), "'tech-T-9' is not a worker"),
    ],
)
def test_a_session_that_cannot_be_the_profiles_is_refused(
    stack: World, invoke: Invoke, project: Path, argv: tuple[str, ...], said: str
) -> None:
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    code, env = invoke("--json", "workers", "start", *argv, "--confirm-prod-write")
    assert code != 0 and said in env["message"]


def test_the_service_does_not_start_a_disabled_profile(tmp_path: Path, project: Path) -> None:
    """Rule: a disabled profile is not started, nor looked at, when the service starts; an
    enabled one beside it is (the control)."""
    text = route_toml(project) + f'\n[profile.tech]\ncwd = "{project}"\nenabled = false\n'
    world = World(tmp_path, text, [])
    assert world.core.delivery.ensure() == {"support-worker": "idle"}
    assert world.worker.calls == [("ensure", False)]


def test_sessions_of_several_start_only_by_name_and_count_however_they_start(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Failure (review): the limit was checked only with --profile; a remembered session named
    with --session, or a plain `workers start`, started past it."""
    text = route_toml(project) + MANUAL.format(project=project).replace("false", "true")
    (stack.tmp / "routes.toml").write_text(text)
    for name in ("tech-T-1", "tech-T-2"):
        argv = ("--profile", "tech", "--session", name)
        assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] == 0
    _, env = invoke("--json", "workers", "start", "--confirm-prod-write")
    assert [r["worker"] for r in env["data"]["workers"]] == ["support-worker"]
    stack.worker.outcome = Outcome("launch")
    argv = ("--profile", "tech", "--session", "tech-T-3")
    assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] == 0
    stack.worker.outcome = Outcome("inject")  # all three are up now
    code, env = invoke(
        "--json", "workers", "start", "--session", "tech-T-1", "--confirm-prod-write"
    )
    assert code != 0 and "already has 2 session(s) running" in env["message"]


def test_a_session_that_did_not_start_is_not_remembered_and_one_can_be_forgotten(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Failure (review): a typo or a failed launch stayed a session of the profile for good."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    stack.worker.ensured = Outcome("error", "cannot launch")
    argv = ("--profile", "tech", "--session", "tech-typo")
    assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] != 0
    _, env = invoke("--json", "workers", "status")
    assert [r["worker"] for r in env["data"]] == ["support-worker"]
    stack.worker.ensured = Outcome("idle", "already running")
    invoke(
        "--json",
        "workers",
        "start",
        "--profile",
        "tech",
        "--session",
        "tech-T-1",
        "--confirm-prod-write",
    )
    forget = ("--json", "workers", "forget", "--session", "tech-T-1", "--confirm-prod-write")
    code, env = invoke(*forget)
    assert code != 0 and "is running" in env["message"]  # the control: it is up
    stack.worker.outcome = Outcome("launch")
    assert invoke(*forget)[0] == 0
    _, env = invoke("--json", "workers", "status")
    assert [r["worker"] for r in env["data"]] == ["support-worker"]


def test_restart_without_a_session_is_still_the_routes_only_worker(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Failure (review): with a profile beside it, restart no longer found its one worker."""
    text = route_toml(project) + f'\n[profile.tech]\ncwd = "{project}"\nenabled = false\n'
    (stack.tmp / "routes.toml").write_text(text)
    stack.core.store.remember_worker("support-worker", {"sid": "s"})
    code, env = invoke("--json", "workers", "restart", "--confirm-prod-write")
    assert code == 0 and env["data"]["session"] == "support-worker"


def test_a_session_launched_then_failing_is_counted(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Failure (review): a launch that then reported an error left a process running that no
    count saw."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    stack.worker.ensured = Outcome("error", "verify failed", launched=True)
    argv = ("--profile", "tech", "--session", "tech-T-1")
    assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] != 0
    _, env = invoke("--json", "workers", "status")
    assert "tech-T-1" in [r["worker"] for r in env["data"]]


def test_forget_dry_run_says_what_the_real_one_would(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Failure (review): the dry run said it would forget a running session the real command
    refuses."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    invoke(
        "--json",
        "workers",
        "start",
        "--profile",
        "tech",
        "--session",
        "tech-T-1",
        "--confirm-prod-write",
    )
    code, env = invoke("--json", "workers", "forget", "--session", "tech-T-1", "--dry-run")
    assert code != 0 and "is running" in env["message"]


TWO_ENGINES = """
[profile.tech]
engine = "worker"
cwd = "{project}"
instances = 2
enabled = false
[profile.tech.other]
mode = "strict"
"""


def test_a_session_starts_on_the_engine_asked_for_and_keeps_it(
    stack: World, invoke: Invoke, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a session of a profile is started on any engine the profile has keys for, and
    status, restart and a later start know which one it runs on."""
    other = FakeWorker("other")
    install(
        monkeypatch, engines=stack.engines, workers=[stack.worker, other], channels=[stack.chat]
    )
    text = route_toml(project, worker="worker") + TWO_ENGINES.format(project=project)
    (stack.tmp / "routes.toml").write_text(text)
    argv = ("--profile", "tech", "--session", "tech-T-1", "--engine", "other")
    assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] == 0
    assert ("ensure", False) in other.calls and ("ensure", False) not in stack.worker.calls
    _, env = invoke("--json", "workers", "status")
    assert {r["worker"]: r["runtime"] for r in env["data"]}["tech-T-1"] == "other"
    code, env = invoke(
        "--json", "workers", "start", *argv[:4], "--engine", "worker", "--confirm-prod-write"
    )
    assert code != 0 and "is running on 'other'" in env["message"]
    code, env = invoke(
        "--json", "workers", "start", *argv[:4], "--engine", "nope", "--confirm-prod-write"
    )
    assert code != 0 and "no launch keys for engine 'nope'" in env["message"]


def test_engine_is_for_sessions_started_by_name(stack: World, invoke: Invoke) -> None:
    """Rule: a route's worker runs on its profile's engine; --engine is for sessions by name."""
    code, env = invoke("--json", "workers", "start", "--engine", "worker", "--confirm-prod-write")
    assert code != 0 and "use it with --profile" in env["message"]


def test_a_session_remembers_the_engine_itself_and_drops_the_others_record(
    stack: World, invoke: Invoke, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure (review): a session on the profile's own engine was stored as "the profile's",
    so editing `engine` moved it; and a move handed the old engine's record to the new one."""
    other = FakeWorker("other")
    install(
        monkeypatch, engines=stack.engines, workers=[stack.worker, other], channels=[stack.chat]
    )
    text = route_toml(project, worker="worker") + TWO_ENGINES.format(project=project)
    (stack.tmp / "routes.toml").write_text(text)
    # Its record, and no launch within the grace: it is stopped below, free to move.
    stack.worker.ensured = Outcome("idle", record={"sid": "old"})
    argv = ("--profile", "tech", "--session", "tech-T-1")
    assert invoke("--json", "workers", "start", *argv, "--confirm-prod-write")[0] == 0
    assert stack.core.store.engines() == {"tech-T-1": "worker"}
    stack.worker.outcome = Outcome("launch")  # it stopped: it may move
    seen: list[Any] = []
    other.ensure = lambda spec, record, *, recent: seen.append(record) or Outcome("idle")  # type: ignore[method-assign]
    assert (
        invoke("--json", "workers", "start", *argv, "--engine", "other", "--confirm-prod-write")[0]
        == 0
    )
    assert seen == [{}] and stack.core.store.engines() == {"tech-T-1": "other"}


def test_a_routes_worker_is_not_moved_to_another_engine(
    stack: World, invoke: Invoke, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure (review): --engine on a route's worker started it elsewhere while the routes
    kept handing it prompts on its own engine."""
    other = FakeWorker("other")
    install(
        monkeypatch, engines=stack.engines, workers=[stack.worker, other], channels=[stack.chat]
    )
    text = f"""
[profile.solo]
engine = "worker"
cwd = "{project}"
[profile.solo.other]
mode = "strict"
""" + route_toml(project, session=None, cwd=None, worker_profile="solo")
    (stack.tmp / "routes.toml").write_text(text)
    code, env = invoke(
        "--json",
        "workers",
        "start",
        "--profile",
        "solo",
        "--engine",
        "other",
        "--confirm-prod-write",
    )
    assert code != 0 and "is a route's worker" in env["message"]


def test_status_shows_a_session_its_profile_can_no_longer_start(
    stack: World, invoke: Invoke, project: Path
) -> None:
    """Rule: it is listed as unusable, and `forget` drops it."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    stack.core.store.remember_instance("tech-T-1", "tech", "gone")
    _, env = invoke("--json", "workers", "status")
    assert {r["worker"]: r["next"] for r in env["data"]}["tech-T-1"] == "unusable"
    assert (
        invoke("--json", "workers", "forget", "--session", "tech-T-1", "--confirm-prod-write")[0]
        == 0
    )
