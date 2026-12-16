"""A session says when it waits for a person, and nothing is typed into what it asks."""

from __future__ import annotations

import json
from typing import Any

import pytest

from claude_sessions import delivery, listing, live, paths, rename, switch, transcripts

SID = "aaaaaaaa-1111-2222-3333-444444444444"
AT = 1_790_000_000_500


def file(**more: Any) -> dict[str, Any]:
    return {"pid": 7, "sessionId": SID, "status": "idle", "statusUpdatedAt": AT, **more}


@pytest.fixture
def job() -> Any:
    """Write a background session's job file, as Claude Code keeps it."""
    folder = paths.CLAUDE_HOME / "jobs" / "ab12"
    folder.mkdir(parents=True)

    def write(text: str) -> None:
        (folder / "state.json").write_text(text)

    return write


@pytest.mark.parametrize(
    ("waits", "kind"),
    [
        ("permission prompt", "permission"),
        ("input needed", "answer"),
        ("dialog open", "dialog"),
        ("something new", "dialog"),
        (None, "dialog"),
    ],
)
def test_an_open_prompt_is_a_need_of_its_kind(waits: str | None, kind: str) -> None:
    """Rule: each prompt has its kind, and one nobody has seen before is not dropped."""
    asked = live.needs(file(status="waiting", waitingFor=waits))
    assert asked == {"kind": kind, "text": "", "since": AT / 1000, "open": True}


@pytest.mark.parametrize("status", ["idle", "busy", "shell"])
def test_a_session_that_asks_nothing_needs_nothing(status: str) -> None:
    """Control: a finished turn, one under way, and one with a command in the background."""
    assert live.needs(file(status=status)) is None


def test_a_background_session_says_what_it_asks(job: Any) -> None:
    """Rule: its job file has the words; and a turn that ended asking in prose is idle and
    needs an answer. Control: one that is not blocked needs nothing, whatever words are left."""
    job(json.dumps({"tempo": "blocked", "needs": "approve Bash:\n make check"}))
    asked = live.needs(file(status="waiting", waitingFor="permission prompt", jobId="ab12"))
    assert asked and (asked["kind"], asked["text"]) == ("permission", "approve Bash: make check")
    prose = live.needs(file(jobId="ab12"))
    assert prose and (prose["kind"], prose["open"]) == ("answer", False)
    job(json.dumps({"tempo": "idle", "needs": "old words"}))
    assert live.needs(file(jobId="ab12")) is None


@pytest.mark.parametrize("text", ["", "{", "[]", '{"tempo": "blocked"}'])
def test_a_job_file_that_says_nothing_leaves_the_kind(job: Any, text: str) -> None:
    job(text)
    asked = live.needs(file(status="waiting", waitingFor="input needed", jobId="ab12"))
    assert asked and (asked["kind"], asked["text"]) == ("answer", "")
    assert live.needs(file(status="waiting", jobId="../../x")) is not None


def test_the_listing_has_it_and_null_when_nothing_is_known(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = {"sessionId": SID, "pid": 7, "kind": "interactive", "status": "waiting", "cwd": "/w"}
    monkeypatch.setattr(live, "agents", lambda: [agent])
    for status, kind in (("waiting", "dialog"), ("idle", None)):
        monkeypatch.setattr(live, "session_files", lambda status=status: [file(status=status)])
        [row] = listing.list_sessions(all_projects=True, include_closed=False)
        assert (row["needs"] or {}).get("kind") == kind


def test_nothing_is_typed_while_it_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a message, a new name or another model typed over a permission prompt would answer
    it, and the Enter after it could approve. Control: with no prompt, the message is typed."""
    typed: list[str] = []
    monkeypatch.setattr(live, "live_pid", lambda sid: 7)
    monkeypatch.setattr(live, "agents", lambda: [{"sessionId": SID, "pid": 7, "name": "one"}])
    monkeypatch.setattr(live, "send_live", lambda pid, text: (typed.append(text), (False, "x"))[1])
    monkeypatch.setattr(transcripts, "find_session", lambda sid: None)
    monkeypatch.setattr(live, "session_files", lambda: [file(status="waiting")])
    code, why = delivery.dispatch(SID, "yes")
    assert (code, why.code) == (3, "claude.prompt_open")  # type: ignore[attr-defined]
    assert (
        rename.rename_session(SID, "two")[0] is False
        and switch.switch_open(SID, "opus")[0] is False
    )
    assert typed == []
    monkeypatch.setattr(live, "session_files", lambda: [file()])
    delivery.dispatch(SID, "yes")
    assert typed == ["yes"]


def test_only_a_session_at_work_is_stopped_each_in_its_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: ESC on a prompt answers it, so there it is refused; one that answers with no terminal
    has none to send ESC to, and is interrupted."""
    did: list[tuple[str, int]] = []
    monkeypatch.setattr(
        live, "interrupt_live", lambda pid: (did.append(("esc", pid)), (True, ""))[1]
    )
    monkeypatch.setattr(live.os, "kill", lambda pid, sig: did.append((sig.name, pid)))
    for more, done in (
        ({"status": "busy", "entrypoint": "cli"}, True),
        ({"status": "busy", "entrypoint": "sdk-cli"}, True),
        ({"status": "waiting"}, False),
        ({"status": "idle"}, False),
    ):
        monkeypatch.setattr(live, "session_files", lambda more=more: [file(**more)])
        told = live.stop(SID)
        assert told and told[0] is done
    assert did == [("esc", 7), ("SIGINT", 7)]
    monkeypatch.setattr(live, "session_files", list)
    monkeypatch.setattr(live, "agents", list)
    assert live.stop(SID) is None


@pytest.mark.parametrize("status", ["busy", "idle"])
def test_one_listed_with_no_state_file_is_stopped_by_what_the_listing_says(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    """Rule: a file that is missing or unreadable does not make a live session "not alive"."""
    agent = {"sessionId": SID, "pid": 7, "status": status}
    monkeypatch.setattr(live, "session_files", list)
    monkeypatch.setattr(live, "agents", lambda: [agent])
    monkeypatch.setattr(live, "interrupt_live", lambda pid: (True, "esc"))
    told = live.stop(SID)
    assert told is not None and told[0] is (status == "busy")


def test_a_command_left_behind_is_not_a_turn_at_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: it was listed as busy for hours, with nothing to stop. Control: a turn is busy."""
    agent = {"sessionId": SID, "pid": 7, "kind": "interactive", "status": "busy", "cwd": "/w"}
    monkeypatch.setattr(live, "agents", lambda: [agent])
    for status, shown in (("shell", "idle"), ("busy", "busy")):
        monkeypatch.setattr(live, "session_files", lambda status=status: [file(status=status)])
        [row] = listing.list_sessions(all_projects=True, include_closed=False)
        assert row["status"] == shown
