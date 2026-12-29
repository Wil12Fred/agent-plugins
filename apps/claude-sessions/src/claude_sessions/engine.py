"""The Claude engine, as whoever drives conversations plugs it in (an entry point)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from opscore.said import said

from claude_sessions import (
    activity,
    archive,
    changes,
    choices,
    delivery,
    forms,
    inside,
    listing,
    live,
    messages,
    modes,
    permissions,
    remotecontrol,
    rename,
    requirements,
    sessions,
    skills,
    switch,
    transcripts,
    trusted,
)
from claude_sessions.transcripts import matching

FULL_ID = 36
"""A session id in full (a UUID): only that is looked up among the live sessions."""


class ClaudeEngine:
    """Claude Code behind the engine port, which it satisfies structurally."""

    key = "claude"
    label = "🔵 Claude"
    """The text of its badge."""
    order = 10
    wake_word = ""
    """It is the default engine: no word selects it."""
    models = ("opus", "sonnet", "haiku")
    """Model names it understands, offered where one can be chosen."""
    headless = True
    """``start(terminal="headless")`` answers once and opens nothing."""
    chooses_model = True
    """``dispatch(model=)``: a closed session can go on with another model."""
    texts = {"es": messages.ES}
    """Its sentences in other languages, by the code they carry."""

    def resolve(self, sid: str) -> str | None:
        """A full id or a prefix with a transcript; or the full id of a session open in a
        terminal and not spoken to yet, which has none."""
        found = sessions.resolve_sid(sid)
        if found is None and len(sid) == FULL_ID:
            try:
                if live.live_pid(sid):
                    return sid
            except Exception:  # noqa: BLE001 - a listing that fails knows no session, as before
                return None
        return found

    def lookup_error(self, sid: str) -> str:
        """Why ``sid`` names no session when it is not simply unknown; ``""`` otherwise."""
        found = [] if sessions.resolve_sid(sid) else matching(sid)
        if len(found) < 2:
            return ""
        shown = len(os.path.commonprefix(found)) + 4  # enough of each to tell them apart
        return said(
            "ambiguous session id '{sid}': it fits {count} sessions (give more of it: {choices})",
            "claude.ambiguous",
            sid=sid,
            count=len(found),
            choices=", ".join(s[:shown] for s in found[:6]),
        )

    def find_token(self, text: str) -> str | None:
        return sessions.first_session_token(text)

    def last_response(self, sid: str) -> str:
        return sessions.last_response(sid) or ""

    def live_pid(self, sid: str) -> int | None:
        return sessions.live_pid(sid)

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
            sid,
            instruction,
            wait_timeout=wait,
            fork=fork,
            suffix=suffix,
            model=model,
            effort=effort,
        )[1]

    def switch_open(self, sid: str, model: str, effort: str) -> tuple[bool, str]:
        return switch.switch_open(sid, model, effort)

    def answer_form(self, sid: str, form: str, answers: Any) -> tuple[bool, bool, str]:
        return forms.answer(sid, form, answers)

    def answer_permission(self, sid: str, call: str, allow: bool) -> tuple[bool, str]:
        return permissions.answer(sid, call, allow)

    def change_mode(self, sid: str, mode: str) -> tuple[bool, str, str]:
        return modes.change(sid, mode)

    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]:
        return sessions.list_sessions(
            project=project, all_projects=all_projects, limit=limit, include_closed=include_closed
        )

    def folder(self, sid: str) -> str:
        """Where a session works, as a listing says it; ``""`` when nothing does."""
        for open_one in live.session_files():  # an open one is listed where it is now
            if open_one.get("sessionId") == sid and open_one.get("cwd"):
                return str(open_one["cwd"])
        if where := transcripts.session_cwd(transcripts.find_session(sid)):
            return where
        return next(
            (str(a.get("cwd") or "") for a in live.agents() if a.get("sessionId") == sid), ""
        )

    def row(self, sid: str) -> dict[str, Any] | None:
        """The one row of ``sid``, as ``rows`` gives it; ``None``: not listed."""
        found = listing.list_sessions(all_projects=True, limit=1, include_closed=True, only=sid)
        return found[0] if found else None

    def _heard(self) -> changes.Changes:
        if getattr(self, "_changes", None) is None:
            self._changes = changes.Changes()
        return self._changes

    def watch_paths(self) -> list[tuple[Path, int]]:
        return self._heard().watch_paths()

    def changes(self, path: Path, kind: str) -> list[tuple[str, str]]:
        return self._heard().changes(path, kind)

    def live_pids(self) -> dict[str, int]:
        return self._heard().live_pids()

    def stop(self, sid: str) -> tuple[bool, str] | None:
        return live.stop(sid)

    def interrupt(self, pid: int) -> tuple[bool, str]:
        return sessions.interrupt_live(pid)

    def close(self, pid: int) -> tuple[bool, str]:
        return sessions.close_live(pid)

    def archive(self, sid: str) -> str:
        return sessions.archive_session(sid)

    def unarchive(self, sid: str) -> str:
        return archive.unarchive_session(sid)

    def delete(self, sid: str) -> str:
        return archive.delete_session(sid)

    def models_in(self, cwd: Path) -> dict[str, Any]:
        return choices.available(cwd)

    def skills(self, cwd: Path) -> list[dict[str, str]]:
        return skills.available(cwd)

    def trusted(self) -> list[str]:
        return trusted.folders()

    def rename(self, sid: str, name: str) -> tuple[bool, str]:
        return rename.rename_session(sid, name)

    def archived(self, limit: int) -> list[dict[str, Any]]:
        return listing.archived_rows(limit)

    def history(self, sid: str) -> list[dict[str, str]]:
        return archive.history(sid)

    def activity(self, sid: str) -> dict[str, Any]:
        return activity.activity(sid)

    def inside(self, sid: str) -> list[dict[str, Any]]:
        return inside.inside(sid)

    def look(self, sid: str, key: str) -> dict[str, Any] | None:
        return inside.look(sid, key)

    def open(self, sid: str, terminal: str = "") -> tuple[str | None, str]:
        """The saved session in a terminal, on the model it ran on."""
        return delivery.reopen(sid, terminal)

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
        """A live terminal session, whose answer arrives later, in the transcript; or with
        ``terminal="headless"`` a single answer, which is there when this returns."""
        if terminal == "headless":
            made, answer = sessions.create_headless(prompt, cwd, model)
            return made, "headless", answer
        sid, where = sessions.open_terminal_session(
            prompt, cwd, model=model, effort=effort, terminal=terminal
        )
        return sid, where, None

    def remote_status(self, names: Sequence[str] | None) -> dict[str, Any]:
        """Which named sessions (``None``: every live one) are reachable from elsewhere."""
        live = remotecontrol.live_sessions()
        rows = (
            remotecontrol.status_all(live) if names is None else remotecontrol.status(names, live)
        )
        return {"sessions": rows, "ok": remotecontrol.all_ok(rows)}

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
