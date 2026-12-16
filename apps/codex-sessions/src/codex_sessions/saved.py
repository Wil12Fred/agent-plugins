"""Archiving, bringing back and deleting a saved session, with Codex's own commands.

Codex keeps a session in a transcript and in databases of its own, whose shape changes with its
versions. So nothing here writes to either: it is asked of Codex.

* **archive** — out of the way, and it can come back. Codex moves the transcript.
* **delete** — gone, transcript included. For what somebody asked to be forgotten.
"""

from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from typing import Any

from opscore.errors import ApiError, NotFoundError, ValidationError
from opscore.said import said

from codex_sessions import config, drive
from codex_sessions.state import thread_metadata
from codex_sessions.transcripts import UUID_RE, shorten

TIMEOUT = 60.0
RENAME_TIMEOUT = 30.0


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


def unarchive_session(sid: str) -> str:
    """:func:`unarchive`, said in words."""
    try:
        unarchive(find_archived(sid))
    except (ApiError, NotFoundError, ValidationError) as exc:
        return said(
            "Codex did not bring back `{short}`: {why}",
            "codex.not_unarchived",
            short=sid[:8],
            why=exc.message,
        )
    return said("📤 Session `{short}` is back in the listings.", "codex.unarchived", short=sid[:8])


def delete_session(sid: str) -> str:
    """:func:`delete`, said in words."""
    try:
        gone = delete(sid)
    except (ApiError, ValidationError) as exc:
        return said(
            "Codex did not delete `{short}`: {why}",
            "codex.not_deleted",
            short=sid[:8],
            why=exc.message,
        )
    if not gone:
        return said("There was nothing left of `{short}`.", "codex.delete_nothing", short=sid[:8])
    return said("🗑️ Session `{short}` deleted for good.", "codex.deleted", short=sid[:8])


def rename(sid: str, name: str) -> None:
    """Asked of ``codex app-server``: no command of Codex's names a session."""
    if not UUID_RE.fullmatch(sid):
        raise ValidationError(f"not a whole session id: {sid!r}")
    hello = {"clientInfo": {"name": "codex-sessions", "title": None, "version": "1"}}
    _ask_server(
        ("initialize", {**hello, "capabilities": None}),
        ("thread/name/set", {"threadId": sid, "name": name}),
    )


def _ask_server(*requests: tuple[str, dict[str, Any]]) -> None:
    """Each request in turn, each waiting for the answer to the one before; the first refusal
    raises."""
    command = [config.current().binary, "app-server"]
    try:
        server = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=Path.home(),
            env=drive._environment(),
        )
    except OSError as exc:
        raise ApiError(f"codex app-server: {exc}") from exc
    late = threading.Timer(RENAME_TIMEOUT, server.kill)
    late.start()
    try:
        assert server.stdin and server.stdout
        for number, (method, params) in enumerate(requests, 1):
            server.stdin.write(
                json.dumps({"id": number, "method": method, "params": params}) + "\n"
            )
            server.stdin.flush()
            answer = next((a for a in map(_message, server.stdout) if a.get("id") == number), None)
            if answer is None:
                raise ApiError(f"codex app-server did not answer {method}")
            if "error" in answer:
                why = (answer["error"] or {}).get("message") or "refused"
                raise ApiError(f"codex {method}: {shorten(str(why), 200)}")
            if method == "initialize":
                server.stdin.write(json.dumps({"method": "initialized"}) + "\n")
    except OSError as exc:
        raise ApiError(f"codex app-server: {exc}") from exc
    finally:
        late.cancel()
        server.kill()
        server.communicate()


def _message(line: str) -> dict[str, Any]:
    try:
        found = json.loads(line)
    except json.JSONDecodeError:
        return {}
    return found if isinstance(found, dict) else {}


def rename_session(sid: str, name: str) -> tuple[bool, str]:
    """:func:`rename`, said in words."""
    try:
        rename(sid, name)
    except (ApiError, ValidationError) as exc:
        return False, said(
            "Codex did not rename `{short}`: {why}",
            "codex.not_renamed",
            short=sid[:8],
            why=exc.message,
        )
    return True, said(
        "✏️ Session `{short}` is now «{name}».", "codex.renamed", short=sid[:8], name=name
    )
