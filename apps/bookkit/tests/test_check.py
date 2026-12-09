"""``bookkit check``: every rule of book format v1, each shown to fail, with the good book as
the control that passes."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit

from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
N2 = "02-fractions.md"
ES1 = "translations/es/01-numbers.md"


def rules_of(book: Path) -> set[str]:
    return {p.rule for p in check(read(book)).problems}


def test_the_good_fixture_passes_with_every_block_kind() -> None:
    """Control: a book with every typed block, a figure spec, hints, a mixed concept map and a
    translation passes, and its counts are what the files hold."""
    report = check(read(FIXTURES / "good"))
    assert report.problems == []
    assert report.stats == {
        "chapters": 2,
        "sections": 3,
        "subsections": 2,
        "items": 1,
        "links": 9,
        "hints/es.json": 5,
        "concept-map.json": 3,
        "blocks.definition": 1,
        "blocks.example": 1,
        "blocks.exercise": 4,
        "blocks.mistake": 1,
        "blocks.theorem": 1,
    }


def test_a_bad_exercise_fails_with_every_problem_named() -> None:
    """Acceptance 1: the fixture's one exercise breaks four rules, and all four are listed, each
    with its file and line, not only the first."""
    report = check(read(FIXTURES / "bad-exercise"))
    assert sorted((p.where, p.rule) for p in report.problems) == [
        ("01-counting.md:7", "block-answer"),
        ("01-counting.md:7", "block-concept"),
        ("01-counting.md:7", "block-level"),
        ("01-counting.md:7", "block-solution"),
    ]
    assert "answer 'c' is not one of the options ['a', 'b']" in report.problems[-1].message


MUTATIONS: list[tuple[str, str, str, str, str]] = [
    # (rule, file, old, new, why)
    ("heading-anchor", N1, '## <a id="1.2"></a>1.2 Order', "## 1.2 Order", "no anchor"),
    ("anchor-number", N1, '<a id="1.2"></a>1.2 Order', '<a id="1.2"></a>1.3 Order', "number"),
    ("depth", N1, '### <a id="1.1.1"></a>', '## <a id="1.1.1"></a>', "level vs parts"),
    ("duplicate-number", N2, '<a id="2.1.1.1"></a>2.1.1.1', '<a id="2.1.1"></a>2.1.1', "reuse"),
    ("order", N1, '<a id="1.2"></a>1.2 Order', '<a id="1.0"></a>1.0 Order', "goes backwards"),
    ("chapter", N2, '<a id="2.1"></a>2.1 Equivalent', '<a id="3.1"></a>3.1 Equivalent', "file"),
    (
        "fence",
        N2,
        "The greatest common divisor is",
        "```text\nThe greatest common divisor is",
        "never closed",
    ),
    ("link", N1, "(#1.2)", "(#1.9)", "unresolved anchor"),
    (
        "contents",
        "00-contents.md",
        "| [1.2 Order of operations](01-numbers.md#1.2) |  |\n",
        "",
        "stale",
    ),
    (
        "hints",
        "hints/es.json",
        '"01-numbers.md#1.2": "Primero se multiplica, después se suma.",',
        "",
        "a section without a hint",
    ),
    ("concept-map", "concept-map.json", '"01-numbers.md#1.2"', '"01-numbers.md#1.7"', "unresolved"),
    ("block-id", N2, "id: ex-equivalent-short", "id: ex-place-value-choice", "repeated id"),
    ("block-id", N2, "id: ex-equivalent-short", "id: 3", "not text"),
    (
        "block-concept",
        N2,
        "concept: equivalent-fractions\nprompt: Write",
        "concept: percentages\nprompt: Write",
        "not in the map",
    ),
    (
        "block-concept",
        N1,
        "concept: order-of-operations\nwrong",
        "concept: nothing\nwrong",
        "a mistake's concept too",
    ),
    ("block-level", N2, "level: advanced", "level: expert", "not a declared level"),
    ("block-answer", N1, "answer: b\n", "answer: d\n", "choice answer not an option"),
    ("block-answer", N1, "answer: [a, c]", "answer: a", "multi-choice answer not a list"),
    ("block-answer", N2, 'answer: "3/4"', "answer: 0.75", "an unquoted number"),
    (
        "block-answer",
        N1,
        '  - {id: b, text: "fifty"}\n  - {id: c, text: "five hundred"}\n',
        "",
        "one option is not a choice",
    ),
    ("block-solution", N2, "solution: 1/2 = (1 x 2)/(2 x 2) = 2/4.\n", "", "no solution"),
    ("block-solution", N2, "solution: 1/2 = (1 x 2)/(2 x 2) = 2/4.", "solution: ''", "empty"),
    (
        "block-field",
        N2,
        "prompt: In simplest form, 6/8 = ___.",
        "prompt: Simplify 6/8.",
        "a fill-blank without its gap",
    ),
    ("block-field", N1, "hint: Count the places", "hints: Count the places", "unknown field"),
    ("block-field", N2, "  kind: fraction-bar\n", "", "a figure without a kind"),
    ("block-field", N1, "type: choice", "type: essay", "an unknown exercise type"),
    ("block-yaml", N1, "term: place value", "term: [place value", "not YAML"),
    (
        "block-yaml",
        N1,
        "term: place value\ntext: |\n  The value",
        "- term\n- text\n- The value",
        "not a mapping",
    ),
    (
        "block-location",
        N2,
        '# <a id="2"></a>2 Fractions',
        '```example\nid: eg-early\nproblem: p\nsolution: s\n```\n\n# <a id="2"></a>2 Fractions',
        "before the chapter heading",
    ),
    (
        "code-span",
        N1,
        "hint: Count the places from the right.",
        "hint: |\n  Count `the places\n  from` the right.",
        "a field's span over a line break",
    ),
    ("code-span", N1, "fifty-two |", "fifty-two `oops |", "a span never closed in a table"),
    (
        "book-toml",
        "book.toml",
        'version = "1.0.0"',
        'version = "1.0.0"\nedition = 2',
        "unknown key",
    ),
    ("book-toml", "book.toml", 'title = "Arithmetic"\n', "", "a required key"),
    (
        "translation",
        ES1,
        '<a id="1.2"></a>1.2 Orden',
        '<a id="1.3"></a>1.3 Orden',
        "anchors differ",
    ),
    ("translation", ES1, "en `352` el", "en 352 el", "a code span dropped"),
    ("translation", ES1, "id: eg-order", "id: eg-orden", "a typed block renamed"),
]


@pytest.mark.parametrize(
    ("rule", "file", "old", "new", "why"),
    MUTATIONS,
    ids=[f"{m[0]}:{m[4]}" for m in MUTATIONS],
)
def test_each_rule_refuses_its_mutation(
    copy_book: Callable[[str], Path], rule: str, file: str, old: str, new: str, why: str
) -> None:
    """Rule: one change that breaks ``rule`` is reported under it (``why`` says how)."""
    book = copy_book("good")
    edit(book / file, old, new)
    assert rule in rules_of(book), why


def test_a_code_span_may_continue_on_the_next_line_of_its_paragraph(
    copy_book: Callable[[str], Path],
) -> None:
    """Control: prose may wrap a code span across lines (the existing books do, dozens of
    times); one still open when its paragraph ends is refused."""
    book = copy_book("good")
    assert "`2 + 3\nx 4`" in (book / N1).read_text(encoding="utf-8")
    assert "code-span" not in rules_of(book)
    edit(book / N1, "x 4` does here.", "x 4 does here.")
    problems = [p for p in check(read(book)).problems if p.rule == "code-span"]
    assert [p.where for p in problems] == [f"{N1}:11"]


def test_a_translation_must_have_every_chapter(copy_book: Callable[[str], Path]) -> None:
    """Rule: a translation is full: a missing chapter is named, and an extra one too."""
    book = copy_book("good")
    (book / "translations/es/02-fractions.md").rename(book / "translations/es/03-extra.md")
    found = {p.where for p in check(read(book)).problems if p.rule == "translation"}
    assert {"translations/es/02-fractions.md", "translations/es/03-extra.md"} <= found


def test_a_book_from_before_format_v1_is_valid(tmp_path: Path) -> None:
    """Rule: no book.toml (directory name and English), the list form of the concept map, no
    typed blocks and no exercises: the books written before v1 pass unchanged."""
    book = tmp_path / "old-style"
    book.mkdir()
    (book / "01-intro.md").write_text(
        '# <a id="1"></a>1 Intro\n\n## <a id="1.1"></a>1.1 Scope\n\nText.\n', encoding="utf-8"
    )
    (book / "concept-map.json").write_text(
        json.dumps({"scope": ["01-intro.md#1.1"]}), encoding="utf-8"
    )
    (book / "00-contents.md").write_text(
        "| [1 Intro](01-intro.md#1) |\n| [1.1 Scope](01-intro.md#1.1) |\n", encoding="utf-8"
    )
    found = read(book)
    assert (found.meta.id, found.meta.title, found.meta.language) == (
        "old-style",
        "Old Style",
        "en",
    )
    assert check(found).problems == []


def test_an_exercise_needs_declared_levels(copy_book: Callable[[str], Path]) -> None:
    """Rule: without ``levels`` in book.toml no exercise level can be valid, and the message
    says so rather than listing an empty set."""
    book = copy_book("good")
    edit(book / "book.toml", 'levels = ["beginner", "intermediate", "advanced"]\n', "")
    messages = [p.message for p in check(read(book)).problems if p.rule == "block-level"]
    assert messages and all("book.toml declares no levels" in m for m in messages)


def test_the_fixtures_are_unchanged_by_reading() -> None:
    """Rule: checking reads only; the fixture tree is byte-identical afterwards."""
    before = {p: p.read_bytes() for p in (FIXTURES / "good").rglob("*") if p.is_file()}
    check(read(FIXTURES / "good"))
    assert before == {p: p.read_bytes() for p in (FIXTURES / "good").rglob("*") if p.is_file()}
