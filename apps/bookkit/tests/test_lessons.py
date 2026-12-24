"""A lesson block, and the fields a book declares for a kind (``[[block_fields]]``).

Each rule is refused on a mutation of a fixture book, beside its control: the same book with
the lesson or the declared fields written right, which passes. Without either, a book checks
and exports as before (the existing suites hold that)."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import bundle, epub, knowledge, spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
SECTION = '## <a id="1.2"></a>1.2 Order of operations\n'
"""The good book's section with a theorem, an example, a mistake and an exercise."""
THEOREM = "```theorem\nid: thm-distributive\n"
LESSON = (
    "```lesson\nid: l-order\nobjective: Evaluate an expression in the right order.\n"
    "items: [thm-distributive, eg-order, mis-left-to-right, ex-order-multi]\n```\n\n"
)
FIELDS = """
[[block_fields]]
kind = "exercise"
fields = { assessments = "list", "placement_phase?" = "enum:probe,sweep", "feedback?" = "text" }
translatable = ["feedback"]
"""
EXERCISE = "```exercise\nid: ex-order-multi\n"
MARKED = EXERCISE + "assessments: [practice, placement]\nplacement_phase: probe\n"


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_lesson(book: Path, lesson: str = LESSON) -> Path:
    """The lesson as the first typed block of section 1.2."""
    edit(book / N1, THEOREM, lesson + THEOREM)
    return book


def declare(book: Path, fields: str = FIELDS) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write(fields)
    return book


def every_exercise(book: Path, text: str) -> None:
    """``text`` added after the id of every exercise of the book and of its translation."""
    for file in (N1, "02-fractions.md", ES1, "translations/es/02-fractions.md"):
        path = book / file
        path.write_text(
            re.sub(
                r"(```exercise\nid: [^\n]+\n)",
                lambda m: m.group(1) + text,
                path.read_text(encoding="utf-8"),
            ),
            encoding="utf-8",
        )


# --- the lesson ---------------------------------------------------------------------------


