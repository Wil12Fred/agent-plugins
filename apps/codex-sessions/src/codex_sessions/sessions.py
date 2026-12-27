"""Everything about Codex sessions under one name, for callers outside this package.

The work is in :mod:`.transcripts`, :mod:`.processes`, :mod:`.state`, :mod:`.drive` and
:mod:`.listing`; patch a name there, where it is looked up, not here.
"""

from __future__ import annotations

from typing import Any

from codex_sessions import config
from codex_sessions.drive import (
    COMPOSER,
    classify_issue,
    create_session,
    dispatch,
    parse_exec_json,
    resume,
    send_live,
    unsent,
    wait_for_turn,
)
from codex_sessions.listing import list_sessions
from codex_sessions.processes import (
    Process,
    match_clients,
)
from codex_sessions.processes import (
    held_pid as live_pid,
)
from codex_sessions.saved import archive_session
from codex_sessions.state import (
    FOLLOW_UP_RE,
    active_turns,
    thread_metadata,
)
from codex_sessions.transcripts import (
    SID_TOKEN_RE,
    TURN_TAIL_BYTES,
    UUID_RE,
    AmbiguousSessionError,
    CodexSession,
    find_session,
    first_session_token,
    last_turn,
    load_sessions,
    parse_session,
    resolve_session,
    shorten,
)

_OLD_CONSTANTS = {
    "CODEX_BIN": "binary",
    "CODEX_HOME": "home",
    "SESSIONS_DIR": "sessions_dir",
    "RESUME_TIMEOUT": "timeout",
    "START_WINDOW": "start_window",
}


def __getattr__(name: str) -> Any:
    """The old constants, now read from the settings on every access."""
    if name in _OLD_CONSTANTS:
        return getattr(config.current(), _OLD_CONSTANTS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "COMPOSER",
    "FOLLOW_UP_RE",
    "SID_TOKEN_RE",
    "TURN_TAIL_BYTES",
    "UUID_RE",
    "AmbiguousSessionError",
    "CodexSession",
    "Process",
    "active_turns",
    "archive_session",
    "classify_issue",
    "create_session",
    "dispatch",
    "find_session",
    "first_session_token",
    "last_turn",
    "list_sessions",
    "live_pid",
    "load_sessions",
    "match_clients",
    "parse_exec_json",
    "parse_session",
    "resolve_session",
    "resume",
    "send_live",
    "shorten",
    "thread_metadata",
    "unsent",
    "wait_for_turn",
]
