"""Archiving, bringing back and deleting a saved session, with Codex's own commands.

Codex keeps a session in a transcript and in databases of its own, whose shape changes with its
versions. So nothing here writes to either: it is asked of Codex.

* **archive** — out of the way, and it can come back. Codex moves the transcript.
* **delete** — gone, transcript included. For what somebody asked to be forgotten.
"""

from __future__ import annotations

from pathlib import Path

from opscore.errors import ApiError, NotFoundError, ValidationError
from opscore.said import said

from codex_sessions import config, drive
from codex_sessions.state import thread_metadata
from codex_sessions.transcripts import UUID_RE, shorten

TIMEOUT = 60.0


def _codex(verb: str, sid: str, *flags: str) -> None:
    """``codex <verb> <sid>``. The whole id only: Codex also takes a session's *name*, and a
    piece of an id that is somebody's name would pick the wrong one."""
    if not UUID_RE.fullmatch(sid):
        raise ValidationError(f"not a whole session id: {sid!r}")
    command = [config.current().binary, verb, *flags, sid]
    code, out, err = drive._execute(command, Path.home(), TIMEOUT)
    if code:
        lines = (err or out).strip().splitlines()
        why = lines[-1].removeprefix("Error: ") if lines else f"codex {verb} failed"
        raise ApiError(f"codex {verb} {sid[:8]}: {shorten(why, 200)}")


def _files(sid: str) -> list[Path]:
    """The session's transcripts, archived or not."""
    now = config.current()
    folders = (now.sessions_dir, now.home / "archived_sessions")
    return [f for folder in folders for f in folder.rglob(f"*{sid}.jsonl")]


def archive(sid: str) -> None:
    _codex("archive", sid)


def unarchive(sid: str) -> None:
    """Bring it back. One that was only marked as archived, as this package once did, still has its
    transcript in place, and Codex refuses it: archived properly first, it takes it."""
    if any(config.current().sessions_dir.rglob(f"*{sid}.jsonl")):
        _codex("archive", sid)
    _codex("unarchive", sid)


def delete(sid: str) -> bool:
    """Delete it for good. ``False``: there was nothing left to delete."""
    if not _files(sid) and sid not in thread_metadata():
        return False
    _codex("delete", sid, "--force")
    return True


def find_archived(prefix: str) -> str:
    """The archived session this id, or the start of one, names."""
    known = {s for s, row in thread_metadata().items() if row["archived"]}
    folder = config.current().home / "archived_sessions"
    known |= {f.stem[-36:] for f in folder.rglob("*.jsonl")}
    found = sorted(s for s in known if s.startswith(prefix.strip().lower()))
    if not prefix.strip() or not found:
        raise NotFoundError(f"no archived session {prefix!r}")
    if len(found) > 1:
        raise ValidationError(
            f"{prefix!r} fits {len(found)} archived sessions: give more of the id"
        )
    return found[0]


def archive_session(sid: str) -> str:
    """:func:`archive`, said in words."""
    try:
        archive(sid)
    except (ApiError, ValidationError) as exc:
        return said(
            "Codex did not archive `{short}`: {why}",
            "codex.not_archived",
            short=sid[:8],
            why=exc.message,
        )
    return said(
        "📦 Session `{short}` archived (its transcript was kept).",
        "codex.archived",
        short=sid[:8],
    )