def test_a_lesson_first_in_its_section_naming_its_blocks_passes(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for every lesson rule below: the lesson they each break, written right."""
    book = with_lesson(copy_book("good"))
    assert rules(book) == []


def test_the_lesson_is_exported_seen_and_heard(copy_book: Callable[[str], Path]) -> None:
    """The bundle holds it with the schema's shape; the EPUB boxes its objective; the
    spoken text reads it in place."""
    book = read(with_lesson(copy_book("good")))
    found = bundle.export(book)
    assert bundle.validate(found) == []
    lesson = next(b for b in found["blocks"] if b["kind"] == "lesson")
    assert lesson["fields"]["items"][0] == "thm-distributive"
    assert lesson["locator"].endswith("#1.2")
    built = epub.build(book, book.path.parent / "dist")
    with zipfile.ZipFile(built.epub) as z:
        page = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
    assert 'class="block lesson" id="b-l-order"' in page
    assert "Evaluate an expression in the right order." in page
    said = spoken.speak(book, "en")
    assert "Lesson. Evaluate an expression in the right order." in said.chapters[0].text


def test_a_lesson_after_another_block_of_its_section_is_refused(
    copy_book: Callable[[str], Path],
) -> None:
    """``lesson-place``: what follows a lesson is the lesson, so it opens its section."""
    book = copy_book("good")
    edit(book / N1, "```example\nid: eg-order\n", LESSON + "```example\nid: eg-order\n")
    assert rules(book) == ["lesson-place"]
    assert "first typed block of section" in messages(book)


def test_a_second_lesson_in_one_section_is_refused(copy_book: Callable[[str], Path]) -> None:
    """``lesson-place``: one section is one lesson."""
    book = with_lesson(copy_book("good"))
    second = LESSON.replace("l-order", "l-again")
    edit(book / N1, "```example\nid: eg-order\n", second + "```example\nid: eg-order\n")
    assert "lesson-place" in rules(book)
    assert "already is lesson l-order" in messages(book)


@pytest.mark.parametrize(
    ("items", "rule", "said"),
    [
        (
            "[thm-distributive, nothing-here]",
            "lesson-item",
            "item nothing-here is missing in the book",
        ),
        ("[thm-distributive, thm-distributive]", "block-field", "items repeat an id"),
        ("thm-distributive", "block-field", "items must be a list of block ids"),
        ("[thm-distributive, l-order]", "lesson-item", "a lesson holds blocks"),
        ("[thm-distributive, '01-numbers.md#1.1']", "lesson-item", "is a section, not a block"),
    ],
)
def test_a_lesson_names_only_blocks_of_the_book_once(
    copy_book: Callable[[str], Path], items: str, rule: str, said: str
) -> None:
    """``lesson-item``: an item is a block of this book that is not a lesson (a section's
    locator resolves, but is not a block); the list is ids, without repeats."""
    book = with_lesson(copy_book("good"))
    edit(
        book / N1,
        "items: [thm-distributive, eg-order, mis-left-to-right, ex-order-multi]",
        f"items: {items}",
    )
    assert rule in rules(book)
    assert said in messages(book)


def test_a_lesson_without_its_objective_is_refused(copy_book: Callable[[str], Path]) -> None:
    """``block-field``: the objective is what makes a section a lesson."""
    book = with_lesson(copy_book("good"))
    edit(book / N1, "objective: Evaluate an expression in the right order.\n", "")
    assert rules(book) == ["block-field"]
    assert "objective is required" in messages(book)


def test_another_books_item_is_checked_with_its_library(copy_book: Callable[[str], Path]) -> None:
    """``knowledge-ref``: ``book:id`` is not this book's to resolve; the library's check
    (``bookkit refs``) finds it missing, and finds a real one."""
    book = with_lesson(copy_book("good"))
    edit(book / N1, "ex-order-multi]", "ex-order-multi, support:def-account, support:nope]")
    assert rules(book) == []
    other = copy_book("support")
    books = {"arithmetic": read(book), "support": read(other)}
    found = [p.message for p in knowledge.cross_problems(books)]
    assert found == ["lesson l-order: support:nope is missing in the library"]


def test_a_lesson_may_not_name_a_block_its_readers_cannot_see(
    copy_book: Callable[[str], Path],
) -> None:
    """``audience-ref``: an exercise only staff see, in a lesson every client sees, would
    leave its id in the client's view."""
    book = copy_book("support")
    lesson = (
        "```lesson\nid: l-sign-in\nobjective: Sign in.\nitems: [def-account, ex-sign-in{}]\n```\n\n"
    )
    anchor = "```definition\nid: def-account\n"
    edit(book / "01-basics.md", anchor, lesson.format("") + anchor)
    assert rules(book) == []  # control: what every reader sees
    edit(book / "01-basics.md", "ex-sign-in]", "ex-sign-in, ex-reset-for-client]")
    assert rules(book) == ["audience-ref"]
    assert "who may not see the exercise ex-reset-for-client" in messages(book)
    edit(book / "01-basics.md", "objective: Sign in.\n", "objective: Sign in.\naudience: staff\n")
    assert rules(book) == []  # a lesson for staff may name it


def test_a_translated_lesson_keeps_its_items(copy_book: Callable[[str], Path]) -> None:
    """``translation``: the objective is translated, the items are the book's."""
    book = with_lesson(copy_book("good"))
    translated = LESSON.replace(
        "Evaluate an expression in the right order.", "Evalúa una expresión en orden."
    )
    edit(book / ES1, THEOREM, translated + THEOREM)
    assert rules(book) == []
    edit(book / ES1, "mis-left-to-right, ex-order-multi]", "ex-order-multi, mis-left-to-right]")
    assert rules(book) == ["translation"]
    assert "items changed from the book's" in messages(book)


# --- declared fields ----------------------------------------------------------------------


def test_declared_fields_are_checked_and_exported_apart(copy_book: Callable[[str], Path]) -> None:
    """Control for the field rules below: every exercise carries the required declared
    field, one an optional one. The bundle keeps them in ``declared``, so ``fields`` keeps
    v1's shape and the schema validates both."""
    book = declare(copy_book("good"))
    every_exercise(book, "assessments: [practice]\n")
    for file in (N1, ES1):
        edit(book / file, EXERCISE + "assessments: [practice]\n", MARKED)
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    marked = next(b for b in found["blocks"] if b["id"] == "ex-order-multi")
    assert marked["declared"] == {
        "assessments": ["practice", "placement"],
        "placement_phase": "probe",
    }
    assert "assessments" not in marked["fields"]
    assert found["book"]["block_fields"] == [
        {
            "kind": "exercise",
            "fields": {
                "assessments": "list",
                "placement_phase": "enum:probe,sweep",
                "feedback": "text",
            },
            "required": ["assessments"],
            "translatable": ["feedback"],
        }
    ]


def test_without_a_declaration_the_same_field_is_unknown(copy_book: Callable[[str], Path]) -> None:
    """``block-field``: a field is the kind's or the book's, never a writer's guess."""
    book = copy_book("good")
    edit(book / N1, EXERCISE, MARKED)
    assert set(rules(book)) == {"block-field", "translation"}  # its translation lacks it
    assert "unknown field 'assessments'" in messages(book)


@pytest.mark.parametrize(
    ("mutate", "said"),
    [
        (
            lambda t: t.replace("assessments: [practice, placement]\n", ""),
            "assessments is required",
        ),
        (
            lambda t: t.replace("placement_phase: probe", "placement_phase: final"),
            "must be one of probe, sweep",
        ),
        (
            lambda t: t.replace("[practice, placement]", "practice"),
            "assessments must be a list of text",
        ),
        (
            lambda t: t.replace(
                "placement_phase: probe\n", "placement_phase: probe\nfeedback: 3\n"
            ),
            "feedback must be non-empty text (quote it in YAML)",
        ),
        (
            lambda t: t.replace("placement_phase: probe\n", "placement_phase: probe\nnotes: x\n"),
            "unknown field 'notes'",
        ),
    ],
)
def test_a_declared_field_of_the_wrong_shape_is_refused(
    copy_book: Callable[[str], Path], mutate: Callable[[str], str], said: str
) -> None:
    """``block-field``: required when declared without ``?``, of its type, and still no
    field the kind and the book do not have."""
    book = declare(copy_book("good"))
    every_exercise(book, "assessments: [practice]\n")
    edit(book / N1, EXERCISE + "assessments: [practice]\n", MARKED)
    path = book / N1
    path.write_text(mutate(path.read_text(encoding="utf-8")), encoding="utf-8")
    assert "block-field" in rules(book)
    assert said in messages(book)


@pytest.mark.parametrize(
    ("toml", "said"),
    [
        (
            'kind = "exercise"\nfields = { answer = "text" }',
            "field 'answer' is already one of the kind's own",
        ),
        (
            'kind = "exercise"\nfields = { due = "date" }',
            "fields.due is not one of text, number, list, bool, enum:...",
        ),
        ('kind = "exercise"\nfields = { due = "ref:word" }', "fields.due is not one of"),
        ('kind = "chapter"\nfields = { x = "text" }', "kind must be one of"),
        ('kind = "entity"\nfields = { x = "text" }', "an entity's are its type's attrs"),
        (
            'kind = "exercise"\nfields = { x = "number" }\ntranslatable = ["x"]',
            "translatable 'x' is not a declared text, list or shape field",
        ),
        ('kind = "exercise"\nfields = { Bad = "text" }', "is not lowercase letters, digits and _"),
        ('kind = "exercise"\nfields = {}', "fields must be a table of name = type"),
        ('kind = "exercise"\nfields = { x = "text" }\nshow = true', "unknown key 'show'"),
    ],
)
def test_a_declaration_that_is_not_one_is_refused(
    copy_book: Callable[[str], Path], toml: str, said: str
) -> None:
    """``book-toml``: a declared field adds to a teaching or knowledge kind (an entity's
    attrs are its type's), never replaces one of its fields, and is text, a number, a list
    or an enum."""
    book = declare(copy_book("good"), f"\n[[block_fields]]\n{toml}\n")
    assert "book-toml" in rules(book)
    assert said in messages(book)


def test_a_kind_declared_twice_is_refused(copy_book: Callable[[str], Path]) -> None:
    book = declare(copy_book("good"), FIELDS.replace("assessments", "x") + FIELDS)
    assert "declared twice" in messages(book)


def test_a_translation_translates_only_the_fields_declared_translatable(
    copy_book: Callable[[str], Path],
) -> None:
    """``translation``: ``feedback`` is translated, ``assessments`` copied as the book has
    it, like an exercise's ``answer``."""
    book = declare(copy_book("good"))
    every_exercise(book, "assessments: [practice]\n")
    for file, words in ((N1, "Look at the brackets."), (ES1, "Mira los paréntesis.")):
        edit(book / file, EXERCISE + "assessments: [practice]\n", MARKED + f"feedback: {words}\n")
    assert rules(book) == []  # control: the feedback differs, as a translation's does
    edit(book / ES1, MARKED, MARKED.replace("[practice, placement]", "[practice]"))
    assert rules(book) == ["translation"]
    assert "assessments changed from the book's" in messages(book)


def test_a_view_for_one_audience_keeps_the_declarations(copy_book: Callable[[str], Path]) -> None:
    """A view rewrites ``book.toml``; its blocks still carry the declared fields, so it
    must still declare them, or the view would refuse its own blocks."""
    book = copy_book("support")
    declare(book, '\n[[block_fields]]\nkind = "definition"\nfields = { "tag?" = "text" }\n')
    for file in ("01-basics.md", "translations/es/01-basics.md"):
        edit(
            book / file,
            "```definition\nid: def-account\n",
            "```definition\nid: def-account\ntag: basics\n",
        )
    assert rules(book) == []
    found = bundle.export(read(book), audience="client")
    assert bundle.validate(found) == []
    assert found["book"]["block_fields"][0]["kind"] == "definition"
    account = next(b for b in found["blocks"] if b["id"] == "def-account")
    assert account["declared"] == {"tag": "basics"}
