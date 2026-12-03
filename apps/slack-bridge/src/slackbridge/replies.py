"""Turning a Slack thread into an instruction for a session.

This is the ``--process-replies`` logic of both legacy scripts, unified.

**How a session is identified**, in order of reliability:

1. the **parent** message — the bridge writes the session id at the START of every
   message it posts, precisely so the thread it opens is self-identifying. When the parent
   names a session, *all* the human replies are the instruction;
2. otherwise the first reply whose first token resolves to a session — that token is
   stripped and the rest of the replies become the instruction;
3. otherwise the first token of the first reply, verbatim (the original behaviour).

Two shapes a reply can take, and they mean different things:

* a reply that is **just a session id** returns that session's last response and runs
  nothing (cheap "what did it say?");
* a reply whose **first token is a session id** sends the rest as an instruction, which
  ends up wrapping ``claude --resume <id> -p "<instruction>"`` for a closed session, or a
  keystroke injection for a live one.

Only messages from allowlisted humans are read as instructions; the bridge's own posts are
excluded by ``bot_id``/``app_id`` (see :mod:`slackbridge.access`).
"""

from __future__ import annotations

import os
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from slackbridge import claude, codex
from slackbridge.access import human_texts, is_human_instruction, is_instruction
from slackbridge.api import SlackAPI
from slackbridge.config import SlackConfig


@dataclass(frozen=True)
class ThreadBatch:
    """The human messages of one thread, plus where to answer."""

    channel: str
    thread_ts: str | None
    parent_text: str
    texts: list[str]
    bridge_text: str
    """Concatenated non-human text of the thread — used as a session-id hint."""
    files: tuple[dict[str, Any], ...] = ()
    """Files the allowed humans attached (screenshots, mostly), oldest first."""


@dataclass(frozen=True)
class Instruction:
    """What a thread resolved to."""

    sid: str
    text: str
    """Empty means "just show the last response"."""


def read_thread(
    api: SlackAPI,
    config: SlackConfig,
    *,
    channel: str | None = None,
    thread_ts: str | None = None,
    limit: int = 50,
    only_ts: str | None = None,
) -> ThreadBatch:
    """Read one thread's human replies.

    ``only_ts`` keeps just that one reply as the instruction (its text and its files);
    the rest of the thread is still read, because the bridge's own posts in it are what
    name the session. The listener passes the message that triggered it: re-sending the
    whole thread each time repeated every earlier request, test pings included
    (2026-12-02).

    Passing ``thread_ts`` reads that exact thread, which is what the Socket Mode listener
    does: it is deterministic and immune to another thread being active at the same time.
    Without it, the newest thread that has human replies is used, falling back to the
    newest top-level human message.
    """
    target = config.require_channel(channel)

    if thread_ts:
        messages = api.replies(target, thread_ts, limit=limit)
        if only_ts and not any(m.get("ts") == only_ts for m in messages):
            # A thread longer than one page: fetch the triggering reply itself.
            response = api.client.conversations_replies(
                channel=target, ts=thread_ts, oldest=only_ts, inclusive=True, limit=2
            )
            messages += [m for m in response.get("messages") or [] if m.get("ts") == only_ts]
        return _batch(config, target, thread_ts, messages, only_ts=only_ts)

    tops = api.history(target, limit=max(limit, 10))
    for parent in tops:
        ts = parent.get("thread_ts") or parent.get("ts")
        if not ts or not (parent.get("reply_count") or parent.get("thread_ts")):
            continue
        messages = api.replies(target, ts, limit=limit)
        if human_texts(config, messages[1:]):
            return _batch(config, target, ts, messages)

    for parent in tops:
        text = (parent.get("text") or "").strip()
        if text and is_human_instruction(config, parent):
            return ThreadBatch(
                channel=target,
                thread_ts=parent.get("ts"),
                parent_text="",
                texts=[text],
                bridge_text="",
            )
    return ThreadBatch(channel=target, thread_ts=None, parent_text="", texts=[], bridge_text="")


