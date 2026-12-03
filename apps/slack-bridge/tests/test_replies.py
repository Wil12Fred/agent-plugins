"""Resolving "which session is this thread about, and what should it be sent?"."""

from __future__ import annotations

import pytest
from conftest import FakeEngine, install

from slackbridge.replies import ThreadBatch, resolve_instruction

KNOWN = "019ee964-1111-2222-3333-444455556666"


@pytest.fixture(autouse=True)
def known_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make exactly one session id resolvable."""
    install(monkeypatch, FakeEngine("claude"), FakeEngine("codex", sid=KNOWN))


def batch(parent: str = "", texts: list[str] | None = None, bridge: str = "") -> ThreadBatch:
    return ThreadBatch(
        channel="C_TARGET",
        thread_ts="1000.0001",
        parent_text=parent,
        texts=texts or [],
        bridge_text=bridge,
    )


class TestResolveInstruction:
    def test_no_replies_resolves_to_nothing(self) -> None:
        assert resolve_instruction(batch()) is None

    def test_parent_names_the_session_so_all_replies_are_the_instruction(self) -> None:
        result = resolve_instruction(
            batch(parent=f"{KNOWN}\n\nrespuesta previa", texts=["sigue", "y luego commit"])
        )
        assert result is not None
        assert result.sid == KNOWN
        assert result.text == "sigue\ny luego commit"

    def test_bare_session_id_reply_means_show_last_response(self) -> None:
        result = resolve_instruction(batch(texts=[KNOWN]))
        assert result is not None
        assert result.sid == KNOWN
        assert result.text == ""

    def test_leading_session_id_sends_the_rest_as_the_instruction(self) -> None:
        result = resolve_instruction(batch(texts=[f"{KNOWN} corre los tests"]))
        assert result is not None
        assert result.sid == KNOWN
        assert result.text == "corre los tests"

    def test_markdown_wrapped_id_in_the_parent_is_still_found(self) -> None:
        result = resolve_instruction(batch(parent=f"`{KNOWN}` terminó", texts=["dale"]))
        assert result is not None
        assert result.sid == KNOWN

    def test_unknown_first_token_is_not_dispatched(self) -> None:
        result = resolve_instruction(batch(texts=["deadbeef arregla el bug"]))
        assert result is None

    def test_ordinary_prose_is_not_dispatched_to_a_fake_session(self) -> None:
        assert (
            resolve_instruction(batch(texts=["Si te fijas en learn, revisa los ejercicios"]))
            is None
        )

    def test_id_inside_a_later_reply_pulls_the_other_replies_in(self) -> None:
        result = resolve_instruction(batch(texts=["contexto extra", f"{KNOWN} resume"]))
        assert result is not None
        assert result.sid == KNOWN
        assert result.text == "resume\ncontexto extra"

    def test_the_threads_own_id_alone_asks_for_the_last_response(self) -> None:
        """Rule: the timeout notice tells the human to reply with just the id; it was sent to
        the session as a prompt and started another turn."""
        result = resolve_instruction(batch(parent=KNOWN, texts=[KNOWN[:8]]))
        assert result is not None and (result.sid, result.text) == (KNOWN, "")

    def test_an_id_typed_first_is_an_address_not_part_of_the_message(self) -> None:
        result = resolve_instruction(batch(parent=KNOWN, texts=[f"{KNOWN[:8]} stop"]))
        assert result is not None and (result.sid, result.text) == (KNOWN, "stop")

    def test_another_sessions_id_typed_first_wins_over_the_threads(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other = "abcdef01-x"
        install(monkeypatch, FakeEngine("a", sid=KNOWN), FakeEngine("b", sid=other))
        result = resolve_instruction(batch(parent=KNOWN, texts=["abcdef01 sigue"]))
        assert result is not None and (result.sid, result.text) == ("abcdef01", "sigue")
