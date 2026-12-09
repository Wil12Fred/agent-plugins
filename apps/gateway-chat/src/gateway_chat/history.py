"""A keyed session's conversation: the messages kept, the window sent, the running summary.

What a turn sends is bounded: the last :data:`WINDOW` messages (starting with a user one, as
the contract wants) and, once the conversation is longer, a summary of what came before. What
is stored is bounded too: older messages are folded into the summary by the gateway itself. A
fold that fails keeps them, and the next turn tries again; past :data:`KEEP` they are dropped
and the summary says so, rather than the file growing without end.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

WINDOW = 40
"""Messages sent with each turn (a user message and an answer are two)."""
KEEP = 2 * WINDOW
"""Messages kept when the summary cannot be updated, at most."""
FOLDER = "histories"
"""Under a key's directory: one file per conversation, ``<conversation_id>.json``; the key's
record says which one is current, the others stay, each addressable by its id."""
ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
VERSION = 1


@dataclass(frozen=True)
class History:
    conversation_id: str
    messages: tuple[dict[str, str], ...] = ()
    summary: str = ""
    dropped: int = 0
    """Messages lost because the summary could not take them (see :data:`KEEP`)."""

    @property
    def resumed(self) -> bool:
        """The conversation had a turn before this one."""
        return bool(self.messages or self.summary)

    def window(self) -> list[dict[str, str]]:
        """The last :data:`WINDOW` messages, starting with a user one."""
        found = list(self.messages[-WINDOW:])
        while found and found[0]["role"] != "user":
            found.pop(0)
        return found

    def system(self, instructions: str) -> str:
        """The instructions, and what the summary remembers of the earlier conversation."""
        if not self.summary and not self.dropped:
            return instructions
        lines = [instructions.rstrip(), "", "Earlier in this conversation (summary):"]
        lines.append(self.summary or "(no summary yet)")
        if self.dropped:
            lines.append(f"({self.dropped} earlier messages could not be summarised.)")
        return "\n".join(lines)

    def with_turn(self, user: str, answer: str) -> History:
        turn = ({"role": "user", "content": user}, {"role": "assistant", "content": answer})
        return replace(self, messages=(*self.messages, *turn))

    def overflow(self) -> tuple[dict[str, str], ...]:
        """The messages older than the window: an even number, so the window starts with a
        user message."""
        extra = len(self.messages) - WINDOW
        if extra <= 0:
            return ()
        return self.messages[: extra + extra % 2]

    def folded(self, summary: str, count: int) -> History:
        """The first ``count`` messages gone into ``summary``."""
        return replace(self, summary=summary, messages=self.messages[count:])

    def bounded(self) -> History:
        """Past :data:`KEEP`, the oldest are dropped and counted."""
        extra = len(self.messages) - KEEP
        if extra <= 0:
            return self
        extra += extra % 2
        return replace(self, messages=self.messages[extra:], dropped=self.dropped + extra)


def new() -> History:
    return History(conversation_id="conv_" + uuid.uuid4().hex)


def path(home: Path, conversation_id: str) -> Path:
    if not ID.match(conversation_id):
        raise ValueError(f"{conversation_id!r} is not a conversation id")
    return home / FOLDER / f"{conversation_id}.json"


def exists(home: Path, conversation_id: str) -> bool:
    """A conversation of this key with that id is stored."""
    return bool(ID.match(conversation_id)) and path(home, conversation_id).is_file()


def ids(home: Path) -> list[str]:
    """Every conversation stored for this key."""
    return sorted(p.stem for p in (home / FOLDER).glob("*.json"))


def load(home: Path, conversation_id: str = "") -> History:
    """The conversation ``conversation_id`` of this key; a new one for ``""``."""
    if not conversation_id:
        return new()
    target = path(home, conversation_id)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return History(conversation_id=conversation_id)
    except (OSError, ValueError) as exc:
        raise OSError(f"the conversation in {target} cannot be read: {exc}") from exc
    messages = tuple(
        {"role": str(m["role"]), "content": str(m["content"])}
        for m in data.get("messages", [])
        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
    )
    return History(
        conversation_id=conversation_id,
        messages=messages,
        summary=str(data.get("summary") or ""),
        dropped=int(data.get("dropped") or 0),
    )


def save(home: Path, history: History) -> None:
    """Written whole, then moved into place: a crash leaves the old file, never half a new one."""
    target = path(home, history.conversation_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "version": VERSION,
        "conversation_id": history.conversation_id,
        "summary": history.summary,
        "dropped": history.dropped,
        "messages": list(history.messages),
    }
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".history.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle, ensure_ascii=False, indent=1)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
