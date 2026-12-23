"""``bookkit mcp``: the tools over a books root, rehearsing writes unless confirmed."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bookkit import mcp_server

EXERCISE = {
    "type": "choice",
    "level": "beginner",
    "concept": "equivalent-fractions",
    "prompt": "Which fraction equals 1/2?",
    "options": [{"id": "a", "text": "2/4"}, {"id": "b", "text": "2/3"}],
    "answer": "a",
    "hint": "Multiply the top and the bottom by the same number.",
    "solution": "1/2 = 2/4: both were multiplied by 2.",
}


def call(root: Path, name: str, **arguments: Any) -> tuple[dict[str, Any], bool]:
    payload, is_error = mcp_server.call(name, arguments, root)
    return json.loads(payload), is_error


def test_the_tools_are_the_ones_the_spec_names() -> None:
    """Rule: the server exposes exactly the thirteen tools of the README."""
    assert [t["name"] for t in mcp_server.TOOLS] == [
        "book_outline",
        "book_section_get",
        "book_section_add",
        "book_exercise_add",
        "book_concept_add",
        "book_check",
        "book_export",
        "book_spoken",
        "book_audiences",
        "book_library",
        "book_search",
        "book_entity",
        "book_facts",
    ]
    assert mcp_server.build_server(Path(".")) is not None


def test_an_exercise_round_trips(copy_book: Callable[[str], Path]) -> None:
    """Acceptance 4: book_exercise_add (confirmed), then book_check passes, and the outline
    and the section show the new exercise."""
    root = copy_book("good").parent
    added, is_error = call(
        root,
        "book_exercise_add",
        book="good",
        section="02-fractions.md#2.1",
        exercise=EXERCISE,
        confirm=True,
    )
    assert not is_error and added["data"]["written"] is True
    checked, _ = call(root, "book_check", book="good")
    assert checked["data"]["ok"] is True, checked
    outline, _ = call(root, "book_outline", book="good")
    assert {"kind": "exercise", "id": "ex-2-1-1", "locator": "02-fractions.md#2.1"} in outline[
        "data"
    ]["blocks"]
    section, _ = call(root, "book_section_get", book="good", locator="02-fractions.md#2.1")
    assert [b["id"] for b in section["data"]["blocks"]] == ["ex-equivalent-short", "ex-2-1-1"]
    assert section["data"]["hints"] == {
        "es": "Multiplicar arriba y abajo por lo mismo no cambia la fracción."
    }


def test_a_write_rehearses_unless_confirmed(copy_book: Callable[[str], Path]) -> None:
    """Rule: without ``confirm`` the call says what it would write and writes nothing."""
    book = copy_book("good")
    before = (book / "02-fractions.md").read_text()
    rehearsed, is_error = call(
        book.parent,
        "book_exercise_add",
        book="good",
        section="02-fractions.md#2.1",
        exercise=EXERCISE,
    )
    assert not is_error
    assert rehearsed["data"]["written"] is False
    assert rehearsed["data"]["files"] == ["02-fractions.md"]
    assert (book / "02-fractions.md").read_text() == before


def test_refusals_are_error_payloads(copy_book: Callable[[str], Path]) -> None:
    """Rule: a bad exercise, a missing section, a book outside the root and an unknown tool
    each come back as ``ok: false`` with what went wrong, never as a traceback."""
    root = copy_book("good").parent
    bad, is_error = call(
        root,
        "book_exercise_add",
        book="good",
        section="02-fractions.md#2.1",
        exercise={**EXERCISE, "answer": "z"},
        confirm=True,
    )
    assert is_error and bad["error"] == "BookProblems"
    assert [p["rule"] for p in bad["problems"]] == ["block-answer"]
    for name, arguments in (
        ("book_section_get", {"book": "good", "locator": "01-numbers.md#9"}),
        ("book_check", {"book": "../good"}),
        ("book_check", {"book": "missing"}),
        ("book_nothing", {}),
    ):
        payload, is_error = call(root, name, **arguments)
        assert is_error and payload["ok"] is False, name


def test_the_outline_lists_books_and_reads_a_translation(copy_book: Callable[[str], Path]) -> None:
    """Rule: without a book the outline names the books under the root; ``language`` reads a
    section of a translation."""
    root = copy_book("good").parent
    copy_book("bad-exercise")
    books, _ = call(root, "book_outline")
    assert books["data"] == {"books": ["bad-exercise", "good"]}
    section, _ = call(
        root, "book_section_get", book="good", locator="01-numbers.md#1.1", language="es"
    )
    assert section["data"]["title"] == "Valor posicional"
    shallow, _ = call(root, "book_outline", book="good", depth=1)
    assert [n["locator"] for n in shallow["data"]["outline"]] == [
        "01-numbers.md#1",
        "02-fractions.md#2",
    ]


def test_section_and_concept_add(copy_book: Callable[[str], Path]) -> None:
    """Rule: a concept is added through the server; a section in a translated book is refused
    with the reason."""
    root = copy_book("good").parent
    added, is_error = call(
        root,
        "book_concept_add",
        book="good",
        id="rounding",
        title="Rounding",
        sections=["01-numbers.md#1.1"],
        confirm=True,
    )
    assert not is_error and added["data"]["written"]
    checked, _ = call(root, "book_check", book="good")
    assert checked["data"]["ok"] is True
    refused, is_error = call(
        root,
        "book_section_add",
        book="good",
        title="X",
        parent="01-numbers.md#1.1",
        hints={"es": "x"},
        confirm=True,
    )
    assert is_error and "translations" in refused["message"]


def test_export_returns_the_bundle(copy_book: Callable[[str], Path]) -> None:
    """Rule: book_export is the same bundle the command line writes."""
    root = copy_book("good").parent
    exported, is_error = call(root, "book_export", book="good")
    assert not is_error and exported["data"]["format"] == "bookkit.bundle"
