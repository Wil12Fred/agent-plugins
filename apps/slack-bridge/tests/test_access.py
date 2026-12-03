"""Access control and the "never answer yourself" guards."""

from __future__ import annotations

import pytest
from conftest import BOT_USER, HUMAN, FakeEngine, install, make_config

from slackbridge.access import human_texts, is_allowed, is_bridge_post, is_human_instruction


class TestAllowlist:
    def test_allowlisted_user_is_allowed(self) -> None:
        assert is_allowed(make_config(), HUMAN)

    def test_stranger_is_refused(self) -> None:
        assert not is_allowed(make_config(), "U_STRANGER")

    def test_bot_user_is_never_allowed_even_when_listed(self) -> None:
        config = make_config(allowed_user_ids=frozenset({HUMAN, BOT_USER}))
        assert not is_allowed(config, BOT_USER)

    def test_empty_allowlist_is_open(self) -> None:
        assert is_allowed(make_config(allowed_user_ids=frozenset()), "U_ANYONE")

    def test_missing_user_is_refused(self) -> None:
        assert not is_allowed(make_config(), None)


class TestBridgePostGuard:
    """The reply loop: the bridge posted a completion notice, the allowlist was empty in that
    process so ``is_allowed`` failed open, and the notice was ingested as a new request —
    every answer spawned another session. The bot_id guard must hold regardless of config.
    """

    @pytest.mark.parametrize(
        "message",
        [
            {"user": BOT_USER, "bot_id": "B0BRIDGE", "app_id": "A0APP", "text": "listo"},
            {"user": BOT_USER, "subtype": "bot_message", "text": "listo"},
            {"bot_id": "B123", "text": "listo"},
        ],
    )
    def test_bridge_posts_are_never_instructions(self, message: dict[str, object]) -> None:
        open_config = make_config(allowed_user_ids=frozenset(), bot_user_id="")
        assert is_bridge_post(message)
        assert not is_human_instruction(open_config, message)

    def test_human_post_is_an_instruction(self) -> None:
        message = {"user": HUMAN, "text": "revisa el MR"}
        assert not is_bridge_post(message)
        assert is_human_instruction(make_config(), message)


class TestHumanTexts:
    def test_keeps_order_drops_duplicates_and_bots(self) -> None:
        config = make_config()
        messages = [
            {"user": HUMAN, "text": "uno"},
            {"user": BOT_USER, "bot_id": "B1", "text": "ruido"},
            {"user": HUMAN, "text": "uno"},
            {"user": HUMAN, "text": "dos"},
            {"user": "U_STRANGER", "text": "tres"},
            {"user": HUMAN, "text": "   "},
        ]
        assert human_texts(config, messages) == ["uno", "dos"]


class TestUserTokenInstruction:
    """A post made with the human's own ``xoxp-`` token carries the app's bot_id, so the
    bridge-post guard drops it and a thread could not be driven from a script (2026-12-02).
    The exception is narrow because sessions and the support worker post with that same
    token: only an allowlisted human, only a message that opens with a session id, and
    only in a thread the bridge bot started."""

    @pytest.fixture(autouse=True)
    def _one_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        install(monkeypatch, FakeEngine("codex", sid="0a1b2c3d-x"))

    USER_TOKEN_POST = {
        "user": HUMAN,
        "bot_id": "B0USERTOKEN",
        "app_id": "A0APP",
        "text": "0a1b2c3d responde OK",
    }

    def test_human_user_token_post_opening_with_a_session_id_counts(self) -> None:
        from slackbridge.access import is_user_token_instruction

        assert is_user_token_instruction(make_config(), self.USER_TOKEN_POST)

    @pytest.mark.parametrize(
        "change",
        [
            {"user": BOT_USER},  # the bridge bot itself
            {"user": "U_STRANGER"},  # not allowlisted
            {"text": "Listo, ya puse el modal."},  # an agent's answer: no session id first
            {"text": "20261202 informe listo"},  # a date is eight hex characters too
            {"text": "c4d55ad1 ya está desplegado"},  # and so is a commit
            {"text": "cafe responde"},  # a short hex word is not an id
            {"subtype": "bot_message"},
            {"bot_id": None, "app_id": None},  # a plain human post: not this path
        ],
    )
    def test_everything_else_is_refused(self, change: dict[str, object]) -> None:
        from slackbridge.access import is_user_token_instruction

        assert not is_user_token_instruction(make_config(), {**self.USER_TOKEN_POST, **change})

    def test_never_fails_open_on_an_empty_allowlist(self) -> None:
        from slackbridge.access import is_user_token_instruction

        config = make_config(allowed_user_ids=frozenset())
        assert not is_user_token_instruction(config, self.USER_TOKEN_POST)

    def test_only_a_bridge_thread_admits_it_into_the_instruction(self) -> None:
        config = make_config()
        assert human_texts(config, [self.USER_TOKEN_POST]) == []
        assert human_texts(config, [self.USER_TOKEN_POST], bridge_thread=True) == [
            "0a1b2c3d responde OK"
        ]
