"""A menu Claude Code draws itself is read off the screen, offered as a form, answered with keys."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import terminals

from claude_sessions import activity, forms, live, transcripts

SID = "bbbbbbbb-1111-2222-3333-444444444444"
RULE = "─" * 60
MENU = f"""{RULE}
  Ask · Model switch

  │ The model's safeguards flagged this message. Switch to the other model and keep going?
  ❯ 1. Switch automatically
       Continue on the other model now, and switch without asking from now on
    2. Stay on this model
       Stop here without switching, and ask me each time
    3. Type something else

  ↑/↓ to navigate · enter to select · esc to cancel

✻ Waiting for API response
"""
GONE = f"{RULE}\n● Switched.\n"
CLOSED = MENU.replace("    3. Type something else\n", "")
"""The same menu without a row for one's own words."""


def test_a_menu_on_the_screen_is_one_question_with_no_words_of_ones_own() -> None:
    """Rule: the app said "asks you something: answer it in its terminal" for a model-switch menu,
    which is in no transcript. Read off the screen: heading, words, rows and what each says; its
    row for one's own words is the form's row of words, as the Claude app draws it. Control: a menu
    without that row takes no words."""
    form = forms.menu_on_screen(MENU)
    assert form is not None and form["id"].startswith(forms.MENU)
    [asked] = form["questions"]
    assert asked["header"] == "Model switch" and asked["question"].startswith("The model's")
    assert asked["multi"] is False and asked["other"] is True
    assert [o["label"] for o in asked["options"]] == ["Switch automatically", "Stay on this model"]
    assert asked["options"][1]["description"] == "Stop here without switching, and ask me each time"
    closed = forms.menu_on_screen(CLOSED)
    assert closed is not None and closed["questions"][0]["other"] is False
    assert len(closed["questions"][0]["options"]) == 2
    assert forms.menu_on_screen(MENU)["id"] == form["id"]  # the same menu, the same id


@pytest.mark.parametrize(
    "shown",
    [
        "",
        None,
        GONE,
        "1. a list in an answer\n2. is no menu\n",  # numbered, but nothing selects it
        MENU.replace("❯ 1.", "❯ 2.", 1),  # rows that do not start at 1
        MENU.replace("❯ 1.", "  1.", 1),  # no cursor: the arrows would start at a guess
    ],
)
def test_what_is_no_menu_is_not_offered(shown: str | None) -> None:
    """Control: words, a numbered list in an answer and broken rows are no menu."""
    assert forms.menu_on_screen(shown) is None


class Session:
    """A session waiting on a menu, which goes once a row is chosen."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.write_text("")
        self.shown = MENU
        self.typed: list[str] = []
        self.state: dict[str, Any] = {"status": "waiting", "waitingFor": "input needed"}

    def files(self) -> list[dict[str, Any]]:
        return [{"pid": 7, "sessionId": SID, **self.state}]

    def send(self, pid: int, text: str) -> tuple[bool, str]:
        self.typed.append(text)
        self.shown, self.state = GONE, {"status": "busy"}
        return True, ""


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Session:
    made = Session(tmp_path / f"{SID}.jsonl")
    monkeypatch.setattr(transcripts, "find_session", lambda sid: made.path)
    monkeypatch.setattr(live, "session_files", made.files)
    monkeypatch.setattr(live, "live_pid", lambda sid: 7)
    monkeypatch.setattr(live, "send_keys", made.send)
    monkeypatch.setattr(terminals, "screen", lambda pid, hosts=None: made.shown)
    for name, value in (("PAUSE", 0.0), ("PATIENCE", 0.05), ("STEP", 0.01)):
        monkeypatch.setattr(forms, name, value)
    return made


def test_the_menu_is_in_what_the_session_needs_and_is_answered_by_its_row(session: Session) -> None:
    """Rule: the menu is the session's open form; a row is the arrows down to it and the Enter, and
    it was chosen once the menu is gone. Control: under a permission prompt nothing is read off
    the screen."""
    form = activity.activity(SID)["needs"]["form"]
    assert form["questions"][0]["header"] == "Model switch"
    assert forms.answer(SID, form["id"], [{"choices": [0, 1], "text": ""}])[0] is False
    assert session.typed == []
    done, half, words = forms.answer(SID, form["id"], [{"choices": [1], "text": ""}])
    assert (done, half, str(words)) == (True, False, "Chosen.")
    assert session.typed == [forms.STILL + forms.DOWN]
    session.shown, session.state = MENU, {"status": "waiting", "waitingFor": "permission prompt"}
    assert "form" not in (activity.activity(SID)["needs"] or {})


def test_a_menu_that_stays_was_not_chosen(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: keys that went in and left the menu there are a half answer, to finish in the
    terminal, never "Chosen"."""
    monkeypatch.setattr(live, "send_keys", lambda pid, text: (True, ""))
    form = activity.activity(SID)["needs"]["form"]
    done, half, _ = forms.answer(SID, form["id"], [{"choices": [1], "text": ""}])
    assert (done, half) == (False, True)


def test_words_go_to_the_row_for_them_and_a_menu_without_it_takes_none(session: Session) -> None:
    """Rule: one's own words are typed at the row after the choices, as a form's are. Control: a
    menu with no such row refuses them and types nothing."""
    form = activity.activity(SID)["needs"]["form"]
    assert forms.answer(SID, form["id"], [{"choices": [], "text": "keep going"}])[0] is True
    assert session.typed == [forms.DOWN * 2 + "keep going"]
    session.shown, session.typed = CLOSED, []
    session.state = {"status": "waiting", "waitingFor": "input needed"}
    closed = activity.activity(SID)["needs"]["form"]
    assert forms.answer(SID, closed["id"], [{"choices": [], "text": "keep going"}])[0] is False
    assert session.typed == []
