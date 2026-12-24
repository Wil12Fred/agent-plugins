"""A session is as recent as its last message, not as the last write to its file."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime

import pytest

from claude_sessions import listing, live, paths, transcripts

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
