"""The Codex engine, as a conversation gateway plugs it in (``slackbridge.engines``)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import terminals

from codex_sessions import sessions


class CodexEngine:
    """Codex behind the gateway's engine port (satisfied structurally)."""

    key = "codex"
    order = 20
    wake_word = "codex"
    """A new conversation opening with this word is for this engine."""

    def resolve(self, sid: str) -> str | None:
        session, _ = sessions.resolve_session(sid)
        return session.sid if session else None

    def find_token(self, text: str) -> str | None:
        return sessions.first_session_token(text)

    def last_response(self, sid: str) -> str:
        session, _ = sessions.resolve_session(sid)
        return session.last_response if session else ""

    def live_pid(self, sid: str) -> int | None:
        session, _ = sessions.resolve_session(sid)
        return sessions.live_pid(session) if session else None

    def dispatch(
        self, sid: str, instruction: str, *, wait: int, fork: bool = False, suffix: str = ""
    ) -> str:
        return sessions.dispatch(sid, instruction, wait_timeout=wait, suffix=suffix)[1]

    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]:
        return sessions.list_sessions(project=project, all_projects=all_projects, limit=limit)

    def interrupt(self, pid: int) -> tuple[bool, str]:
        return terminals.interrupt(pid)

    def close(self, pid: int) -> tuple[bool, str]:
        return terminals.terminate(pid)

    def archive(self, sid: str) -> str:
        if self.live_pid(sid):
            return f"No se puede archivar `{sid[:8]}` porque sigue activa."
        return sessions.archive_session(sid)

    def start(
        self, prompt: str, cwd: Path, *, model: str = "", terminal: str = "auto", suffix: str = ""
    ) -> tuple[str | None, str, str | None]:
        """Codex answers once and exits: the answer is there, with nothing left to poll."""
        code, thread, answer = sessions.create_session(prompt, cwd, suffix=suffix)
        return thread, "Codex", answer or f"[error] codex exited {code}"

    def healthy(self) -> bool:
        return bool(shutil.which(sessions.CODEX_BIN))


ENGINE = CodexEngine()
