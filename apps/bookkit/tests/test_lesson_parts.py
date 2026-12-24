"""A lesson's parts: an explanation, a wrong/right contrast, a check, in order, each with its
title and text, placing the blocks it is about.

A part places blocks, it never copies them: the contrast is a ``mistake`` block, the check
an ``exercise``. Each rule is refused on a mutation of the good fixture book, beside its
control."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import bundle, epub, search, spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
THEOREM = "```theorem\nid: thm-distributive\n"
LESSON = """```lesson
id: l-order
objective: Evaluate an expression in the right order.
parts:
  - title: Why order matters
    text: The same digits give `14` or `20`, by which operation goes first.
  - title: The usual mistake
    text: Reading left to right.
    items: [mis-left-to-right]
  - title: Check yourself
    text: Pick the expressions that equal 14.
    items: [ex-order-multi]
```

"""
LESSON_ES = (
    LESSON.replace("Evaluate an expression in the right order.", "Evalúa una expresión en orden.")
    .replace("Why order matters", "Por qué importa el orden")
    .replace(
        "The same digits give `14` or `20`, by which operation goes first.",
        "Las mismas cifras dan `14` o `20`, según qué operación va primero.",
    )
    .replace("The usual mistake", "El error habitual")
    .replace("Reading left to right.", "Leer de izquierda a derecha.")
    .replace("Check yourself", "Compruébalo")
    .replace("Pick the expressions that equal 14.", "Elige las expresiones que valen 14.")
)


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_parts(book: Path, lesson: str = LESSON, translated: str = LESSON_ES) -> Path:
    edit(book / N1, THEOREM, lesson + THEOREM)
    edit(book / ES1, THEOREM, translated + THEOREM)
    return book


def test_a_lesson_s_parts_are_checked_exported_shown_heard_and_searched(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the part rules below: three parts, two placing a block, translated."""
    book = with_parts(copy_book("good"))
    assert rules(book) == []
    loaded = read(book)
    found = bundle.export(loaded)
    assert bundle.validate(found) == []
    lesson = next(b for b in found["blocks"] if b["kind"] == "lesson")
    assert [p["title"] for p in lesson["fields"]["parts"]] == [
        "Why order matters",
        "The usual mistake",
        "Check yourself",
    ]
    built = epub.build(loaded, book.parent / "dist")
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        page = z.read("OEBPS/01-numbers.xhtml").decode()
    assert '<p class="label">The usual mistake</p>' in page and "Reading left to right." in page
    said = spoken.speak(loaded).chapters[0].text
    assert (
        "Lesson. Evaluate an expression in the right order. Why order matters. The same digits"
        in said
    )
    assert "Por qué importa el orden." in spoken.speak(loaded, "es").chapters[0].text
    served = [search.Served("good", loaded, None, search.index(loaded))]
    assert "l-order" in [h["id"] for h in search.search(served, "yourself")["hits"]]


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("    items: [mis-left-to-right]", "    items: [mis-nowhere]", "parts[1].items"),
        ("    items: [ex-order-multi]", "    items: [l-order]", "is a lesson"),
        (
            "    items: [ex-order-multi]",
            "    items: [ex-order-multi, ex-order-multi]",
            "repeat an id",
        ),
        (
            "  - title: Check yourself\n",
            "  - heading: Check yourself\n",
            "parts[2] must be {title, text, items?}",
        ),
        (
            "    text: Reading left to right.\n",
            "    text: ''\n",
            "parts[1].text must be non-empty text",
        ),
        (
            "    items: [mis-left-to-right]",
            "    items: [mis-left-to-right]\n    note: x",
            "parts[1]: unknown field 'note'",
        ),
    ],
)
def test_a_part_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``block-field`` and ``lesson-item``: a part has a title, a text and blocks of the
    book that are not lessons, each once."""
    book = with_parts(copy_book("good"), LESSON.replace(old, new), LESSON_ES.replace(old, new))
    assert said in messages(book)


def test_parts_must_be_a_list_of_parts(copy_book: Callable[[str], Path]) -> None:
    bad = LESSON.split("parts:")[0] + "parts: []\n```\n\n"
    book = with_parts(copy_book("good"), bad, bad)
    assert "parts must be a list of {title, text, items?}" in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            "    items: [ex-order-multi]",
            "    items: [mis-left-to-right]",
            "parts[2].items changed from the book's",
        ),
        ("las mismas cifras", "x", "code spans of the book missing"),
    ],
)
def test_a_translated_lesson_keeps_its_parts(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``translation``: a part's title and text are translated; its blocks, and each code
    span of its text, are the book's."""
    translated = LESSON_ES.replace(old, new)
    if old == "las mismas cifras":
        translated = LESSON_ES.replace("`14` o `20`", "catorce o veinte")
    book = with_parts(copy_book("good"), translated=translated)
    assert said in messages(book)


def test_a_translation_with_other_parts_is_refused(copy_book: Callable[[str], Path]) -> None:
    two = LESSON_ES.split("  - title: Compruébalo")[0] + "```\n\n"
    book = with_parts(copy_book("good"), translated=two)
    assert "parts has 2 parts, the book's 3" in messages(book)


def test_a_part_may_not_place_a_block_its_readers_cannot_see(
    copy_book: Callable[[str], Path],
) -> None:
    """``audience-ref``: as with the lesson's own items, a part placing an exercise only
    staff see, in a lesson every client sees, would leave its id in the client's view."""
    book = copy_book("support")
    lesson = (
        "```lesson\nid: l-sign-in\nobjective: Sign in.\nparts:\n"
        "  - {{title: Try it, text: Sign in once., items: [ex-sign-in{}]}}\n```\n\n"
    )
    anchor = "```definition\nid: def-account\n"
    edit(book / "01-basics.md", anchor, lesson.format("") + anchor)
    assert rules(book) == []  # control: what every reader sees
    edit(book / "01-basics.md", "[ex-sign-in]", "[ex-sign-in, ex-reset-for-client]")
    assert rules(book) == ["audience-ref"]
