"""The permission mode is told, and changed only where it can be read back."""

from __future__ import annotations

import json
from typing import Any

import pytest
import terminals

from claude_sessions import live, modes

SID = "aaaaaaaa-1111-2222-3333-444444444444"
WORDS = {
    "manual": "⏸ manual mode on",
    "acceptEdits": "⏵⏵ accept edits on (shift+tab to cycle)",
    "plan": "⏸ plan mode on (shift+tab to cycle)",
    "auto": "⏵⏵ auto mode on (shift+tab to cycle)",
    "dontAsk": "⏵⏵ don't ask on (shift+tab to cycle)",
    "bypassPermissions": "⏵⏵ bypass permissions on (shift+tab to cycle)",
}
CYCLE = ["manual", "acceptEdits", "plan", "auto"]


class Pane:
    """A session's terminal, going through the modes as measured."""

    def __init__(self) -> None:
        self.now, self.cycle, self.keys = "manual", CYCLE, 0
        self.status, self.readable, self.working = "idle", True, False

    def screen(self, pid: int) -> str | None:
        line = "─" * 20
        more = " · esc to interrupt" if self.working else ""
        return f"{line}\n❯ a draft\n{line}\n  {WORDS[self.now]}{more}" if self.readable else None

    def press(self, pid: int, keys: str) -> tuple[bool, str]:
        assert keys == "\x1b[Z"  # nothing that could send the draft
        self.keys += 1
        at = self.cycle.index(self.now) + 1 if self.now in self.cycle else 0
        self.now = self.cycle[at % len(self.cycle)]
        return True, ""


@pytest.fixture
def pane(monkeypatch: pytest.MonkeyPatch) -> Pane:
    made = Pane()
    monkeypatch.setattr(terminals, "screen", made.screen)
    monkeypatch.setattr(terminals, "press", made.press)
    file: Any = lambda: [{"pid": 7, "sessionId": SID, "status": made.status}]  # noqa: E731
    monkeypatch.setattr(live, "session_files", file)
    monkeypatch.setattr(live, "agents", list)  # as when `claude agents` fails
    monkeypatch.setattr(modes, "PATIENCE", 0.05)
    monkeypatch.setattr(modes, "STEP", 0.001)
    return made


@pytest.mark.parametrize("start", [*CYCLE, "dontAsk", "bypassPermissions"])
@pytest.mark.parametrize("wanted", CYCLE)
def test_it_ends_in_the_mode_asked(pane: Pane, start: str, wanted: str) -> None:
    pane.now = start
    if start == "bypassPermissions":
        pane.cycle = ["manual", "acceptEdits", "plan", "bypassPermissions", "auto"]
    assert modes.change(SID, wanted)[:2] == (True, wanted)
    assert pane.now == wanted


@pytest.mark.parametrize("wanted", ["dontAsk", "bypassPermissions", "", "x"])
def test_the_ones_that_ask_nobody_are_never_set_nor_offered(pane: Pane, wanted: str) -> None:
    assert modes.change(SID, wanted)[0] is False and pane.keys == 0
    pane.now = "dontAsk"
    assert modes.mode(7, []) == {"now": "dontAsk", "offered": CYCLE}


def test_nothing_is_pressed_when_it_cannot_be_checked_or_could_act(pane: Pane) -> None:
    """Rule: at work, a mode gone through would let it act; over a prompt, a key answers it; and
    a terminal that cannot be read would leave it in a mode nobody knows."""
    for pane.status, pane.readable in (("busy", True), ("waiting", True), ("idle", False)):
        assert modes.change(SID, "plan")[0] is False
    assert pane.keys == 0
    assert modes.change("another", "plan")[0] is False


def test_either_sign_of_a_turn_is_enough_and_it_is_looked_at_before_each_key(pane: Pane) -> None:
    """Rule: a change went through while a turn ran, because the one sign that was asked said
    nothing. Control: a command left in the background is not a turn."""
    pane.working = True
    assert modes.change(SID, "plan")[0] is False and pane.keys == 0
    pane.working, pane.status = False, "shell"
    assert modes.change(SID, "acceptEdits")[0] is True
    press = pane.press

    def starts(pid: int, keys: str) -> tuple[bool, str]:
        pane.status = "busy"  # somebody sent a prompt meanwhile
        return press(pid, keys)

    terminals.press, kept = starts, terminals.press
    try:
        assert modes.change(SID, "manual")[:2] == (False, "plan")
    finally:
        terminals.press = kept


def test_one_it_does_not_have_leaves_it_as_it_was(pane: Pane) -> None:
    pane.cycle = ["manual", "acceptEdits", "plan"]
    assert modes.change(SID, "auto")[:2] == (False, "manual")


def test_where_the_screen_cannot_be_read_the_last_prompt_says_it(pane: Pane) -> None:
    pane.readable = False
    lines = [json.dumps({"type": "user", "permissionMode": m}) for m in ("plan", "default")]
    assert modes.mode(7, lines) == {"now": "manual", "offered": [], "why": modes.UNREAD}
    assert modes.mode(7, []) is None
