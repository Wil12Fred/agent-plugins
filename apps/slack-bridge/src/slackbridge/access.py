"""Who is allowed to drive a Claude/Codex session from Slack.

Access control is an **allowlist by Slack user id** (``SLACK_ALLOWED_USER_IDS``, comma or
space separated; ``SLACK_PRIVATE_USER_ID`` is accepted as a single-user fallback). Anyone
not on the list is ignored — the bridge can run arbitrary local commands through the
Claude CLI, so this is the security boundary, not a convenience filter.

Two independent guards keep the bridge from answering itself, and both are needed:

1. :func:`is_bridge_post` drops anything carrying ``bot_id``/``app_id``/``subtype=bot_message``.
   This is **config-independent**: it holds even when the allowlist env vars are empty in
   the listener process, where :func:`is_allowed` would otherwise fail open.
2. the allowlist itself never contains ``SLACK_BOT_USER_ID``.

Regression that motivates guard 1: the app posted a completion notice as
itself; the allowlist was empty in that process, ``is_allowed`` failed open, and the
notice was ingested as a new top-level request — every answer spawned another session.
"""

from __future__ import annotations

import re
from typing import Any

from slackbridge.config import SlackConfig


def is_allowed(config: SlackConfig, user_id: str | None) -> bool:
    """True when ``user_id`` may drive sessions.

    An empty allowlist means "open" for backwards compatibility with the original
    single-user setup — set ``SLACK_ALLOWED_USER_IDS`` to lock the bridge down.
    """
    if not user_id or user_id == config.bot_user_id:
        return False
    if not config.allowed_user_ids:
        return True
    return user_id in config.allowed_user_ids


def is_bridge_post(message: dict[str, Any]) -> bool:
    """True when the message was posted by an app/bot — including this bridge itself."""
    return bool(
        message.get("bot_id") or message.get("app_id") or message.get("subtype") == "bot_message"
    )


def is_human_instruction(config: SlackConfig, message: dict[str, Any]) -> bool:
    """True when a message counts as an actionable instruction from an allowed human."""
    if is_bridge_post(message):
        return False
    return is_allowed(config, message.get("user"))


SESSION_ID_RE = re.compile(r"^[0-9a-f]{8}[0-9a-f-]*$", re.I)
"""A session id (Claude or Codex) is at least 8 hex characters."""


def is_user_token_instruction(config: SlackConfig, message: dict[str, Any]) -> bool:
    """True for an allowlisted human's post made through the API with their ``xoxp-`` token.

    Slack stamps such a post with the app's ``bot_id``/``app_id``, so
    :func:`is_bridge_post` drops it — which is what made testing a thread from a script
    impossible. This accepts it, but narrowly, because sessions and the support worker
    post with that same token and must never be read back as orders (the reply loop):

    * the author is an allowlisted human, never the bridge bot, and the allowlist is set
      (no fail-open here);
    * it is a plain message (no ``subtype``);
    * its first token is a session id — an agent's answer does not open with one.

    The caller must also require the thread's parent to be the bridge bot's own post.
    """
    if message.get("subtype") or not (message.get("bot_id") or message.get("app_id")):
        return False
    user = message.get("user")
    if not user or user == config.bot_user_id or not config.allowed_user_ids:
        return False
    if user not in config.allowed_user_ids:
        return False
    words = (message.get("text") or "").split(maxsplit=1)
    return bool(words) and bool(SESSION_ID_RE.match(words[0].strip("`*,;:()[]")))


def is_instruction(
    config: SlackConfig, message: dict[str, Any], *, bridge_thread: bool = False
) -> bool:
    """A human instruction, or — only in a thread the bridge bot started — a user-token one."""
    if is_human_instruction(config, message):
        return True
    return bridge_thread and is_user_token_instruction(config, message)


def human_texts(
    config: SlackConfig, messages: list[dict[str, Any]], *, bridge_thread: bool = False
) -> list[str]:
    """Non-empty texts of the allowed humans in ``messages``, de-duplicated in order.

    ``bridge_thread`` (the thread's parent is the bridge bot's post) also admits the
    human's own user-token posts; see :func:`is_user_token_instruction`.
    """
    texts = [
        (m.get("text") or "").strip()
        for m in messages
        if is_instruction(config, m, bridge_thread=bridge_thread) and (m.get("text") or "").strip()
    ]
    return list(dict.fromkeys(texts))
