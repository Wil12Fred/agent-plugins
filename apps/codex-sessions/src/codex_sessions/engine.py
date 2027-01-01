"""The Codex engine, as whoever drives conversations plugs it in (an entry point)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import terminals
from opscore.errors import BridgeError
from opscore.said import said
from terminals import hosts

from codex_sessions import (
    activity,
    changes,
    choices,
    config,
    drive,
    listing,
    messages,
    permissions,
    processes,
    saved,
    sessions,
    skills,
    transcripts,
    trusted,
)
from codex_sessions.listing import ENGINE_KEY
from codex_sessions.transcripts import describe


class CodexEngine:
    """Codex behind the engine port, which it satisfies structurally."""

    key = ENGINE_KEY
    label = "🟣 Codex"
    order = 20
    wake_word = "codex"
    """A new conversation opening with this word is for this engine."""
    chooses_model = True
    """``dispatch(model=)``: a closed session can go on with another model."""
    texts = {"es": messages.ES}
    """Its sentences in other languages, by the code they carry."""

    def resolve(self, sid: str) -> str | None:
        session, _ = sessions.resolve_session(sid)
        return session.sid if session else None

    def lookup_error(self, sid: str) -> str:
        """Why ``sid`` names no session when it is not simply unknown; ``""`` otherwise."""
        if not sid.strip():
            return ""
        try:
            sessions.find_session(sid)
        except sessions.AmbiguousSessionError as exc:
            return describe(exc)
        except BridgeError:
            return ""
        return ""

    def status_label(self, row: dict[str, Any]) -> str:
        """What a listing says of a row: its ``status`` alone does not tell open from closed."""
        if row.get("status") == "busy":
            return "working"
        return "live" if row.get("pid") else "inactive"

    def find_token(self, text: str) -> str | None:
        return sessions.first_session_token(text)

    def last_response(self, sid: str) -> str:
        session, _ = sessions.resolve_session(sid)
        return session.last_response if session else ""

    def turn(self, sid: str, turn: str = "") -> transcripts.Turn | None:
        """How the newest turn of a session, or the one named, is going."""
        path = transcripts.transcript_of(sid)
        return transcripts.turn(path, turn) if path else None

    def live_pid(self, sid: str) -> int | None:
        session, _ = sessions.resolve_session(sid)
        return sessions.live_pid(session) if session else None

    def live_pids(self) -> dict[str, int]:
        """Threads whose rollout is held read-write, for listings and lifecycle events."""
        return processes.match_clients(transcripts.load_sessions(), processes.codex_processes())

    def dispatch(
        self,
        sid: str,
        instruction: str,
        *,
        wait: int,
        fork: bool = False,
        suffix: str = "",
        model: str = "",
        effort: str = "",
    ) -> str:
        return sessions.dispatch(
            sid, instruction, wait_timeout=wait, suffix=suffix, model=model, effort=effort
        )[1]

    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]:
        return sessions.list_sessions(project=project, all_projects=all_projects, limit=limit)

    def folder(self, sid: str) -> str:
        """Where a session works, as a listing says it; ``""`` when nothing does."""
        session, _ = sessions.resolve_session(sid)
        return (session.cwd or "") if session else ""

    def _heard(self) -> changes.Changes:
        if getattr(self, "_changes", None) is None:
            self._changes = changes.Changes()
        return self._changes

    def watch_paths(self) -> list[tuple[Path, int]]:
        return self._heard().watch_paths()

    def changes(self, path: Path, kind: str) -> list[tuple[str, str]]:
        return self._heard().changes(path, kind)

    def stop(self, sid: str) -> tuple[bool, str] | None:
        if processes.interrupt_run(sid):
            return True, "SIGINT"
        session, _ = sessions.resolve_session(sid)
        held = processes.held_pid(session) if session else None
        pid = processes.terminal_pid(held) if held else None
        return self.interrupt(pid) if pid else None

    def interrupt(self, pid: int) -> tuple[bool, str]:
        return terminals.interrupt(pid)

    def close(self, pid: int) -> tuple[bool, str]:
        return terminals.terminate(pid)

    def history(self, sid: str) -> list[dict[str, str]]:
        path = transcripts.transcript_of(sid)
        return transcripts.history(path) if path else []

    def activity(self, sid: str) -> dict[str, Any]:
        return activity.activity(sid)

    def answer_permission(self, sid: str, call: str, allow: bool) -> tuple[bool, str]:
        return permissions.answer(sid, call, allow)

    def inside(self, sid: str) -> list[dict[str, Any]]:
        return activity.inside(sid)

    def look(self, sid: str, key: str) -> dict[str, Any] | None:
        return activity.look(sid, key)

    def archive(self, sid: str) -> str:
        try:
            full = sessions.find_session(sid).sid
        except sessions.AmbiguousSessionError as exc:
            return describe(exc)
        except BridgeError:
            full = sid  # the index can know a thread whose transcript is gone
        if self.live_pid(full):
            return said(
                "Cannot archive `{short}`: it is still open.", "codex.archive_open", short=full[:8]
            )
        return sessions.archive_session(full)

    def unarchive(self, sid: str) -> str:
        return saved.unarchive_session(sid)

    def delete(self, sid: str) -> str:
        try:
            full = sessions.find_session(sid).sid
        except sessions.AmbiguousSessionError as exc:
            return describe(exc)
        except BridgeError:
            full = sid  # archived: its transcript was moved aside
        if self.live_pid(full):
            return said(
                "Cannot delete `{short}`: it is still open.", "codex.delete_open", short=full[:8]
            )
        return saved.delete_session(full)

    def models_in(self, cwd: Path) -> dict[str, Any]:
        return choices.available(cwd)

    def switch_open(self, sid: str, model: str, effort: str) -> tuple[bool, str]:
        """Apply ``/model`` to an open terminal session, without resuming or typing while busy.

        The catalog is the authority for both hosted and local models.  A Codex ``exec`` process
        may hold the rollout too, but it has no terminal to type into and is therefore reported as
        busy rather than being mistaken for an interactive client.
        """
        session, _ = sessions.resolve_session(sid)
        if session is None:
            return False, said("Codex could not find that session.", "codex.no_resume")
        pid = processes.live_pid(session)
        if not pid:
            if processes.held_pid(session):
                return False, said(
                    "Codex is busy in another process; wait for it to finish.", "codex.switch_busy"
                )
            return False, said("That Codex session is not open.", "codex.switch_closed")
        if activity.activity(session.sid).get("running"):
            return False, said("Codex is busy; wait for its turn to finish.", "codex.switch_busy")

        catalog = choices.available(Path(session.cwd) if session.cwd else Path.cwd())
        models = catalog.get("models", [])
        selected = (
            next((item for item in models if item.get("id") == model), None) if model else None
        )
        if model and selected is None:
            return False, said(
                "That model is not available in this Codex installation.", "codex.switch_bad"
            )
        if effort:
            efforts = (
                selected.get("efforts", [])
                if selected
                else [effort_name for item in models for effort_name in item.get("efforts", [])]
            )
            if efforts and effort not in efforts:
                return False, said(
                    "That model or effort is not available in this Codex installation.",
                    "codex.switch_bad",
                )

        command = "/model"
        if model:
            command += f" {model}"
        if effort:
            command += f" --reasoning={effort}"
        done, why = drive.send_live(pid, command)
        if not done:
            return False, said(
                "Could not type into the live Codex session: {info}", "codex.not_typed", info=why
            )
        return (
            True,
            f"Set model{f' to {model}' if model else ''}"
            f"{f' with {effort} effort' if effort else ''}.",
        )

    def skills(self, cwd: Path) -> list[dict[str, str]]:
        return skills.available(cwd)

    def trusted(self) -> list[str]:
        return trusted.folders()

    def rename(self, sid: str, name: str) -> tuple[bool, str]:
        return saved.rename_session(sid, name)

    def archived(self, limit: int) -> list[dict[str, Any]]:
        return listing.archived_rows(limit)

    def start(
        self,
        prompt: str,
        cwd: Path,
        *,
        model: str = "",
        effort: str = "",
        terminal: str = "auto",
        suffix: str = "",
    ) -> tuple[str | None, str, str | None]:
        """Codex answers once and exits: the answer is there, with nothing left to poll."""
        code, thread, answer = sessions.create_session(
            prompt, cwd, suffix=suffix, model=model, effort=effort
        )
        return thread, "Codex", answer or f"[error] codex exited {code}"

    def healthy(self) -> bool:
        return bool(shutil.which(config.current().binary))

    def requirements(self) -> list[dict[str, Any]]:
        """What has to be installed, whether it is, and what is lost without it."""
        binary = config.current().binary
        return [
            {
                "program": binary,
                "level": "required",
                "satisfied": self.healthy(),
                "purpose": "there is no Codex to resume or start sessions with",
                "install": "npm install -g @openai/codex, or point CODEX_BIN at an existing one",
            },
            {
                "program": "a terminal host",
                "level": "degraded",
                "satisfied": any(h["enabled"] and h["available"] for h in hosts.known()),
                "purpose": "a session open in a terminal cannot be typed into or interrupted",
                "install": "run sessions in tmux or Konsole; see `terminals hosts`",
            },
        ]


ENGINE = CodexEngine()
