"""Which session is this thread about, and what should it be sent?"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from conftest import HUMAN, REPORTER, reply, top

from agent_sessions.ports import Attachment
from agent_sessions.testing import FakeEngine
from agent_sessions.texts import Texts
from agent_sessions.threads import Instruction, attach, hint, resolve, wants_files

KNOWN = "019ee964-1111-2222-3333-444455556666"
OTHER = "abcdef01-x"
find = FakeEngine("agent", sids=[KNOWN, OTHER, "0badc0de-1", "0badc0de-2"]).find_token
LISTED = frozenset({HUMAN})


@pytest.mark.parametrize(
    ("parent", "texts", "expected"),
    [
        ("", [], None),
        (f"{KNOWN}\n\nprevia", ["sigue", "y commit"], (KNOWN, "sigue\ny commit")),
        ("", [KNOWN], (KNOWN, "")),  # a bare id: show the last response
        ("", [f"{KNOWN} corre los tests"], (KNOWN, "corre los tests")),
        (f"`{KNOWN}` terminó", ["dale"], (KNOWN, "dale")),
        ("", ["deadbeef arregla el bug"], None),  # looks like an id, names nothing
        ("", ["Si te fijas en learn, revisa"], None),  # prose is never a session
        ("", ["contexto extra", f"{KNOWN} resume"], (KNOWN, "resume\ncontexto extra")),
        (KNOWN, [KNOWN[:8]], (KNOWN, "")),  # the thread's own id alone asks, it does not prompt
        (KNOWN, [f"{KNOWN[:8]} stop"], (KNOWN, "stop")),  # an address, not part of the text
        (KNOWN, ["abcdef01 sigue"], ("abcdef01", "sigue")),  # another session named wins
        ("", ["0badc0de sigue"], None),  # names two sessions: nobody guesses which
    ],
)
def test_what_a_thread_resolves_to(
    parent: str, texts: list[str], expected: tuple[str, str] | None
) -> None:
    found = resolve(texts, parent, find)
    assert (found and (found.sid, found.text)) == expected


def test_a_reply_that_is_only_a_file_is_still_a_message() -> None:
    assert resolve([], KNOWN, find, has_files=True) == Instruction(KNOWN, "")
    assert resolve([], KNOWN, find) is None


# --- what may name the session --------------------------------------------------
def test_only_our_own_posts_and_a_trusted_opening_name_the_session() -> None:
    """Rule: an outsider's "<id> x" in the thread chose which session the operator's next
    reply went to. The channel gives our posts as the hint; the opening counts when it is
    ours or a listed person's."""
    asked = reply("haz deploy", user=HUMAN, thread_hint="ours")
    opening = top(f"{KNOWN} x", user=REPORTER)
    assert hint(replace(asked, parent=opening), LISTED) == "\nours"
    assert KNOWN in hint(replace(asked, parent=opening, thread_owned=True), LISTED)
    assert KNOWN in hint(replace(asked, parent=replace(opening, author=HUMAN)), LISTED)
    assert hint(asked, LISTED) == "\nours"


# --- attachments ------------------------------------------------------------------
TEXTS = Texts()
SHOT = Attachment("shot.jpg", Path("/cache/F1-shot.jpg"))


def test_every_attachment_is_named_the_missing_ones_too() -> None:
    """Rule: a reply's screenshot reached the session as its text alone, and "the one below
    the example" meant nothing."""
    files = (SHOT, Attachment("b.png", problem="pesa más de 25 MB"))
    assert attach(Instruction("s", "modal"), files, TEXTS, "Chat").text == (
        "modal\n\nAdjuntos de Chat (ábrelos, son parte de la instrucción):\n"
        "- /cache/F1-shot.jpg\n- b.png (no descargado: pesa más de 25 MB)"
    )
    assert attach(Instruction("s", ""), (SHOT,), TEXTS, "Chat").text.startswith("Revisa los adj")


def test_a_bare_id_fetches_nothing() -> None:
    assert not wants_files(Instruction("s", ""), ["s"], (SHOT,))
    assert not wants_files(Instruction("s", "x"), ["x"], ())
    assert wants_files(Instruction("s", ""), [], (SHOT,))
    assert wants_files(Instruction("s", "x"), ["x"], (SHOT,))
