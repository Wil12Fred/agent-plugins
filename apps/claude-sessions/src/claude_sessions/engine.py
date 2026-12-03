"""The Claude engine, as a conversation gateway plugs it in (an entry point)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from claude_sessions import requirements, sessions


class ClaudeEngine:
    """Claude Code behind the gateway's engine port (satisfied structurally)."""

    key = "claude"
    label = "🔵 Claude"
    """The text of its badge."""
    order = 10
    wake_word = ""
    """It is the default engine: no word selects it."""

    def resolve(self, sid: str) -> str | None:
        return sessions.resolve_sid(sid)

    def find_token(self, text: str) -> str | None:
        return sessions.first_session_token(text)

    def last_response(self, sid: str) -> str:
        return sessions.last_response(sid) or ""

    def live_pid(self, sid: str) -> int | None:
        return sessions.live_pid(sid)

    def dispatch(
        self, sid: str, instruction: str, *, wait: int, fork: bool = False, suffix: str = ""
    ) -> str:
        return sessions.dispatch(sid, instruction, wait_timeout=wait, fork=fork, suffix=suffix)[1]

    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]:
        return sessions.list_sessions(
            project=project, all_projects=all_projects, limit=limit, include_closed=include_closed
        )

    def interrupt(self, pid: int) -> tuple[bool, str]:
        return sessions.interrupt_live(pid)

    def close(self, pid: int) -> tuple[bool, str]:
        return sessions.close_live(pid)

    def archive(self, sid: str) -> str:
        return sessions.archive_session(sid)

    def start(
        self, prompt: str, cwd: Path, *, model: str = "", terminal: str = "auto", suffix: str = ""
    ) -> tuple[str | None, str, str | None]:
        """A live terminal session; its answer arrives later, in the transcript."""
        sid, where = sessions.open_terminal_session(prompt, cwd, model=model, terminal=terminal)
        return sid, where, None

    def requirements(self) -> list[dict[str, Any]]:
        return requirements.check()

    def healthy(self) -> bool:
        """The CLI is installed and answers. No auth call, no token cost."""
        if not shutil.which(sessions.CLAUDE_BIN):
            return False
        try:
            result = subprocess.run(
                [sessions.CLAUDE_BIN, "agents", "--json", "--all"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return False
        return result.returncode == 0


ENGINE = ClaudeEngine()
