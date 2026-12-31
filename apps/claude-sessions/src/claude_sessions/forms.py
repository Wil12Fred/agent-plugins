"""The questions a session asks with a form (``AskUserQuestion``): read, and answered.

Claude Code writes the call to the transcript when something else happens in the session, which may
be only once it is answered. So it is read first from where a hook (a plugin of this repository)
keeps it, and from the transcript for a session without that hook.

Answered as a person would, with keys typed in its terminal. Each question is one message and the
Enter after it, which is all that every terminal can be given. Measured with Claude Code 2.1.346 and
2.1.351:

* a list starts at its first row; after the options comes a row for the person's own words, and
  in a question of several choices one more, ``Next`` or ``Submit``. Enter takes a row;
* a digit ticks a choice, but two in a row are taken as pasted text and tick nothing: an arrow
  down and one up go between them, and also where a question needs no key at all;
* a form of more than one question ends at ``Submit answers``, its first row;
* words longer than :data:`MOST_WORDS` were not tried.

A menu Claude Code draws itself (a model switch, how to resume a long session) is no call and is
written nowhere: it is read off the screen (:func:`menu_on_screen`) and shown as a form of one
question; its last row, when it is for one's own words ("Type something else"), is the form's row of
words, typed into as a form's is. Its answer is the arrows to the row, from the one its cursor is on
(it may start at the choice in force), and the Enter; it was taken once the menu is gone from the
screen.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Sequence
from typing import Any

import terminals
from opscore.said import Said, said

from claude_sessions import live, paths, transcripts

TOOL = "AskUserQuestion"
DOWN, UP, LEFT = "\x1b[B", "\x1b[A", "\x1b[D"
STILL = DOWN + UP
"""Keys that leave the list where it was."""
MOST_OPTIONS, MOST_WORDS = 8, 1000
PAUSE, PATIENCE, STEP = 1.0, 10.0, 0.25
"""Seconds for the form to show the next question, until it must have gone, and between looks."""


MENU = "menu-"
"""The id of a menu read off the screen begins so; a form's is its call's, ``toolu_…``."""
FOOTER = re.compile(r"\benter to (?:select|confirm)\b", re.IGNORECASE)
"""``confirm`` ends the menu that asks how to resume a long session (2026-12-31)."""
ROW = re.compile(r"^\s*(?:[❯›>]\s*)?(\d{1,2})\.\s+(\S.*?)\s*$")
OWN = re.compile(r"^(type something|something else|other)\b", re.IGNORECASE)
"""A menu's row for one's own words."""
MOST_WORDS_LINES = 8
"""How far above its rows a menu's words and heading are looked for, up to its rule."""
EDGE = re.compile(r"^[\s─━═\-]*$")


def menu_on_screen(shown: str | None) -> dict[str, Any] | None:
    """The menu Claude Code draws on ``shown``, as a form of one question, or ``None``.

    The last ``enter to select`` or ``enter to confirm`` line ends it; above it, rows numbered from
    1, each maybe followed by lines that say more of it; above those, its words (a ``│`` before each
    is the box it is drawn in) and, first, its heading (``Ask · Model switch``) up to a rule or an
    empty line.
    ``at``: the row its cursor is on."""
    lines = (shown or "").splitlines()
    end = next((i for i in range(len(lines) - 1, -1, -1) if FOOTER.search(lines[i])), None)
    if end is None:
        return None
    rows: list[dict[str, str]] = []
    at = end - 1
    told: list[str] = []
    while at >= 0:
        line = lines[at]
        found = ROW.match(line)
        if found:
            rows.insert(
                0,
                {
                    "n": found.group(1),
                    "label": found.group(2),
                    "description": " ".join(reversed(told)),
                    "on": "yes" if line.lstrip()[0] in "❯›>" else "",
                },
            )
            told = []
        elif not rows and not told and EDGE.match(line):
            pass  # an empty line or a rule between the rows and the footer
        elif (
            line.strip()
            and line.startswith((" " * 4, "\t"))
            and not line.lstrip().startswith("│")
        ):
            told.append(line.strip())
        else:
            break
        at -= 1
    if (
        not rows
        or [r["n"] for r in rows] != [str(n + 1) for n in range(len(rows))]
        or len(rows) > MOST_OPTIONS
    ):
        return None
    at_row = next((i for i, r in enumerate(rows) if r["on"]), None)
    if at_row is None:
        return None  # the arrows are counted from the cursor: with none seen, any row is a guess
    words: list[str] = [*reversed(told)]
    heading = ""
    top = max(-1, at - MOST_WORDS_LINES)
    while at > top and not (lines[at].strip() and EDGE.match(lines[at])):
        text = lines[at].strip().lstrip("│").strip()
        if text:
            words.insert(0, text)
        at -= 1
    if words and "·" in words[0] and len(words) > 1:
        heading = words.pop(0).split("·", 1)[1].strip() or words[0]
    question = " ".join(words)
    # Its last row may be one's own words ("Type something else"), drawn as a form's: the row of
    # words, not a choice, and typed into as a form's is.
    own = len(rows) > 1 and OWN.match(rows[-1]["label"]) is not None
    options = [
        {"label": r["label"], "description": r["description"]} for r in rows[: -1 if own else None]
    ]
    key = json.dumps([heading, question, options], ensure_ascii=False).encode()
    return {
        "id": MENU + hashlib.sha256(key).hexdigest()[:12],
        "questions": [
            {
                "header": heading,
                "question": question,
                "multi": False,
                "options": options,
                "other": own,
                "at": at_row,
            }
        ],
    }


