"""A session is as recent as its last message, not as the last write to its file."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime

import pytest

from claude_sessions import activity, listing, live, paths, transcripts

SID = "21111111-2222-3333-4444-555555555555"
FRESH = "31111111-2222-3333-4444-555555555555"


def _stamp(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat().replace("+00:00", "Z")


def test_records_of_its_own_written_later_do_not_make_a_session_recent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the list's time of a Claude session is that of its last message. Claude Code writes
    records of its own, without a time, hours after the last message: measured on 2026-12-24, a
    session answered at 19:43, its file was written at 01:01, and the list said "13 min" and put it
    among the newest. The control: one that has no message yet is as recent as its file."""
    monkeypatch.setattr(live, "agents", list)
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    said = time.time() - 5 * 3600
    old = folder / f"{SID}.jsonl"
    old.write_text(
        "\n".join(
            json.dumps(record)
            for record in (
                {
                    "type": "user",
                    "timestamp": _stamp(said - 60),
                    "message": {"role": "user", "content": "hola"},
                },
                {
                    "type": "assistant",
                    "timestamp": _stamp(said),
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "listo"}],
                    },
                },
                {"type": "system", "subtype": "turn_duration", "timestamp": _stamp(said + 1)},
                {"type": "atis-latch", "sessionId": SID},
                {"type": "data-flow-records", "v": 1, "sessionId": SID},
            )
        )
        + "\n"
    )
    fresh = folder / f"{FRESH}.jsonl"
    fresh.write_text(json.dumps({"type": "bridge-session", "sessionId": FRESH}) + "\n")
    now = time.time()
    for path in (old, fresh):
        os.utime(path, (now, now))

    assert transcripts.said_at(old) == pytest.approx(said, abs=1)
    rows = {row["sid"]: row for row in listing.list_sessions(all_projects=True)}
    assert rows[SID]["updated_at"] == pytest.approx(said, abs=1)
    assert rows[FRESH]["updated_at"] == pytest.approx(now, abs=1)


def _lines(*records: dict[str, object]) -> list[str]:
    return [json.dumps(r) for r in records]


PROMPT = {"type": "user", "message": {"role": "user", "content": "go"}}
WORDS = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text"}]}}
ENDED = {"type": "system", "subtype": "turn_duration"}


def test_a_turn_is_over_once_turn_duration_follows_its_last_words() -> None:
    """Rule: Claude Code kept a session ``busy`` for its subagent in the background while it took
    what was typed: measured on 2026-12-24, ``busy`` from 16:04 on with its turn over at 16:32,
    and the app held a queued message with nothing working. The controls: a turn that goes on,
    one begun again by a task's notice, and a subagent's own end, are not over."""
    side = {**ENDED, "isSidechain": True}
    notice = {"type": "user", "message": {"role": "user", "content": "<task-notification>"}}
    assert transcripts.turn_over(_lines(PROMPT, WORDS, ENDED, {"type": "queue-operation"}))
    assert not transcripts.turn_over(_lines(PROMPT, WORDS))
    assert not transcripts.turn_over(_lines(PROMPT, WORDS, ENDED, notice))
    assert not transcripts.turn_over(_lines(PROMPT, side))
    assert not transcripts.turn_over([])


def test_a_session_whose_turn_is_over_is_idle_though_its_file_says_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the list, the activity and the wait for an answer agree that it can be written to."""
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    path = folder / f"{SID}.jsonl"
    state = {"sessionId": SID, "status": "busy", "pid": 4242, "kind": "interactive", "cwd": "/u"}
    monkeypatch.setattr(live, "agents", lambda: [{**state, "startedAt": 1}])
    monkeypatch.setattr(live, "session_files", lambda: [state])
    for lines, busy in ((_lines(PROMPT, WORDS, ENDED), False), (_lines(PROMPT, WORDS), True)):
        path.write_text("\n".join(lines) + "\n")
        assert live.is_busy(SID) is busy
        assert activity.activity(SID)["running"] is busy
        [row] = listing.list_sessions(all_projects=True, include_closed=False)
        assert row["status"] == ("busy" if busy else "idle")


def test_a_notice_taken_while_the_turn_ended_begins_no_turn() -> None:
    """Rule: one taken from its queue before ``turn_duration`` is written after it and begins
    nothing: measured on 2026-12-24, taken at 17:37:51, written just after the end, and nothing
    more until 17:41:07, while the app said the session worked. The control: one taken after the
    end begins a turn, and so does one taken during the turn and written in it."""
    taken = {"type": "queue-operation", "operation": "dequeue"}
    notice = {"type": "user", "message": {"role": "user", "content": "<task-notification>"}}
    assert transcripts.turn_over(_lines(PROMPT, WORDS, taken, ENDED, notice))
    assert not transcripts.turn_over(_lines(PROMPT, WORDS, ENDED, taken, notice))
    assert not transcripts.turn_over(_lines(PROMPT, taken, notice, WORDS))
    assert not transcripts.turn_over(_lines(PROMPT, WORDS, taken, ENDED, notice, WORDS))
