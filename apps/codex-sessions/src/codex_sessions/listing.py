"""Codex sessions as rows."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from codex_sessions import config, permissions
from codex_sessions.processes import codex_processes, match_clients
from codex_sessions.state import active_turns, thread_metadata
from codex_sessions.transcripts import _parsed, load_sessions, shorten

ENGINE_KEY = "codex"
OPENING = 1000
"""How much of the first message a row says: enough to tell that an agent opened the session."""


def list_sessions(
    *,
    project: Path | None = None,
    all_projects: bool = False,
    limit: int = 10,
    active_window: float | None = None,
) -> list[dict[str, Any]]:
    """Codex sessions as uniform rows.

    ``pid`` is the process holding the row's rollout read-write, and no other. A row is closed
    whenever no process holds that file, regardless of transcript age.
    """
    sessions = load_sessions()
    metadata = thread_metadata()
    turn_states = active_turns()
    if metadata:
        sessions = [s for s in sessions if not metadata.get(s.sid, {}).get("archived", False)]
    want = str((project or Path.cwd()).resolve())
    rows = [s for s in sessions if all_projects or s.cwd == want][:limit]
    clients = codex_processes()
    matched = match_clients(load_sessions(), clients)
    return [
        {
            "engine": ENGINE_KEY,
            "sid": s.sid,
            "short": s.sid[:8],
            "status": (
                "busy"
                if s.sid in matched and turn_states.get(s.sid, False)
                else "idle"
                if s.sid in matched
                else "closed"
            ),
            "started": time.strftime("%m-%d %H:%M", time.localtime(s.mtime)),
            "title": shorten(s.first_user or s.last_response or "(untitled)", 100),
            "project": s.cwd or "",
            "model": s.model or "",
            "context_tokens": s.context_tokens,
            "context_window": s.context_window,
            "parent": s.parent or "",
            "opening": s.first_user[:OPENING],
            "pid": matched.get(s.sid),
            "needs": permissions.asking(s.sid) if s.sid in matched else None,
            "name": metadata.get(s.sid, {}).get("name", ""),
            "updated_at": s.mtime,
        }
        for s in rows
    ]


def archived_rows(limit: int = 10) -> list[dict[str, Any]]:
    """The archived sessions, newest first, as rows with ``status="archived"``: Codex moves
    their transcripts aside, where :func:`list_sessions` does not look."""
    folder = config.current().home / "archived_sessions"
    found = [s for p in folder.rglob("*.jsonl") if (s := _parsed(p))] if folder.is_dir() else []
    found.sort(key=lambda s: s.mtime, reverse=True)
    metadata = thread_metadata()
    return [
        {
            "engine": ENGINE_KEY,
            "sid": s.sid,
            "short": s.sid[:8],
            "status": "archived",
            "started": time.strftime("%m-%d %H:%M", time.localtime(s.mtime)),
            "title": shorten(s.first_user or s.last_response or "(untitled)", 100),
            "project": s.cwd or "",
            "model": s.model or "",
            "context_tokens": s.context_tokens,
            "context_window": s.context_window,
            "parent": s.parent or "",
            "opening": s.first_user[:OPENING],
            "pid": None,
            "name": metadata.get(s.sid, {}).get("name", ""),
            "updated_at": s.mtime,
        }
        for s in found[:limit]
    ]
