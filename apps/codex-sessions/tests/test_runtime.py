"""The Codex worker runtime: its declaration, its decision, and what it does about it.

No test starts tmux or Codex: the pane, the processes and the transcripts are fakes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from codex_sessions import runtime, workerspec
from codex_sessions.runtime import RUNTIME
from codex_sessions.workerspec import CodexWorker

RULE = "─" * 40
COMPOSER = f"{RULE}\n› Ask Codex to do anything\n{RULE}\n  model · ~/project\n"
THREAD = "01a241ee-b49f-7481-91c3-178f05244d1d"


@dataclass
class FakeTmux:
    sessions: dict[str, int] = field(default_factory=dict)
    screen: str = COMPOSER
    launched: list[tuple[str, str, list[str]]] = field(default_factory=list)
    killed: list[str] = field(default_factory=list)
    next_pid: int = 500
    exits: bool = False
    refuses: bool = False
    """Codex quits right after every launch."""
    started: list[str] = field(default_factory=list)
    """The command line each launch leaves in its pane."""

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
        if self.refuses:
            return False, "no server running"
        if not self.exits:
            self.sessions[name] = self.next_pid
            self.started = argv
        return True, ""


@dataclass
class Machine:
    tmux: FakeTmux
    argv: dict[int, list[str]] = field(default_factory=dict)
    live: dict[str, int] = field(default_factory=dict)
    busy: set[str] = field(default_factory=set)
    typed: list[tuple[int, str]] = field(default_factory=list)
    kids: dict[int, list[int]] = field(default_factory=dict)
    lingering: set[int] = field(default_factory=set)
    """Processes still alive after their tmux session was killed."""
    terminated: list[int] = field(default_factory=list)
    unsure: dict[str, str] = field(default_factory=dict)
    """Threads with an open turn that cannot be told whose."""
    forgotten: set[str] = field(default_factory=set)
    """Threads Codex no longer has a transcript of."""
    adopt: str = ""
    """The thread a worker's first prompt creates, known once it is typed."""

    def command_line(self, pid: int) -> list[str]:
        if pid == self.tmux.next_pid and self.tmux.started:
            return self.tmux.started
        return self.argv.get(pid, [])


@pytest.fixture
def spec(tmp_path: Path) -> CodexWorker:
    found, _ = workerspec.parse({"session": "worker", "cwd": str(tmp_path)}, "route")
    return found


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch, spec: CodexWorker) -> Machine:
    m = Machine(FakeTmux())
    ticks = iter(range(10**6))
    monkeypatch.setattr(runtime, "tmux_ops", lambda: m.tmux)
    monkeypatch.setattr(runtime, "clients", lambda record=None: dict(m.live))
    monkeypatch.setattr(runtime, "command_line", m.command_line)
    monkeypatch.setattr(runtime, "children", lambda pid: m.kids.get(pid, []))
    monkeypatch.setattr(runtime, "started_at", lambda pid: 100.0)
    monkeypatch.setattr(
        runtime, "open_turn", lambda sid, since: "mine" if sid in m.busy else m.unsure.get(sid, "")
    )
    monkeypatch.setattr(runtime, "process_id", lambda pid: f"proc-{pid}" if pid else None)
    monkeypatch.setattr(runtime, "pause", lambda seconds: None)
    monkeypatch.setattr(runtime, "thread_exists", lambda sid: sid not in m.forgotten)
    monkeypatch.setattr(runtime, "alive", lambda pid: pid in m.lingering)
    monkeypatch.setattr(runtime, "terminate", lambda pid: m.terminated.append(pid))
    monkeypatch.setattr(runtime, "clock", lambda: float(next(ticks)))

    def type_into(pid: int, prompt: str) -> tuple[bool, str]:
        m.typed.append((pid, prompt))
        if m.adopt and not prompt.startswith("/rename "):
            m.live[m.adopt] = pid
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


