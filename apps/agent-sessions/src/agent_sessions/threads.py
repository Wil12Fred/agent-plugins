"""Which session a thread is about, and what to send it.

**How a session is identified**, in order of reliability:

1. an id the human typed first is an address, and wins over the thread's own;
2. the thread itself: the session manager writes the session id at the start of everything it posts,
   precisely so the thread it opens is self-identifying. When it names a session, *all* the
   texts are the instruction;
3. otherwise the first text that holds a known id: the id is stripped and the rest, with the
   other texts, is the instruction.

Ordinary prose never names a session: an id has to be one an engine knows. A text that is
**just an id** means "show the last response" and runs nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from agent_sessions.access import FindToken, is_person_instruction
from agent_sessions.ports import Attachment, Message
from agent_sessions.texts import Texts


@dataclass(frozen=True)
class Instruction:
    """What a thread resolved to."""

    sid: str
    text: str
    """Empty means "just show the last response"."""


def hint(message: Message, allowed: frozenset[str]) -> str:
    """The text that may name the thread's session: our own posts, and the thread's opening
    when it is ours or an allowed person's. An outsider's "<id> x" names nothing."""
    parent = message.parent
    opening = ""
    if parent is not None and (message.thread_owned or is_person_instruction(parent, allowed)):
        opening = parent.text
    return f"{opening}\n{message.thread_hint}"


def _same(one: str, other: str) -> bool:
    return one.lower().startswith(other.lower()) or other.lower().startswith(one.lower())


def resolve(
    texts: Sequence[str], hint_text: str, find_token: FindToken, *, has_files: bool = False
) -> Instruction | None:
    """The instruction in ``texts``; ``None`` when there is none or no session is named."""
    if not texts and not has_files:
        return None
    sid = find_token(hint_text)
    if sid:
        return _addressed(texts, sid, find_token)
    for index, text in enumerate(texts):
        token = find_token(text)
        if not token:
            continue
        rest = text.replace(token, "", 1).strip()
        others = [*texts[:index], *texts[index + 1 :]]
        return Instruction(token, "\n".join(([rest] if rest else []) + others).strip())
    return None


def _addressed(texts: Sequence[str], sid: str, find_token: FindToken) -> Instruction:
    kept: list[str] = []
    for text in texts:
        head, _, rest = text.partition(" ")
        named = find_token(head)
        if named:
            sid, text = (sid if _same(sid, named) else named), rest.strip()
        if text:
            kept.append(text)
    return Instruction(sid, "\n".join(kept).strip())


def wants_files(
    instruction: Instruction, texts: Sequence[str], attachments: Sequence[Attachment]
) -> bool:
    """False with nothing attached, or for a bare id: it runs nothing."""
    return bool(attachments) and not (texts and not instruction.text)


def attach(
    instruction: Instruction, attachments: Sequence[Attachment], texts: Texts, label: str
) -> Instruction:
    """Name every attachment in the instruction, also the ones that could not be fetched, so
    the session knows something is missing instead of silently answering without it."""
    lines = [texts("attachments", channel=label)]
    for one in attachments:
        shown = (
            str(one.path)
            if one.path
            else texts("attachment_missing", name=one.name, problem=one.problem or "?")
        )
        lines.append(f"- {shown}")
    request = instruction.text or texts("attachments_only")
    return replace(instruction, text=f"{request}\n\n" + "\n".join(lines))
