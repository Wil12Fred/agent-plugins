"""The configured programs, places and waits, as module attributes resolved on each read."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from claude_sessions import config

CLAUDE_BIN: str
"""The Claude Code entry point. Configurable: not everyone has it on `PATH`."""
CLAUDE_HOME: Path
PROJECTS: Path
SESSION_FILES: Path
"""One ``<pid>.json`` per running session. Not a documented interface: read defensively."""
ARCHIVED_SESSIONS: Path
ARCHIVE_ROOT: Path
FORMS: Path
"""The question each session asks now, kept by a hook."""
AGENTS_TIMEOUT: int
RESUME_TIMEOUT: int
DEFAULT_WAIT: int
"""Seconds to wait for a live session's new answer after injecting an instruction."""


def _read(name: str) -> Any:
    return globals()[name] if name in globals() else LAZY[name]()


LAZY: dict[str, Callable[[], Any]] = {
    "CLAUDE_BIN": lambda: config.get("claude_binary"),
    "CLAUDE_HOME": lambda: config.get("claude_home"),
    "PROJECTS": lambda: _read("CLAUDE_HOME") / "projects",
    "SESSION_FILES": lambda: _read("CLAUDE_HOME") / "sessions",
    "ARCHIVED_SESSIONS": lambda: config.get("archived_sessions"),
    "ARCHIVE_ROOT": lambda: config.get("archive_dir"),
    "FORMS": lambda: config.state_home() / config.NAME / "forms",
    "AGENTS_TIMEOUT": lambda: config.get("agents_timeout"),
    "RESUME_TIMEOUT": lambda: config.get("resume_timeout"),
    "DEFAULT_WAIT": lambda: config.get("answer_wait"),
}


def __getattr__(name: str) -> Any:
    if name in LAZY:
        return LAZY[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def override(name: str, value: Any) -> None:
    """Pin ``name`` to ``value``; the value it would resolve to anyway un-pins it."""
    globals().pop(name, None)
    if LAZY[name]() != value:
        globals()[name] = value
