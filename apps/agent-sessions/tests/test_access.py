"""Who may drive a session, and the guards that keep the session manager from answering itself."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import HUMAN, REPORTER, SELF_USER, reply

from agent_sessions.access import (
    instruction_texts,
    is_instruction,
    is_person_instruction,
    is_tool_instruction,
    is_trusted,
)
from agent_sessions.ports import PERSON, SELF, SYSTEM, TOOL
from agent_sessions.testing import FakeEngine

LISTED = frozenset({HUMAN})
NOBODY: frozenset[str] = frozenset()
find = FakeEngine("agent", sid="0a1b2c3d-x").find_token


@pytest.mark.parametrize(
    ("change", "allowed", "expected"),
    [
        ({}, LISTED, True),
        ({"user": REPORTER}, LISTED, False),
        ({"user": REPORTER, "trusted": True}, LISTED, True),  # the channel vouches
        ({"user": REPORTER}, NOBODY, True),  # an empty list is open
        ({"user": ""}, NOBODY, False),
        ({"user": SELF_USER, "kind": SELF}, frozenset({SELF_USER}), False),
        ({"user": SELF_USER, "kind": SELF, "trusted": True}, NOBODY, False),
        ({"kind": SYSTEM}, NOBODY, False),
    ],
)
def test_trust(change: dict[str, Any], allowed: frozenset[str], expected: bool) -> None:
    """Rule: the list decides, the channel may add to it, and our own posts never count."""
    message = reply("x", **{"user": HUMAN, **change})
    assert is_trusted(message, allowed) is expected


@pytest.mark.parametrize("kind", [SELF, TOOL, SYSTEM])
def test_only_a_person_gives_instructions_whatever_the_configuration(kind: str) -> None:
    """Rule: the reply loop. A completion notice was ingested as a request because the list
    was empty in that process; the guard on ``kind`` holds regardless. Control: a person."""
    assert not is_person_instruction(reply("listo", user=HUMAN, kind=kind), NOBODY)
    assert is_person_instruction(reply("listo", user=HUMAN, kind=PERSON), NOBODY)


def test_texts_keep_order_and_drop_repeats_tools_and_strangers() -> None:
    messages = [
        reply("uno", user=HUMAN),
        reply("ruido", user=SELF_USER, kind=SELF),
        reply("uno", user=HUMAN),
        reply("dos", user=HUMAN),
        reply("tres", user=REPORTER),
        reply("   ", user=HUMAN),
    ]
    assert instruction_texts(messages, LISTED, find, owned=False) == ["uno", "dos"]


class TestToolInstruction:
    """Rule: agents post under their operator's identity, so a post made through the API is an
    order only when a listed person opens it with the id of an existing session."""

    def post(self, **change: Any) -> Any:
        return reply(**{"text": "0a1b2c3d responde OK", "user": HUMAN, "kind": TOOL, **change})

    def test_a_listed_persons_post_opening_with_a_session_id_counts(self) -> None:
        assert is_tool_instruction(self.post(), LISTED, find)

    @pytest.mark.parametrize(
        "change",
        [
            {"kind": SELF, "user": SELF_USER},
            {"user": "U0STRANGER"},
            {"user": "U0STRANGER", "trusted": True},  # vouched for is not listed
            {"text": "Listo, ya puse el modal."},  # an agent's answer: no session id first
            {"text": "20261202 informe listo"},  # a date is eight hex characters too
            {"text": "c4d55ad1 ya está desplegado"},  # and so is a commit
            {"text": "cafe responde"},
            {"text": "responde 0a1b2c3d"},  # an id further on is not an address
            {"text": ""},
            {"plain": False},  # a shared file, or a reply repeated in the channel
            {"kind": PERSON},  # a person's own message is not this path
        ],
    )
    def test_everything_else_is_refused(self, change: dict[str, Any]) -> None:
        assert not is_tool_instruction(self.post(**change), LISTED, find)

    def test_it_never_fails_open_on_an_empty_list(self) -> None:
        assert not is_tool_instruction(self.post(trusted=True), NOBODY, find)

    def test_only_a_thread_we_started_admits_it(self) -> None:
        assert is_instruction(self.post(), LISTED, find, owned=True)
        assert not is_instruction(self.post(), LISTED, find, owned=False)
