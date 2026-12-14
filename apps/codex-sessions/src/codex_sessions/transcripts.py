"""Codex transcripts: one JSONL per session, its turns, and finding a session by its id.

* The session id is in the ``session_meta`` record and, redundantly, in the filename — the
  filename is the fallback when the record is missing.
* Transcripts mix two record shapes: ``event_msg`` (``user_message`` / ``agent_message`` /
  ``task_complete``) and ``response_item`` (``role`` + ``content`` blocks). Both must be
  read or the last answer comes back empty for half the sessions.
* The first user message is usually **not** the human's prompt: Codex injects
  ``<environment_context>``, ``<permissions instructions>``, the AGENTS.md preamble and so
  on first. :func:`_is_user_prompt` skips those so the listing shows a real title.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, NotFoundError, ValidationError
from opscore.said import Said

from codex_sessions import config

UUID_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)

_TECHNICAL_PREFIXES = (
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "<skills_instructions>",
    "<apps_instructions>",
    "<tools>",
    "# AGENTS.md instructions",
    "# AGENTS Guide",
)


@dataclass(frozen=True)
class CodexSession:
    """One parsed Codex transcript."""

    sid: str
    path: Path
    cwd: str | None
    started_at: str | None
    model: str | None
    originator: str | None
    first_user: str
    last_response: str
    mtime: float
    parent: str | None = None
    """The thread that spawned it, when it is a subagent's."""
    context_tokens: int | None = None
    """What the model held after its last call, as Codex counted it."""
    context_window: int | None = None


def shorten(text: str, limit: int = 70) -> str:
    """Collapse whitespace and truncate for a one-line title."""
    clean = " ".join((text or "").split())
    return clean[: limit - 3] + "..." if len(clean) > limit else clean


def _is_user_prompt(text: str) -> bool:
    """False for Codex's injected context blocks, so the title is the human's prompt."""
    clean = (text or "").lstrip()
    return bool(clean) and not clean.startswith(_TECHNICAL_PREFIXES)


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts = [
        item["text"]
        for item in content
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ]
    return "\n".join(p for p in parts if p).strip()


def parse_session(path: Path) -> CodexSession | None:
    """Parse one transcript; ``None`` when it is unreadable or has no session id."""
    match = UUID_RE.search(path.name)
    sid = match.group(1) if match else None
    cwd = started_at = model = originator = parent = None
    first_user = last_response = ""
    tokens = window = None
    described = False

    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rtype = record.get("type")
                raw_payload = record.get("payload")
                payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}

                if rtype == "session_meta":
                    if described:
                        continue  # a subagent's holds its parent's too, and is not its parent
                    described = True
                    sid = payload.get("id") or sid
                    cwd = payload.get("cwd") or cwd
                    started_at = payload.get("timestamp") or started_at
                    originator = payload.get("originator") or originator
                    parent = payload.get("parent_thread_id") or parent
                    raw_git = payload.get("git")
                    git: dict[str, Any] = raw_git if isinstance(raw_git, dict) else {}
                    model = payload.get("model") or model or git.get("model")
                elif rtype == "turn_context":
                    cwd = payload.get("cwd") or cwd
                    model = payload.get("model") or model
                elif rtype == "event_msg":
                    ptype = payload.get("type")
                    if ptype == "user_message" and not first_user:
                        message = payload.get("message") or ""
                        if _is_user_prompt(message):
                            first_user = message
                    elif ptype == "token_count" and isinstance(payload.get("info"), dict):
                        info = payload["info"]
                        last = info.get("last_token_usage") or {}
                        tokens = last.get("total_tokens") or tokens
                        window = info.get("model_context_window") or window
                    elif ptype == "agent_message":
                        last_response = payload.get("message") or last_response
                    elif ptype == "task_complete":
                        last_response = payload.get("last_agent_message") or last_response
                elif rtype == "response_item" and payload.get("type") == "message":
                    role = payload.get("role")
                    text = _content_text(payload.get("content"))
                    if role == "user" and not first_user and _is_user_prompt(text):
                        first_user = text
                    elif role == "assistant" and text:
                        last_response = text
    except OSError:
        return None

    if not sid:
        return None
    return CodexSession(
        sid=sid,
        path=path,
        cwd=cwd,
        started_at=started_at,
        model=model,
        originator=originator,
        first_user=first_user,
        last_response=last_response,
        mtime=path.stat().st_mtime,
        parent=parent,
        context_tokens=tokens,
        context_window=window,
    )


