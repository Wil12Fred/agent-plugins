"""What a session asks permission for is read from its transcript, and answered with one key."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import terminals

from claude_sessions import activity, listing, live, permissions, transcripts

SID = "bbbbbbbb-1111-2222-3333-444444444444"
PROMPT = "Do you want to proceed?\n❯ 1. Yes\n  2. No\n"


def call(name: str, given: dict[str, Any], key: str = "t1") -> dict[str, Any]:
    block = {"type": "tool_use", "id": key, "name": name, "input": given}
    return {"type": "assistant", "message": {"content": [block]}}


def result(key: str = "t1") -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": key, "content": "x"}
    return {"type": "user", "message": {"content": [block]}}


class Terminal:
    """A session that asks permission for its last call, and ends the prompt at the first key."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.state: dict[str, Any] = {"status": "waiting", "waitingFor": "permission prompt"}
        self.pressed: list[str] = []
        self.interrupted = 0
        self.shows: str | None = PROMPT
        self.ends = True

    def show(self, *records: dict[str, Any]) -> None:
        with self.path.open("a") as handle:
            handle.writelines(json.dumps(r) + "\n" for r in records)

    def files(self) -> list[dict[str, Any]]:
        return [{"pid": 7, "sessionId": SID, **self.state}]

    def press(self, pid: int, keys: str) -> tuple[bool, str]:
        self.pressed.append(keys)
        if self.ends:
            self.state = {"status": "busy"}
            self.show(result())
        return True, ""

    def interrupt(self, pid: int) -> tuple[bool, str]:
        self.interrupted += 1
        if self.ends:
            self.state = {"status": "idle"}
        return True, ""


@pytest.fixture
def term(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Terminal:
    made = Terminal(tmp_path / f"{SID}.jsonl")
    monkeypatch.setattr(transcripts, "find_session", lambda sid: made.path)
    monkeypatch.setattr(live, "session_files", made.files)
    monkeypatch.setattr(live, "live_pid", lambda sid: 7)
    monkeypatch.setattr(live, "interrupt_live", made.interrupt)
    monkeypatch.setattr(terminals, "press", made.press)
    monkeypatch.setattr(terminals, "screen", lambda pid: made.shows)
    monkeypatch.setattr(live, "send_live", lambda *a, **k: pytest.fail("no Enter is typed"))
    for name, value in (("PATIENCE", 0.05), ("STEP", 0.01)):
        monkeypatch.setattr(permissions, name, value)
    return made


def test_what_is_asked_is_in_what_the_session_is_doing(term: Terminal) -> None:
    """Rule: the app said only "Answer it on the server, in its terminal" (2026-12-24). The call
    asked for, with what it would do in a line. Controls: once it has a result, or while the
    session waits for something else, nothing is offered."""
    term.show(call("Bash", {"command": "echo hi > /tmp/x", "description": "d"}))
    needs = activity.activity(SID)["needs"]
    assert needs["permission"] == {"id": "t1", "tool": "Bash", "text": "echo hi > /tmp/x"}
    term.state["waitingFor"] = "sandbox request"
    assert "permission" not in activity.activity(SID)["needs"]
    term.state["waitingFor"] = "permission prompt"
    term.show(result())
    term.shows = None
    assert "permission" not in activity.activity(SID)["needs"]


EDIT = (
    " 361 +a line of the file\n╌╌╌╌\n Do you want to make this edit to pasos.md?\n"
    " ❯ 1. Yes\n   2. Yes, and always allow access to /p/docs for this session\n   3. No\n"
)


def test_a_question_not_written_yet_is_read_on_the_screen(term: Terminal) -> None:
    """Rule: the app said "Answer it on the server" while the terminal asked "Do you want to make
    this edit to pasos.md?" (2026-12-26): Claude Code had not written the call yet. The question
    on the screen is offered, keeps its id while it stands, and ``1`` answers it. Controls: a
    screen whose first option does not allow, or with no question, offers nothing."""
    term.shows = EDIT
    asked = activity.activity(SID)["needs"]["permission"]
    assert asked["tool"] == "Edit" and asked["text"] == "Do you want to make this edit to pasos.md?"
    assert asked["id"].startswith("screen-") and permissions.asking(SID) == asked
    # The id comes back through sessions-api, which takes only these (its CALL): "screen:…" was
    # refused there and the app could not answer.
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", asked["id"])
    done, words = permissions.answer(SID, asked["id"], True)
    assert done and words.code == "claude.permission_allowed" and term.pressed == ["1"]
    term.state = {"status": "waiting", "waitingFor": "permission prompt"}
    term.shows = EDIT.replace("1. Yes", "1. No")
    assert "permission" not in activity.activity(SID)["needs"]
    term.shows = " ❯ 1. Yes\n   2. No\n"
    assert "permission" not in activity.activity(SID)["needs"]


def test_a_listing_says_it_too(term: Terminal, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the list and the session's own screen say the same of what it waits for."""
    term.show(call("Write", {"file_path": "/p/a.py", "content": "x" * 5000}))
    state = {"sessionId": SID, "pid": 7, **term.state}
    assert listing._needs(state)["permission"] == {"id": "t1", "tool": "Write", "text": "/p/a.py"}


def test_allowed_with_the_one_key_measured(term: Terminal) -> None:
    """Rule: ``1`` alone takes "Yes" (measured on 2.1.358); an Enter after it would be typed into
    whatever comes next."""
    term.show(call("Bash", {"command": "ls"}))
    done, words = permissions.answer(SID, "t1", True)
    assert done and words.code == "claude.permission_allowed"
    assert term.pressed == ["1"] and term.interrupted == 0


def test_refused_with_escape(term: Terminal) -> None:
    """Rule: ESC refuses it and the session waits for what to do instead."""
    term.show(call("Bash", {"command": "ls"}))
    done, words = permissions.answer(SID, "t1", False)
    assert done and words.code == "claude.permission_denied"
    assert term.pressed == [] and term.interrupted == 1


def test_nothing_is_typed_into_another_prompt(term: Terminal) -> None:
    """Rule: the prompt is looked at again before the key; one answered in the terminal meanwhile,
    or another one, takes nothing. Control: the first option on the screen must be the one that
    allows, when the screen can be read."""
    term.show(
        call("Bash", {"command": "ls"}, key="t1"),
        result("t1"),
        call("Bash", {"command": "rm x"}, key="t2"),
    )
    done, words = permissions.answer(SID, "t1", True)
    assert not done and words.code == "claude.permission_gone" and term.pressed == []
    term.shows = "Do you want to proceed?\n❯ 1. No, keep it\n"
    done, words = permissions.answer(SID, "t2", True)
    assert not done and words.code == "claude.permission_unmeasured" and term.pressed == []
    term.shows = None  # unread: the transcript and the state file are all there is
    assert permissions.answer(SID, "t2", True)[0] and term.pressed == ["1"]


def test_a_key_that_did_not_end_it_says_so(term: Terminal) -> None:
    """Rule: "done" only once the prompt is gone."""
    term.show(call("Bash", {"command": "ls"}))
    term.ends = False
    done, words = permissions.answer(SID, "t1", True)
    assert not done and words.code == "claude.permission_stuck"
