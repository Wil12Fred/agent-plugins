"""Reading, archiving, bringing back and deleting a saved session, as Claude Code does it.

Claude Code has no command for any of them; the vendor's Agent SDK has a function for each,
in JavaScript only. ``node/saved.mjs`` calls it, pinned to one version beside it. So nothing here
writes: not the transcript, not a list of our own.

* **archive** — a mark beside the transcript, which stays. Writing to the session again takes it
  off. Claude Code still deletes old transcripts by itself (``cleanupPeriodDays``), and nothing it
  documents spares an archived one.
* **delete** — the transcript and its subagents' are gone. What was typed stays in Claude Code's
  ``history.jsonl``, and the copies of edited files in ``file-history``, until it cleans them up.

Sessions archived before this were compressed into :data:`paths.ARCHIVE_ROOT` and listed in a file.
Both are still read, so those stay out of the listings; neither is written any more.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from opscore.errors import ApiError, ConfigError, GuardError, NotFoundError
from opscore.said import said

from claude_sessions import cleanenv, config, heard, legacy, live, paths, transcripts

NODE_DIR = Path(__file__).resolve().parent / "node"
INSTALL = (
    f"npm ci --prefix {NODE_DIR} --legacy-peer-deps --omit=optional --ignore-scripts"
    " (`make sync` does it)"
)
TIMEOUT = 60


def installed() -> bool:
    return bool(shutil.which(config.get("node_binary"))) and (NODE_DIR / "node_modules").is_dir()


def _run(argv: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def _sdk(verb: str, sid: str, *rest: str) -> Any:
    node = config.get("node_binary")
    if not shutil.which(node):
        raise ConfigError(
            f"cannot {verb} a Claude session: no {node!r} program",
            detail="install Node 18 or later, or set CLAUDE_SESSIONS_NODE_BINARY",
        )
    env = {**cleanenv.clean_environ(os.environ), "CLAUDE_CONFIG_DIR": str(paths.CLAUDE_HOME)}
    try:
        done = _run([node, str(NODE_DIR / "saved.mjs"), verb, sid, *rest], env)
        answer = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as exc:
        raise ApiError(f"cannot {verb} session {sid[:8]}: {exc}") from exc
    if answer.get("missing"):
        raise ConfigError(f"cannot {verb} a Claude session: {answer['error']}", detail=INSTALL)
    if not answer.get("ok"):
        raise ApiError(f"cannot {verb} session {sid[:8]}: {answer.get('error')}")
    return answer.get("result")


# --- what is archived ---------------------------------------------------------------
def _ids(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(sid) for sid in data if isinstance(sid, str)}
    except (OSError, ValueError, TypeError):
        return set()


def _marked(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("archived") is True
    except (OSError, ValueError, AttributeError):
        return False


def archived_sessions() -> set[str]:
    """Ids of the archived sessions: Claude Code's own marks, and the lists kept before."""
    marks = paths.PROJECTS.glob("*/*/archived.json") if paths.PROJECTS.is_dir() else ()
    old = _ids(paths.ARCHIVED_SESSIONS) | _ids(legacy.archived_sessions())
    return old | {mark.parent.name for mark in marks if _marked(mark)}


def history(sid: str) -> list[dict[str, Any]]:
    """What was said: ``{role, content, at}``, oldest first, and ``images``: how many pictures the
    person's message carried (pasted in a terminal, sent from the web), when it carried some. The
    person's words and the answers' text; not the tools, nor the reminders Claude Code adds. What
    another session wrote to it has the role ``agent`` and a ``from``, and a notice about one
    ``notice`` (:mod:`heard`).

    The SDK follows the conversation through its branches, and begins at the last time it was
    summarised (``/compact``): the summary is then the first message, as it is for the model."""
    said: list[dict[str, Any]] = []
    path = transcripts.find_session(sid)
    told = transcripts.told(path) if path else set()
    for one in _sdk("messages", sid) or []:
        role, message = one.get("type"), one.get("message")
        # A compaction's summary is marked meta too, but it is what the model goes on from.
        meta = one.get("is_meta") and not one.get("isCompactSummary")
        if role not in ("user", "assistant") or not isinstance(message, dict):
            continue
        if message.get("model") == "<synthetic>":
            continue  # Claude Code's own line where nobody answered, not an answer
        content = message.get("content")
        images = 0
        if isinstance(content, list):
            blocks = [b for b in content if isinstance(b, dict)]
            images = sum(1 for b in blocks if b.get("type") == "image")
            content = "\n".join(
                w
                for b in blocks
                if (w := transcripts.words({"staysIfReplyIsCut": one.get("uuid") in told}, b))
            )
        text = content.strip() if isinstance(content, str) else ""
        if meta:
            other = heard.heard(text, one.get("origin")) if role == "user" and text else None
            if other:
                said.append({**other, "at": str(one.get("timestamp") or "")})
            continue
        # A picture alone is a message too: only what Claude Code adds starts with "<".
        if (text or images) and not (role == "user" and text.startswith("<")):
            said.append(
                {
                    "role": role,
                    "content": text,
                    "at": str(one.get("timestamp") or ""),
                    **({"images": images} if images and role == "user" else {}),
                }
            )
    return said


