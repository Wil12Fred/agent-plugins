"""Another session's message is told as its own, and never as the user's."""

from __future__ import annotations

import pytest

from agent_sessions import heard, opened_by
from agent_sessions.sessions_mcp import REPLY, TRUST

SID = "aaaaaaaa-1111-4222-8333-444444444444"
WHAT = "opened by hand, one, id aaaaaaaa, in /home/u/a [b] (c)"


def trust(how: str) -> str:
    return TRUST.format(sender="my builds", what=WHAT, how=how)


@pytest.mark.parametrize(
    "mark",
    [
        trust(opened_by.SENT),
        trust(opened_by.OPENED.format(sid=SID)),
        REPLY.format(target="my builds", what="agent builds"),
    ],
)
@pytest.mark.parametrize("gap", ["\n", " "])  # an engine may keep it on one line
def test_rule_the_sender_is_told_and_the_mark_is_not(mark: str, gap: str) -> None:
    """They were shown as the user's own words, under a paragraph meant for the model."""
    message = {"role": "user", "content": f"{mark}{gap}look [at] this.]\n\n- one", "at": "t"}
    body = "look [at] this.]\n\n- one"
    assert heard.told(message) == {"role": "agent", "from": "my builds", "content": body, "at": "t"}


@pytest.mark.parametrize(
    ("role", "content"),
    [
        ("user", "hello"),
        ("user", "look at this: " + trust(opened_by.SENT) + "\nhi"),  # quoting is not sending
        ("user", trust(opened_by.SENT)[:120]),  # cut short: whole rather than guessed
        ("assistant", trust(opened_by.SENT) + "\nhi"),
    ],
)
def test_control_any_other_message_is_left_as_it_is(role: str, content: str) -> None:
    message = {"role": role, "content": content}
    assert heard.told(message) == message
