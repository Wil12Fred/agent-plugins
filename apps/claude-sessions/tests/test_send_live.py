"""What is typed into the terminal of an open session."""

from __future__ import annotations

from typing import Any

import pytest
import terminals

from claude_sessions import live


def test_a_message_typed_into_a_session_keeps_its_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: Alt+Enter goes between the lines, where an Enter would send the first one alone.
    Collapsed to one line, a list written from the app reached the session as a run-on line
    (2026-12-24)."""
    given: list[tuple[str, dict[str, Any]]] = []

    def send(pid: int, message: str, **keys: Any) -> tuple[bool, str]:
        given.append((message, keys))
        return True, ""

    monkeypatch.setattr(terminals, "send", send)
    live.send_live(7, "uno\n  - dos")
    assert given == [("uno\n  - dos", {"dry_run": False, "newline": "\x1b\r"})]
    assert terminals.pieces("uno\n  - dos", live.NEWLINE) == ["uno", "\x1b\r", "  - dos"]
