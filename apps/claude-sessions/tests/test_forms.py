"""A form of questions is read from the transcript and answered with keys."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import terminals

from claude_sessions import activity, forms, live, paths, transcripts

SEND_KEYS = live.send_keys
"""The real one: the fixture stands in for it."""
SID = "aaaaaaaa-1111-2222-3333-444444444444"
J = forms.STILL
D = forms.DOWN


def question(name: str, *labels: str, multi: bool = False, **more: Any) -> dict[str, Any]:
    options = [{"label": label, "description": f"about {label}", **more} for label in labels]
    return {"header": name, "question": f"{name}?", "multiSelect": multi, "options": options}


def call(*questions: dict[str, Any], key: str = "t1") -> dict[str, Any]:
    block = {
        "type": "tool_use",
        "id": key,
        "name": "AskUserQuestion",
        "input": {"questions": list(questions)},
    }
    return {"type": "assistant", "message": {"content": [block]}}


def result(answers: dict[str, str], key: str = "t1") -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": key, "content": "x"}
    return {
        "type": "user",
        "message": {"content": [block]},
        "toolUseResult": {"answers": answers},
    }


ONE, MANY = question("Color", "Red", "Blue"), question("Fruits", "Fig", "Kiwi", "Plum", multi=True)


class Screen:
    """A session that shows a form and takes it as answered after ``ends`` messages."""

    def __init__(self, path: Path, answers: dict[str, str], ends: int) -> None:
        self.path, self.answers, self.ends = path, answers, ends
        self.typed: list[str] = []
        self.state: dict[str, Any] = {"status": "waiting", "waitingFor": "input needed"}
        self.refuse_from = 99

    def show(self, *records: dict[str, Any]) -> None:
        with self.path.open("a") as handle:
            handle.writelines(json.dumps(r) + "\n" for r in records)

    def files(self) -> list[dict[str, Any]]:
        return [{"pid": 7, "sessionId": SID, **self.state}]

    def send(self, pid: int, text: str) -> tuple[bool, str]:
        if len(self.typed) >= self.refuse_from:
            return False, "no terminal"
        self.typed.append(text)
        if len(self.typed) == self.ends:
            self.state = {"status": "busy"}
            self.show(result(self.answers))
        return True, ""


@pytest.fixture
def screen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Screen:
    made = Screen(tmp_path / f"{SID}.jsonl", {"Color?": "Blue", "Fruits?": "Fig, Plum, mine"}, 3)
    monkeypatch.setattr(transcripts, "find_session", lambda sid: made.path)
    monkeypatch.setattr(live, "session_files", made.files)
    monkeypatch.setattr(live, "live_pid", lambda sid: 7)
    monkeypatch.setattr(live, "send_keys", made.send)
    for name, value in (("PAUSE", 0.0), ("PATIENCE", 0.05), ("STEP", 0.01)):
        monkeypatch.setattr(forms, name, value)
    return made


BOTH = [{"choices": [1], "text": ""}, {"choices": [2, 0], "text": "mine"}]


def test_the_open_form_is_in_what_the_session_is_doing(screen: Screen) -> None:
    """Rule: the app could only say "asks you something". Controls: one that was answered, one
    under a permission prompt, and one whose keys are not known are not offered."""
    screen.show(call(ONE, MANY))
    form = activity.activity(SID)["needs"]["form"]
    assert form["id"] == "t1" and [q["multi"] for q in form["questions"]] == [False, True]
    assert form["questions"][0]["options"][1] == {"label": "Blue", "description": "about Blue"}
    screen.state["waitingFor"] = "permission prompt"
    assert "form" not in activity.activity(SID)["needs"]
    screen.state["waitingFor"] = "input needed"
    screen.show(result({}))
    assert "form" not in activity.activity(SID)["needs"]
    screen.show(call(question("P", "a", "b", preview="box"), key="t2"))
    assert "form" not in activity.activity(SID)["needs"]


def test_a_form_not_written_down_yet_is_read_from_the_hook(screen: Screen) -> None:
    """Rule: Claude Code kept the open question in memory, so a transcript alone had none. Control:
    what the hook left of an answered one is not shown for the next thing the session asks."""
    screen.show({"type": "user", "message": {"content": "hi"}})
    assert "form" not in activity.activity(SID)["needs"]
    paths.FORMS.mkdir(parents=True)
    kept = {"id": "t1", "input": {"questions": [ONE, MANY]}}
    (paths.FORMS / f"{SID}.json").write_text(json.dumps(kept))
    assert activity.activity(SID)["needs"]["form"]["id"] == "t1"
    assert forms.answer(SID, "t1", BOTH)[0] is True
    screen.state = {"status": "waiting", "waitingFor": "input needed"}
    assert "form" not in activity.activity(SID)["needs"]


def test_each_question_is_one_message_and_the_last_submits(screen: Screen) -> None:
    """Rule: the digits of two choices go apart. Together they were taken as pasted text, and the
    question was sent as not answered."""
    screen.show(call(ONE, MANY))
    assert forms.answer(SID, "t1", BOTH)[:2] == (True, False)
    assert screen.typed == [forms.LEFT + J + D, f"1{J}3{J}" + D * 3 + "mine" + D, J]


@pytest.mark.parametrize(
    ("asked", "answer", "typed"),
    [
        (ONE, {"choices": [0]}, J),
        (ONE, {"text": "a\n\x1b[Bb "}, D * 2 + "a [Bb"),
        (MANY, {"choices": [1], "text": ""}, f"2{J}" + D * 4),
    ],
)
def test_a_form_of_one_question_needs_no_submit(
    screen: Screen, asked: dict[str, Any], answer: dict[str, Any], typed: str
) -> None:
    """Rule: its Enter already sends it; and no key can come in a person's words."""
    screen.ends = 1
    screen.show(call(asked))
    assert forms.answer(SID, "t1", [answer])[0] is True
    assert screen.typed == [typed]


