"""A conversation held elsewhere, kept as a Claude Code session.

A model asked directly (a local one, over HTTP) keeps no session: nothing shows what was said,
and nobody can go in. Written here, its conversation is listed, read, archived, deleted and
opened like any other session, on the model that answered.

The transcript's format is Claude Code's own and is documented for nobody to write. What is
written is the least it resumes from (measured, 2.1.346: one line per message, each naming the
one before), and nothing but looking depends on it: the conversation belongs to whoever held it.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from opscore.errors import ValidationError

from claude_sessions import paths, transcripts

MARK = "notedBy"
"""In every line written here: Claude Code ignores it, and :func:`is_noted` reads it."""
WINDOW = "contextWindow"
"""Beside a noted answer: the most its model held at once. Claude Code writes none."""


def session_id(ident: str) -> str:
    """Claude Code's id for ``ident``: itself, or the one after a prefix (``chat_<32 hex>``)."""
    try:
        return str(uuid.UUID(ident.rpartition("_")[2]))
    except ValueError:
        raise ValidationError(f"{ident!r} cannot name a Claude Code session: not a UUID") from None


def _last(path: Path) -> str | None:
    """The last message's id, which the next one names."""
    found = None
    for line in path.open(encoding="utf-8", errors="ignore"):
        if '"uuid"' not in line:
            continue
        try:
            found = json.loads(line).get("uuid") or found
        except json.JSONDecodeError:
            continue
    return found


def note(
    ident: str,
    cwd: Path,
    model: str,
    messages: Sequence[Mapping[str, str]],
    usage: Mapping[str, Any] | None = None,
) -> str:
    """Add ``messages`` (``{role, content}``) to the session, made when it is not there yet.
    ``usage``: what the last of them took, as the model counted it (``context_tokens``, its whole
    input and answer, and ``context_window``). Returns the session's id."""
    sid = session_id(ident)
    path = transcripts.find_session(sid)
    if path is None:
        path = paths.PROJECTS / transcripts.encode_project(cwd) / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
    parent = _last(path) if path.exists() else None
    lines = []
    for one in messages:
        line = _line(one, sid, str(cwd), model, parent)
        if one is messages[-1] and one["role"] == "assistant" and usage:
            _count(line, usage)
        parent = line["uuid"]
        lines.append(json.dumps(line, ensure_ascii=False) + "\n")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write("".join(lines))
    return sid


def _line(
    one: Mapping[str, str], sid: str, cwd: str, model: str, parent: str | None
) -> dict[str, Any]:
    role, text = one["role"], one["content"]
    message: dict[str, Any] = {"role": role, "content": text}
    if role == "assistant":
        message = {
            "id": f"msg_{uuid.uuid4().hex[:24]}",
            "type": "message",
            "role": role,
            "model": model,
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {
        "parentUuid": parent,
        "isSidechain": False,
        "type": role,
        "message": message,
        "uuid": str(uuid.uuid4()),
        "timestamp": now,
        "userType": "external",
        "cwd": cwd,
        "sessionId": sid,
        MARK: "claude-sessions",
    }


def _count(line: dict[str, Any], usage: Mapping[str, Any]) -> None:
    """The turn's tokens where Claude Code looks for them: what it shows as the context in use."""
    answer = int(usage.get("output_tokens") or 0)
    held = int(usage.get("context_tokens") or 0) or int(usage.get("input_tokens") or 0) + answer
    answer = min(answer, held)
    line["message"]["usage"] = {"input_tokens": held - answer, "output_tokens": answer}
    if window := usage.get("context_window"):
        line[WINDOW] = int(window)


def is_noted(path: Path) -> bool:
    """The session was held elsewhere and written here."""
    with path.open(encoding="utf-8", errors="ignore") as lines:
        return f'"{MARK}"' in next(iter(lines), "")


TAIL = 256 * 1024
MOST_TAIL = 64 * TAIL
"""How far back the last answer is looked for: summarising a conversation writes more than one
``TAIL`` after it (508 kB measured), and a session just summarised still has its model."""
COUNTED = (
    "input_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "output_tokens",
)


@dataclass(frozen=True)
class Held:
    """What the model holds after the last answer of a session."""

    model: str = ""
    tokens: int | None = None
    window: int | None = None
    """The most it can hold; ``None``: neither the transcript nor Claude Code's settings say."""
    effort: str = ""


def _tail(path: Path, most: int = TAIL) -> list[str]:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - most))
            return handle.read().decode("utf-8", errors="ignore").splitlines()
    except OSError:
        return []


def given_name(path: Path, lines: Sequence[str] | None = None) -> str:
    """The name a saved session was given (``/rename``, ``--name``), which Claude Code writes
    again as the transcript grows; ``""`` when it was given none."""
    for line in reversed(lines if lines is not None else _tail(path)):
        if '"custom-title"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") == "custom-title":
            return str(record.get("customTitle") or "")
    return ""


def _compacts_at(model: str) -> int | None:
    """The tokens at which Claude Code summarises a conversation on ``model``, as its settings say
    for each model. Its own transcripts never say the most a model holds."""
    try:
        kept = json.loads((paths.CLAUDE_HOME / "settings.json").read_text(encoding="utf-8"))
        found = kept["modelSettings"][model]["autoCompactWindow"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if isinstance(found, int) and found > 0 else None


def held(path: Path, lines: Sequence[str] | None = None) -> Held:
    """The last call's model and tokens, a subagent's aside, looked for from the end back."""
    if lines is not None:
        return _held(list(lines))
    most = TAIL
    while not (found := _held(_tail(path, most))).model:
        if most >= MOST_TAIL or most >= _size(path):
            break
        most *= 8
    return found


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _held(lines: list[str]) -> Held:
    summarised, left = False, None
    for line in reversed(lines):
        if '"usage"' not in line and '"compact_boundary"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("subtype") == "compact_boundary" and not summarised:
            # What the last answer counted is no longer held; Claude Code does not always say
            # what is left, and then the next answer does.
            summarised = True
            left = (record.get("compactMetadata") or {}).get("postTokens")
            continue
        message = record.get("message")
        if record.get("type") != "assistant" or record.get("isSidechain"):
            continue
        if not isinstance(message, dict) or str(message.get("model") or "<").startswith("<"):
            continue  # Claude Code signs its own notices as <synthetic>
        usage = message.get("usage") or {}
        tokens = left if summarised else sum(int(usage.get(k) or 0) for k in COUNTED)
        effort = str(record.get("effort") or "")
        model = str(message["model"])
        return Held(model, tokens or None, record.get(WINDOW) or _compacts_at(model), effort)
    return Held()