# --- the three ----------------------------------------------------------------------
def running(sid: str) -> bool:
    """A process holds the session. Claude Code goes on listing a background one after it was
    stopped, as ``done`` or as ``blocked`` (2.1.348): only ``working`` is believed without one."""
    for agent in (a for a in live.agents() if a.get("sessionId") == sid):
        if agent.get("kind") != "background" or agent.get("pid") or agent.get("state") == "working":
            return True
    # A parked TUI is in no listing, and archiving it cut its worker's history.
    return any(data.get("sessionId") == sid for data in live.session_files())


def _closed(sid: str, verb: str) -> None:
    if running(sid):
        raise GuardError(f"cannot {verb} {sid[:8]}: it is still running", detail="close it first")


def archive(sid: str) -> None:
    _closed(sid, "archive")
    _sdk("archive", sid)


def unarchive(sid: str) -> None:
    """Back to the listings. One compressed the old way is refused, saying where its copy is."""
    if transcripts.find_session(sid) is None:
        copy = next(paths.ARCHIVE_ROOT.glob(f"*/{sid}*.jsonl.gz"), None)
        if copy is None:
            raise NotFoundError(f"session not found: {sid!r}")
        raise NotFoundError(
            f"session {sid[:8]} was archived the old way, and Claude Code no longer has it",
            detail=f"its transcript is in {copy}; to resume it, decompress it into "
            f"{paths.PROJECTS / copy.parent.name}",
        )
    _sdk("unarchive", sid)


def delete(sid: str) -> bool:
    """Delete it for good. ``False``: there was no transcript left to delete."""
    _closed(sid, "delete")
    if transcripts.find_session(sid) is None:
        return False
    _sdk("delete", sid)
    return True


def archive_session(sid: str) -> str:
    """:func:`archive`, said in words."""
    if running(sid):
        return said(
            "cannot archive `{short}`: it is still running", "claude.archive_live", short=sid[:8]
        )
    if transcripts.find_session(sid) is None:
        return said(
            "no transcript of `{short}` was found", "claude.archive_no_transcript", short=sid[:8]
        )
    try:
        _sdk("archive", sid)
    except (ApiError, ConfigError) as exc:
        why = f"{exc.message}. {exc.detail}" if exc.detail else exc.message
        return said(
            "could not archive `{short}`: {why}", "claude.archive_failed", short=sid[:8], why=why
        )
    return said(
        "📦 session `{short}` archived (its transcript was kept)",
        "claude.archived",
        short=sid[:8],
    )


def unarchive_session(sid: str) -> str:
    """:func:`unarchive`, said in words."""
    try:
        unarchive(sid)
    except (ApiError, ConfigError, NotFoundError) as exc:
        why = f"{exc.message}. {exc.detail}" if exc.detail else exc.message
        return said(
            "could not bring back `{short}`: {why}",
            "claude.unarchive_failed",
            short=sid[:8],
            why=why,
        )
    return said("📤 session `{short}` is back in the listings", "claude.unarchived", short=sid[:8])


def delete_session(sid: str) -> str:
    """:func:`delete`, said in words. A running session is refused: it would write it back."""
    if running(sid):
        return said(
            "cannot delete `{short}`: it is still running", "claude.delete_live", short=sid[:8]
        )
    try:
        gone = delete(sid)
    except (ApiError, ConfigError, GuardError) as exc:
        why = f"{exc.message}. {exc.detail}" if exc.detail else exc.message
        return said(
            "could not delete `{short}`: {why}", "claude.delete_failed", short=sid[:8], why=why
        )
    if not gone:
        return said(
            "no transcript of `{short}` was found", "claude.archive_no_transcript", short=sid[:8]
        )
    return said("🗑️ session `{short}` deleted for good", "claude.deleted", short=sid[:8])