def test_a_discovered_thread_is_named_after_its_worker(
    spec: CodexWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: an interactive worker's Codex thread is named at discovery, like Claude's launch.
    Failure: Codex showed the first prompt as its title and sessions MCP could not identify the
    worker by name until somebody manually used ``/rename``."""
    named: list[tuple[str, str]] = []
    monkeypatch.setattr(runtime, "thread_metadata", lambda: {})
    monkeypatch.setattr(runtime.saved, "rename", lambda sid, name: named.append((sid, name)))
    assert runtime._name(spec, THREAD) == ""
    assert named == [(THREAD, "worker")]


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
    running_worker(machine, spec, argv=["bash"])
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


def test_inspecting_an_idle_real_worker_returns_inject(machine: Machine, spec: CodexWorker) -> None:
    """Rule: an idle live Codex worker is still live; the manager must not relaunch it."""
    running_worker(machine, spec)
    assert RUNTIME.inspect(spec, {}).action == "inject"
    assert RUNTIME.live(spec, {})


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


def test_a_launch_resumes_then_types_the_prompt(machine: Machine, spec: CodexWorker) -> None:
    """Rule: the prompt that found the worker down is not lost: it is typed into the resumed
    thread once the composer is there, never put on the command line (a 16 KiB alert broke
    ``tmux new-session``, and the command line is readable by every local user)."""
    big = "x" * 100_000
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, big, recent=False)
    [(name, _, argv)] = machine.tmux.launched
    assert (done.action, done.launched, done.delivered, name) == ("launch", True, True, "worker")
    assert argv[1:3] == ["resume", THREAD] and big not in argv and "--" not in argv
    assert machine.typed == [(500, big)]


def test_a_codex_that_exits_at_launch_is_a_failure_not_a_delivery(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (review): tmux accepting the session was reported as delivered while Codex had
    quit. It is an error; one exit (login, configuration, a crash) says nothing about the
    thread, so it is kept and counted, and only a second in a row drops it."""
    machine.tmux.exits = True
    record = {"tmux": "worker", "sid": THREAD}
    first = RUNTIME.deliver(spec, record, "hello", recent=False)
    assert first.action == "error" and not first.delivered and machine.typed == []
    assert first.record == {**record, "failed_resumes": 1} and first.warnings == ()
    second = RUNTIME.deliver(spec, first.record, "hello", recent=False)
    assert second.record == {"tmux": "worker"} and THREAD in second.warnings[0]


def test_a_launch_that_works_forgets_the_failures(machine: Machine, spec: CodexWorker) -> None:
    """Control: failures count only in a row."""
    done = RUNTIME.deliver(
        spec, {"tmux": "worker", "sid": THREAD, "failed_resumes": 1}, "hi", recent=False
    )
    assert done.delivered and done.record is not None and "failed_resumes" not in done.record


def test_a_launch_not_ready_in_time_keeps_the_prompt(machine: Machine, spec: CodexWorker) -> None:
    """Rule: a worker still drawing gets nothing typed; the prompt waits, within the grace."""
    machine.tmux.screen = "loading"
    done = RUNTIME.deliver(spec, {}, "hello", recent=False)
    assert (done.action, done.launched, done.delivered) == ("busy", True, False)
    assert machine.typed == []


def test_a_new_thread_is_adopted_with_its_first_prompt(machine: Machine, spec: CodexWorker) -> None:
    """Failure (review): a worker launched on a new thread did not know it until a later
    hand-over, so its first answer was nobody's. It is known once the prompt is typed."""
    machine.adopt = THREAD
    done = RUNTIME.deliver(spec, {}, "hello", recent=False)
    assert done.record is not None and done.record["sid"] == THREAD
    assert RUNTIME.owns(done.record, THREAD)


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
    machine.tmux.started = ["codex", "--ask-for-approval", "on-request"]
    left = RUNTIME.ensure(spec, {}, recent=False)
    assert left.action == "idle" and machine.tmux.killed == []


@pytest.mark.parametrize("resume", [False, True], ids=["new-thread", "existing-thread"])
def test_ensure_registers_only_a_new_thread(
    machine: Machine, spec: CodexWorker, resume: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a new worker is renamed before its first prompt, and a resume stays quiet.

    Failure: the startup check and /rename were submitted together as the first prompt.
    """
    machine.adopt = THREAD
    send = runtime.type_into
    rename = f"/rename {spec.session}"
    waits: list[float] = []

    def type_into(pid: int, message: str) -> tuple[bool, str]:
        assert machine.tmux.screen == COMPOSER
        if message == rename:
            machine.tmux.screen = COMPOSER.replace("Ask Codex to do anything", rename)
        return send(pid, message)

    def clear_composer(seconds: float) -> None:
        waits.append(seconds)
        machine.tmux.screen = COMPOSER

    monkeypatch.setattr(runtime, "type_into", type_into)
    monkeypatch.setattr(runtime, "pause", clear_composer)
    record = {"tmux": spec.session, "sid": THREAD} if resume else {}
    started = RUNTIME.ensure(spec, record, recent=False)
    assert started.action == "launch"
    assert (started.record or record)["sid"] == THREAD
    pid = machine.tmux.next_pid
    prompt = "Internal startup check. Do not perform any external action. Reply exactly READY."
    expected = [] if resume else [(pid, rename), (pid, prompt)]
    assert machine.typed == expected
    assert len(waits) == (0 if resume else 1)
    machine.live[THREAD] = pid
    RUNTIME.ensure(spec, started.record or record, recent=False)
    assert machine.typed == expected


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


def test_only_the_framed_composer_counts_as_ready() -> None:
    """Failure (measured): ``codex resume`` without a thread opens the session picker, whose
    rows also start with ``›``; so do past prompts above a dialog. Typing there picks a row."""
    picker = "  › 9s ago   Run sleep\n    20m ago  Reply X\n" + "─" * 30 + " 1 / 4 ─\n enter resume"
    dialog = f"› an old prompt\n• answer\n{RULE}\nAllow command? [y/n]\n"
    assert not runtime.ready(picker) and not runtime.ready(dialog)
    assert runtime.ready(COMPOSER)


def test_a_working_screen_is_busy_whatever_the_transcript(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: the screen says a turn runs even before its transcript does."""
    running_worker(machine, spec)
    machine.tmux.screen = "• Working (3s • esc to interrupt)\n" + COMPOSER
    assert runtime.plan(spec, {}, recent=False).action == "busy"


def test_a_turn_cut_short_before_this_process_does_not_keep_it_busy(
    tmp_path: Path,
) -> None:
    """Failure (measured): a turn killed mid-way stays open in the transcript after the thread
    is resumed, and the worker was busy for good. Only a turn this process wrote counts."""
    day = tmp_path / "home" / ".codex" / "sessions" / "2026" / "12" / "04"
    day.mkdir(parents=True)
    started = '{"timestamp":"2026-12-04T10:00:00.000Z","type":"event_msg",'
    started += '"payload":{"type":"task_started","turn_id":"t1"}}'
    (day / f"rollout-2026-12-04T10-00-00-{THREAD}.jsonl").write_text(started + "\n")
    at = datetime(2026, 12, 4, 10, 0, tzinfo=UTC).timestamp()
    assert runtime.open_turn(THREAD, at - 60) == "mine"
    assert runtime.open_turn(THREAD, at + 60) == ""
    assert runtime.open_turn(THREAD, None) == "unsure"


def test_a_launcher_that_does_not_exec_is_looked_through(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: an install whose ``node`` launcher keeps running has Codex as its child; the
    worker must not look dead (and be relaunched at every prompt)."""
    running_worker(machine, spec, pid=41, argv=["node", "/usr/lib/codex.js"])
    machine.kids[41] = [42]
    machine.argv[42] = ["/opt/bin/codex", *spec.launch_flags()]
    found = runtime.plan(spec, {}, recent=False)
    assert (found.action, found.pid) == ("inject", 42)


def test_a_relaunch_never_resumes_a_thread_held_elsewhere(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (review): only a missing session was checked for a conflict; a dead pane or a
    mode change resumed a thread another Codex had open."""
    running_worker(machine, spec, argv=["bash"])
    machine.live[THREAD] = 999
    found = runtime.plan(spec, {"tmux": "worker", "sid": THREAD}, recent=False)
    assert found.action == "conflict"


def test_a_relaunch_waits_for_the_old_codex_to_exit(machine: Machine, spec: CodexWorker) -> None:
    """Failure (measured): Codex killed mid-command outlived its tmux session for seconds and
    held its thread, so the resume was refused. The old one is waited for, then terminated."""
    running_worker(machine, spec, argv=["codex", "--ask-for-approval", "on-request"])
    machine.lingering.add(42)
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    assert machine.terminated == [42] and done.action == "error"
    machine.lingering.clear()
    machine.terminated.clear()
    running_worker(machine, spec, argv=["codex", "--ask-for-approval", "on-request"])
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    assert done.action == "relaunch" and machine.terminated == []


def test_a_failure_that_says_nothing_about_the_thread_keeps_it(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (review): any failed launch dropped the thread, so a tmux hiccup or an old Codex
    slow to exit cost the worker its whole conversation."""
    machine.tmux.refuses = True
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    assert done.action == "error" and done.warnings == ()
    assert done.record is not None and done.record["sid"] == THREAD


def test_a_fresh_restart_is_not_held_back_by_the_thread_it_drops(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (review): the command meant to clear a worker was refused over the old thread."""
    machine.live[THREAD] = 999
    record = {"tmux": "worker", "sid": THREAD}
    assert RUNTIME.restart(spec, record, wait=0).action == "conflict"
    done = RUNTIME.restart(spec, record, wait=0, fresh=True)
    assert done.action == "relaunch" and "resume" not in machine.tmux.launched[-1][2]
    assert "pid 999" in done.warnings[-1]


def test_only_the_status_line_says_a_turn_runs() -> None:
    """Failure (review): an answer quoting the words kept the worker busy until it scrolled."""
    quoted = (
        "› what does the status say?\n• Working (3s • esc to interrupt) is the status.\n"
        "  Resuming session… too.\n› and now?\n• Nothing.\n" + COMPOSER
    )
    assert not runtime.working(quoted) and not runtime.resuming(quoted)
    hinted = (
        f"› go\n• Working (12s • esc to interrupt)\n  ↳ queued: one\n  ↳ queued: two\n{COMPOSER}"
    )
    assert runtime.working(hinted)


def test_a_worker_always_gets_this_codex_home(tmp_path: Path) -> None:
    """Failure (review): with the default home nothing was passed, and a tmux server started
    elsewhere handed the worker another one, where none of its threads could be seen."""
    given = dict(runtime.tmux_ops().environment())
    assert given == {"CODEX_HOME": str(tmp_path / "home" / ".codex")}


def test_a_thread_still_opening_is_not_ready(machine: Machine, spec: CodexWorker) -> None:
    """Failure (measured): Codex draws its composer under "Resuming session…" and only then
    quits on a thread it cannot open; the prompt was typed into it and reported delivered."""
    machine.tmux.screen = f"  Resuming session…\n{COMPOSER}"
    machine.tmux.started = ["codex", "resume", THREAD, *spec.launch_flags()]
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    assert done.action == "busy" and machine.typed == []


def test_a_thread_codex_no_longer_has_is_not_resumed(machine: Machine, spec: CodexWorker) -> None:
    """Rule: whether a thread can be resumed is read from Codex's sessions before launching,
    not guessed from a screen: a deleted or archived one starts a new thread, and says so."""
    machine.forgotten.add(THREAD)
    machine.adopt = "01a2420a-a61a-7320-b9fe-f0d55fbdd02d"
    done = RUNTIME.deliver(spec, {"tmux": "worker", "sid": THREAD}, "hello", recent=False)
    assert "resume" not in machine.tmux.launched[-1][2]
    assert done.delivered and THREAD in done.warnings[0]
    assert done.record is not None and done.record["sid"] == machine.adopt


def test_a_start_stuck_past_the_grace_needs_a_person_and_restart_clears_it(
    machine: Machine, spec: CodexWorker
) -> None:
    """Failure (review): a hung launcher or resume screen was busy for good, and the restart
    meant to clear it waited on it and gave up."""
    running_worker(machine, spec, pid=41, argv=["node", "--no-warnings", "/usr/lib/codex.mjs"])
    assert runtime.plan(spec, {}, recent=True).needs == ""
    stuck = runtime.plan(spec, {}, recent=False)
    assert (stuck.action, stuck.needs) == ("busy", "stuck")
    assert RUNTIME.restart(spec, {}, wait=60).action == "relaunch"


def test_the_launcher_alone_is_starting_and_not_any_node_program(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule: only Codex's own script makes a node pane the launcher; a node program that
    merely mentions codex is a pane with no Codex, and is replaced."""
    for argv in (["node", "--no-warnings", "/lib/codex.mjs"], ["env", "A=1", "node", "/b/codex"]):
        assert runtime.launcher(argv), argv
    for argv in (["node", "server.js", "--root", "/srv/codex"], ["env", "bash", "-c", "codex"]):
        assert not runtime.launcher(argv), argv


def test_an_unsure_open_turn_types_nothing_and_restart_clears_it(
    machine: Machine, spec: CodexWorker
) -> None:
    """Rule (reviews 3 and 4 disagreed): a turn that cannot be told this process's is neither
    typed into nor waited on for good: a person looks, and restart does not wait on it."""
    running_worker(machine, spec)
    machine.live[THREAD] = 42
    machine.unsure[THREAD] = "unsure"
    found = runtime.plan(spec, {}, recent=False)
    assert (found.action, found.needs) == ("busy", "stuck")
    assert RUNTIME.restart(spec, {}, wait=60).action == "relaunch"


def test_with_the_prompt_scrolled_off_only_the_status_lines_count() -> None:
    """Failure (review): with no prompt on screen every line above the composer was read, so
    a long answer quoting the status kept the worker busy."""
    answer = "• Working (3s • esc to interrupt) is what it says.\n" + "  more\n" * 5
    assert not runtime.working(answer + COMPOSER)
    assert runtime.working("  text\n• Working (3s • esc to interrupt)\n" + COMPOSER)


# --- launching as an agent profile -------------------------------------------------------------


def _profile(root: Path, extra: str = "") -> Path:
    folder = root / "agents" / "reviewer"
    folder.mkdir(parents=True)
    (folder / "agent.toml").write_text(
        'name = "reviewer"\ndescription = "Reviews changes."\nmcp_servers = ["tracker"]\n'
        '[codex]\nmodel = "m-1"\nsandbox = "read-only"\nreasoning_effort = "high"\n' + extra
    )
    (folder / "prompt.md").write_text('You review "merge requests".\nNever merge.')
    return folder


def _agent_worker(tmp_path: Path, **keys: Any) -> tuple[CodexWorker, list[str]]:
    raw = {
        "session": "reviewer-1",
        "cwd": str(tmp_path),
        "agent": str(_profile(tmp_path)),
        "mcp_servers": {"tracker": "http://127.0.0.1:1/mcp"},
        **keys,
    }
    return workerspec.parse(raw, "w")


def test_rule_an_agent_worker_is_launched_with_its_profile_as_overrides(tmp_path: Path) -> None:
    """Rule: the profile reaches Codex as `--config` overrides at launch; nothing is written
    into $CODEX_HOME. The prompt is developer instructions (measured to reach the model)."""
    spec, _ = _agent_worker(tmp_path)
    flags = spec.launch_flags()
    configs = [flags[i + 1] for i, f in enumerate(flags) if f == "--config"]
    assert configs[0] == 'developer_instructions="You review \\"merge requests\\".\\nNever merge."'
    assert 'mcp_servers.tracker.url="http://127.0.0.1:1/mcp"' in configs
    assert 'model_reasoning_effort="high"' in configs
    assert flags[flags.index("--model") + 1] == "m-1"
    assert flags[flags.index("--sandbox") + 1] == "read-only"
    assert not (tmp_path / ".codex").exists()


def test_rule_the_workers_own_keys_win_over_the_profile(tmp_path: Path) -> None:
    """Rule: a deployment can correct a profile — its model, sandbox and overrides apply last.
    Control: without them, the profile's are used (previous test)."""
    spec, _ = _agent_worker(
        tmp_path, model="m-2", sandbox="workspace-write", config=["model_reasoning_effort=low"]
    )
    flags = spec.launch_flags()
    configs = [flags[i + 1] for i, f in enumerate(flags) if f == "--config"]
    assert flags[flags.index("--model") + 1] == "m-2"
    assert flags[flags.index("--sandbox") + 1] == "workspace-write"
    assert configs[-1] == "model_reasoning_effort=low"


def test_rule_an_unmapped_capability_refuses_to_start(tmp_path: Path) -> None:
    """Rule: the capability the profile names must be mapped, or the worker does not start."""
    with pytest.raises(ConfigError, match="tracker"):
        workerspec.parse(
            {"session": "r", "cwd": str(tmp_path), "agent": str(_profile(tmp_path))}, "w"
        )


def test_skills_and_unknown_codex_keys_are_reported(tmp_path: Path) -> None:
    """Codex takes no per-session skill list; a profile's skills and an untranslated key are
    warnings, never a silent drop."""
    folder = _profile(tmp_path, extra='tools = ["Read"]\n')
    toml = (
        (folder / "agent.toml")
        .read_text()
        .replace('mcp_servers = ["tracker"]', 'mcp_servers = ["tracker"]\nskills = ["review"]')
    )
    (folder / "agent.toml").write_text(toml)
    _, warnings = workerspec.parse(
        {
            "session": "r",
            "cwd": str(tmp_path),
            "agent": str(folder),
            "mcp_servers": {"tracker": "http://t/mcp"},
        },
        "w",
    )
    assert any("skills" in w for w in warnings) and any("'tools'" in w for w in warnings)


def test_an_edited_prompt_is_a_different_launch(tmp_path: Path) -> None:
    """`started_with` compares the launch flags, so a running worker on the old profile is
    told apart and relaunched."""
    before, _ = _agent_worker(tmp_path)
    (tmp_path / "agents" / "reviewer" / "prompt.md").write_text("You review, carefully.")
    after, _ = workerspec.parse(
        {
            "session": "reviewer-1",
            "cwd": str(tmp_path),
            "agent": str(tmp_path / "agents" / "reviewer"),
            "mcp_servers": {"tracker": "http://127.0.0.1:1/mcp"},
        },
        "w",
    )
    assert not after.started_with(["codex", *before.launch_flags()])
    assert after.started_with(["codex", *after.launch_flags()])


def test_a_servers_env_reaches_codex_and_the_summary_hides_the_prompt(tmp_path: Path) -> None:
    """Rule: a command server's env becomes `mcp_servers.<n>.env.*`; the summary names the
    prompt instead of printing it."""
    spec, _ = _agent_worker(
        tmp_path, mcp_servers={"tracker": {"command": "srv", "args": ["mcp"], "env": {"T": "x"}}}
    )
    flags = spec.launch_flags()
    assert 'mcp_servers.tracker.env."T"="x"' in flags
    assert "developer_instructions=<agent prompt>" in spec.summary()["launch"]


def test_rule_the_summary_hides_a_session_s_identity_header(tmp_path: Path) -> None:
    """Failure (review): `routes check` printed every worker's signed header, which proves who
    a session is to the hub. Control: another header is shown."""
    spec, _ = _agent_worker(
        tmp_path,
        mcp_servers={
            "tracker": {
                "url": "http://h/t",
                "headers": {"X-Agent-Session": "w.abc", "X-Other": "shown"},
            },
        },
    )
    launch = " ".join(spec.summary()["launch"])
    assert "w.abc" not in launch and "<hidden>" in launch
    assert "shown" in launch
    assert any("w.abc" in f for f in spec.launch_flags())  # still sent
