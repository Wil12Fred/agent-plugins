"""The worker runtime: a visible, attachable Claude session kept in its mode.

The failure this exists for: a prompt typed into a session whose mode the operator changed
with Shift+Tab, which then stops on a permission prompt nobody sees. And its mirror image:
typing into, or killing, a session that merely shares the worker's name. Both directions are
pinned here, against a fake tmux; the real launch was measured by hand (see the module
docstring of :mod:`claude_sessions.tmuxworker`).
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import NAME, PID, SID, FakeTmux

from claude_sessions import restart as restart_module
from claude_sessions import runtime, tmuxworker, worker
from claude_sessions import sessions as claude
from claude_sessions.runtime import RUNTIME, Outcome
from claude_sessions.workerspec import ClaudeWorker

FOOTER = {
    "dontAsk": "  ⏵⏵ don't ask on (shift+tab to cycle) · ← 2 agents",
    "manual": "  ⏸ manual mode on · ← 2 agents",
    "acceptEdits": "  ⏵⏵ accept edits on (shift+tab to cycle) · ← 2 agents",
    "plan": "  ⏸ plan mode on (shift+tab to cycle) · ← 2 agents",
    "auto": "  ⏵⏵ auto mode on (shift+tab to cycle) · ← 2 agents",
}
RECORD = {"sid": SID, "tmux": NAME}


class World:
    """A fake tmux, the sessions Claude lists, its state files, and what was typed."""

    def __init__(self, cwd: Path) -> None:
        self.tmux = FakeTmux()
        self.agents: list[dict[str, Any]] = []
        self.files: list[dict[str, Any]] = []
        self.injected: list[tuple[int, str]] = []
        self.inject_ok = True
        self.record: dict[str, Any] = {}
        self.spec = ClaudeWorker(
            session=NAME, cwd=cwd, permission_mode="dontAsk", setting_sources=("project",)
        )

    def ours(self, mode: str, status: str = "idle") -> None:
        """The recorded worker is running in its tmux session, footer showing ``mode``."""
        self.record = dict(RECORD)
        self.tmux.sessions[NAME] = {"pid": PID, "footer": FOOTER[mode]}
        self.agents = [
            {
                "pid": PID,
                "kind": "interactive",
                "name": NAME,
                "sessionId": SID,
                "status": status,
                "cwd": "/w",
            }
        ]

    def keep(self, outcome: Outcome) -> Outcome:
        if outcome.record is not None:
            self.record = dict(outcome.record)
        return outcome

    def deliver(self, prompt: str = "haz ABC", *, recent: bool = False) -> Outcome:
        return self.keep(RUNTIME.deliver(self.spec, self.record, prompt, recent=recent))

    def ensure(self, *, recent: bool = False) -> Outcome:
        return self.keep(RUNTIME.ensure(self.spec, self.record, recent=recent))

    def untouched(self) -> bool:
        return not (self.injected or self.tmux.killed or self.tmux.launched)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> World:
    w = World(tmp_path)
    monkeypatch.setattr(runtime, "tmux_ops", lambda: w.tmux)
    # A recorded worker's conversation exists on disk unless a test says otherwise.
    monkeypatch.setattr(claude, "find_session", lambda sid: tmp_path / f"{sid}.jsonl")
    monkeypatch.setattr(claude, "agents", lambda: list(w.agents))
    monkeypatch.setattr(claude, "session_files", lambda: list(w.files))
    monkeypatch.setattr(
        claude, "session_file", lambda pid: next((f for f in w.files if f["pid"] == pid), None)
    )
    monkeypatch.setattr(
        claude,
        "send_live",
        lambda pid, msg: (w.injected.append((pid, msg)), (w.inject_ok, "tmux:worker"))[1],
    )
    return w


def flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


# --- launch -----------------------------------------------------------------
def test_no_worker_is_launched_in_a_detached_tmux_session_with_its_flags(
    world: World, tmp_path: Path
) -> None:
    """Rule: the worker runs where the operator can attach to it, in its mode, and carries
    its first prompt on the command line (measured: Claude submits it itself)."""
    out = world.deliver()
    assert (out.action, out.launched, out.delivered) == ("launch", True, True)
    [(name, cwd, argv)] = world.tmux.launched
    assert (name, cwd) == (NAME, str(tmp_path))
    assert argv[0] == claude.CLAUDE_BIN and flag(argv, "--name") == NAME
    assert flag(argv, "--permission-mode") == "dontAsk"
    assert flag(argv, "--permission-prompts") == "none"
    assert flag(argv, "--setting-sources") == "project"
    assert "--resume" not in argv and argv[-1] == "haz ABC"
    assert out.record == {"sid": flag(argv, "--session-id"), "tmux": NAME}
    assert world.injected == []


def test_a_recorded_worker_that_is_not_running_is_resumed(world: World) -> None:
    """Rule: a relaunch keeps the conversation — `--resume <recorded sid>`."""
    world.record = dict(RECORD)
    assert world.deliver().action == "launch"
    [(_, _, argv)] = world.tmux.launched
    assert flag(argv, "--resume") == SID and "--session-id" not in argv


def test_a_record_for_another_tmux_session_is_not_resumed(world: World) -> None:
    """Rule: a record without this tmux name is not this worker's (a background record)."""
    world.record = {"sid": SID}
    assert world.deliver().action == "launch"
    assert "--resume" not in world.tmux.launched[0][2]


