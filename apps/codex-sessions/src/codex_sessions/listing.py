"""Codex sessions as rows."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from codex_sessions import config
from codex_sessions.processes import _codex_processes, match_clients
from codex_sessions.state import active_turns, thread_metadata
from codex_sessions.transcripts import load_sessions, shorten

ENGINE_KEY = "codex"


def list_sessions(
    *,
    project: Path | None = None,
    all_projects: bool = False,
    limit: int = 10,
    active_window: float | None = None,
) -> list[dict[str, Any]]:
    """Codex sessions as uniform rows.

    ``pid`` is populated when a local Codex client can be matched by project and start time.
    Otherwise it remains ``None`` and the row is classified from transcript recency.
    """
    window = config.current().active_window if active_window is None else active_window
    sessions = load_sessions()
    processes = _codex_processes()
    metadata = thread_metadata()
    turn_states = active_turns()
    if metadata:
        sessions = [s for s in sessions if not metadata.get(s.sid, {}).get("archived", False)]
    want = str((project or Path.cwd()).resolve())
    rows = [s for s in sessions if all_projects or s.cwd == want][:limit]
    now = time.time()
    matched = match_clients(sessions, processes)
    process_by_session = {s.sid: matched.get(s.sid) for s in rows}
    used_pids = {pid for pid in process_by_session.values() if pid is not None}
    # A resumed Codex client may have neither the original start time nor a fresh
    # shell snapshot. If the remaining session/process pairing is unambiguous for a
    # repository, use it instead of incorrectly reporting the open session inactive.
    for cwd in {s.cwd for s in rows if s.cwd}:
        pending_sessions = [s for s in rows if s.cwd == cwd and process_by_session[s.sid] is None]
        pending_processes = [p for p in processes if p[1] == cwd and p[0] not in used_pids]
        if len(pending_sessions) == len(pending_processes) == 1:
            process_by_session[pending_sessions[0].sid] = pending_processes[0][0]
            used_pids.add(pending_processes[0][0])
    return [
        {
            "engine": ENGINE_KEY,
            "sid": s.sid,
            "short": s.sid[:8],
            "status": ("busy" if turn_states.get(s.sid, now - s.mtime <= window) else "idle"),
            "started": time.strftime("%m-%d %H:%M", time.localtime(s.mtime)),
            "title": shorten(s.first_user or s.last_response or "(untitled)", 100),
            "project": s.cwd or "",
            "model": s.model or "",
            "pid": process_by_session[s.sid],
            "name": metadata.get(s.sid, {}).get("name", ""),
            "updated_at": s.mtime,
        }
        for s in rows
    ]
