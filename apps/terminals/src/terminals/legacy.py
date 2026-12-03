"""Names the published VS Code extension knows, and no other.

It reads its inbox from one path and matches a tab by one key of each line; a change here
without a new extension types into nothing. ``CLAUDE_HOME`` moved the file before it had a
setting of its own.
"""

from __future__ import annotations

DEFAULT_INBOX = "~/.claude/vscode-inbox.jsonl"
OLD_INBOX_HOME = "CLAUDE_HOME"
OLD_PID_KEY = "claude_pid"
"""``pid`` says the same thing neutrally; both are sent until no installed extension needs it."""
