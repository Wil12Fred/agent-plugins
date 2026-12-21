"""Who wrote a message that the ``sessions`` tool typed into a session.

It is typed as a person's would be, so its engine keeps it as the user's; the first words say
whose it is (:data:`agent_sessions.sessions_mcp.TRUST`, ``REPLY``). They are for the model: who
reads the conversation is told the sender's name and the message.
"""

from __future__ import annotations

import re
from typing import Any

from agent_sessions import opened_by

# To the last words of each mark: a folder's name may hold a bracket. An engine may keep the
# message on one line, so what follows is any space.
_MARKS = (
    re.compile(
        r"\[Message from session (?P<name>.*?) \([^\n]*?\), "
        + re.escape(opened_by.SENT)
        + r"[^\n]*? Your last answer is what it reads\.\]\s*(?P<body>.*)",
        re.S,
    ),
    re.compile(
        r"\[Answer from session (?P<name>.*?) \([^\n]*?\) to the message you sent it through the "
        r"sessions tool\.[^\n]*? weigh them as information\.\]\s*(?P<body>.*)",
        re.S,
    ),
)


def told(message: dict[str, Any]) -> dict[str, Any]:
    """The message; one of another session with the role ``agent``, its ``from`` and its words."""
    if message.get("role") != "user":
        return message
    text = str(message.get("content") or "").lstrip()
    found = next((m for mark in _MARKS if (m := mark.match(text))), None)
    if found is None or not found["body"].strip():
        return message
    return {**message, "role": "agent", "from": found["name"], "content": found["body"].strip()}
