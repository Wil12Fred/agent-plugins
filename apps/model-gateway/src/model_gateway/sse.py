"""Server-sent events: :mod:`opscore.sse`, under its old name here.

The framing moved to ``opscore`` when other products began to speak it (a client of this
gateway, a channel that streams answers the same way): one copy, one framing.
"""

from __future__ import annotations

from opscore.sse import encode, event, heartbeat, parse

__all__ = ["encode", "event", "heartbeat", "parse"]