@pytest.mark.parametrize(
    "answers",
    [
        None,
        [BOTH[0]],
        [{"choices": [2]}, BOTH[1]],
        [{"choices": [True]}, BOTH[1]],
        [{"choices": [0], "text": "and"}, BOTH[1]],
        [{"choices": [0, 1]}, BOTH[1]],
        [BOTH[0], {"choices": [], "text": " "}],
        [BOTH[0], {"choices": [], "text": "x" * 1001}],
    ],
)
def test_an_answer_that_does_not_fit_types_nothing(screen: Screen, answers: Any) -> None:
    screen.show(call(ONE, MANY))
    assert forms.answer(SID, "t1", answers)[:2] == (False, False)
    assert screen.typed == []


def test_a_form_that_is_gone_gets_no_key(screen: Screen, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: it may be answered in the terminal, before or half way: the rest of the keys would
    land in whatever is open by then."""
    screen.show(call(ONE, MANY))
    assert forms.answer(SID, "older", BOTH)[:2] == (False, False) and screen.typed == []

    def send(pid: int, text: str) -> tuple[bool, str]:
        screen.typed.append(text)
        screen.state = {"status": "idle"}
        return True, ""

    monkeypatch.setattr(live, "send_keys", send)
    assert forms.answer(SID, "t1", BOTH)[:2] == (False, True)
    assert len(screen.typed) == 1


def test_what_did_not_end_is_told_from_what_did_not_start(screen: Screen) -> None:
    screen.show(call(ONE, MANY))
    screen.refuse_from = 0
    assert forms.answer(SID, "t1", BOTH)[:2] == (False, False)
    screen.refuse_from = 1
    assert forms.answer(SID, "t1", BOTH)[:2] == (False, True)
    screen.typed, screen.refuse_from, screen.ends = [], 99, 99
    assert forms.answer(SID, "t1", BOTH)[:2] == (False, True)


def test_a_right_answer_is_never_doubted(screen: Screen) -> None:
    """Rule: a false warning makes a person doubt what is right. Both were seen: the request that
    follows repeats the result without the answers, and quotes are escaped among several."""
    said = 'say "hi"'
    screen.answers = {"Color?": "Blue", "Fruits?": 'Fig, Plum, "say \\"hi\\""'}
    screen.show(call(ONE, MANY))
    show = screen.show

    def twice(*records: dict[str, Any]) -> None:
        blobs = [{"type": "api-request-blob", "message": r["message"]} for r in records]
        show(*records, *blobs)

    screen.show = twice  # type: ignore[method-assign]
    answers = [BOTH[0], {"choices": [0, 2], "text": said}]
    words = forms.answer(SID, "t1", answers)[2]
    assert words.code == "claude.form_answered"  # type: ignore[attr-defined]


def test_one_recorded_otherwise_is_said(screen: Screen) -> None:
    """Rule: the keys cannot be seen landing, so what was written down is compared."""
    screen.answers = {"Color?": "Blue"}
    screen.show(call(ONE, MANY))
    answered, half, words = forms.answer(SID, "t1", BOTH)
    assert (answered, half, words.code) == (  # type: ignore[attr-defined]
        True,
        False,
        "claude.form_otherwise",
    )


def test_the_keys_reach_the_terminal_as_keys(
    screen: Screen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: an arrow is pressed, not written. Measured: typed as a message, every ESC was taken
    out and the session wrote down ``[D[D[D[B[A`` as the person's answer (2026-12-25). Through the
    terminals package itself, which the other tests stand in for."""
    given: list[str] = []

    class Host:
        name = "fake"

        def send_pieces(
            self, target: object, pieces: list[str], unsent: object
        ) -> tuple[bool, str]:
            given.append("".join(pieces))
            return screen.send(7, "".join(pieces))

    monkeypatch.setattr(terminals, "locate", lambda pid, hosts=None: (Host(), "t"))
    monkeypatch.setattr(live, "send_keys", SEND_KEYS)
    screen.show(call(ONE, MANY))
    assert forms.answer(SID, "t1", BOTH)[0] is True
    assert given[0] == forms.LEFT + J + D and given[-1] == J
    # Control: a message, typed as such, still has no ESC in it: there it would be a key.
    live.send_live(7, "uno \x1b[D dos")
    assert given[-1] == "uno [D dos"


RESUME = f"""  enter to select, said an older answer

{"─" * 80}
  This session is 3d 15h old and 941.2k tokens.

  Resuming the full session uses a lot of your usage limits. Resuming from a summary uses less.

  ❯ 1. Resume from summary (instant, recommended)
    2. Resume full session as-is
    3. Don't ask again

  enter to confirm · esc to cancel
"""


def test_the_menu_that_asks_how_to_resume_is_a_form(
    screen: Screen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a menu ending in "enter to confirm" is offered too. Seen (2026-12-31): a long session
    opened again waited at this one, and the app said a menu was open and not what it asked.
    Control: a screen with no menu offers none."""
    shown = [RESUME]
    monkeypatch.setattr(terminals, "screen", lambda pid: shown[0])
    screen.state["waitingFor"] = "dialog open"
    form = activity.activity(SID)["needs"]["form"]
    (asked,) = form["questions"]
    assert asked["question"].startswith("This session is 3d 15h old")
    assert [o["label"] for o in asked["options"]] == [
        "Resume from summary (instant, recommended)",
        "Resume full session as-is",
        "Don't ask again",
    ]
    screen.ends = 1
    assert forms.answer(SID, form["id"], [{"choices": [1], "text": ""}])[:2] == (True, False)
    assert screen.typed == [J + D]
    screen.state = {"status": "waiting", "waitingFor": "dialog open"}
    shown[0] = "  nothing to choose\n"
    assert "form" not in activity.activity(SID)["needs"]


@pytest.mark.parametrize(("chosen", "typed"), [(0, forms.UP), (1, ""), (2, D)])
def test_a_menu_is_answered_from_where_its_cursor_is(
    screen: Screen, monkeypatch: pytest.MonkeyPatch, chosen: int, typed: str
) -> None:
    """Rule: the arrows are counted from the row the cursor is on: counted from the first, a menu
    that starts at the choice in force would take another row than the person's."""
    moved = RESUME.replace("❯ 1.", "  1.").replace("  2. Resume", "❯ 2. Resume")
    monkeypatch.setattr(terminals, "screen", lambda pid: moved)
    screen.state["waitingFor"], screen.ends = "dialog open", 1
    form = forms.menu_on_screen(moved)
    assert form is not None
    assert forms.answer(SID, form["id"], [{"choices": [chosen], "text": ""}])[0] is True
    assert screen.typed == [J + typed]
