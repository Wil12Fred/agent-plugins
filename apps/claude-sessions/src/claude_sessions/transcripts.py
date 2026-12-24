"""Claude transcripts on disk: where they are, what they say, who they belong to.

* The transcript's ``ai-title`` record holds the real Claude-generated title; the opening
  user prompt (``history.jsonl`` display, or the first user message) is the fallback.
"""

from __future__ import annotations

import glob
import json
import os
import re
from datetime import datetime
from pathlib import Path

from claude_sessions import paths

TAIL_BYTES = 2_000_000
"""How much of a transcript's end is read to find its newest turn."""


def tail(path: Path) -> list[str]:
    """The whole lines at the end of a transcript."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            start = max(0, handle.tell() - TAIL_BYTES)
            handle.seek(start)
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[1:] if start else lines


SAID_FIRST_BYTES = 256_000
"""How much of a transcript's end is read first for its last message; all of ``TAIL_BYTES`` only
when none is there."""


def said_at(path: Path) -> float | None:
    """When the last message of a transcript was written, user or assistant, as epoch seconds;
    ``None`` when its end holds none.

    Not the file's own time: Claude Code writes records of its own into a transcript
    (``atis-latch``, ``bridge-session``, ``api-request-route``, ``data-flow-records``, without a
    time), hours after the last message. Measured on 2026-12-24: a session's last message was at
    19:43, its file was written at 01:01, and the list said "13 min" and put it among the newest."""
    for most in (SAID_FIRST_BYTES, TAIL_BYTES):
        try:
            with path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                start = max(0, size - most)
                handle.seek(start)
                lines = handle.read().decode("utf-8", errors="replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines[1:] if start else lines):
            if '"timestamp"' not in line or not ('"user"' in line or '"assistant"' in line):
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            at = _epoch(record.get("timestamp"))
            if record.get("type") in ("user", "assistant") and at is not None:
                return at
        if not start:
            return None
    return None


def _epoch(stamp: object) -> float | None:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def encode_project(path: Path) -> str:
    """Claude's on-disk project folder name: ``/a/.b`` -> ``-a--b``."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path.resolve()))


def find_session(sid: str) -> Path | None:
    """Locate a transcript by full session id or short prefix, across every project."""
    if not sid or not paths.PROJECTS.is_dir():
        return None
    exact = sorted(paths.PROJECTS.glob(f"*/{glob.escape(sid)}.jsonl"))
    if exact:
        return exact[0]
    # An ambiguous prefix is an error, not a silent pick — glob order is arbitrary, and
    # dispatching an instruction to the wrong session is worse than refusing. Ambiguous across
    # projects too: the first project that held one match used to win.
    found = sorted(paths.PROJECTS.glob(f"*/{glob.escape(sid)}*.jsonl"))
    return found[0] if len({p.stem for p in found}) == 1 else None


def matching(sid: str) -> list[str]:
    """Every session id that starts with ``sid``, sorted."""
    if not sid or not paths.PROJECTS.is_dir():
        return []
    return sorted({p.stem for p in paths.PROJECTS.glob(f"*/{glob.escape(sid)}*.jsonl")})


def resolve_sid(sid: str) -> str | None:
    """Expand a session prefix to its full id, or ``None`` when nothing matches."""
    transcript = find_session(sid)
    return transcript.stem if transcript else None


def session_cwd(transcript: Path | None) -> str | None:
    """The project directory a session belongs to (``claude --resume`` is cwd-scoped)."""
    if not transcript or not transcript.is_file():
        return None
    try:
        for line in transcript.open(encoding="utf-8", errors="ignore"):
            if '"cwd"' not in line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("cwd"):
                return str(record["cwd"])
    except OSError:
        return None
    return None


def last_response(sid: str) -> str | None:
    """Text of the last assistant message in a session, or ``None``."""
    transcript = find_session(sid)
    if not transcript:
        return None
    latest: str | None = None
    for line in transcript.open(encoding="utf-8", errors="ignore"):
        if '"assistant"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        if record.get("type") != "assistant" and message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, list):
            text = "\n".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ).strip()
        else:
            text = content.strip() if isinstance(content, str) else ""
        if text:
            latest = text  # keep overwriting -> ends on the last assistant text
    return latest


def ai_title(transcript: Path) -> str | None:
    """The Claude-generated title (last ``ai-title`` record), if the session has one."""
    if not transcript.is_file():
        return None
    title: str | None = None
    for line in transcript.open(encoding="utf-8", errors="ignore"):
        if '"ai-title"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") == "ai-title" and record.get("aiTitle"):
            title = str(record["aiTitle"])
    return title


def first_prompt(transcript: Path) -> str:
    """The opening user prompt — the title a human actually recognises the session by."""
    for line in transcript.open(encoding="utf-8", errors="ignore"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") not in ("user", "message") or record.get("isMeta"):
            continue
        message = record.get("message") or {}
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(
                item.get("text", "")
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            )
        text = (content or "").strip().replace("\n", " ") if isinstance(content, str) else ""
        if text and not text.startswith("<"):
            return text
    return ""


def history_titles() -> dict[str, str]:
    """``sessionId -> opening prompt`` from ``~/.claude/history.jsonl``."""
    titles: dict[str, str] = {}
    path = paths.CLAUDE_HOME / "history.jsonl"
    if not path.exists():
        return titles
    for line in path.open(encoding="utf-8", errors="ignore"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        sid = record.get("sessionId")
        display = (record.get("display") or "").strip().replace("\n", " ")
        if sid and display and sid not in titles:
            titles[sid] = display
    return titles


SID_TOKEN_RE = re.compile(r"^[0-9a-f]{8}[0-9a-f-]*$", re.I)
"""A token may only be treated as a session id if it looks like one: >= 8 hex chars.

Defect found in the legacy ``list.py``: ``_first_session_token`` accepted **any** token
that prefix-matched a transcript filename, and :func:`find_session` globs ``<token>*``.
A one-letter word like "a" therefore matched some arbitrary session, so an ordinary
sentence could be dispatched to a random session. Observed live on 2026-08-06: the reply
"Continuamos con la revisión de …" resolved to session ``a``.
"""


def first_session_token(text: str) -> str | None:
    """First whitespace token of ``text`` that resolves to a session.

    Tolerates a leading ``@mention`` and markdown decoration, so a reply of
    ``` `019ee964` sigue ``` still finds the id — but only id-shaped tokens are considered
    (see :data:`SID_TOKEN_RE`), so ordinary prose never resolves to a session by accident.
    """
    for token in (text or "").split():
        for candidate in (token, token.strip("`*_<>()[]:.,…")):
            if candidate and SID_TOKEN_RE.match(candidate) and find_session(candidate):
                return candidate
    return None
