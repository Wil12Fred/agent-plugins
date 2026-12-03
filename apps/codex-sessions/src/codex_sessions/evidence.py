"""Which thread a running client shows, from what the client itself wrote down.

Measured 2026-12-03 (Codex 0.173): for every answer it finishes showing, the TUI logs
``source_len=<bytes>`` in ``logs_2.sqlite`` under its own pid, and the transcript records that
answer within the same second or two. On four live clients 50 answers of 50 matched one thread
and no other. The moment a client started does not say it any more: the app-server daemon
rewrites every shell snapshot when it restarts.

A client that has shown nothing since it started leaves no evidence, and one that was moved to
another thread (``/resume``) is known only when that one answers.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from codex_sessions import config
from codex_sessions.transcripts import CodexSession

Answer = tuple[int, int]
"""``(when, bytes)`` of an answer."""

TARGET = "codex_tui::app::agent_message_consolidation"
LENGTH_RE = re.compile(r"\bsource_len=(\d+)")
RECENT = 8
"""Newest answers of a client that are compared."""
ENOUGH = 2
"""Answers that must be the thread's, the newest among them: one can be a coincidence."""
TOLERANCE = 3
"""Seconds between the two records of one answer."""
TAIL_BYTES = 8_000_000
"""How much of a transcript's end is read (they reach 50+ MB)."""


def shown(pid: int, since: float) -> list[Answer]:
    """The newest answers client ``pid`` showed after ``since`` (its start), newest first."""
    database = config.current().home / "logs_2.sqlite"
    if not database.is_file():
        return []
    query = (
        "SELECT ts, feedback_log_body FROM logs WHERE thread_id IS NULL"
        " AND process_uuid >= ? AND process_uuid < ? AND target = ? AND ts >= ?"
        " AND feedback_log_body LIKE '%source_len=%' ORDER BY ts DESC, id DESC LIMIT ?"
    )
    values = (f"pid:{pid}:", f"pid:{pid};", TARGET, int(since), RECENT)
    try:
        with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1)) as found:
            rows = found.execute(query, values).fetchall()
    except (OSError, sqlite3.Error):
        return []
    return [
        (int(when), int(length.group(1)))
        for when, body in rows
        if (length := LENGTH_RE.search(str(body)))
    ]


_cache: dict[Path, tuple[tuple[int, int], frozenset[Answer]]] = {}


def answers(path: Path) -> frozenset[Answer]:
    """The answers at the end of a transcript, re-read only when the file changed."""
    try:
        stat = path.stat()
        version = (stat.st_mtime_ns, stat.st_size)
        known = _cache.get(path)
        if known is None or known[0] != version:
            with path.open("rb") as handle:
                handle.seek(max(0, stat.st_size - TAIL_BYTES))
                lines = handle.read().split(b"\n")
            known = (version, frozenset(a for line in lines if (a := _answer(line))))
            _cache[path] = known
    except OSError:
        return frozenset()
    return known[1]


def _answer(line: bytes) -> Answer | None:
    if b'"agent_message"' not in line and b'"assistant"' not in line:
        return None
    try:
        record: Any = json.loads(line)
        payload = record["payload"]
        if payload.get("type") == "agent_message":
            text = payload.get("message")
        elif payload.get("type") == "message" and payload.get("role") == "assistant":
            text = "".join(str(part.get("text") or "") for part in payload["content"])
        else:
            return None
        when = datetime.fromisoformat(str(record["timestamp"]).replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return (int(when.timestamp()), len(text.encode())) if isinstance(text, str) and text else None


def _has(found: frozenset[Answer], answer: Answer) -> bool:
    when, length = answer
    return any((when + d, length) in found for d in range(-TOLERANCE, TOLERANCE + 1))


def _started(session: CodexSession) -> float:
    with contextlib.suppress(TypeError, ValueError, AttributeError):
        stamp = str(session.started_at).replace("Z", "+00:00")
        return datetime.fromisoformat(stamp).timestamp()
    return 0.0


def thread_of(
    pid: int, cwd: str, since: float, sessions: list[CodexSession]
) -> tuple[str | None, bool]:
    """``(session id, known)`` of the thread client ``pid`` shows.

    ``known`` without an id: the evidence says it moved on, so nothing older may be assumed.
    """
    seen = shown(pid, since)
    if len(seen) < ENOUGH:
        return None, False
    here = [s for s in sessions if s.cwd and not s.parent and os.path.realpath(s.cwd) == cwd]
    matching = [
        s for s in here if s.mtime >= seen[0][0] - TOLERANCE and _has(answers(s.path), seen[0])
    ]
    if len(matching) != 1:
        return None, False
    [one] = matching
    if sum(_has(answers(one.path), a) for a in seen) < ENOUGH:
        return None, False
    if any(
        s.sid != one.sid
        and s.originator == "codex-tui"
        and not s.parent
        and _started(s) > seen[0][0]
        for s in here
    ):
        # A thread was started in this directory after that answer: it may be this client's.
        return None, True
    return one.sid, True
