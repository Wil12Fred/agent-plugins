"""Names this package had before it was a product: still read, never written.

Every other module uses the current names only, so this is the one place that mentions
whoever used to own a variable or a file.
"""

from __future__ import annotations

from pathlib import Path

ALIASES: dict[str, tuple[str, ...]] = {
    "claude_binary": ("CLAUDE_BIN",),
    "claude_home": ("CLAUDE_HOME",),
    "resume_timeout": ("SLACK_RESUME_TIMEOUT",),
    "archived_sessions": ("SLACKBRIDGE_ARCHIVED_SESSIONS",),
    "archive_dir": ("SLACKBRIDGE_CLAUDE_ARCHIVE_DIR",),
    "terminal": ("NEW_SESSION_TERMINAL",),
    "backend": ("AGENT_BACKEND",),
    "worker_model": ("AGENT_MODEL",),
    "ollama_url": ("AGENT_OLLAMA_BASE_URL",),
    "ollama_token": ("AGENT_OLLAMA_AUTH_TOKEN",),
    "ollama_context": ("OLLAMA_CONTEXT_LENGTH",),
}


def archived_sessions() -> Path:
    """Where the list of archived session ids used to be kept."""
    return Path.home() / ".config/slackbridge/archived_sessions.json"
