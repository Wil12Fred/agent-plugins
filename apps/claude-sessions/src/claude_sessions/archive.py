"""Archiving closed sessions: compressed, and out of the resume index."""

from __future__ import annotations

import contextlib
import gzip
import json
import shutil
from pathlib import Path

from opscore.said import said

from claude_sessions import legacy, live, paths, transcripts


def _ids(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(sid) for sid in data if isinstance(sid, str)}
    except (OSError, ValueError, TypeError):
        return set()


def archived_sessions() -> set[str]:
    """Ids of the archived sessions: the current list and the one from before it moved.

    Both are read and only the current one is written, so nothing archived earlier comes
    back and an older installation can still read its own list.
    """
    return _ids(paths.ARCHIVED_SESSIONS) | _ids(legacy.archived_sessions())


def archive_session(sid: str) -> str:
    """Compress and remove a closed Claude transcript from the resume index."""
    matching_agent = next((agent for agent in live.agents() if agent.get("sessionId") == sid), None)
    if matching_agent and not (
        matching_agent.get("kind") == "background" and matching_agent.get("state") == "done"
    ):
        return said(
            "cannot archive `{short}`: it is still running", "claude.archive_live", short=sid[:8]
        )
    if any(data.get("sessionId") == sid for data in live.session_files()):
        # A parked TUI is in no listing, and archiving it cut its worker's history.
        return said(
            "cannot archive `{short}`: it is still running", "claude.archive_live", short=sid[:8]
        )
    transcript = transcripts.find_session(sid)
    if not transcript:
        return said(
            "no transcript of `{short}` was found", "claude.archive_no_transcript", short=sid[:8]
        )
    archived = archived_sessions()
    archived.add(sid)
    destination = paths.ARCHIVE_ROOT / transcript.parent.name / f"{transcript.name}.gz"
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            return said(
                "session `{short}` is already archived in `{destination}`",
                "claude.archive_already",
                short=sid[:8],
                destination=destination,
            )
        with (
            transcript.open("rb") as source,
            gzip.open(destination, "wb", compresslevel=9) as target,
        ):
            shutil.copyfileobj(source, target)
        try:
            paths.ARCHIVED_SESSIONS.parent.mkdir(parents=True, exist_ok=True)
            paths.ARCHIVED_SESSIONS.write_text(
                json.dumps(sorted(archived), indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        try:
            transcript.unlink()
        except OSError as exc:
            return said(
                "📦 transcript compressed, but the original could not be removed: {why}",
                "claude.archive_kept",
                why=exc,
            )
    except OSError as exc:
        with contextlib.suppress(OSError):
            destination.unlink(missing_ok=True)
        return said(
            "could not archive `{short}`: {why}", "claude.archive_failed", short=sid[:8], why=exc
        )
    return said(
        "📦 session `{short}` archived and compressed in `{destination}`",
        "claude.archived",
        short=sid[:8],
        destination=destination,
    )