def test_launch_records_the_session_id_published_by_claude(world: World) -> None:
    """A changed interactive launch may fork its requested resume id; record the real id."""
    world.record = dict(RECORD)
    real = {"pid": PID, "kind": "interactive", "name": NAME, "sessionId": "actual-session-id"}

    def launch(name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        world.tmux.sessions[NAME] = {"pid": PID, "footer": FOOTER["dontAsk"]}
        world.agents = [real]
        return True, ""

    world.tmux.launch = launch  # type: ignore[method-assign]
    assert world.deliver().record == {"sid": "actual-session-id", "tmux": NAME}


def test_a_failed_launch_is_an_error_that_records_nothing(world: World) -> None:
    world.tmux.launch_ok = False
    out = world.deliver()
    assert (out.action, out.record, out.launched, out.ok) == ("error", None, False, False)
    assert out.reason == "launch failed: duplicate session" and "tmux attach" in out.advice


def test_a_tmux_failure_is_an_outcome_not_a_crash(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(name: str) -> bool:
        raise subprocess.TimeoutExpired("tmux", 10)

    monkeypatch.setattr(world.tmux, "exists", boom)
    for out in (world.deliver(), world.ensure(), RUNTIME.inspect(world.spec, {})):
        assert out.action == "error" and out.reason.startswith("tmux worker failed: ")


def test_a_launch_moments_ago_is_busy_instead_of_launching_twice(world: World) -> None:
    """Rule: right after a launch nothing lists it yet; a second one would be a second worker."""
    assert world.deliver().launched
    assert world.deliver(recent=True).action == "busy"
    assert len(world.tmux.launched) == 1
    assert world.deliver(recent=False).action == "launch"  # control: the grace is over


# --- inject / relaunch / conflict --------------------------------------------
@pytest.mark.parametrize("status", ["idle", "busy"])
def test_our_worker_in_its_mode_gets_the_prompt_typed_in(world: World, status: str) -> None:
    """Rule: our worker in mode is injected into — also mid-turn, because Claude queues what
    arrives while it works (measured: queue-operation enqueue/dequeue)."""
    world.ours("dontAsk", status)
    out = world.deliver()
    assert (out.action, out.launched, out.record) == ("inject", False, None)
    assert world.injected == [(PID, "haz ABC")]
    assert world.tmux.launched == [] and world.tmux.killed == []


def test_a_failed_injection_is_an_error(world: World) -> None:
    world.ours("dontAsk")
    world.inject_ok = False
    out = world.deliver()
    assert (out.action, out.reason) == ("error", "inject failed: tmux:worker")


@pytest.mark.parametrize("mode", ["manual", "acceptEdits", "plan", "auto"])
def test_a_shift_tabbed_worker_is_killed_and_resumed_in_its_mode(
    world: World, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the footer is the live mode (measured: the transcript only learns of a Shift+Tab
    with the next prompt), so a stale transcript saying dontAsk must not win."""
    monkeypatch.setattr(worker, "last_mode", lambda path: "dontAsk")
    world.ours(mode)
    assert world.deliver().action == "relaunch"
    assert world.tmux.killed == [NAME] and world.injected == []
    [(_, _, argv)] = world.tmux.launched
    assert flag(argv, "--resume") == SID and flag(argv, "--permission-mode") == "dontAsk"


def test_a_wrong_mode_worker_mid_turn_is_not_killed(world: World) -> None:
    """Rule: killing it would lose the turn; the prompt waits in the caller's queue."""
    world.ours("manual", "busy")
    out = world.deliver()
    assert out.action == "busy" and out.ok and not out.delivered
    assert world.untouched()


def test_a_worker_on_another_model_is_relaunched_on_the_configured_one(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the backend's model is part of "the right mode". Control: the same model injects."""
    monkeypatch.setenv("CLAUDE_SESSIONS_WORKER_MODEL", "opus")
    world.ours("dontAsk")
    monkeypatch.setattr(tmuxworker, "process_model", lambda pid: "opus")
    assert world.deliver().action == "inject"
    monkeypatch.setattr(tmuxworker, "process_model", lambda pid: None)
    assert world.deliver().action == "relaunch"
    assert flag(world.tmux.launched[0][2], "--model") == "opus"


def test_an_unavailable_backend_is_a_conflict_with_its_own_advice(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the advice matches the cause. Control: another cause names the tmux session."""
    monkeypatch.setattr(tmuxworker.backend, "available", lambda selected: False)
    out = world.deliver()
    assert out.action == "conflict" and "local model server" in out.advice and world.untouched()
    other = runtime.failure_advice(world.spec, f"tmux session {NAME!r} runs no Claude session")
    assert "Ollama" not in other and f"tmux attach -t {NAME}" in other


@pytest.mark.parametrize(("recorded", "action"), [("default", "inject"), ("plan", "relaunch")])
def test_the_transcript_is_the_fallback_when_the_footer_shows_no_mode(
    world: World, monkeypatch: pytest.MonkeyPatch, recorded: str, action: str
) -> None:
    """Rule (measured): Shift+Tab to "manual" is recorded as "default"; a manual worker must
    not be relaunched forever over the spelling."""
    world.spec = replace(world.spec, permission_mode="manual", permission_prompts=None)
    world.ours("dontAsk")
    world.tmux.sessions[NAME]["footer"] = "(no footer)"
    monkeypatch.setattr(worker, "last_mode", lambda path: recorded)
    monkeypatch.setattr(worker, "transcript", lambda w, projects=None: None)
    assert world.deliver().action == action


@pytest.mark.parametrize(
    "record", [{}, {"sid": "99999999-0000-0000-0000-000000000000", "tmux": NAME}]
)
def test_a_tmux_session_that_is_not_the_recorded_worker_is_left_alone(
    world: World, record: dict[str, str]
) -> None:
    """Rule: only the pid whose tmux session AND session id match the recorded worker is
    ours. Anything else with the name is neither typed into nor killed."""
    world.ours("manual")
    world.record = record
    out = world.deliver()
    assert out.action == "conflict" and "not ours, left alone" in out.reason
    assert world.untouched()


def test_an_interactive_namesake_outside_tmux_is_never_typed_into(world: World) -> None:
    world.agents = [{"pid": 777, "kind": "interactive", "name": NAME, "sessionId": "other"}]
    assert world.deliver().action == "launch" and world.injected == []


def test_a_namesake_of_our_worker_is_reported(world: World) -> None:
    world.ours("dontAsk")
    world.agents.append({"pid": 777, "kind": "interactive", "name": NAME, "sessionId": "o"})
    out = world.deliver()
    assert out.action == "inject" and [p for p, _ in world.injected] == [PID]
    assert len(out.warnings) == 1 and "777" in out.warnings[0]


# --- continued elsewhere ------------------------------------------------------
NEXT = "aaaaaaaa-0000-4000-8000-000000000001"
NEXT_SID = "bbbbbbbb-0000-4000-8000-000000000002"
DAEMON_PID = 2308110


def continued(tmp_path: Path, sid: str, into: str) -> None:
    """Write the ``continued-in`` record Claude Code leaves in a transcript it moved out of."""
    record = {"type": "continued-in", "sessionId": sid, "continuedInSessionId": into}
    (tmp_path / f"{sid}.jsonl").write_text(
        '{"type": "custom-title"}\n' + json.dumps(record) + "\n", encoding="utf-8"
    )


def moved(world: World, tmp_path: Path, **change: Any) -> None:
    """Measured 2026-12-01: the TUI still runs in the pane, but ``claude agents`` lists the
    session under a daemon pid, a new session id and a suffixed name."""
    world.ours("dontAsk")
    world.agents = [
        {
            "pid": DAEMON_PID,
            "id": NEXT[:8],
            "kind": "background",
            "name": f"{NAME} (5)",
            "sessionId": NEXT_SID,
            "status": "idle",
            "cwd": str(tmp_path),
            **change,
        }
    ]


def test_a_worker_that_continued_in_a_daemon_session_is_still_ours(
    world: World, tmp_path: Path
) -> None:
    """Rule: a worker the recorded transcript says it continued in is ours — typed into
    through its pane (not the daemon pid), and recorded under its new id."""
    moved(world, tmp_path)
    continued(tmp_path, SID, NEXT)
    assert world.deliver().record == {"sid": NEXT_SID, "tmux": NAME}
    # The next hand-over finds it by its recorded id, still under the daemon pid.
    again = world.deliver()
    assert (again.action, again.record) == ("inject", None)
    assert [pid for pid, _ in world.injected] == [PID, PID]
    assert world.tmux.launched == [] and world.tmux.killed == []


@pytest.mark.parametrize(
    ("change", "linked"),
    [
        ({}, False),  # no `continued-in` link: somebody else's session
        ({"name": f"{NAME}-2"}, True),
        ({"name": "other"}, True),
        ({"name": f"{NAME} (x)"}, True),
        ({"cwd": "/somewhere/else"}, True),
    ],
)
def test_a_session_not_provably_the_continuation_is_not_adopted(
    world: World, tmp_path: Path, change: dict[str, Any], linked: bool
) -> None:
    moved(world, tmp_path, **change)
    if linked:
        continued(tmp_path, SID, NEXT)
    out = world.deliver()
    assert out.action == "conflict" and out.record is None and world.untouched()


def test_the_pane_process_reporting_its_continued_session_is_adopted(
    world: World, tmp_path: Path
) -> None:
    """The earlier shape of the same move: pane pid unchanged, session id new."""
    world.ours("dontAsk")
    world.agents[0].update(sessionId=NEXT_SID, cwd=str(tmp_path))
    continued(tmp_path, SID, NEXT_SID)
    assert world.deliver().record == {"sid": NEXT_SID, "tmux": NAME}


def test_an_adopted_session_is_kept_even_when_the_hand_over_fails(
    world: World, tmp_path: Path
) -> None:
    """Rule: the live conversation is learnt by looking, not by delivering."""
    moved(world, tmp_path)
    continued(tmp_path, SID, NEXT)
    world.inject_ok = False
    out = world.deliver()
    assert out.action == "error" and out.record == {"sid": NEXT_SID, "tmux": NAME}


def test_the_continuation_chain_is_followed_and_cycle_safe() -> None:
    links = {"a": "b", "b": "c", "c": "a"}
    assert tmuxworker.continuation("a", links.get) == ["a", "b", "c"]
    assert tmuxworker.continuation("z", links.get) == ["z"]


# --- a worker parked on a background job (the `←` key) ------------------------
JOB = "cccccccc"
JOB_SID = "dddddddd-0000-4000-8000-000000000003"


def parked(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Measured 2026-12-02: the pane's own state file names the job its conversation moved to;
    no listing shows the pane and no transcript links the recorded id to the live one."""
    world.ours("dontAsk")
    world.agents = []
    world.files = [
        {"pid": PID, "name": NAME, "cwd": str(tmp_path), "parkedJobId": JOB, "status": "idle"}
    ]
    monkeypatch.setattr(tmuxworker, "_argv", lambda pid: ["claude", "--name", NAME])


def job(tmp_path: Path) -> dict[str, Any]:
    return {
        "pid": DAEMON_PID,
        "id": JOB,
        "kind": "background",
        "name": f"{NAME} (5)",
        "sessionId": JOB_SID,
        "status": "idle",
        "cwd": str(tmp_path),
    }


def test_a_parked_worker_is_followed_to_its_live_job(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the job our pane is parked on is our worker, whatever its session id is now."""
    parked(world, monkeypatch, tmp_path)
    world.agents = [job(tmp_path)]
    out = world.deliver()
    assert (out.action, out.record) == ("inject", {"sid": JOB_SID, "tmux": NAME})
    assert [pid for pid, _ in world.injected] == [PID] and world.tmux.killed == []


def test_a_parked_worker_whose_job_is_gone_is_relaunched_by_ensure(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: an empty pane with no job behind it is no worker; waiting loses the prompts."""
    parked(world, monkeypatch, tmp_path)
    assert world.ensure().action == "launch" and world.tmux.killed == [NAME]
    assert flag(world.tmux.launched[0][2], "--resume") == SID


@pytest.mark.parametrize("case", ["argv", "name", "dir", "not parked"])
def test_a_pane_that_is_not_provably_ours_is_left_alone_and_reported(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    """Control: a stranger's pane is never killed; the caller is told, with advice."""
    parked(world, monkeypatch, tmp_path)
    if case == "argv":
        monkeypatch.setattr(tmuxworker, "_argv", lambda pid: ["claude"])
    world.files[0].update({"name": {"name": "other"}, "dir": {"cwd": "/else"}}.get(case, {}))
    if case == "not parked":
        world.files[0].pop("parkedJobId")
    out = world.ensure()
    assert out.action == "conflict" and not out.ok and "tmux attach" in out.advice
    assert world.untouched()


RULE_LINE = "─" * 40
PHRASE = tmuxworker.AGENTS_VIEW
VIEW = f"""
 ▝▝   ▝▝   1 awaiting input · 1 working
  Your session moved to the background · enter opens it · esc returns to it · ctrl+c twice exits
  Needs input
❯ ✻ parktest      OK
  Working
  · other  ...
{RULE_LINE}
❯ {PHRASE}
{RULE_LINE}
  ⏵⏵ don't ask · enter to return · space to reply · ctrl+x to remove · ? for shortcuts
"""
"""Captured from a real pane, Claude Code 2.1.335."""


def conversation(said: str = "", box: str = "", footer: str = FOOTER["dontAsk"]) -> str:
    return f"● {said}\n\n{RULE_LINE}\n❯ {box}\n{RULE_LINE}\n{footer}\n"


VIEW_ADVICE = "open the worker in `tmux attach"


def by_pid(world: World, *_: Any) -> None:
    world.ours("dontAsk")


def by_continuation(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    world.ours("dontAsk")
    other = "11111111-0000-4000-8000-000000000001"
    monkeypatch.setattr(tmuxworker, "continued_in", lambda sid: other if sid == SID else None)
    agent = {**world.agents[0], "pid": 99, "sessionId": other, "kind": "background"}
    world.agents = [{**agent, "cwd": str(tmp_path)}]


def by_parked_job(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    parked(world, monkeypatch, tmp_path)
    world.agents = [job(tmp_path)]


def unknown(world: World, *_: Any) -> None:
    world.ours("dontAsk")
    world.agents = []


@pytest.mark.parametrize("found", [by_pid, by_continuation, by_parked_job, unknown])
def test_nothing_is_typed_into_the_agents_view(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, found: Any
) -> None:
    """Rule (measured): text typed there starts a new session, and a relaunch kills the view the
    operator is looking at, however the worker was found. The prompt waits (``busy``) with
    advice: refused as a conflict, its queue was thrown away. Control: the same worker with the
    view closed is not waiting for anybody."""
    found(world, monkeypatch, tmp_path)
    world.tmux.sessions[NAME]["footer"] = VIEW
    out = world.deliver()
    assert (out.action, out.delivered) == ("busy", False) and world.untouched()
    assert VIEW_ADVICE in out.advice
    assert world.ensure().action == "busy" and world.untouched()
    world.tmux.sessions[NAME]["footer"] = conversation()
    assert VIEW_ADVICE not in world.deliver().advice


@pytest.mark.parametrize(
    "pane",
    [
        conversation(said=f"alguien escribió: {PHRASE}"),
        conversation(said=f"❯ {PHRASE}"),
        conversation(said=VIEW),
        conversation(box=PHRASE),  # typed as a prompt, or a ghost suggestion: the same on screen
        conversation(box=f"{PHRASE} and more"),
        conversation(said="plan mode on"),
        f"{PHRASE}\n{FOOTER['dontAsk']}",
    ],
)
def test_the_phrase_alone_is_not_the_agents_view(world: World, pane: str) -> None:
    """Rule: the view is a structure. Matching the phrase anywhere, one message that quoted it
    stopped a healthy worker and its queue was discarded."""
    world.ours("dontAsk")
    world.tmux.sessions[NAME]["footer"] = pane
    assert world.deliver().action == "inject" and len(world.injected) == 1


@pytest.mark.parametrize(
    ("pane", "view"),
    [
        (VIEW, True),
        (VIEW.replace(f"❯ {PHRASE}", "❯ half typed"), True),  # the operator is typing in it
        (VIEW.replace("enter to return", "something new"), True),  # reworded footer
        (VIEW.replace("❯ ", "❯\u00a0"), True),
        (conversation() + VIEW, True),  # only the last input box is the pane's
        (VIEW + conversation(), False),
        (f"❯ {PHRASE}", True),  # nothing else on screen says it is a conversation
        (conversation(box=PHRASE), False),
        (conversation(), False),
        ("", False),
    ],
)
def test_only_a_conversations_own_footer_says_it_is_not_the_view(pane: str, view: bool) -> None:
    """Rule: when in doubt nothing is typed and the prompt waits."""
    assert tmuxworker.shows_agents_view(pane) is view


def test_a_mode_named_in_the_conversation_is_not_the_mode() -> None:
    """Rule: only what is under the input box counts. Control: without one, the last line."""
    assert tmuxworker.footer_mode(conversation("plan mode on", footer="  ? for shortcuts")) is None
    assert tmuxworker.footer_mode("x\n⏸ plan mode on") == "plan"


def test_stopping_a_session_prints_nothing(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Rule: `claude stop` writes to stdout, where the CLI owes exactly one envelope."""
    program = tmp_path / "claude"
    program.write_text("#!/bin/sh\necho stopped\n")
    program.chmod(0o755)
    monkeypatch.setattr(claude, "CLAUDE_BIN", str(program))
    monkeypatch.setattr(claude, "agents", list)
    assert runtime._stop("abc")
    assert capfd.readouterr().out == ""


# --- an open dialog -----------------------------------------------------------
def test_nothing_is_typed_into_an_open_dialog(world: World) -> None:
    """Rule: with status `waiting` a menu or permission prompt is on screen, and text plus
    Enter would answer it. Control: the same file saying `idle` is typed into."""
    world.ours("dontAsk")
    world.files = [
        {"pid": PID, "sessionId": SID, "status": "waiting", "waitingFor": "permission prompt"}
    ]
    out = world.deliver()
    assert out.action == "busy" and not out.delivered and world.untouched()
    assert "permission prompt" in out.reason and f"tmux attach -t {NAME}" in out.advice
    assert RUNTIME.inspect(world.spec, world.record).action == "busy"
    world.files[0]["status"] = "idle"
    assert world.deliver().action == "inject"


def test_the_listing_alone_is_enough_to_see_the_dialog(world: World) -> None:
    """Rule: no state file (another layout, not Linux) still must not type into a dialog."""
    world.ours("dontAsk", "waiting")
    assert world.deliver().action == "busy" and world.injected == []


def test_another_session_waiting_does_not_hold_ours(world: World) -> None:
    """Control: only the worker's own dialog counts."""
    world.ours("dontAsk")
    world.files = [
        {"pid": PID, "sessionId": SID, "status": "idle"},
        {"pid": 9, "sessionId": "other", "status": "waiting"},
    ]
    world.agents.append({"pid": 9, "sessionId": "other", "status": "waiting"})
    assert world.deliver().action == "inject"


@pytest.mark.parametrize(
    ("pane", "behind", "action"), [("waiting", "idle", "inject"), ("idle", "waiting", "busy")]
)
def test_a_parked_pane_is_judged_by_its_job(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    pane: str,
    behind: str,
    action: str,
) -> None:
    """Rule: a parked pane's own file stays as it was when it was parked; the job has its own.
    Reading the pane's would hold the worker for ever, or type into the job's dialog."""
    parked(world, monkeypatch, tmp_path)
    world.agents = [job(tmp_path)]
    world.files[0].update(status=pane, sessionId=SID)
    world.files.append({"pid": DAEMON_PID, "jobId": JOB, "sessionId": "x", "status": behind})
    out = world.deliver()
    assert out.action == action and bool(world.injected) is (action == "inject")
    assert out.record == {"sid": JOB_SID, "tmux": NAME}  # adopted either way


def test_a_continued_session_waiting_is_seen_by_its_new_id(world: World, tmp_path: Path) -> None:
    moved(world, tmp_path)
    continued(tmp_path, SID, NEXT)
    world.files = [{"pid": DAEMON_PID, "sessionId": NEXT_SID, "status": "waiting"}]
    assert world.deliver().action == "busy" and world.injected == []


# --- ensure / inspect ----------------------------------------------------------
def test_ensure_launches_a_missing_worker_without_a_prompt(world: World) -> None:
    out = world.ensure()
    assert (out.action, out.launched) == ("launch", True)
    [(_, _, argv)] = world.tmux.launched
    assert argv[-2] == "--session-id"  # nothing after the id: no prompt
    assert out.record == {"sid": argv[-1], "tmux": NAME}


@pytest.mark.parametrize("mode", ["dontAsk", "manual"])
def test_ensure_leaves_a_running_worker_as_it_is(world: World, mode: str) -> None:
    """Rule: wrong mode included — the first hand-over relaunches it, not a start-up check."""
    world.ours(mode)
    out = world.ensure()
    assert out.action == "idle" and out.ok and not out.delivered and world.untouched()


def test_ensure_does_not_start_a_background_worker(world: World) -> None:
    world.spec = replace(world.spec, terminal="background")
    assert world.ensure().action == "idle" and world.untouched()


def test_a_failed_ensure_is_an_error_with_advice(world: World) -> None:
    world.tmux.launch_ok = False
    out = world.ensure()
    assert out.action == "error" and "duplicate session" in out.reason and out.advice


@pytest.mark.parametrize("case", ["nothing", "wrong mode", "adoptable", "ok"])
def test_inspect_says_what_deliver_would_do_and_changes_nothing(
    world: World, tmp_path: Path, case: str
) -> None:
    if case == "adoptable":
        moved(world, tmp_path)
        continued(tmp_path, SID, NEXT)
    elif case != "nothing":
        world.ours("manual" if case == "wrong mode" else "dontAsk")
    found = RUNTIME.inspect(world.spec, world.record)
    assert world.untouched() and found.record is None and not found.launched
    assert found.action == world.deliver().action


def test_a_recorded_session_without_a_transcript_is_started_fresh_under_its_id(
    world: World,
) -> None:
    """Rule: `--resume` of a conversation that never had a turn exits at once and takes the
    tmux session with it; the same id is started fresh instead."""
    argv, sid = tmuxworker.command(
        world.spec, resume="sid-1", prompt=None, has_transcript=lambda s: False
    )
    assert sid == "sid-1" and argv[-2:] == ["--session-id", "sid-1"]
    argv, _ = tmuxworker.command(
        world.spec, resume="sid-1", prompt=None, has_transcript=lambda s: True
    )
    assert argv[-2:] == ["--resume", "sid-1"]


@pytest.mark.parametrize(("mode", "line"), sorted(FOOTER.items()))
def test_every_measured_footer_reads_as_its_mode(mode: str, line: str) -> None:
    assert tmuxworker.footer_mode("x\n" + line + "\n") == mode
    assert tmuxworker.footer_mode("no mode here") is None


# --- background ----------------------------------------------------------------
STOPPED = {
    "name": NAME,
    "kind": "background",
    "id": "bg-stopped",
    "sessionId": "sid-bg",
    "cwd": "/srv/work",
    "startedAt": 2,
    "state": "done",
}
IDLE = {**STOPPED, "id": "bg-idle", "pid": 99, "status": "idle"}
BUSY = {**STOPPED, "id": "bg-busy", "pid": 98, "status": "busy", "state": "working"}
INTERACTIVE = {
    "name": NAME,
    "kind": "interactive",
    "pid": 7,
    "sessionId": "sid-live",
    "startedAt": 3,
}


class Background:
    """Every subprocess captured; the worker's mode and saved flags set per test."""

    def __init__(self, cwd: Path) -> None:
        self.run: list[tuple[list[str], str | None]] = []
        self.mode: str | None = "auto"
        self.flags: dict[str, str] | None = None
        self.plugins: tuple[Path, ...] | None = None
        self.agents: list[dict[str, Any]] = []
        self.rc, self.boom = 0, False
        self.spec = ClaudeWorker(session=NAME, cwd=cwd, terminal="background")

    def deliver(
        self, record: dict[str, Any] | None = None, *, recent: bool = False, prompt: str = "haz"
    ) -> Outcome:
        return RUNTIME.deliver(self.spec, record or {}, prompt, recent=recent)


@pytest.fixture
def bg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Background:
    b = Background(tmp_path)

    def forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a background worker is never typed into")

    monkeypatch.setattr(claude, "send_live", forbidden)
    monkeypatch.setattr(claude, "agents", lambda: list(b.agents))
    monkeypatch.setattr(worker, "transcript", lambda w, projects=None: None)
    monkeypatch.setattr(worker, "last_mode", lambda path: b.mode)
    monkeypatch.setattr(worker, "saved_flags", lambda w, home=None: b.flags)
    monkeypatch.setattr(worker, "saved_plugin_dirs", lambda w, home=None: b.plugins)

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        b.run.append((command, kwargs.get("cwd")))
        if b.boom:
            raise subprocess.TimeoutExpired(command, 60)
        return subprocess.CompletedProcess(command, b.rc, "", "no se pudo")

    monkeypatch.setattr(runtime.subprocess, "run", run)
    return b


def test_an_interactive_namesake_is_never_typed_into_nor_resumed(
    bg: Background, tmp_path: Path
) -> None:
    """Rule: an interactive session with the same name may be in whatever mode the operator
    last chose (Shift+Tab) and block on a prompt."""
    bg.agents = [INTERACTIVE]
    out = bg.deliver()
    assert out.action == "new" and out.launched and "never used" in out.warnings[0]
    [(command, cwd)] = bg.run
    assert command[1:6] == ["--bg", "--name", NAME, "--permission-mode", "auto"]
    assert "sid-live" not in command and "--resume" not in command and cwd == str(tmp_path)


def test_a_stopped_worker_in_its_mode_is_woken_without_flags(bg: Background) -> None:
    """Rule (measured): any flag on `--bg --resume` of a stopped session starts a copy; no flag
    continues the same session with its saved options."""
    bg.agents = [INTERACTIVE, STOPPED]
    out = bg.deliver()
    assert out.action == "wake" and out.record == {"sid": "sid-bg"}
    [(command, _)] = bg.run
    assert command == [claude.CLAUDE_BIN, "--bg", "--resume", "sid-bg", "haz"]


def test_an_idle_live_worker_is_stopped_before_it_is_woken(bg: Background) -> None:
    """Rule (measured): resuming a session whose process is alive, even idle, starts a copy."""
    bg.agents = [IDLE]
    assert bg.deliver().action == "wake"
    [(stop, _), (wake, _)] = bg.run
    assert stop == [claude.CLAUDE_BIN, "stop", "bg-idle"]
    assert wake[:4] == [claude.CLAUDE_BIN, "--bg", "--resume", "sid-bg"]


@pytest.mark.parametrize("mode", ["acceptEdits", "default", None])
def test_a_background_worker_in_another_or_unknown_mode_is_relaunched(
    bg: Background, mode: str | None
) -> None:
    """Rule: an unreadable mode is a wrong one: relaunching costs a copy, guessing a prompt."""
    bg.agents, bg.mode = [IDLE], mode
    assert bg.deliver().action == "relaunch"
    [(stop, _), (command, _)] = bg.run
    assert stop == [claude.CLAUDE_BIN, "stop", "bg-idle"]
    assert command[1:-1] == [
        "--bg",
        "--name",
        NAME,
        "--permission-mode",
        "auto",
        "--resume",
        "sid-bg",
    ]


def test_a_saved_launch_option_that_differs_relaunches_it(bg: Background) -> None:
    """Rule: the other launch options are part of "the right mode" when Claude Code's saved
    flags can be read; unreadable flags compare the mode only (the control)."""
    bg.spec = replace(bg.spec, setting_sources=("project",))
    bg.agents = [STOPPED]
    bg.flags = {"--permission-mode": "auto", "--setting-sources": "user,project"}
    assert bg.deliver().action == "relaunch"
    for flags in ({"--setting-sources": "project"}, None):
        bg.flags = flags
        assert bg.deliver().action == "wake"


def test_a_busy_background_worker_is_not_touched(bg: Background) -> None:
    """Rule (measured): `--bg --resume` of a busy session starts a copy instead of delivering."""
    bg.agents = [BUSY]
    out = bg.deliver()
    assert out.action == "busy" and bg.run == [] and out.record == {"sid": "sid-bg"}


def test_a_turn_launched_moments_ago_counts_as_busy(bg: Background) -> None:
    assert bg.deliver(recent=True).action == "busy" and bg.run == []
    assert bg.deliver(recent=False).action == "new"  # control


def test_a_remembered_worker_is_resumed_with_flags_when_no_longer_listed(bg: Background) -> None:
    assert bg.deliver({"sid": "sid-old"}).action == "new"
    [(command, _)] = bg.run
    assert command[1:4] == ["--bg", "--name", NAME] and flag(command, "--resume") == "sid-old"


def test_a_background_launch_that_fails_is_an_error(bg: Background) -> None:
    bg.rc = 3
    out = bg.deliver()
    assert (out.action, out.launched) == ("error", False)
    assert out.reason == "claude --bg exited 3: no se pudo" and out.advice
    bg.boom = True
    assert bg.deliver().reason.startswith("background launch failed: ")


def test_inspecting_a_background_worker_runs_nothing(bg: Background) -> None:
    bg.agents = [IDLE]
    assert RUNTIME.inspect(bg.spec, {}).action == "wake" and bg.run == []


def test_a_real_claude_runtime_reports_a_worker_in_tmux_as_live(world: World) -> None:
    """Rule: the manager must keep a live Claude worker on Claude regardless of plan choice."""
    world.ours("dontAsk")
    assert RUNTIME.live(world.spec, world.record)


def test_the_transcript_mode_is_the_last_one_recorded(tmp_path: Path) -> None:
    """Rule: the mode the worker is in now is the LAST permissionMode of its transcript."""
    path = tmp_path / "t.jsonl"
    lines = [{"permissionMode": "auto"}, {"x": 1}, {"permissionMode": "dontAsk"}, {"y": 2}]
    path.write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in lines))
    assert worker.last_mode(path) == "dontAsk"
    assert worker.last_mode(tmp_path / "missing.jsonl") is None


def test_the_project_slug_replaces_every_non_alphanumeric() -> None:
    """Rule (measured): `/home/u/.cache/x` is stored under `-home-u--cache-x`."""
    assert worker.project_slug("/home/u/.cache/sb-probe") == "-home-u--cache-sb-probe"
    assert worker.project_slug("/home/u/Projects/a-b") == "-home-u-Projects-a-b"


# --- restart / owns --------------------------------------------------------------
def test_restart_needs_a_tmux_worker_with_a_record(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: refused before anything is stopped. Control: with a record it is attempted."""
    asked: list[Any] = []

    def fake(
        spec: Any, sid: str, ops: Any, *, wait_idle: float, fresh: bool
    ) -> restart_module.Result:
        asked.append((sid, wait_idle, fresh))
        return restart_module.Result(ok=True, steps=["idle", "launched"])

    monkeypatch.setattr(restart_module, "restart", fake)
    background = replace(world.spec, terminal="background")
    assert RUNTIME.restart(background, RECORD, wait=0).reason.endswith("is not a tmux worker")
    for record in ({}, {"sid": SID}, {"sid": SID, "tmux": "other"}):
        out = RUNTIME.restart(world.spec, record, wait=0)
        assert out.action == "error" and "no recorded session" in out.reason
    assert asked == []
    out = RUNTIME.restart(world.spec, RECORD, wait=7)
    assert asked == [(SID, 7, False)]
    assert (out.action, out.steps, out.record) == ("relaunch", ("idle", "launched"), None)


def test_a_restart_records_the_session_that_came_back(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.ours("dontAsk")
    world.agents[0]["sessionId"] = NEXT_SID
    ok = restart_module.Result(ok=True)
    monkeypatch.setattr(restart_module, "restart", lambda *a, **k: ok)
    assert RUNTIME.restart(world.spec, RECORD, wait=0).record == {"sid": NEXT_SID, "tmux": NAME}


def test_a_failed_restart_keeps_its_steps(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = restart_module.Result(ok=False, steps=["idle"], error="is busy")
    monkeypatch.setattr(restart_module, "restart", lambda *a, **k: bad)
    out = RUNTIME.restart(world.spec, RECORD, wait=0)
    assert (out.action, out.reason, out.steps, out.record) == ("error", "is busy", ("idle",), None)


def test_a_worker_owns_its_recorded_session_only() -> None:
    """Rule: the next launch resumes it, so it is never archived. Controls: another, none."""
    assert RUNTIME.owns(RECORD, SID) and RUNTIME.owns({"sid": SID}, SID)
    assert not RUNTIME.owns(RECORD, JOB_SID) and not RUNTIME.owns({"sid": ""}, "")


# --- sessions the listing omits ----------------------------------------------------
def session_state(folder: Path, **change: Any) -> None:
    folder.mkdir(exist_ok=True)
    data = {
        "pid": os.getpid(),
        "procStart": claude._proc_start(os.getpid()),
        "kind": "bg",
        "jobId": JOB,
        "name": NAME,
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


def test_a_running_session_is_never_archived(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(claude, "SESSION_FILES", tmp_path / "s")
    monkeypatch.setattr(claude, "_listed_agents", list)
    monkeypatch.setattr(claude, "find_session", lambda sid: pytest.fail("must not get this far"))
    session_state(tmp_path / "s", kind="interactive", jobId=None, parkedJobId=JOB)
    assert "still running" in claude.archive_session(JOB_SID)


# --- /clear -----------------------------------------------------------------
PROC = f"{PID}@boot:1"


@pytest.fixture
def cleared(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """Our worker, its process recorded, after ``/clear``: same process, another session."""
    monkeypatch.setattr(tmuxworker, "process_id", lambda pid: PROC if pid == PID else None)
    world.ours("dontAsk")
    assert world.deliver("uno").record == {**RECORD, "proc": PROC}
    world.agents[0]["sessionId"] = NEXT_SID
    return world


def test_a_cleared_worker_is_followed_by_its_process(cleared: World) -> None:
    """Rule: /clear changes the conversation, not the worker: the next prompt reaches it and the
    new session is the one a relaunch resumes."""
    out = cleared.deliver("dos")
    assert out.action == "inject" and out.record == {"sid": NEXT_SID, "tmux": NAME, "proc": PROC}
    assert [m for _, m in cleared.injected] == ["uno", "dos"]
    assert cleared.deliver("tres").record is None  # nothing new to store


def test_inspecting_a_cleared_worker_says_it_would_be_used(cleared: World) -> None:
    assert RUNTIME.inspect(cleared.spec, cleared.record).action == "inject"
    assert cleared.ensure().record == {"sid": NEXT_SID, "tmux": NAME, "proc": PROC}


@pytest.mark.parametrize("proc", [f"{PID}@boot:2", f"{PID}@other:1", "999@boot:1", "", None])
def test_another_process_with_another_session_is_still_not_ours(
    cleared: World, proc: str | None
) -> None:
    """Rule: the same pid started at another moment (reused, or after a reboot) is a stranger,
    and so is a pane nobody recorded."""
    cleared.record = {**RECORD, **({} if proc is None else {"proc": proc})}
    before = len(cleared.injected)
    out = cleared.deliver("dos")
    assert out.action == "conflict" and "not ours" in out.reason
    assert len(cleared.injected) == before and not cleared.tmux.killed


def test_the_process_of_a_worker_under_another_name_is_not_used(cleared: World) -> None:
    """Rule: a record of another tmux session vouches for nothing here."""
    cleared.record = {"sid": SID, "tmux": "other", "proc": PROC}
    assert cleared.deliver("dos").action == "conflict"


def test_the_record_is_completed_the_first_time_the_worker_is_recognised(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a record from before processes were kept gains one, without a restart."""
    monkeypatch.setattr(tmuxworker, "process_id", lambda pid: PROC)
    world.ours("dontAsk")
    assert world.ensure().record == {**RECORD, "proc": PROC}


def test_a_cleared_worker_restarts_on_its_new_session(
    cleared: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def fake(spec: Any, sid: str, ops: Any, **how: Any) -> restart_module.Result:
        asked.append((sid, how["fresh"]))
        return restart_module.Result(ok=True)

    monkeypatch.setattr(restart_module, "restart", fake)
    RUNTIME.restart(cleared.spec, cleared.record, wait=0, fresh=True)
    assert asked == [(NEXT_SID, True)]


def test_a_process_is_told_from_another_with_its_pid() -> None:
    mine = tmuxworker.process_id(os.getpid())
    assert (
        mine and mine.startswith(f"{os.getpid()}@") and mine == tmuxworker.process_id(os.getpid())
    )
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    assert f"@{boot}:" in mine
    parent = tmuxworker.process_id(os.getppid())
    assert parent != mine
    assert tmuxworker.process_id(None) is None and tmuxworker.process_id(2**22 + 1) is None


def _plugin(root: Path, name: str) -> Path:
    path = root / name
    (path / "skills").mkdir(parents=True)
    return path.resolve()


def test_rule_a_background_worker_missing_its_plugins_is_relaunched(
    bg: Background, tmp_path: Path
) -> None:
    """Rule: plugins added to a route reach a running worker; it is not woken without them.
    Control: the same plugins wake it."""
    plugin = _plugin(tmp_path, "slack-bridge")
    bg.spec = replace(bg.spec, plugin_dirs=(plugin,))
    bg.agents, bg.mode, bg.flags = [IDLE], "auto", {"--permission-mode": "auto"}
    bg.plugins = ()
    assert bg.deliver().action == "relaunch"
    assert ["--plugin-dir", str(plugin)] == [
        a for a in bg.run[-1][0] if a in ("--plugin-dir", str(plugin))
    ]
    bg.run.clear()
    bg.plugins = (plugin,)
    assert bg.deliver().action == "wake"


def test_rule_a_tmux_worker_missing_its_plugins_is_relaunched(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the live process's --plugin-dir values are compared with the route's.
    Control: matching plugins inject."""
    plugin = _plugin(tmp_path, "agent-sessions")
    world.spec = replace(world.spec, plugin_dirs=(plugin,))
    world.ours("dontAsk")
    monkeypatch.setattr(tmuxworker, "process_plugin_dirs", lambda pid: (plugin,))
    assert world.deliver().action == "inject"
    monkeypatch.setattr(tmuxworker, "process_plugin_dirs", lambda pid: ())
    assert world.deliver().action == "relaunch"


def test_plugin_dirs_are_read_back_from_a_command_line(tmp_path: Path) -> None:
    """Every repeated --plugin-dir counts, resolved and unordered, like the spec's."""
    a, b = _plugin(tmp_path, "a"), _plugin(tmp_path, "b")
    args = ["claude", "--plugin-dir", str(b), "--name", "x", "--plugin-dir", str(a)]
    assert worker.plugin_dirs_in(args) == (a, b)


def test_rule_a_tmux_worker_with_another_agent_profile_is_relaunched(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: an edited profile (same agent, different --agents JSON) reaches the running
    worker by a relaunch; it is not injected into a session running the old profile.
    Control: the same profile injects."""
    profile = '{"reviewer": {"description": "d", "prompt": "p"}}'
    world.spec = replace(world.spec, agent="reviewer", agent_json=profile)
    world.ours("dontAsk")
    monkeypatch.setattr(tmuxworker, "process_plugin_dirs", lambda pid: ())
    monkeypatch.setattr(tmuxworker, "process_agent", lambda pid: ("reviewer", profile))
    assert world.deliver().action == "inject"
    monkeypatch.setattr(
        tmuxworker, "process_agent", lambda pid: ("reviewer", profile.replace('"p"', '"old"'))
    )
    plan = world.deliver()
    assert plan.action == "relaunch"


def test_rule_a_background_worker_with_another_agent_profile_is_relaunched(
    bg: Background,
) -> None:
    """Rule: the saved --agents of a background worker is compared like its other flags.
    Control: the same profile wakes it."""
    profile = '{"reviewer": {"description": "d", "prompt": "p"}}'
    bg.spec = replace(bg.spec, agent="reviewer", agent_json=profile)
    bg.agents, bg.mode = [IDLE], "auto"
    bg.flags = {"--permission-mode": "auto", "--agent": "reviewer", "--agents": profile}
    bg.plugins = ()
    assert bg.deliver().action == "wake"
    bg.flags = {"--permission-mode": "auto", "--agent": "reviewer", "--agents": "{}"}
    assert bg.deliver().action == "relaunch"


def test_rule_a_background_worker_launched_without_its_agent_is_relaunched(bg: Background) -> None:
    """Rule: respawnFlags records the launch flags, so a state with no --agent ran without the
    profile; a route that now names one relaunches it rather than waking a plain session."""
    profile = '{"reviewer": {"description": "d", "prompt": "p"}}'
    bg.spec = replace(bg.spec, agent="reviewer", agent_json=profile)
    bg.agents, bg.mode, bg.plugins = [IDLE], "auto", ()
    bg.flags = {"--permission-mode": "auto"}
    assert bg.deliver().action == "relaunch"
