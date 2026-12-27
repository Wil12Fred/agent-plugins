"""Codex permission dialogs are read from, and answered in, the worker's terminal."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import terminals

from codex_sessions import permissions, processes, transcripts

COMMAND = """Would you like to run the following command?
Environment: local
Reason: inspect the generated file
and compare its contents
$ git worktree add -b branch .work origin/main
  --no-checkout
› 1. Yes, proceed (y)
  2. No
Press enter to confirm or esc to cancel
"""
MCP = """Field 1/1
Allow the sessions MCP server to run tool "session_last"?
session: agent-sessions
› 1. Allow
  2. Cancel
enter to submit | esc to cancel
"""


def test_the_listing_call_keeps_a_long_command_and_reason() -> None:
    """Rule: approval shows the whole command and reason, not a clipped transcript summary."""
    call = permissions.on_screen(COMMAND)
    assert call is not None
    assert call["tool"] == "command"
    assert "git worktree add -b branch .work origin/main" in call["text"]
    assert "--no-checkout" in call["text"] and "Reason: inspect the generated file" in call["text"]


def test_mcp_permission_is_a_call_too() -> None:
    """Rule: an MCP approval is exposed as permission, while an unrelated menu is not."""
    call = permissions.on_screen(MCP)
    assert call is not None and call["tool"] == "session_last"
    assert permissions.on_screen("Update available\n› 1. Update now\n") is None


def test_a_quoted_dialog_above_the_composer_is_not_a_permission() -> None:
    """Rule: old transcript text is not a live prompt when the composer is below it."""
    quoted = COMMAND + "\n────────\n›"
    assert permissions.on_screen(quoted) is None


def test_the_last_quoted_dialog_is_the_one_that_is_offered() -> None:
    """Rule: an old quoted dialog must not replace the current command above the options."""
    old = COMMAND.replace("branch .work", "old .old")
    call = permissions._screen(old + "\n" + COMMAND)
    assert call is not None and call["complete"] is True
    assert "branch .work" in call["text"] and "old .old" not in call["text"]


def test_a_scrolled_command_is_reported_but_cannot_be_allowed() -> None:
    """Rule: options without the command header never present a partial command as complete."""
    shown = "› 1. Yes, proceed (y)\n  2. No\nPress enter to confirm or esc to cancel\n"
    call = permissions._screen(shown)
    assert call is not None and call["complete"] is False
    assert "not complete" in call["text"]


def test_answer_rechecks_the_dialog_before_typing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a changed dialog is refused, so option one cannot answer a different request."""
    session = SimpleNamespace(mtime=12.0)
    shown = [MCP]
    pressed: list[str] = []
    monkeypatch.setattr(transcripts, "find_session", lambda sid: session)
    monkeypatch.setattr(processes, "live_pid", lambda session: 7)
    monkeypatch.setattr(terminals, "screen", lambda pid: shown.pop(0))
    monkeypatch.setattr(terminals, "press", lambda pid, keys: pressed.append(keys) or (True, ""))
    old = permissions.on_screen(COMMAND)
    assert old is not None
    done, words = permissions.answer("sid", old["id"], True)
    assert not done and words.code == "codex.permission_gone" and pressed == []


def test_answer_allows_once_when_the_screen_still_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: allow is option one once, never the remember-for-later option."""
    session = SimpleNamespace(mtime=12.0)
    pressed: list[str] = []
    monkeypatch.setattr(transcripts, "find_session", lambda sid: session)
    monkeypatch.setattr(processes, "live_pid", lambda session: 7)
    monkeypatch.setattr(terminals, "screen", lambda pid: COMMAND)
    monkeypatch.setattr(terminals, "press", lambda pid, keys: pressed.append(keys) or (True, ""))
    call = permissions.on_screen(COMMAND)
    assert call is not None
    done, words = permissions.answer("sid", call["id"], True)
    assert done and words.code == "codex.permission_allowed" and pressed == ["1"]
