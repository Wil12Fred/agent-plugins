"""Codex's local databases: thread names, archive state and whether a turn is running.

They are optional: a transcript alone is enough to list and drive a session.
"""

from __future__ import annotations

import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from opscore.said import said

from codex_sessions import config

FOLLOW_UP_RE = re.compile(r"needs_follow_up=(true|false)")


def _databases() -> list[Path]:
    found = config.current().home.glob("state_*.sqlite")
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def thread_metadata() -> dict[str, dict[str, Any]]:
    """Read Codex's optional local index for names and archive state.

    The JSONL transcript is the portable source for dispatch.  Codex's desktop/TUI
    names live in its SQLite state, so listings need this small read-only join to
    show them.
    """
    for database in _databases():
        try:
            with closing(
                sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1)
            ) as connection:
                rows = connection.execute("SELECT id, name, archived, updated_at_ms FROM threads")
                return {
                    str(sid): {
                        "name": str(name or ""),
                        "archived": bool(archived),
                        "updated_at_ms": int(updated_at_ms or 0),
                    }
                    for sid, name, archived, updated_at_ms in rows
                }
        except (OSError, sqlite3.Error):
            continue
    return {}


def archive(sid: str) -> bool:
    """Archive a thread in the local index; its transcript stays. ``False``: not in it."""
    for database in _databases():
        try:
            with closing(
                sqlite3.connect(f"file:{database}?mode=rw", uri=True, timeout=2)
            ) as connection:
                cursor = connection.execute(
                    "UPDATE threads SET archived = 1, archived_at = ? WHERE id = ?",
                    (int(time.time()), sid),  # seconds, as Codex writes it
                )
                if cursor.rowcount:
                    connection.commit()
                    return True
        except (OSError, sqlite3.Error):
            continue
    return False


def archive_session(sid: str) -> str:
    """:func:`archive`, said in words."""
    if archive(sid):
        return said(
            "📦 Session `{short}` archived (its transcript was kept).",
            "codex.archived",
            short=sid[:8],
        )
    return said(
        "Codex session `{short}` is not in the local index, so it was not archived.",
        "codex.not_in_index",
        short=sid[:8],
    )


def active_turns() -> dict[str, bool]:
    """Read Codex's last turn state for each thread, when its local log exists.

    Transcript mtimes stop changing while Codex waits on the model or a tool, so they
    cannot distinguish an idle terminal from a turn that is still processing. The
    session-turn log records ``needs_follow_up`` for exactly that distinction.
    """
    database = config.current().home / "logs_2.sqlite"
    if not database.is_file():
        return {}
    try:
        with closing(
            sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1)
        ) as connection:
            rows = connection.execute(
                """
                SELECT feedback_log_body
                FROM logs
                WHERE target = 'codex_core::session::turn'
                  AND feedback_log_body IS NOT NULL
                ORDER BY id DESC
                LIMIT 5000
                """
            )
            result: dict[str, bool] = {}
            for (body,) in rows:
                if not isinstance(body, str):
                    continue
                thread = re.search(r"thread_id=([0-9a-f-]{36})", body)
                states = FOLLOW_UP_RE.findall(body)
                if thread and states and thread.group(1) not in result:
                    # Codex may log the field twice in one record; the final value is
                    # the authoritative one for that turn.
                    result[thread.group(1)] = states[-1] == "true"
            return result
    except (OSError, sqlite3.Error):
        return {}
