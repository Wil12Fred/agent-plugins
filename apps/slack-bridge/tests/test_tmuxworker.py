"""The tmux worker: a visible, attachable Claude session the bridge owns and keeps in mode.

The failure this exists for: an alert typed into a session whose mode the operator changed
with Shift+Tab, which then stops on a permission prompt nobody sees. And its mirror image:
the bridge typing into, or killing, a session that merely shares the worker's name. Both
directions are pinned here, against a fake tmux; the real launch was measured by hand (see
the module docstring of :mod:`slackbridge.tmuxworker`).
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import make_config
from opscore.errors import ConfigError

from slackbridge import alerts, claude, items, routes, tmuxworker
from slackbridge.config import load
from slackbridge.routes import AlertRoute

CHANNEL = "C0ALERTS"
LOG = logging.getLogger("test-tmux")
SID = "11111111-2222-3333-4444-555555555555"
PID = 4321
FOOTER = {
    "dontAsk": "  ⏵⏵ don't ask on (shift+tab to cycle) · ← 2 agents",
    "manual": "  ⏸ manual mode on · ← 2 agents",
    "acceptEdits": "  ⏵⏵ accept edits on (shift+tab to cycle) · ← 2 agents",
    "plan": "  ⏸ plan mode on (shift+tab to cycle) · ← 2 agents",
    "auto": "  ⏵⏵ auto mode on (shift+tab to cycle) · ← 2 agents",
}


class FakeTmux:
    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.launched: list[tuple[str, str, list[str]]] = []
        self.killed: list[str] = []

    def exists(self, name: str) -> bool:
        return name in self.sessions

    def pane_pid(self, name: str) -> int | None:
        return self.sessions[name]["pid"]

    def capture(self, name: str) -> str:
        return "\n".join(["❯ ", "─" * 20, self.sessions[name]["footer"]])

    def kill(self, name: str) -> bool:
        self.killed.append(name)
        return self.sessions.pop(name, None) is not None

    def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        self.launched.append((name, cwd, argv))
        return True, ""


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    fake = FakeTmux()
    seen: dict[str, Any] = {"tmux": fake, "agents": [], "injected": []}
    monkeypatch.setattr(alerts, "tmux_ops", lambda: fake)
    # A recorded worker's conversation exists on disk unless a test says otherwise.
    monkeypatch.setattr(claude, "find_session", lambda sid: tmp_path / f"{sid}.jsonl")
    monkeypatch.setattr(claude, "agents", lambda: list(seen["agents"]))
    monkeypatch.setattr(
        claude,
        "send_live",
        lambda pid, msg: (seen["injected"].append((pid, msg)), (True, "tmux:worker"))[1],
    )
    route = AlertRoute(
        name="r",
        channels=frozenset({CHANNEL}),
        trigger="URGENT ALERT",
        session="support-worker",
        cwd=tmp_path,
        instructions="Haz X.",
        permission_mode="dontAsk",
        setting_sources=("project",),
    )
    seen["config"] = make_config(alert_routes=(route,))
    seen["store"] = alerts.AlertStore(tmp_path / "alerts.json")
    return seen


def ours(env: dict[str, Any], mode: str, status: str = "idle") -> None:
    """The recorded worker is running in its tmux session, footer showing ``mode``."""
    env["store"].remember_worker("support-worker", SID, tmux="support-worker")
    env["tmux"].sessions["support-worker"] = {"pid": PID, "footer": FOOTER[mode]}
    env["agents"] = [
        {
            "pid": PID,
            "kind": "interactive",
            "name": "support-worker",
            "sessionId": SID,
            "status": status,
            "cwd": "/w",
        }
    ]


def dispatch(env: dict[str, Any], at: str = "1795564509.1") -> str:
    event = alerts.classify(
        {"channel": CHANNEL, "ts": at, "user": "U0X", "text": "URGENT ALERT\nTicket: ABC-1"},
        env["config"],
        env["store"],
    )
    assert event is not None
    return alerts.dispatch(event, env["config"], env["store"], LOG)


def flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_no_worker_is_launched_in_a_detached_tmux_session_with_the_route_flags(
    env: dict[str, Any], tmp_path: Path
) -> None:
    """Rule: the worker runs where the operator can attach to it, in the route's mode, and
    carries its first prompt on the command line (measured: Claude submits it itself)."""
    assert dispatch(env) == "launch"
    [(name, cwd, argv)] = env["tmux"].launched
    assert (name, cwd) == ("support-worker", str(tmp_path))
    assert argv[0] == claude.CLAUDE_BIN and flag(argv, "--name") == "support-worker"
    assert flag(argv, "--permission-mode") == "dontAsk"
    assert flag(argv, "--permission-prompts") == "none"
    assert flag(argv, "--setting-sources") == "project"
    assert "--resume" not in argv and "ABC-1" in argv[-1]
    record = env["store"].worker_record("support-worker")
    assert record == {"sid": flag(argv, "--session-id"), "tmux": "support-worker"}
    assert env["injected"] == []


def test_a_recorded_worker_that_is_not_running_is_resumed(env: dict[str, Any]) -> None:
    """Rule: a relaunch keeps the conversation — `--resume <recorded sid>`."""
    env["store"].remember_worker("support-worker", SID, tmux="support-worker")
    assert dispatch(env) == "launch"
    [(_, _, argv)] = env["tmux"].launched
    assert flag(argv, "--resume") == SID and "--session-id" not in argv


def test_launch_records_the_session_id_published_by_claude(env: dict[str, Any]) -> None:
    """A changed interactive launch may fork its requested resume id; store the pane's real id."""
    env["tmux"].sessions["support-worker"] = {"pid": PID, "footer": FOOTER["dontAsk"]}
    env["agents"] = [
        {
            "pid": PID,
            "kind": "interactive",
            "name": "support-worker",
            "sessionId": "actual-session-id",
            "status": "idle",
        }
    ]
    route = env["config"].routes()[0]
    ok, _ = alerts._launch_tmux(route, env["store"], SID, None)
    assert ok
    assert env["store"].worker_session("support-worker") == "actual-session-id"