def _batch(
    config: SlackConfig,
    channel: str,
    thread_ts: str,
    messages: list[dict[str, Any]],
    *,
    only_ts: str | None = None,
) -> ThreadBatch:
    parent = messages[0] if messages else {}
    replies = messages[1:]
    asked = [m for m in replies if m.get("ts") == only_ts] if only_ts else replies
    bridge_thread = bool(config.bot_user_id) and parent.get("user") == config.bot_user_id
    bridge_parts: list[str] = []
    for message in replies:
        if is_instruction(config, message, bridge_thread=bridge_thread):
            continue
        bridge_parts.append(str(message.get("text") or ""))
        # Slack's rendered fallback text does not contain the session id when the
        # bridge posted Block Kit. Recover it from section text and action values so
        # old threads remain routable even before the new plain-text prefix existed.
        for block in message.get("blocks") or []:
            if not isinstance(block, dict):
                continue
            block_text = block.get("text")
            if isinstance(block_text, dict):
                bridge_parts.append(str(block_text.get("text") or ""))
            for element in block.get("elements") or []:
                if isinstance(element, dict) and element.get("value"):
                    bridge_parts.append(str(element["value"]))
    bridge_text = "\n".join(bridge_parts)
    files = tuple(
        file
        for message in replies
        if is_instruction(config, message, bridge_thread=bridge_thread) and message in asked
        for file in (message.get("files") or [])
        if isinstance(file, dict)
    )
    return ThreadBatch(
        channel=channel,
        thread_ts=thread_ts,
        parent_text=(parent.get("text") or ""),
        texts=human_texts(config, asked, bridge_thread=bridge_thread),
        bridge_text=bridge_text,
        files=files,
    )


def resolve_instruction(batch: ThreadBatch) -> Instruction | None:
    """Work out which session the thread is about and what to send it.

    Returns ``None`` when the thread carries no human text at all.
    """
    if not batch.texts:
        return None

    hint = f"{batch.parent_text}\n{batch.bridge_text}"
    sid = claude.first_session_token(hint) or codex.first_session_token(hint)
    if sid:
        return Instruction(sid=sid, text="\n".join(batch.texts).strip())

    for index, text in enumerate(batch.texts):
        token = claude.first_session_token(text) or codex.first_session_token(text)
        if not token:
            continue
        rest = text.replace(token, "", 1).strip()
        others = batch.texts[:index] + batch.texts[index + 1 :]
        return Instruction(sid=token, text="\n".join(([rest] if rest else []) + others).strip())

    # Never guess a session from ordinary prose (for example, treating "Si" as an
    # id). A thread without a bridge-provided id or an explicit session id is not
    # dispatchable and must remain untouched.
    return None


ATTACHMENTS_NOTE = "Adjuntos de Slack (ábrelos, son parte de la instrucción):"


def attachments_dir() -> Path:
    """Where thread attachments are saved for the session to open."""
    root = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(root) / "slackbridge" / "attachments"


def _download(url: str, token: str) -> bytes:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - Slack file URL
        data: bytes = response.read()
    return data


def attach_files(
    instruction: Instruction,
    batch: ThreadBatch,
    config: SlackConfig,
    *,
    download: Callable[[str, str], bytes] = _download,
) -> Instruction:
    """Save the thread's attachments locally and name their paths in the instruction.

    Without this a reply carrying a screenshot reached the session as its text alone,
    and "the exercises sit below the example" meant nothing (2026-12-02). Slack serves
    files only to a token with ``files:read``: the bridge bot lacks it, the operator's
    user token has it. A file that cannot be fetched is still named, so the session
    knows something is missing instead of silently answering without it.
    """
    if not instruction.text or not batch.files:
        return instruction
    folder = attachments_dir() / re.sub(r"[^\w.-]", "_", f"{batch.channel}-{batch.thread_ts}")
    lines: list[str] = []
    for file in batch.files:
        name = re.sub(r"[^\w.-]", "_", str(file.get("name") or file.get("id") or "archivo"))
        target = folder / f"{file.get('id', 'F')}-{name}"
        url = file.get("url_private_download") or file.get("url_private")
        if not target.is_file():
            if not url or not config.user_token:
                lines.append(f"- {name} (no descargado: falta SLACK_TOKEN con files:read)")
                continue
            try:
                data = download(str(url), config.user_token)
            except Exception as exc:  # noqa: BLE001 - reported to the session, not raised
                lines.append(f"- {name} (no descargado: {exc})")
                continue
            if data[:15].lower().startswith(b"<!doctype html") or data[:5] == b"<html":
                lines.append(f"- {name} (no descargado: Slack devolvió una página de login)")
                continue
            folder.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        lines.append(f"- {target}")
    note = "\n".join([ATTACHMENTS_NOTE, *lines])
    return replace(instruction, text=f"{instruction.text}\n\n{note}")