def _form(call: dict[str, Any]) -> dict[str, Any] | None:
    """What a call asks, or ``None`` when it is not a form whose keys are known."""
    given = call.get("input")
    asked = given.get("questions") if isinstance(given, dict) else None
    questions = []
    for one in asked if isinstance(asked, list) else []:
        options = one.get("options") if isinstance(one, dict) else None
        if not isinstance(options, list) or not 0 < len(options) <= MOST_OPTIONS:
            return None
        # A preview is drawn beside the list, which was not measured.
        if any(not isinstance(o, dict) or not o.get("label") or o.get("preview") for o in options):
            return None
        questions.append(
            {
                "header": str(one.get("header") or ""),
                "question": str(one.get("question") or ""),
                "multi": bool(one.get("multiSelect")),
                "options": [
                    {"label": str(o["label"]), "description": str(o.get("description") or "")}
                    for o in options
                ],
            }
        )
    return {"id": str(call.get("id") or ""), "questions": questions} if questions else None


def _read(lines: Sequence[str]) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """The form nobody answered yet, and what was answered to the others, by the call's id."""
    last: dict[str, Any] | None = None
    ended: dict[str, dict[str, Any]] = {}
    for line in lines:
        if '"tool_use' not in line and '"tool_result"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("isSidechain"):
            continue
        if record.get("type") not in ("user", "assistant"):
            continue  # an `api-request-blob` repeats a result, and leaves out what was answered
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == TOOL:
                last = block
            elif block.get("type") == "tool_result":
                result = record.get("toolUseResult")
                answers = result.get("answers") if isinstance(result, dict) else None
                ended[str(block.get("tool_use_id"))] = answers if isinstance(answers, dict) else {}
    return (_form(last) if last and str(last.get("id")) not in ended else None), ended


