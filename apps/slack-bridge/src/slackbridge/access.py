"""What a Slack message is to the session manager, and who may press a button.

Slack's own facts become data on :class:`agent_sessions.ports.Message`, and the session
manager's policy decides on them:

``self``    posted by the app's own user;
``system``  an edit, a join, a deletion, a bot's post: any ``subtype`` that is not a person
            writing (``file_share``: a message with attachments; ``thread_broadcast``: a reply
            also sent to the channel. Dropping every subtype silently lost both);
``tool``    posted through an app's API (``bot_id``/``app_id``), under whoever's name;
``person``  somebody typing.

The kind is **config-independent**: it holds when the allowlist is empty, where everybody may
drive sessions. Regression that motivates it: the app posted a completion notice as itself, the
allowlist was empty in that process, and every answer spawned another session.
"""

from __future__ import annotations

from typing import Any

from agent_sessions import access
from agent_sessions.ports import PERSON, SELF, SYSTEM, TOOL, Message
from agent_sessions.settings import Settings

from slackbridge.running import SLACK as SLACK

PERSON_SUBTYPES = frozenset({"file_share", "thread_broadcast"})
"""Subtypes that are still a person writing."""


def kind(event: dict[str, Any], bot_user_id: str) -> str:
    if bot_user_id and event.get("user") == bot_user_id:
        return SELF
    if event.get("subtype") not in (None, "", *PERSON_SUBTYPES):
        return SYSTEM
    return TOOL if event.get("bot_id") or event.get("app_id") else PERSON


def is_allowed(settings: Settings, bot_user_id: str, user: str | None, key: str = SLACK) -> bool:
    """True when ``user`` may drive sessions: the session manager's own rule, for a button or
    a command."""
    if not user or user == bot_user_id:
        return False
    return access.is_trusted(Message("", "", "", user, ""), settings.allowed(key))