@pytest.mark.parametrize("status", ["idle", "busy"])
def test_our_worker_in_the_route_mode_gets_the_prompt_typed_in(
    env: dict[str, Any], status: str
) -> None:
    """Rule: our worker in mode is injected into — also mid-turn, because Claude queues what
    arrives while it works (measured: queue-operation enqueue/dequeue)."""
    ours(env, "dontAsk", status)
    assert dispatch(env) == "inject"
    [(pid, prompt)] = env["injected"]
    assert pid == PID and "ABC-1" in prompt
    assert env["tmux"].launched == [] and env["tmux"].killed == []


@pytest.mark.parametrize("mode", ["manual", "acceptEdits", "plan", "auto"])
def test_a_shift_tabbed_worker_is_killed_and_resumed_in_the_route_mode(
    env: dict[str, Any], mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the footer is the live mode (measured: the transcript only learns of a Shift+Tab
    with the next prompt), so a stale transcript saying dontAsk must not win."""
    monkeypatch.setattr(tmuxworker.worker, "last_mode", lambda path: "dontAsk")
    ours(env, mode)
    assert dispatch(env) == "relaunch"
    assert env["tmux"].killed == ["support-worker"] and env["injected"] == []
    [(_, _, argv)] = env["tmux"].launched
    assert flag(argv, "--resume") == SID and flag(argv, "--permission-mode") == "dontAsk"


def test_a_wrong_mode_worker_mid_turn_is_not_killed(env: dict[str, Any]) -> None:
    """Rule: killing it would lose the turn; the prompt waits in the bridge's queue."""
    ours(env, "manual", "busy")
    assert dispatch(env) == "queued"
    assert env["tmux"].killed == [] and env["tmux"].launched == [] and env["injected"] == []
    assert len(env["store"].pending("support-worker")) == 1


def test_the_transcript_is_the_fallback_when_the_footer_shows_no_mode(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    ours(env, "dontAsk")
    env["tmux"].sessions["support-worker"]["footer"] = "(no footer)"
    monkeypatch.setattr(tmuxworker.worker, "last_mode", lambda path: "default")
    monkeypatch.setattr(tmuxworker.worker, "transcript", lambda w, projects=None: None)
    assert dispatch(env) == "relaunch"  # "default" is the transcript's name for manual


@pytest.mark.parametrize(
    "record",
    [None, {"sid": "99999999-0000-0000-0000-000000000000", "tmux": "support-worker"}],
)
def test_a_tmux_session_that_is_not_the_recorded_worker_is_left_alone(
    env: dict[str, Any], record: dict[str, str] | None
) -> None:
    """Rule: only the pid whose tmux session AND session id match the recorded worker is
    ours. Anything else with the name is neither typed into nor killed."""
    ours(env, "manual")
    env["store"]._workers.clear()
    if record:
        env["store"].remember_worker("support-worker", record["sid"], tmux=record["tmux"])
    assert dispatch(env) == "error"
    assert env["tmux"].killed == [] and env["tmux"].launched == [] and env["injected"] == []
    entry = items.ItemLedger().get(f"{CHANNEL}:1795564509.1")
    assert entry is not None and entry["status"] == items.DISPATCH_ERROR


NEXT = "aaaaaaaa-0000-4000-8000-000000000001"
NEXT_SID = "bbbbbbbb-0000-4000-8000-000000000002"
DAEMON_PID = 2308110


def continued(tmp_path: Path, sid: str, into: str) -> None:
    """Write the ``continued-in`` record Claude Code leaves in a transcript it moved out of."""
    record = {"type": "continued-in", "sessionId": sid, "continuedInSessionId": into}
    (tmp_path / f"{sid}.jsonl").write_text(
        '{"type": "custom-title"}\n' + json.dumps(record) + "\n", encoding="utf-8"
    )


def moved_to_daemon(env: dict[str, Any], tmp_path: Path, name: str = "support-worker (5)") -> None:
    """Measured 2026-12-01: the TUI still runs in the pane, but ``claude agents`` lists the
    session under a daemon pid, a new session id and a suffixed name."""
    ours(env, "dontAsk")
    env["agents"] = [
        {
            "pid": DAEMON_PID,
            "id": NEXT[:8],
            "kind": "background",
            "name": name,
            "sessionId": NEXT_SID,
            "status": "idle",
            "cwd": str(tmp_path),
        }
    ]


def test_a_worker_that_continued_in_a_daemon_session_is_still_ours(
    env: dict[str, Any], tmp_path: Path
) -> None:
    """Rule: a worker the recorded transcript says it continued in is ours — typed into
    through its pane (not the daemon pid), and recorded under its new id."""
    moved_to_daemon(env, tmp_path)
    continued(tmp_path, SID, NEXT)
    assert dispatch(env) == "inject"
    [(pid, prompt)] = env["injected"]
    assert pid == PID and "ABC-1" in prompt
    assert env["tmux"].launched == [] and env["tmux"].killed == []
    assert env["store"].worker_record("support-worker") == {
        "sid": NEXT_SID,
        "tmux": "support-worker",
    }
    # The next hand-over finds it by its recorded id, still under the daemon pid.
    assert dispatch(env, "1795564509.2") == "inject"
    assert [pid for pid, _ in env["injected"]] == [PID, PID]


def test_a_daemon_session_the_transcript_does_not_name_is_not_adopted(
    env: dict[str, Any], tmp_path: Path
) -> None:
    """Rule: without the ``continued-in`` link it is somebody else's session — refuse."""
    moved_to_daemon(env, tmp_path)
    assert dispatch(env) == "error"
    assert env["injected"] == [] and env["tmux"].killed == []
    assert env["store"].worker_session("support-worker") == SID


@pytest.mark.parametrize("name", ["support-worker-2", "other", "support-worker (x)"])
def test_a_linked_session_under_another_name_is_not_adopted(
    env: dict[str, Any], tmp_path: Path, name: str
) -> None:
    moved_to_daemon(env, tmp_path, name=name)
    continued(tmp_path, SID, NEXT)
    assert dispatch(env) == "error"
    assert env["injected"] == []


def test_a_linked_session_in_another_directory_is_not_adopted(
    env: dict[str, Any], tmp_path: Path
) -> None:
    moved_to_daemon(env, tmp_path)
    env["agents"][0]["cwd"] = "/somewhere/else"
    continued(tmp_path, SID, NEXT)
    assert dispatch(env) == "error"
    assert env["injected"] == []


def test_the_pane_process_reporting_its_continued_session_is_adopted(
    env: dict[str, Any], tmp_path: Path
) -> None:
    """The earlier shape of the same move: pane pid unchanged, session id new."""
    ours(env, "dontAsk")
    env["agents"][0]["sessionId"] = NEXT_SID
    env["agents"][0]["cwd"] = str(tmp_path)
    continued(tmp_path, SID, NEXT_SID)
    assert dispatch(env) == "inject"
    assert env["store"].worker_session("support-worker") == NEXT_SID


def test_the_continuation_chain_is_followed_and_cycle_safe() -> None:
    links = {"a": "b", "b": "c", "c": "a"}
    assert tmuxworker.continuation("a", links.get) == ["a", "b", "c"]
    assert tmuxworker.continuation("z", links.get) == ["z"]


def test_the_failure_notice_advises_by_cause(env: dict[str, Any]) -> None:
    route = env["config"].routes()[0]
    backend_why = "backend 'ollama' is unavailable for model 'qwen3-coder:30b'"
    assert "Ollama" in alerts._failure_action(route, backend_why)
    other = alerts._failure_action(route, "tmux session 'support-worker' runs no Claude session")
    assert "Ollama" not in other and "tmux attach -t support-worker" in other


def test_an_interactive_namesake_outside_tmux_is_never_typed_into(env: dict[str, Any]) -> None:
    env["agents"] = [
        {"pid": 777, "kind": "interactive", "name": "support-worker", "sessionId": "other"}
    ]
    assert dispatch(env) == "launch"
    assert env["injected"] == []


def test_a_launch_moments_ago_queues_instead_of_launching_twice(env: dict[str, Any]) -> None:
    assert dispatch(env, "1795564509.1") == "launch"
    assert dispatch(env, "1795564509.2") == "queued"
    assert len(env["tmux"].launched) == 1


def test_on_start_a_missing_worker_is_launched_without_a_prompt(env: dict[str, Any]) -> None:
    """Rule: after the listener connects the worker is ensured first; the catch-up follows."""
    assert alerts.ensure_workers(env["config"], env["store"], LOG) == {"support-worker": "launch"}
    [(_, _, argv)] = env["tmux"].launched
    assert argv[-2] == "--session-id"  # nothing after the id: no prompt
    alerts._launched.clear()
    ours(env, "dontAsk")
    env["tmux"].launched.clear()
    assert alerts.ensure_workers(env["config"], env["store"], LOG) == {"support-worker": "inject"}
    assert env["tmux"].launched == []  # a running worker is left as it is


def test_the_queue_is_injected_once_the_launch_is_listed(env: dict[str, Any]) -> None:
    dispatch(env, "1795564509.1")
    dispatch(env, "1795564509.2")  # queued during the grace
    sid = env["store"].worker_session("support-worker")
    alerts._launched["support-worker"] = time.monotonic() - alerts.LAUNCH_GRACE - 1
    ours(env, "dontAsk")
    env["store"].remember_worker("support-worker", sid, tmux="support-worker")
    env["agents"][0]["sessionId"] = sid
    assert alerts.drain(env["config"], env["store"], LOG) == {"support-worker": "inject"}
    [(_, prompt)] = env["injected"]
    assert "1795564509.2" in prompt


@pytest.mark.parametrize(("mode", "line"), sorted(FOOTER.items()))
def test_every_measured_footer_reads_as_its_mode(mode: str, line: str) -> None:
    assert tmuxworker.footer_mode("x\n" + line + "\n") == mode
    assert tmuxworker.footer_mode("no mode here") is None


# --- configuration ---------------------------------------------------------------
def _toml(tmp_path: Path, **keys: str) -> str:
    lines = [
        "[[route]]",
        'name = "r"',
        'channels = ["C0A"]',
        'trigger = "X"',
        'instructions = "y"',
        f'cwd = "{tmp_path}"',
    ]
    keys.setdefault("session", "support-worker")
    lines += [f'{k} = "{v}"' for k, v in keys.items()]
    return "\n".join(lines) + "\n"


def test_terminal_defaults_to_tmux_and_only_takes_tmux_or_background(tmp_path: Path) -> None:
    assert routes.parse(_toml(tmp_path), "f").routes[0].terminal == "tmux"
    bg = routes.parse(_toml(tmp_path, terminal="background"), "f").routes[0]
    assert bg.terminal == "background"
    for bad in ("vscode", "konsole", ""):
        with pytest.raises(ConfigError, match="'terminal'"):
            routes.parse(_toml(tmp_path, terminal=bad), "f")


def test_a_tmux_worker_needs_tmux_and_a_name_tmux_can_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: refuse at startup rather than fail at the first alert."""
    with pytest.raises(ConfigError, match="tmux cannot name"):
        routes.parse(_toml(tmp_path, session="a.b"), "f")
    assert routes.parse(_toml(tmp_path, session="a.b", terminal="background"), "f").routes
    monkeypatch.setattr(routes.shutil, "which", lambda _b: None)
    with pytest.raises(ConfigError, match="tmux is not installed"):
        routes.parse(_toml(tmp_path), "f")


def test_the_env_route_takes_its_terminal_from_slack_alerts_terminal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for key in list(os.environ):
        if key.startswith("SLACK_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.setenv("SLACK_ALERTS_CHANNEL_ID", "C0A")
    monkeypatch.setenv("SLACK_ALERTS_TRIGGER", "X")
    monkeypatch.setenv("SLACK_ALERTS_SESSION_NAME", "w")
    assert load().routes()[0].terminal == "tmux"
    monkeypatch.setenv("SLACK_ALERTS_TERMINAL", "background")
    assert load().routes()[0].terminal == "background"
    monkeypatch.setenv("SLACK_ALERTS_TERMINAL", "vscode")
    with pytest.raises(ConfigError, match="SLACK_ALERTS_TERMINAL"):
        load()


def test_tmux_targets_are_exact_and_pane_commands_name_a_pane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (measured live): a bare name is a prefix match, so `=name` is used; and pane
    commands need `=name:` — `capture-pane -t =name` fails, which read as "no footer" and
    hid a Shift+Tab until the transcript caught up."""
    calls: list[tuple[str, ...]] = []

    def fake(*args: str) -> Any:
        calls.append(args)
        return type("R", (), {"returncode": 0, "stdout": "123\n", "stderr": ""})()

    monkeypatch.setattr(tmuxworker, "_tmux", fake)
    monkeypatch.setattr(tmuxworker, "_run", fake)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    ops = tmuxworker.Tmux()
    ops.exists("w")
    ops.pane_pid("w")
    ops.capture("w")
    ops.kill("w")
    ops.launch("w", "/tmp", ["claude"])
    targets = {c[0]: c[c.index("-t") + 1] for c in calls if "-t" in c}
    assert targets == {
        "has-session": "=w",
        "list-panes": "=w:",
        "capture-pane": "=w:",
        "kill-session": "=w",
    }
    [launch] = [c for c in calls if c[0] == "new-session"]
    assert launch[:4] == ("new-session", "-d", "-s", "w") and launch[-1] == "claude"


def test_the_transcript_default_mode_is_manual(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule (measured): Shift+Tab to "manual" is recorded in the transcript as "default"; a
    manual route must not relaunch its worker forever over the spelling."""
    route = AlertRoute(
        name="r",
        channels=frozenset({CHANNEL}),
        trigger="URGENT ALERT",
        session="support-worker",
        cwd=tmp_path,
        instructions="Haz X.",
        permission_mode="manual",
    )
    env["config"] = make_config(alert_routes=(route,))
    ours(env, "dontAsk")
    env["tmux"].sessions["support-worker"]["footer"] = "(no footer)"
    monkeypatch.setattr(tmuxworker.worker, "last_mode", lambda path: "default")
    monkeypatch.setattr(tmuxworker.worker, "transcript", lambda w, projects=None: None)
    assert dispatch(env) == "inject"


def test_a_recorded_session_without_a_transcript_is_started_fresh_under_its_id() -> None:
    """Rule: `--resume` of a conversation that never had a turn exits at once and takes the
    tmux session with it; the same id is started fresh instead."""
    route = AlertRoute(
        name="r",
        channels=frozenset({CHANNEL}),
        trigger="*",
        session="w",
        cwd=Path("/srv"),
        instructions="x",
        permission_mode="dontAsk",
    )
    argv, sid = tmuxworker.command(
        route, resume="sid-1", prompt=None, has_transcript=lambda s: False
    )
    assert sid == "sid-1" and argv[-2:] == ["--session-id", "sid-1"]
    argv, _ = tmuxworker.command(route, resume="sid-1", prompt=None, has_transcript=lambda s: True)
    assert argv[-2:] == ["--resume", "sid-1"]


def test_worker_launch_carries_the_explicit_instructions_file(tmp_path: Path) -> None:
    prompt = tmp_path / "support-worker.md"
    prompt.write_text("rules", encoding="utf-8")
    route = AlertRoute(
        name="r",
        channels=frozenset({CHANNEL}),
        trigger="*",
        session="w",
        cwd=tmp_path,
        instructions="x",
        instructions_file=prompt,
        permission_mode="dontAsk",
    )
    argv, _ = tmuxworker.command(route, resume=None, prompt=None)
    assert argv[argv.index("--append-system-prompt-file") + 1] == str(prompt)


def test_under_systemd_the_worker_is_launched_in_its_own_scope() -> None:
    """Rule: a restart of the bridge's unit (KillMode=control-group) must not kill the worker,
    so the tmux launch leaves the unit's cgroup through a transient scope."""
    scoped = tmuxworker.launch_argv("w", "/srv", ["claude"], scoped=True)
    assert scoped[:3] == ["systemd-run", "--user", "--scope"]
    assert scoped[scoped.index("tmux") :][:4] == ["tmux", "new-session", "-d", "-s"]
    assert tmuxworker.launch_argv("w", "/srv", ["claude"], scoped=False)[0] == "tmux"


def test_systemd_scope_forwards_backend_context_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: a transient scope must not drop the context discovered by the bridge."""
    monkeypatch.setenv("AGENT_BACKEND", "ollama")
    monkeypatch.setenv("AGENT_MODEL", "model-not-loaded")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "65536")
    monkeypatch.setenv("CLAUDE_CODE_MAX_CONTEXT_TOKENS", "65536")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:11434")

    command = tmuxworker.launch_argv("w", "/srv", ["claude"], scoped=True)

    assert "--setenv=CLAUDE_CODE_MAX_CONTEXT_TOKENS=65536" in command
    assert "--setenv=ANTHROPIC_BASE_URL=http://127.0.0.1:11434" in command


def test_remote_control_adds_the_flag_named_after_the_worker(tmp_path: Path) -> None:
    """Rule: a route with remote_control = true launches its worker reachable remotely, named
    after the session (a worker under --setting-sources project never reads the user-level
    remoteControlAtStartup); without the key the flag is absent."""
    on = routes.parse(_toml(tmp_path) + "remote_control = true\n", "f").routes[0]
    flags = on.launch_flags()
    assert flags[flags.index("--remote-control") + 1] == on.session
    off = routes.parse(_toml(tmp_path), "f").routes[0]
    assert "--remote-control" not in off.launch_flags()


def test_remote_control_must_be_a_boolean(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="remote_control"):
        routes.parse(_toml(tmp_path, remote_control="yes"), "f")


# --- a worker parked on a background job (the `←` key) ------------------------------------
JOB = "cccccccc"
JOB_SID = "dddddddd-0000-4000-8000-000000000003"


class Control:
    """The control channel: what the bridge told the operator."""

    def __init__(self) -> None:
        self.posts: list[str] = []

    def chat_postMessage(self, *, channel: str, text: str) -> None:
        self.posts.append(text)


def parked(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Measured 2026-12-02: the pane's own state file names the job its conversation moved to;
    no listing shows the pane and no transcript links the recorded id to the live one."""
    ours(env, "dontAsk")
    env["agents"] = []
    record = {"pid": PID, "name": "support-worker", "cwd": str(tmp_path), "parkedJobId": JOB}
    monkeypatch.setattr(claude, "session_file", lambda pid: record if pid == PID else None)
    monkeypatch.setattr(
        tmuxworker, "_argv", lambda pid: ["claude", "--name", "support-worker", "--resume", SID]
    )


def job(tmp_path: Path, **change: Any) -> dict[str, Any]:
    return {
        "pid": DAEMON_PID,
        "id": JOB,
        "kind": "background",
        "name": "support-worker (5)",
        "sessionId": JOB_SID,
        "status": "idle",
        "cwd": str(tmp_path),
        **change,
    }


def test_a_parked_worker_is_followed_to_its_live_job(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the job our pane is parked on is our worker, whatever its session id is now."""
    parked(env, monkeypatch, tmp_path)
    env["agents"] = [job(tmp_path)]
    assert dispatch(env) == "inject"
    assert [pid for pid, _ in env["injected"]] == [PID] and env["tmux"].killed == []
    assert env["store"].worker_session("support-worker") == JOB_SID


def test_a_parked_worker_whose_job_is_gone_is_relaunched_on_start(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: an empty pane with no job behind it is no worker; waiting loses the alerts."""
    parked(env, monkeypatch, tmp_path)
    out = alerts.ensure_workers(env["config"], env["store"], LOG)
    assert out == {"support-worker": "launch"} and env["tmux"].killed == ["support-worker"]
    assert flag(env["tmux"].launched[0][2], "--resume") == SID


@pytest.mark.parametrize("case", ["argv", "name", "dir", "not parked"])
def test_a_pane_that_is_not_provably_ours_is_left_alone_and_announced(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    """Control: a stranger's pane is never killed; the operator is told on start, once —
    it used to be a log line only, and the first notice came with a lost alert."""
    parked(env, monkeypatch, tmp_path)
    record = dict(claude.session_file(PID) or {})
    if case == "argv":
        monkeypatch.setattr(tmuxworker, "_argv", lambda pid: ["claude"])
    record.update({"name": {"name": "other"}, "dir": {"cwd": "/else"}}.get(case, {}))
    if case == "not parked":
        record.pop("parkedJobId")
    monkeypatch.setattr(claude, "session_file", lambda pid: record)
    alerts._failure_notices.clear()
    control = Control()
    for _ in range(2):
        out = alerts.ensure_workers(env["config"], env["store"], LOG, control)
        assert out == {"support-worker": "conflict"}
    assert env["tmux"].killed == [] and env["tmux"].launched == []
    assert len(control.posts) == 1 and "El agente `support-worker`" in control.posts[0]


def test_a_healthy_worker_is_not_announced(env: dict[str, Any]) -> None:
    ours(env, "dontAsk")
    control = Control()
    alerts.ensure_workers(env["config"], env["store"], LOG, control)
    assert control.posts == []


def session_state(folder: Path, **change: Any) -> None:
    folder.mkdir(exist_ok=True)
    data = {
        "pid": os.getpid(),
        "procStart": claude._proc_start(os.getpid()),
        "kind": "bg",
        "jobId": JOB,
        "name": "support-worker",
        "sessionId": JOB_SID,
        **change,
    }
    (folder / "x.json").write_text(json.dumps(data))


@pytest.mark.parametrize(
    ("change", "seen"),
    [({}, True), ({"procStart": "1"}, False), ({"jobId": None}, False), ({"kind": "x"}, False)],
)
def test_a_running_job_the_listing_omits_is_added(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, change: dict[str, Any], seen: bool
) -> None:
    """Rule: `claude agents` drops a job whose folder moved though its process lives; a reused
    pid or a session that is not a job is not added."""
    monkeypatch.setattr(claude, "SESSION_FILES", tmp_path / "s")
    monkeypatch.setattr(claude, "_listed_agents", list)
    session_state(tmp_path / "s", **change)
    assert [a["id"] for a in claude.agents()] == ([JOB] if seen else [])


def test_a_listed_job_is_not_duplicated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(claude, "SESSION_FILES", tmp_path / "s")
    monkeypatch.setattr(claude, "_listed_agents", lambda: [{"pid": os.getpid()}])
    session_state(tmp_path / "s")
    assert len(claude.agents()) == 1


def test_a_running_session_is_never_archived(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(claude, "SESSION_FILES", tmp_path / "s")
    monkeypatch.setattr(claude, "_listed_agents", list)
    monkeypatch.setattr(claude, "find_session", lambda sid: pytest.fail("must not get this far"))
    session_state(tmp_path / "s", kind="interactive", jobId=None, parkedJobId=JOB)
    assert "sigue activa" in claude.archive_session(JOB_SID)


def test_a_recorded_worker_session_is_never_archived(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the next launch resumes it, running or not. Control: another session archives."""
    from slackbridge import codex, config, sessions

    env["store"].remember_worker("support-worker", SID, tmux="support-worker")
    monkeypatch.setattr(config, "load", lambda: env["config"])
    monkeypatch.setattr(alerts, "store_for", lambda _c: env["store"])
    monkeypatch.setattr(codex, "resolve_session", lambda sid: (None, "no"))
    monkeypatch.setattr(claude, "resolve_sid", lambda sid: sid)
    monkeypatch.setattr(claude, "archive_session", lambda sid: "archivada")
    assert "worker `support-worker`" in sessions.archive(SID)
    assert sessions.archive(JOB_SID) == "archivada"


def test_nothing_is_typed_into_the_agents_view(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the agents view turns typed text into a new session, so it is refused."""
    parked(env, monkeypatch, tmp_path)
    env["agents"] = [job(tmp_path)]
    env["tmux"].sessions["support-worker"]["footer"] = "❯ " + tmuxworker.AGENTS_VIEW
    assert dispatch(env) == "error"
    assert env["injected"] == [] and env["tmux"].killed == []
