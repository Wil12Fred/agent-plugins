"""The Codex worker runtime: its declaration, its decision, and what it does about it.

No test starts tmux or Codex: the pane, the processes and the transcripts are fakes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from codex_sessions import runtime, workerspec
from codex_sessions.runtime import RUNTIME
from codex_sessions.workerspec import CodexWorker

COMPOSER = "› Ask Codex to do anything"
THREAD = "01a241ee-b49f-7481-91c3-178f05244d1d"


@dataclass
class FakeTmux:
    sessions: dict[str, int] = field(default_factory=dict)
    screen: str = COMPOSER
    launched: list[tuple[str, str, list[str]]] = field(default_factory=list)
    killed: list[str] = field(default_factory=list)
    next_pid: int = 500

    def exists(self, name: str) -> bool:
        return name in self.sessions

    def pane_pid(self, name: str) -> int | None:
        return self.sessions.get(name)

    def capture(self, name: str) -> str:
        return self.screen

    def kill(self, name: str) -> bool:
        self.killed.append(name)
        return self.sessions.pop(name, None) is not None

    def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        self.launched.append((name, cwd, argv))
        self.sessions[name] = self.next_pid
        return True, ""


@dataclass
class Machine:
    tmux: FakeTmux
    argv: dict[int, list[str]] = field(default_factory=dict)
    live: dict[str, int] = field(default_factory=dict)
    busy: set[str] = field(default_factory=set)
    typed: list[tuple[int, str]] = field(default_factory=list)


@pytest.fixture
def spec(tmp_path: Path) -> CodexWorker:
    found, _ = workerspec.parse({"session": "worker", "cwd": str(tmp_path)}, "route")
    return found


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch, spec: CodexWorker) -> Machine:
    m = Machine(FakeTmux())
    monkeypatch.setattr(runtime, "tmux_ops", lambda: m.tmux)
    monkeypatch.setattr(runtime, "clients", lambda: dict(m.live))
    monkeypatch.setattr(runtime, "command_line", lambda pid: m.argv.get(pid, []))
    monkeypatch.setattr(runtime, "running", lambda sid: sid in m.busy)
    monkeypatch.setattr(runtime, "process_id", lambda pid: f"proc-{pid}" if pid else None)

    def type_into(pid: int, prompt: str) -> tuple[bool, str]:
        m.typed.append((pid, prompt))
        return True, "typed"

    monkeypatch.setattr(runtime, "type_into", type_into)
    return m


def running_worker(m: Machine, spec: CodexWorker, *, pid: int = 42, **argv: Any) -> None:
    m.tmux.sessions[spec.session] = pid
    m.argv[pid] = argv.get("argv") or ["/opt/bin/codex", *spec.launch_flags()]


# --- the declaration ---------------------------------------------------------
def test_a_worker_asks_for_no_approval_unless_told(tmp_path: Path) -> None:
    """Rule: nobody sits at a worker's terminal, so by default nothing waits on a person."""
    plain, _ = workerspec.parse({"session": "w", "cwd": str(tmp_path)}, "r")
    asked, _ = workerspec.parse(
        {"session": "w", "cwd": str(tmp_path), "approval": "on-request"}, "r"
    )
    assert plain.launch_flags()[:2] == ["--ask-for-approval", "never"]
    assert asked.launch_flags()[:2] == ["--ask-for-approval", "on-request"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("sandbox", "everything"),
        ("approval", "sometimes"),
        ("config", ["no-equals-sign"]),
        ("session", "has.dot"),
        ("cwd", "relative/dir"),
    ],
)
def test_a_value_codex_would_misread_is_refused(tmp_path: Path, key: str, value: Any) -> None:
    """Rule: a worker started silently wrong is worse than one that does not start."""
    raw: dict[str, Any] = {"session": "w", "cwd": str(tmp_path), key: value}
    with pytest.raises(ConfigError, match=key):
        workerspec.parse(raw, "route 1")


def test_every_declared_option_reaches_the_command_and_an_unknown_key_warns(
    tmp_path: Path,
) -> None:
    """Control for the refusals: valid keys are accepted, in the order they are written."""
    found, warnings = workerspec.parse(
        {
            "session": "w",
            "cwd": str(tmp_path),
            "sandbox": "workspace-write",
            "model": "m1",
            "profile": "p",
            "config": ['mcp_servers.x.url="http://localhost:1/mcp"'],
            "sandbx": "typo",
        },
        "route 1",
    )
    assert found.launch_flags() == [
        "--ask-for-approval",
        "never",
        "--sandbox",
        "workspace-write",
        "--model",
        "m1",
        "--profile",
        "p",
        "--config",
        'mcp_servers.x.url="http://localhost:1/mcp"',
    ]
    assert warnings == ["route 1: unknown key 'sandbx' ignored"]


def test_a_prompt_is_always_text_to_the_model(spec: CodexWorker) -> None:
    """Rule: a prompt that starts with a dash would be read as an option without ``--``."""
    argv = spec.command("codex", resume=THREAD, prompt="-x")
    assert argv[:3] == ["codex", "resume", THREAD]
    assert argv[-2:] == ["--", "-x"]
    assert spec.started_with(argv)
    assert spec.command("codex", resume=None, prompt=None) == ["codex", *spec.launch_flags()]


def test_a_worker_started_with_other_options_is_told_apart(spec: CodexWorker) -> None:
    """Rule: the running command line, not a remembered one, says how it was started."""
    assert spec.started_with(["codex", *spec.launch_flags()])
    assert not spec.started_with(["codex", "--ask-for-approval", "on-request"])
    assert not spec.started_with(["codex", *spec.launch_flags(), "--search"])


