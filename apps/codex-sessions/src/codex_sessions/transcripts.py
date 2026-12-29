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
from io import BufferedIOBase
from pathlib import Path
from typing import Any

from opscore import jsonl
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


_PROMPT_MARKS = ('"user_message"', '"role":"user"')
_HEAD_MARKS = ('"session_meta"', *_PROMPT_MARKS)
"""What a line of the head must hold to describe the session or open it.

Codex writes its JSON compact, letters unescaped, so a record of these kinds holds its mark as
written here; a mark inside a string is escaped (``\\"role\\":\\"user\\"``) and does not."""
_TAIL_MARKS = (
    '"turn_context"',
    '"token_count"',
    '"agent_message"',
    '"task_complete"',
    '"assistant"',
)
"""What a line must hold to change what :func:`parse_session` keeps last."""
_PROMPT_BYTES = tuple(mark.encode() for mark in _PROMPT_MARKS)
_KIND = b'"type":"'
_COMPACTED = b'compacted"'


def _compacted(line: bytes) -> bool:
    """A ``compacted`` record, which :func:`parse_session` passes over.

    It holds the history it replaced as JSON of its own, every mark in it, and is the largest
    line there is: measured on 2026-12-26, 25 MB of a 26 MB transcript, and parsing it was most of
    the time. Its kind is the first ``"type"`` of the line, as Codex writes the record's own keys
    before its payload.
    """
    kind = line.find(_KIND)
    return kind >= 0 and line.startswith(_COMPACTED, kind + len(_KIND))


def _record(line: bytes) -> Any:
    """The record of a line as :func:`parse_session` reads it; ``None`` when it does not parse,
    or is one that one passes over (:func:`_compacted`)."""
    if _compacted(line):
        return None
    try:
        return json.loads(line.decode("utf-8", "ignore"))
    except json.JSONDecodeError:
        return None


def scan_session(path: Path) -> CodexSession | None:
    """:func:`parse_session`'s answer, field for field, read from both ends of the transcript.

    What it keeps first (the session's description, its opening prompt) is read from the start
    until found; what it keeps last (the answer, the context, where and with what model it last
    ran) from the end back until found. Only a line that could change one is parsed. Measured on
    2026-12-26, 192 transcripts, 1 GB: 2.3 s read whole, 0.09 s so. A transcript that lacks one
    of them is still read through, from that end: one opened by an agent has its first prompt a
    person wrote, if any, near its end.
    """
    match = UUID_RE.search(path.name)
    sid = match.group(1) if match else None
    try:
        with path.open("rb") as handle:
            meta_at, meta, first_user = _head(handle)
            last_response, tokens, window, cwd, model = _back(handle, meta_at, meta)
            mtime = os.fstat(handle.fileno()).st_mtime
    except OSError:
        return None
    sid = meta.get("id") or sid
    if not sid:
        return None
    return CodexSession(
        sid=sid,
        path=path,
        cwd=cwd,
        started_at=meta.get("timestamp") or None,
        model=model,
        originator=meta.get("originator") or None,
        first_user=first_user,
        last_response=last_response,
        mtime=mtime,
        parent=meta.get("parent_thread_id") or None,
        context_tokens=tokens,
        context_window=window,
    )


def _head(handle: BufferedIOBase) -> tuple[int, dict[str, Any], str]:
    """``(offset, payload)`` of the first ``session_meta`` (``-1``, ``{}``: none) and the first
    prompt a person wrote, reading on from the start until both are found."""
    meta_at, meta, first_user = -1, {}, ""
    for at, line in jsonl.forward(handle, _HEAD_MARKS):
        if meta_at >= 0 and first_user:
            break
        if _compacted(line):
            continue
        if meta_at >= 0 and not any(mark in line for mark in _PROMPT_BYTES):
            continue  # a later session_meta: a subagent's holds its parent's, and is large
        if (record := _record(line)) is None:
            continue
        rtype = record.get("type")
        raw_payload = record.get("payload")
        payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
        if rtype == "session_meta" and meta_at < 0:
            meta_at, meta = at, payload
        elif first_user:
            continue
        elif rtype == "event_msg" and payload.get("type") == "user_message":
            message = payload.get("message") or ""
            if _is_user_prompt(message):
                first_user = message
        elif (
            rtype == "response_item"
            and payload.get("type") == "message"
            and payload.get("role") == "user"
        ):
            text = _content_text(payload.get("content"))
            if _is_user_prompt(text):
                first_user = text
    return meta_at, meta, first_user


_UNSET: Any = object()


def _back(handle: BufferedIOBase, meta_at: int, meta: dict[str, Any]) -> tuple[Any, ...]:
    """``(last_response, tokens, window, cwd, model)`` as :func:`parse_session` ends with them.

    Each is the last value that one kept, so reading back the first found is it. ``cwd`` and
    ``model`` are a ``turn_context``'s, or the first ``session_meta``'s where none after it says;
    ``model`` falls back to that one's ``git`` only when nothing at all said one.
    """
    last_response: Any = _UNSET
    tokens: Any = _UNSET
    window: Any = _UNSET
    cwd: Any = _UNSET
    model: Any = _UNSET
    for at, line in jsonl.backward(handle, (*_TAIL_MARKS, '"session_meta"')):
        if at == meta_at:
            if cwd is _UNSET and meta.get("cwd"):
                cwd = meta["cwd"]
            if model is _UNSET and meta.get("model"):
                model = meta["model"]
        if _UNSET not in (last_response, tokens, window, cwd, model):
            break
        if (record := _record(line)) is None:
            continue
        rtype = record.get("type")
        raw_payload = record.get("payload")
        payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
        if rtype == "turn_context":
            if cwd is _UNSET and payload.get("cwd"):
                cwd = payload["cwd"]
            if model is _UNSET and payload.get("model"):
                model = payload["model"]
        elif rtype == "event_msg":
            ptype = payload.get("type")
            if ptype == "token_count" and isinstance(payload.get("info"), dict):
                info = payload["info"]
                last = info.get("last_token_usage") or {}
                if tokens is _UNSET and last.get("total_tokens"):
                    tokens = last["total_tokens"]
                if window is _UNSET and info.get("model_context_window"):
                    window = info["model_context_window"]
            elif ptype == "agent_message" and last_response is _UNSET:
                last_response = payload.get("message") or _UNSET
            elif ptype == "task_complete" and last_response is _UNSET:
                last_response = payload.get("last_agent_message") or _UNSET
        elif (
            rtype == "response_item"
            and payload.get("type") == "message"
            and payload.get("role") == "assistant"
            and last_response is _UNSET
        ):
            last_response = _content_text(payload.get("content")) or _UNSET
    if model is _UNSET:
        raw_git = meta.get("git")
        model = (raw_git.get("model") if isinstance(raw_git, dict) else None) or None
    return tuple(
        fallback if value is _UNSET else value
        for value, fallback in zip(
            (last_response, tokens, window, cwd, model), ("", None, None, None, None), strict=True
        )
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
    """:func:`scan_session`, re-read only when the file changed (they reach 50+ MB)."""
    try:
        stat = path.stat()
    except OSError:
        return None
    version = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached is None or cached[0] != version:
        cached = (version, scan_session(path))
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
