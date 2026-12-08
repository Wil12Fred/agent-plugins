"""Who is calling: a session's name, signed when the session manager launches it.

A tool that lets one session write to another has to know which session asks, and a name the
session states is a name any session can state. So the session manager signs it: at launch,
every MCP server the routes file lists under ``identify`` is given a header carrying the
session's name and an HMAC of it under a key kept on this machine. The server checks the
signature, and an unsigned or forged header is treated as no caller at all.

A session opened by hand carries no header. It is somebody at a keyboard, not a worker, and
what it may do without one is the server's decision (:mod:`agent_sessions.sessions_mcp`).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

HEADER = "X-Agent-Session"
KEY_FILE = "caller.key"


def key_path(state_file: Path) -> Path:
    """The key sits beside the session manager's state, so every process of this user finds it."""
    return state_file.parent / KEY_FILE


def key(path: Path, *, create: bool) -> bytes | None:
    """The machine's signing key; made (mode 0600) on first launch when ``create``."""
    try:
        found = path.read_bytes().strip()
        if found:
            return found
    except FileNotFoundError:
        pass
    if not create:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = secrets.token_hex(32).encode()
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another process made it first: use theirs
        return key(path, create=False)
    try:
        os.write(descriptor, fresh)
    except BaseException:
        os.close(descriptor)
        raise
    os.close(descriptor)
    return fresh


def _mac(secret: bytes, session: str) -> str:
    return hmac.new(secret, session.encode(), hashlib.sha256).hexdigest()


def sign(secret: bytes, session: str) -> str:
    """The header value for ``session``: ``<name>.<hmac>``."""
    return f"{session}.{_mac(secret, session)}"


def verify(secret: bytes | None, value: str | None) -> str | None:
    """The session a header value proves, or ``None``: missing, malformed or forged."""
    if not secret or not value or "." not in value:
        return None
    session, _, given = value.rpartition(".")
    if not session or not hmac.compare_digest(given, _mac(secret, session)):
        return None
    return session
