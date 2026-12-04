"""Who may drive a session, and the guards that keep the session manager from answering itself.

Access is an allowlist of authors: the session manager can run arbitrary local commands through an
engine, so this is the security boundary. An empty list is open, as the single-user setup
always was. Two guards keep the session manager out of a loop, and both are needed: only a message
whose ``kind`` is ``person`` is an instruction, which holds with no configuration at all, and
our own identity is never trusted whatever the list says.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from agent_sessions.ports import PERSON, SELF, SYSTEM, TOOL, Message

FindToken = Callable[[str], str | None]


def is_trusted(message: Message, allowed: frozenset[str]) -> bool:
    """True when the author may drive sessions."""
    if not message.author or message.kind in (SELF, SYSTEM):
        return False
    return message.trusted or not allowed or message.author in allowed


def is_person_instruction(message: Message, allowed: frozenset[str]) -> bool:
    return message.kind == PERSON and is_trusted(message, allowed)


def is_tool_instruction(message: Message, allowed: frozenset[str], find_token: FindToken) -> bool:
    """True for a listed person's post made through the service's API.

    Dropping every API post made a thread impossible to drive from a script. Accepted
    narrowly, because agents post under that same identity and must never be read back as
    orders: the author is **on the list** (no list, no exception), the message is plain, and
    its first token is the id of an existing session, which an agent's answer never opens
    with. Looking like an id is not enough: a commit hash or a date does too.

    The caller must also require a thread that we started.
    """
    if message.kind != TOOL or not message.plain or message.author not in allowed:
        return False
    opening = message.text.split(maxsplit=1)
    return bool(opening) and find_token(opening[0]) is not None


def is_instruction(
    message: Message, allowed: frozenset[str], find_token: FindToken, *, owned: bool
) -> bool:
    """A person's instruction, or, only in a thread we started, one made through the API."""
    if is_person_instruction(message, allowed):
        return True
    return owned and is_tool_instruction(message, allowed, find_token)


def instruction_texts(
    messages: Iterable[Message], allowed: frozenset[str], find_token: FindToken, *, owned: bool
) -> list[str]:
    """The non-empty texts of the instructions in ``messages``, without repeats, in order."""
    texts = [
        m.text.strip()
        for m in messages
        if m.text.strip() and is_instruction(m, allowed, find_token, owned=owned)
    ]
    return list(dict.fromkeys(texts))
