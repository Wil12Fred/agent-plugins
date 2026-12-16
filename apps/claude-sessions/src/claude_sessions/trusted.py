"""The folders the person told Claude Code to trust: where a session may start unattended.

Elsewhere a new session waits at a question in its terminal, which nobody far away can answer."""

from __future__ import annotations

import json
from pathlib import Path

from claude_sessions import paths


def _state() -> Path:
    """Claude Code's own state: beside the default home, inside one set by hand."""
    home = paths.CLAUDE_HOME
    return (
        home.parent / ".claude.json" if home == Path.home() / ".claude" else home / ".claude.json"
    )


def folders() -> list[str]:
    try:
        projects = json.loads(_state().read_text(encoding="utf-8")).get("projects") or {}
        return [
            path
            for path, kept in projects.items()
            if isinstance(kept, dict)
            and kept.get("hasTrustDialogAccepted") is True
            and Path(path).is_dir()
        ]
    except (OSError, ValueError, AttributeError):
        return []
