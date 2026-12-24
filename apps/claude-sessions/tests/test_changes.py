"""What a change in Claude Code's files means for its sessions."""

from __future__ import annotations

import json
import os

import pytest

from claude_sessions import changes, listing, live, paths

SID = "41111111-2222-3333-4444-555555555555"


def _line(record: dict[str, object]) -> str:
    return json.dumps(record) + "\n"


def test_only_what_was_said_is_a_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: an appended ``user`` or ``assistant`` record is a ``message``; the records Claude Code
    writes of its own are not. Measured on 2026-12-24: such records, hours after a session's
    last message, made it look among the newest. Only what was added is read: what was there
    before the watch began is no news."""
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    path = folder / f"{SID}.jsonl"
    path.write_text(_line({"type": "user", "message": {"role": "user", "content": "before"}}))
    heard = changes.Changes()
    with path.open("a") as out:
        out.write(_line({"type": "atis-latch", "sessionId": SID}))
        out.write(_line({"type": "data-flow-records", "v": 1}))
        # One of its own that speaks of a user and an assistant is still its own.
        out.write(_line({"type": "attachment", "attachment": {"role": "user", "by": "assistant"}}))
    assert heard.changes(path, "modified") == []
    with path.open("a") as out:
        out.write(_line({"type": "assistant", "message": {"role": "assistant", "content": []}}))
    assert heard.changes(path, "modified") == [(SID, "message")]
    # Half a line is read when it is whole.
    with path.open("a") as out:
        out.write('{"type": "user", "message"')
    assert heard.changes(path, "modified") == []
    with path.open("a") as out:
        out.write(': {"role": "user", "content": "hola"}}\n')
    assert heard.changes(path, "modified") == [(SID, "message")]
    # A subagent's lines in the session's own file are not the session speaking.
    with path.open("a") as out:
        out.write(_line({"type": "assistant", "isSidechain": True, "message": {}}))
    assert heard.changes(path, "modified") == []


def test_a_running_session_opens_changes_and_closes() -> None:
    """Rule: a state file seen for the first time is ``opened`` (written by renaming one over it
    as well), another status is ``status``, its removal ``closed``; a rewrite that changes
    nothing that is shown is no news."""
    folder = paths.SESSION_FILES
    folder.mkdir(parents=True)
    heard = changes.Changes()
    state = folder / "7.json"
    aside = folder.parent / "7.json.tmp"
    aside.write_text(json.dumps({"pid": 7, "sessionId": SID, "status": "busy"}))
    os.rename(aside, state)
    assert heard.changes(state, "created") == [(SID, "opened")]
    state.write_text(json.dumps({"pid": 7, "sessionId": SID, "status": "busy", "updatedAt": 2}))
    assert heard.changes(state, "modified") == []
    state.write_text(json.dumps({"pid": 7, "sessionId": SID, "status": "idle"}))
    assert heard.changes(state, "modified") == [(SID, "status")]
    state.unlink()
    assert heard.changes(state, "deleted") == [(SID, "closed")]
    assert heard.changes(paths.PROJECTS / "elsewhere.txt", "modified") == []


def test_one_row_is_the_listing_s_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the row an event carries is the one the listing gives, built by the same code for
    that session alone; one the listing would not give is none."""
    monkeypatch.setattr(live, "agents", list)
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    for sid in (SID, "51111111-2222-3333-4444-555555555555"):
        (folder / f"{sid}.jsonl").write_text(
            _line({"type": "user", "message": {"role": "user", "content": "hola"}})
        )
    [whole] = [r for r in listing.list_sessions(all_projects=True, limit=10) if r["sid"] == SID]
    [alone] = listing.list_sessions(all_projects=True, limit=1, only=SID)
    assert alone == whole
    assert listing.list_sessions(all_projects=True, limit=1, only="61111111-0000") == []
