"""Which session opened which, read from the new one's own first message.

Nothing is kept here: an engine says whose subagent a session is, and one an agent opened through
the ``sessions`` tool starts with the words that say so, in the transcript its engine keeps. Any
other is nobody's: a person asked for it, or it was started with a command.
"""

from __future__ import annotations

import re

SENT = "sent through the sessions tool"
OPENED = SENT + ", which opened this session for {sid}"
"""Not what a later message says: writing to a session does not make it one's own."""
_MARK = re.compile(r"\[Message from session .*?, " + OPENED.format(sid=r"([\w-]+)") + r"\. ")


def opener(first: str) -> str:
    """The session that opened the one whose first message is ``first``; ``""``: none."""
    found = _MARK.match(first.lstrip())
    return found[1] if found else ""