# --- the decision ------------------------------------------------------------
def test_a_worker_not_running_is_launched_on_its_thread(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: a worker that died continues its conversation; one never seen starts one."""
    record = {"tmux": "worker", "sid": THREAD}
    found = runtime.plan(spec, record, recent=False)
    assert (found.action, found.sid) == ("launch", THREAD)
    assert runtime.plan(spec, {}, recent=False).sid is None


def test_a_thread_open_in_another_codex_is_a_conflict(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a second client cannot resume a thread another holds; launching would fail
    later and less clearly."""
    machine.live[THREAD] = 999
    found = runtime.plan(spec, {"tmux": "worker", "sid": THREAD}, recent=False)
    assert found.action == "conflict"


def test_the_launcher_of_a_worker_just_started_is_not_a_dead_pane(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (measured): for ~0.3s after the launch the pane runs ``node …/codex``, and the
    first hand-over relaunched a healthy worker. Within the grace it is starting."""
    running_worker(machine, spec, argv=["node", "/usr/bin/codex"])
    assert runtime.plan(spec, {}, recent=True).action == "busy"
    late = runtime.plan(spec, {}, recent=False)
    assert (late.action, late.dead) == ("relaunch", True)


def test_a_turn_in_progress_keeps_the_prompt_queued(machine: Machine, spec: CodexWorker) -> None:
    """Rule: nothing is typed into a worker mid-turn; its thread is found from its process."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    machine.busy.add(THREAD)
    assert runtime.plan(spec, {}, recent=False).action == "busy"
    machine.busy.clear()
    assert runtime.plan(spec, {}, recent=False).action == "inject"


def test_a_pane_without_a_composer_needs_a_person(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a dialog hides the composer; typing into it would answer the dialog."""
    running_worker(machine, spec)
    machine.tmux.screen = "Allow command? [y/n]"
    found = runtime.plan(spec, {}, recent=False)
    assert (found.action, found.needs) == ("busy", "view")


def test_a_worker_in_the_wrong_mode_is_relaunched(machine: Machine, spec: CodexWorker) -> None:
    """Rule: one worker has one mode; a changed declaration takes effect at the next prompt."""
    running_worker(machine, spec, argv=["codex", "--ask-for-approval", "on-request"])
    found = runtime.plan(spec, {}, recent=False)
    assert (found.action, found.dead) == ("relaunch", False)


# --- acting ------------------------------------------------------------------
def test_an_idle_worker_is_typed_into_and_its_thread_adopted(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: the thread a worker is on is remembered, so it can be resumed after it dies."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    done = RUNTIME.deliver(spec, {}, "hello", recent=False)
    assert (done.action, done.launched) == ("inject", False)
    assert machine.typed == [(42, "hello")]
    assert done.record == {"tmux": "worker", "sid": THREAD, "proc": "proc-42"}
    assert machine.tmux.launched == []


def test_a_launch_carries_the_prompt_and_resumes(machine: Machine, spec: CodexWorker) -> None:
    """Rule: the prompt that found the worker down is not lost: it starts the next turn."""
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    [(name, _, argv)] = machine.tmux.launched
    assert (done.action, done.launched, name) == ("launch", True, "worker")
    assert argv[1:3] == ["resume", THREAD] and argv[-2:] == ["--", "hello"]
    assert machine.typed == []


def test_a_busy_worker_gets_nothing(machine: Machine, spec: CodexWorker) -> None:
    """Rule: ``busy`` means nothing was typed and nothing was launched."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    machine.busy.add(THREAD)
    done = RUNTIME.deliver(spec, {}, "hello", recent=False)
    assert done.action == "busy" and not done.delivered
    assert machine.typed == [] and machine.tmux.launched == []


def test_ensure_starts_what_is_down_and_leaves_a_mode_change_to_the_next_prompt(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: ``start`` brings a worker up; it does not interrupt one that runs."""
    started = RUNTIME.ensure(spec, {}, recent=False)
    assert (started.action, started.launched) == ("launch", True)
    running_worker(machine, spec, pid=500, argv=["codex", "--ask-for-approval", "on-request"])
    left = RUNTIME.ensure(spec, {}, recent=False)
    assert left.action == "idle" and machine.tmux.killed == []


def test_a_restart_resumes_unless_fresh(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a restart keeps the conversation; ``fresh`` is the one way to drop it."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    kept = RUNTIME.restart(spec, {}, wait=0)
    assert kept.action == "relaunch" and machine.tmux.launched[-1][2][1:3] == ["resume", THREAD]
    running_worker(machine, spec)
    RUNTIME.restart(spec, {}, wait=0, fresh=True)
    assert "resume" not in machine.tmux.launched[-1][2]


def test_a_restart_never_cuts_a_turn(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a turn that does not end within the wait is not killed."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    machine.busy.add(THREAD)
    refused = RUNTIME.restart(spec, {}, wait=0)
    assert refused.action == "error" and machine.tmux.killed == []


def test_doctor_fails_only_for_a_pane_that_is_wrong(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a worker not running is started by its first prompt: no failure. A pane with
    something else in it is one."""
    assert RUNTIME.doctor([spec])["ok"]
    running_worker(machine, spec, argv=["bash"])
    report = RUNTIME.doctor([spec])
    assert not report["ok"] and report["workers"][0]["why"] == ["no Codex in its pane"]


def test_the_runtime_has_every_member_of_the_worker_port() -> None:
    """Rule: the session manager finds it by entry point and checks its members by name."""
    for name in (
        "key",
        "parse",
        "keys",
        "summary",
        "same",
        "deliver",
        "ensure",
        "inspect",
        "restart",
        "doctor",
        "owns",
    ):
        assert hasattr(RUNTIME, name), name
    assert RUNTIME.key == "codex"