def history(path: Path) -> list[dict[str, str]]:
    """What was said: ``{role, content, at}``, oldest first; not the tools, nor what Codex adds
    to a prompt."""
    said: list[dict[str, str]] = []
    with path.open(encoding="utf-8", errors="ignore") as lines:
        for line in lines:
            if '"message"' not in line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = record.get("payload")
            if record.get("type") != "response_item" or not isinstance(payload, dict):
                continue
            role, text = payload.get("role"), _content_text(payload.get("content"))
            if payload.get("type") != "message" or role not in ("user", "assistant") or not text:
                continue
            if role == "assistant" or _is_user_prompt(text):
                at = str(record.get("timestamp") or "")
                said.append({"role": role, "content": text, "at": at})
    return said


_cache: dict[Path, tuple[tuple[int, int], CodexSession | None]] = {}


def _parsed(path: Path) -> CodexSession | None:
    """:func:`parse_session`, re-read only when the file changed (they reach 50+ MB)."""
    try:
        stat = path.stat()
    except OSError:
        return None
    version = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached is None or cached[0] != version:
        cached = (version, parse_session(path))
        _cache[path] = cached
    return cached[1]


def load_sessions() -> list[CodexSession]:
    """Every parseable Codex session, newest first."""
    root = config.current().sessions_dir
    if not root.is_dir():
        return []
    sessions = [s for p in root.rglob("*.jsonl") if (s := _parsed(p))]
    sessions.sort(key=lambda s: s.mtime, reverse=True)
    return sessions


TURN_TAIL_BYTES = 4_000_000
"""How much of a transcript's end is read to find its last turn (they reach 50+ MB)."""


def _tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - TURN_TAIL_BYTES))
            return handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []


def progress(path: Path) -> tuple[str, str]:
    """``(timestamp, text)`` of the last thing Codex said in a turn still running.

    Between its start and its final answer Codex says what it is doing (``phase:
    commentary``). ``("", "")`` when no turn is running, or it has said nothing yet.
    """
    for line in reversed(_tail(path)):
        if not any(mark in line for mark in _TURN_MARKS):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        if kind in ("task_started", "task_complete", "turn_aborted"):
            return "", ""
        text = ""
        if kind == "agent_message":
            text = str(payload.get("message") or "").strip()
        elif kind == "message" and payload.get("role") == "assistant":
            text = _content_text(payload.get("content"))
        if text:
            return str(record.get("timestamp") or ""), text
    return "", ""


_TURN_MARKS = (
    '"task_started"',
    '"task_complete"',
    '"turn_aborted"',
    '"agent_message"',
    '"assistant"',
)


@dataclass(frozen=True)
class Turn:
    """One turn: what Codex last said while it runs, its answer when it ended."""

    id: str
    running: bool
    text: str = ""
    at: str = ""


def turn(path: Path, wanted: str = "") -> Turn | None:
    """The newest turn of a transcript, or the one named ``wanted`` (``None``: not there).

    An interrupted turn ended without an answer, and so did one another followed unfinished.
    """
    newest = True
    for line in reversed(_tail(path)):
        if '"task_' not in line and '"turn_aborted"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload")
        kind = payload.get("type") if isinstance(payload, dict) else None
        if kind not in ("task_started", "task_complete", "turn_aborted"):
            continue
        mine = str(payload.get("turn_id") or payload.get("started_at") or "")
        stamp = str(record.get("timestamp") or "")
        if wanted and mine != wanted:
            newest = False
            continue
        if kind != "task_started":
            return Turn(mine, False, str(payload.get("last_agent_message") or ""), stamp)
        if not newest:
            return Turn(mine, False, "", stamp)
        when, text = progress(path)
        return Turn(mine, True, text, when or stamp)
    return None


