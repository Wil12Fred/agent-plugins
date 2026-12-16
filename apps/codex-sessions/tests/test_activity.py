"""What a session is doing is told step by step, and only for its newest turn."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from codex_sessions import activity, processes, state, transcripts

SID = "aaaaaaaa-0000-4000-8000-000000000001"
STARTED = {"type": "task_started"}


def call(key: str, text: str, name: str = "exec") -> dict[str, Any]:
    return {"type": "custom_tool_call", "call_id": key, "name": name, "input": text}


def output(key: str) -> dict[str, Any]:
    return {"type": "custom_tool_call_output", "call_id": key, "output": "x"}


def note(text: str) -> dict[str, Any]:
    content = [{"type": "output_text", "text": text}]
    return {"type": "message", "role": "assistant", "phase": "commentary", "content": content}


@pytest.fixture
def told(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    path = tmp_path / f"rollout-{SID}.jsonl"
    monkeypatch.setattr(transcripts, "transcript_of", lambda sid: path if sid == SID else None)

    def ask(*payloads: dict[str, Any], age: float = 0, goes_on: bool = False) -> dict[str, Any]:
        rows = [{"timestamp": f"t{n}", "payload": p} for n, p in enumerate(payloads)]
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        then = path.stat().st_mtime - age
        os.utime(path, (then, then))
        monkeypatch.setattr(state, "active_turns", lambda: {SID: goes_on})
        return activity.activity(SID)

    return ask


def test_the_steps_of_the_newest_turn_with_how_each_went(told: Any) -> None:
    """Rule: the command is shown, not the script around it; the turn before is not."""
    now = told(
        STARTED,
        call("0", 'tools.exec_command({cmd: "old"})'),
        {"type": "task_complete"},
        STARTED,
        note("voy"),
        {"type": "agent_message", "message": "voy"},
        call("1", 'await tools.exec_command({"cmd": "echo \\"a\\"", workdir: "/x"})'),
        output("1"),
        call("2", "await tools.apply_patch(`SECRET`)"),
    )
    assert now["running"] is True and now["since"] == "t3"
    assert [(s.get("name"), s["text"], s["state"]) for s in now["steps"]] == [
        (None, "voy", "done"),
        ("exec_command", 'echo "a"', "done"),
        ("apply_patch", "", "running"),
    ]


@pytest.mark.parametrize(
    ("end", "age", "goes_on", "running"),
    [
        ([], 0, False, True),
        ([], 1e6, False, False),  # its process died: the transcript never says so
        ([], 1e6, True, True),  # a long command writes nothing for minutes
        ([{"type": "task_complete"}], 0, True, False),
        ([{"type": "turn_aborted"}], 0, False, False),
    ],
)
def test_whether_it_is_still_working(
    told: Any, end: list[dict[str, Any]], age: float, goes_on: bool, running: bool
) -> None:
    now = told(STARTED, call("1", "tools.wait()"), *end, age=age, goes_on=goes_on)
    assert now["running"] is running
    assert now["steps"][0]["state"] == ("running" if running else "stopped")


def test_an_unknown_session_does_nothing(told: Any) -> None:
    assert activity.activity("nope") == {"running": False, "since": "", "steps": []}


def test_what_the_model_holds_goes_with_it(told: Any) -> None:
    """Rule: the newest count, and nothing at all before there is one."""
    counts = [
        {"type": "token_count", "info": {"last_token_usage": {"total_tokens": n}, **more}}
        for n, more in ((5, {}), (7, {"model_context_window": 100}))
    ]
    assert "held" not in told(STARTED)
    assert told(STARTED, *counts, {"type": "token_count", "info": None})["held"] == {
        "tokens": 7,
        "window": 100,
    }


def test_a_session_gives_its_own_subagents_and_no_others(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: a thread is looked at only from the one that spawned it."""

    def thread(sid: str, parent: str | None) -> transcripts.CodexSession:
        return transcripts.CodexSession(
            sid, tmp_path, None, None, "m", None, f"do {sid}", "", 1.0, parent
        )

    threads = [thread("one", SID), thread("two", "other"), thread(SID, None)]
    monkeypatch.setattr(transcripts, "load_sessions", lambda: threads)
    step = {"kind": "text", "text": "pear", "state": "done", "at": "t"}
    now = {"running": False, "since": "t", "steps": [step]}
    monkeypatch.setattr(activity, "activity", lambda sid: now)
    assert [(r["id"], r["name"], r["state"]) for r in activity.inside(SID)] == [
        ("one", "do one", "done")
    ]
    assert (activity.look(SID, "one") or {})["steps"] == [step]
    assert activity.look(SID, "two") is None


def test_only_the_run_that_answers_in_this_thread_is_interrupted(tmp_path: Path) -> None:
    """Rule: the id as a whole argument after ``exec resume``; a program that only names it, such
    as an editor with its transcript open, is left alone."""
    import subprocess
    import sys

    idle = "import time; time.sleep(30)"
    mine = subprocess.Popen([sys.executable, "-c", idle, "exec", "resume", "--", SID, "hi"])
    other = subprocess.Popen([sys.executable, "-c", idle, "open", SID])
    try:
        time.sleep(0.5)
        assert processes.interrupt_run(SID) is True
        mine.wait(timeout=5)
        assert other.poll() is None
        assert processes.interrupt_run(SID) is False
    finally:
        for one in (mine, other):
            one.kill()
            one.wait()
