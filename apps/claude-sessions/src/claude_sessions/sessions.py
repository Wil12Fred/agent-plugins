"""Claude Code sessions: discovery, transcripts, and instruction delivery.

One name for everything; the code lives by responsibility in :mod:`~claude_sessions.paths`,
:mod:`~claude_sessions.transcripts`, :mod:`~claude_sessions.live`,
:mod:`~claude_sessions.archive`, :mod:`~claude_sessions.delivery` and
:mod:`~claude_sessions.listing`.

Replacing a name here replaces it where it is used too, so ``sessions.agents = fake`` means
the same as when all of this was one file.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from claude_sessions import archive, delivery, listing, live, paths, transcripts
from claude_sessions.archive import archive_session, archived_sessions
from claude_sessions.delivery import (
    classify_issue,
    create_headless,
    dispatch,
    open_terminal_session,
    resume,
    wait_for_new_response,
)
from claude_sessions.listing import list_sessions, shorten
from claude_sessions.live import (
    _listed_agents,
    _proc_start,
    agents,
    close_live,
    interrupt_live,
    is_busy,
    live_pid,
    send_live,
    session_file,
    session_files,
)
from claude_sessions.transcripts import (
    SID_TOKEN_RE,
    ai_title,
    encode_project,
    find_session,
    first_prompt,
    first_session_token,
    history_titles,
    last_response,
    resolve_sid,
    session_cwd,
)

CLAUDE_BIN: str
CLAUDE_HOME: Path
PROJECTS: Path
SESSION_FILES: Path
ARCHIVED_SESSIONS: Path
ARCHIVE_ROOT: Path
AGENTS_TIMEOUT: int
RESUME_TIMEOUT: int
DEFAULT_WAIT: int

_PARTS = (transcripts, live, archive, delivery, listing)


class _Facade(ModuleType):
    def __getattr__(self, name: str) -> Any:
        if name in paths.LAZY:
            return getattr(paths, name)
        raise AttributeError(f"module {self.__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        if name in paths.LAZY:
            paths.override(name, value)
            return
        if not name.startswith("__"):
            for part in _PARTS:
                if name in vars(part):
                    setattr(part, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _Facade

__all__ = [
    "AGENTS_TIMEOUT",
    "ARCHIVED_SESSIONS",
    "ARCHIVE_ROOT",
    "CLAUDE_BIN",
    "CLAUDE_HOME",
    "DEFAULT_WAIT",
    "PROJECTS",
    "RESUME_TIMEOUT",
    "SESSION_FILES",
    "SID_TOKEN_RE",
    "_listed_agents",
    "_proc_start",
    "agents",
    "ai_title",
    "archive_session",
    "archived_sessions",
    "classify_issue",
    "close_live",
    "create_headless",
    "dispatch",
    "encode_project",
    "find_session",
    "first_prompt",
    "first_session_token",
    "history_titles",
    "interrupt_live",
    "is_busy",
    "last_response",
    "list_sessions",
    "live_pid",
    "open_terminal_session",
    "resolve_sid",
    "resume",
    "send_live",
    "session_cwd",
    "session_file",
    "session_files",
    "shorten",
    "wait_for_new_response",
]