def transcript_of(sid: str) -> Path | None:
    """The transcript of a full session id, without parsing any."""
    root = config.current().sessions_dir
    return next(root.rglob(f"*{sid}.jsonl"), None) if UUID_RE.fullmatch(sid) else None


def last_turn(path: Path) -> tuple[str, str, str]:
    """``(state, timestamp, final answer)`` of the newest turn in a transcript.

    ``state`` is ``"done"`` (its last turn event is ``task_complete``), ``"running"``
    (``task_started`` with no completion yet) or ``""`` when no turn event is found.
    """
    for line in reversed(_tail(path)):
        if '"task_complete"' not in line and '"task_started"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") or {}
        if payload.get("type") == "task_complete":
            return (
                "done",
                str(record.get("timestamp") or ""),
                str(payload.get("last_agent_message") or ""),
            )
        if payload.get("type") == "task_started":
            return "running", str(record.get("timestamp") or ""), ""
    return "", "", ""


class AmbiguousSessionError(ValidationError):
    """An id prefix that fits several sessions. Picking one could type into the wrong one."""

    sid = ""
    count = 0
    choices = ""


def find_session(sid_or_prefix: str, sessions: list[CodexSession] | None = None) -> CodexSession:
    """The session with this id or unique prefix.

    Raises:
        NotFoundError: there is none.
        AmbiguousSessionError: there are several.
        ValidationError: the id is empty.
    """
    lookup = sid_or_prefix.strip().lower()
    if not lookup:
        raise ValidationError("empty session id")
    pool = load_sessions() if sessions is None else sessions
    exact = [s for s in pool if s.sid.lower() == lookup]
    if exact:
        return exact[0]
    prefixed = [s for s in pool if s.sid.lower().startswith(lookup)]
    if len({s.sid for s in prefixed}) == 1:
        return prefixed[0]
    if prefixed:
        ids = sorted({s.sid for s in prefixed})
        shown = len(os.path.commonprefix(ids)) + 4  # enough of each to tell them apart
        choices = ", ".join(i[:shown] for i in ids[:6])
        error = AmbiguousSessionError(
            f"ambiguous session prefix '{sid_or_prefix}': it fits {len(prefixed)} sessions",
            detail=f"give more of the id: {choices}",
        )
        error.sid, error.count, error.choices = sid_or_prefix, len(prefixed), choices
        raise error
    raise NotFoundError(f"session not found: '{sid_or_prefix}'")


def resolve_session(
    sid_or_prefix: str, sessions: list[CodexSession] | None = None
) -> tuple[CodexSession | None, str | None]:
    """:func:`find_session` as ``(session, error)``, for a caller that does not raise."""
    try:
        return find_session(sid_or_prefix, sessions), None
    except BridgeError as exc:
        return None, describe(exc)


def describe(exc: BridgeError) -> str:
    text = f"{exc.message} ({exc.detail})" if exc.detail else exc.message
    if isinstance(exc, AmbiguousSessionError):
        return Said(text, "codex.ambiguous", sid=exc.sid, count=exc.count, choices=exc.choices)
    return text


SID_TOKEN_RE = re.compile(r"^[0-9a-f]{8}[0-9a-f-]*$")
"""A session id is at least 8 hex characters. Shorter is a word, not an id."""


def first_session_token(text: str, sessions: list[CodexSession] | None = None) -> str | None:
    """First token of ``text`` that resolves to a Codex session.

    A token must *look like* a session id before it is allowed to resolve as
    one. Without that check any unique prefix matched, so an ordinary word
    made of hex letters — ``de``, ``cafe``, ``bed``, ``dada`` — resolved, and the rest of the
    text was dispatched as an instruction to whatever session it happened to hit.
    """
    pool = load_sessions() if sessions is None else sessions
    for token in (text or "").split():
        clean = token.strip("`*,;:()[]")
        if not SID_TOKEN_RE.match(clean):
            continue
        session, _ = resolve_session(clean, pool)
        if session:
            return clean
    return None
