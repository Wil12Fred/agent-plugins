"""What a Slack message is, and who may press a button."""

from __future__ import annotations

from typing import Any

import pytest
from agent_sessions import access as manager_access
from agent_sessions import settings as manager_settings
from agent_sessions.ports import PERSON, SELF, SYSTEM, TOOL
from conftest import BOT_USER, HUMAN, PARENT_TS, SID, STRANGER, Bridge, event, make_config, reply

from slackbridge import access, inbound


def kind(**more: Any) -> str:
    return access.kind(event("x", **more), BOT_USER)


# --- who may press a button ---------------------------------------------------------------
def allowed(user: str | None, allowlist: str = HUMAN) -> bool:
    settings = manager_settings.load({"allowed_users": allowlist}, {})
    return access.is_allowed(settings, BOT_USER, user)


class TestIsAllowed:
    def test_allowlisted_user_is_allowed(self) -> None:
        assert allowed(HUMAN)

    def test_stranger_is_refused(self) -> None:
        assert not allowed(STRANGER)

    def test_bot_user_is_never_allowed_even_when_listed(self) -> None:
        assert not allowed(BOT_USER, f"{HUMAN},{BOT_USER}")

    def test_empty_allowlist_is_open(self) -> None:
        settings = manager_settings.load({}, {})
        assert access.is_allowed(settings, BOT_USER, STRANGER)

    def test_missing_user_is_refused(self) -> None:
        assert not allowed(None) and not allowed("")


# --- the kind of a message ------------------------------------------------------------------
@pytest.mark.parametrize(
    "stamp",
    [
        {"bot_id": "B1"},
        {"app_id": "A1"},
        {"bot_id": "B1", "app_id": "A1"},
        {"subtype": "bot_message"},
    ],
)
def test_bridge_posts_are_never_instructions(stamp: dict[str, str]) -> None:
    """Rule: config-independent. With an empty allowlist the app's own completion notice was
    read as a request, and every answer spawned another session."""
    for settings_user in (HUMAN, BOT_USER, None):
        assert access.kind({"text": "x", "user": settings_user, **stamp}, "") != PERSON


def test_human_post_is_an_instruction() -> None:
    assert kind() == PERSON


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast", "", None])
def test_a_person_writing_is_a_person_whatever_the_subtype(subtype: str | None) -> None:
    """Rule: dropping every subtype silently lost screenshots and broadcast replies."""
    assert kind(subtype=subtype) == PERSON


@pytest.mark.parametrize(
    "subtype", ["message_changed", "message_deleted", "channel_join", "bot_message"]
)
def test_system_subtypes_stay_ignored(subtype: str, bridge: Bridge) -> None:
    assert kind(subtype=subtype) == SYSTEM
    bridge.deliver(event("hola", subtype=subtype))
    assert bridge.opened == []


def test_our_own_post_is_ours_first() -> None:
    assert kind(user=BOT_USER, bot_id="B1") == SELF
    assert kind(user=BOT_USER, subtype="message_changed") == SELF
    assert kind(bot_id="B1") == TOOL  # control: the same stamp under a person's name


def test_without_our_own_id_nobody_is_us() -> None:
    assert access.kind({"user": BOT_USER, "text": "x"}, "") == PERSON


@pytest.mark.parametrize(("subtype", "plain"), [(None, True), ("", True), ("file_share", False)])
def test_a_marked_message_is_not_plain(subtype: str | None, plain: bool) -> None:
    """Rule: only a plain API post may be an instruction."""
    assert inbound.message(event("x", subtype=subtype), BOT_USER).plain is plain


# --- an instruction made through the API -------------------------------------------------------
def user_token_post(**more: Any) -> dict[str, Any]:
    text = more.pop("text", f"{SID[:8]} responde OK")
    return reply(text, **{"bot_id": "B0U", "app_id": "A0U", **more})


def is_instruction(bridge: Bridge, raw: dict[str, Any], *, owned: bool) -> bool:
    found = bridge.core.sessions.find_token
    allowed_users = bridge.core.settings.allowed("slack")
    return manager_access.is_instruction(bridge.message(raw), allowed_users, found, owned=owned)


def test_human_user_token_post_opening_with_a_session_id_counts(bridge: Bridge) -> None:
    assert is_instruction(bridge, user_token_post(), owned=True)


@pytest.mark.parametrize(
    "change",
    [
        {"text": "Listo, ya puse el modal."},
        {"text": ""},
        {"text": "deadbeef es un commit"},
        {"user": STRANGER},
        {"user": BOT_USER},
        {"user": None},
        {"subtype": "file_share"},
        {"subtype": "bot_message"},
    ],
)
def test_everything_else_is_refused(bridge: Bridge, change: dict[str, Any]) -> None:
    assert not is_instruction(bridge, user_token_post(**change), owned=True)


def test_never_fails_open_on_an_empty_allowlist(bridge: Bridge) -> None:
    bridge.env = {"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None}
    assert not is_instruction(bridge.restart(), user_token_post(), owned=True)


def test_only_a_bridge_thread_admits_it_into_the_instruction(bridge: Bridge) -> None:
    assert not is_instruction(bridge, user_token_post(), owned=False)


def test_keeps_order_drops_duplicates_and_bots(bridge: Bridge) -> None:
    raw = [event("uno"), event("dos", bot_id="B1"), event("uno"), event("tres"), event(" ")]
    texts = manager_access.instruction_texts(
        [bridge.message(r) for r in raw],
        bridge.core.settings.allowed("slack"),
        lambda _: None,
        owned=False,
    )
    assert texts == ["uno", "tres"]


# --- whose thread it is ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "owned"),
    [
        (reply("x"), True),
        (reply("x", parent_user_id=HUMAN), False),
        (reply("x", parent_user_id=None), None),
        (event("x"), False),
    ],
)
def test_whose_thread_is_known_from_the_event_or_not_yet(
    raw: dict[str, Any], owned: bool | None
) -> None:
    """Rule: Socket Mode payloads are not consistent about ``parent_user_id``; an absent one is
    "not known", never "not ours"."""
    assert inbound.message(raw, BOT_USER).thread_owned is owned
    assert inbound.message(raw, "").thread_owned is False  # without our id nothing is ours


def test_a_message_carries_what_slack_says(bridge: Bridge) -> None:
    found = bridge.message(reply("hola", reply_count="3", files=[{"id": "F1", "name": "a b.png"}]))
    assert (found.author, found.thread, found.is_reply) == (HUMAN, PARENT_TS, True)
    assert found.reply_count == 3 and [a.name for a in found.attachments] == ["a_b.png"]
    assert make_config().bot_user_id == BOT_USER
