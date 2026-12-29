"""A Slack event, or a message read back from Slack, as the session manager's :class:`Message`."""

from __future__ import annotations

from typing import Any

from agent_sessions.ports import Message

from slackbridge import access
from slackbridge.files import SlackFile


def email_text(event: dict[str, Any]) -> str:
    """The subject and body of a forwarded email, which Slack posts as a file with no text.

    Without this a route watching a channel of forwarded emails (App Store review results, for
    one) would match its trigger against "" and never fire. Any other file stays no text:
    reading its name would turn "image.png" into a question.
    """
    parts: list[str] = []
    for f in event.get("files") or []:
        if f.get("mode") != "email" and f.get("filetype") != "email":
            continue
        parts.append(f.get("title") or f.get("name") or "")
        # An email file also carries its body as plain text: the outcome lives there.
        parts.append(f.get("plain_text") or f.get("preview_plain_text") or "")
    return "\n".join(p for p in parts if p)


def thread_owned(event: dict[str, Any], bot_user_id: str) -> bool | None:
    """We started its thread. ``None``: not known. Socket Mode payloads are not consistent about
    including ``parent_user_id``."""
    if not event.get("thread_ts") or not bot_user_id:
        return False
    parent = event.get("parent_user_id")
    return None if parent is None else parent == bot_user_id


def message(event: dict[str, Any], bot_user_id: str, channel: str = "") -> Message:
    text = event.get("text") or ""
    email = "" if text.strip() else email_text(event)
    ts = str(event.get("ts") or "")
    return Message(
        channel=channel or str(event.get("channel") or ""),
        id=ts,
        thread=str(event.get("thread_ts") or ts),
        author=str(event.get("user") or ""),
        text=email or text,
        kind=access.kind(event, bot_user_id),
        thread_owned=thread_owned(event, bot_user_id),
        email=bool(email),
        reply_count=int(event.get("reply_count") or 0),
        attachments=tuple(SlackFile.of(f) for f in event.get("files") or [] if isinstance(f, dict)),
        plain=not event.get("subtype"),
        direct=event.get("channel_type") == "im",
    )


def own_text(messages: list[dict[str, Any]], bot_user_id: str) -> str:
    """The text of our own posts in ``messages``, and of nobody else's: what may name a session.

    Slack's fallback text of a Block Kit post does not contain the session id, so it is also
    recovered from section text and button values.
    """
    parts: list[str] = []
    for each in messages:
        if not bot_user_id or each.get("user") != bot_user_id:
            continue
        parts.append(str(each.get("text") or ""))
        for block in each.get("blocks") or []:
            if not isinstance(block, dict):
                continue
            section = block.get("text")
            if isinstance(section, dict):
                parts.append(str(section.get("text") or ""))
            for element in block.get("elements") or []:
                if isinstance(element, dict) and element.get("value"):
                    parts.append(str(element["value"]))
    return "\n".join(parts)