def _kept(sid: str) -> dict[str, Any] | None:
    """The call the hook kept for this session."""
    try:
        call = json.loads((paths.FORMS / f"{sid}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return call if isinstance(call, dict) and call.get("id") else None


def pending(sid: str, lines: Sequence[str]) -> dict[str, Any] | None:
    """``{id, questions: [{header, question, multi, options: [{label, description}]}]}``: the form
    that a session has open, given the end of its transcript."""
    written, ended = _read(lines)
    call = _kept(sid)
    return _form(call) if call and str(call["id"]) not in ended else written


def on_screen(sid: str, file: dict[str, Any] | None) -> dict[str, Any] | None:
    """The menu the session ``sid`` shows, when it waits on what is no form or permission."""
    needs = live.needs(file) if file else None
    pid = file.get("pid") if file else None
    if not needs or not needs["open"] or needs["kind"] not in ("answer", "dialog") or not pid:
        return None
    return menu_on_screen(terminals.screen(int(pid)))


def _open(sid: str) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """The form on the session's screen now, and the answered ones; a menu Claude Code draws, when
    there is no form."""
    path = transcripts.find_session(sid)
    lines = transcripts.tail(path) if path else []
    form, ended = pending(sid, lines), _read(lines)[1]
    file = next((d for d in live.session_files() if d.get("sessionId") == sid), None)
    needs = live.needs(file) if file else None
    shown = needs is not None and needs["open"] and needs["kind"] == "answer"
    if form is None or not shown:
        menu = on_screen(sid, file)
        return menu, ended
    return form, ended


def _to(at: int, row: int) -> str:
    """The arrows from the row ``at`` to ``row``."""
    return DOWN * (row - at) if row >= at else UP * (at - row)


def _keys(question: dict[str, Any], answer: Any) -> str | None:
    """What to type before the Enter that ends a question; ``None``: the answer does not fit it."""
    if not isinstance(answer, dict):
        return None
    chosen, words = answer.get("choices") or [], answer.get("text") or ""
    if not isinstance(chosen, list) or not isinstance(words, str):
        return None
    # A control character would be a key, and a line break an Enter.
    words = "".join(c for c in " ".join(words.split()) if c.isprintable() or c == "\u200d")
    count = len(question["options"])
    if any(type(c) is not int or not 0 <= c < count for c in chosen) or len(words) > MOST_WORDS:
        return None
    chosen = sorted(set(chosen))
    at = question.get("at", 0)  # a form's cursor starts at its first row
    if question.get("other") is False:  # a menu: its rows, and no words of one's own
        return STILL + _to(at, chosen[0]) if len(chosen) == 1 and not words else None
    if not question["multi"]:
        if len(chosen) + bool(words) != 1:
            return None
        return _to(at, count) + words if words else STILL + _to(at, chosen[0])
    if not chosen and not words:
        return None
    ticks = "".join(f"{c + 1}{STILL}" for c in chosen)
    return ticks + DOWN * count + (words + DOWN if words else DOWN)


def _as_meant(form: dict[str, Any], answers: list[Any], recorded: dict[str, Any]) -> bool:
    """Whether what the program wrote down holds everything that was answered."""
    for question, answer in zip(form["questions"], answers, strict=True):
        got = str(recorded.get(question["question"]) or "")
        labels = [question["options"][c]["label"] for c in answer.get("choices") or []]
        words = " ".join(str(answer.get("text") or "").split())
        # Of several, one with quotes in it is written as JSON writes it.
        if not got or any(
            part not in got and json.dumps(part, ensure_ascii=False)[1:-1] not in got
            for part in [*labels, words]
        ):
            return False
    return True


def answer(sid: str, form_id: str, answers: Any) -> tuple[bool, bool, str]:
    """Answer the form ``form_id`` of the session ``sid``: ``(answered, half, words)``.

    ``answers``: ``{choices: [index], text}`` for each question, in order. ``answered`` only once
    the program wrote the answers down. ``half``: keys went in and the form did not end, so a
    person has to finish it in the terminal. The form is looked at again before every key: it may
    have been answered there meanwhile, and what is typed next would land in something else.
    """
    gone = Said("That question is not open any more.", "claude.form_gone")
    form, _ = _open(sid)
    if form is None or form["id"] != form_id:
        return False, False, gone
    questions = form["questions"]
    fits = isinstance(answers, list) and len(answers) == len(questions)
    keys = [_keys(q, a) for q, a in zip(questions, answers, strict=True)] if fits else [None]
    if None in keys:
        return False, False, Said("The answers do not fit the questions.", "claude.form_unfit")
    typed = [str(k) for k in keys]
    if len(questions) > 1:
        typed[0] = LEFT * (len(questions) - 1) + typed[0]  # somebody may have looked ahead
        typed.append(STILL)
    pid = live.live_pid(sid)
    if not pid:
        return False, False, gone
    for done, text in enumerate(typed):
        if done:
            time.sleep(PAUSE)
            now, ended = _open(sid)
            if form_id in ended:
                break
            if now is None or now["id"] != form_id:
                return False, True, _half()
        ok, why = live.send_keys(pid, text)
        if not ok:
            if done:
                return False, True, _half()
            return (
                False,
                False,
                said("could not type into the live session: {info}", "claude.not_typed", info=why),
            )
    started = time.monotonic()
    while form_id.startswith(MENU) and time.monotonic() - started < PATIENCE:
        now, _ = _open(sid)
        if now is None or now["id"] != form_id:
            return True, False, Said("Chosen.", "claude.menu_chosen")
        time.sleep(STEP)
    while not form_id.startswith(MENU) and time.monotonic() - started < PATIENCE:
        _, ended = _open(sid)
        if form_id in ended:
            if _as_meant(form, answers, ended[form_id]):
                return True, False, Said("Answered.", "claude.form_answered")
            return (
                True,
                False,
                Said(
                    "It was answered, but not as you chose: look at what the session understood.",
                    "claude.form_otherwise",
                ),
            )
        time.sleep(STEP)
    return False, True, _half()


def _half() -> Said:
    return Said(
        "The answers were typed, but the form did not end: finish it in its terminal.",
        "claude.form_half",
    )
