"""Fields an exercise type declares for its own exercises: ``[[exercise_types]]`` ``fields``
and ``translatable``.

A ``match`` exercise of an English course has an instruction, a context and the meanings
it pairs, which a ``choice`` has not; the Spanish of the course is their translation. Each
rule is refused on a mutation of the good fixture book, beside its control."""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import audience, bundle
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
THEOREM = "```theorem\nid: thm-distributive\n"
TYPE = """
[[exercise_types]]
id = "match"
answer = "any"
fields = { instruction = "text", "context?" = "text", "meanings?" = "list" }
translatable = ["instruction", "meanings"]
"""
MATCH = """```exercise
id: ex-match
type: match
level: beginner
concept: order-of-operations
prompt: Match each expression with its value.
instruction: Draw a line from each expression to its value.
context: order-of-operations
meanings: [fourteen, twenty]
answer: {a: "14", b: "20"}
hint: Multiplication first.
solution: 2 + 3 x 4 is 14 and (2 + 3) x 4 is 20.
```

"""
MATCH_ES = (
    MATCH.replace("Match each expression with its value.", "Une cada expresión con su valor.")
    .replace("Draw a line from each expression to its value.", "Une con una línea.")
    .replace("[fourteen, twenty]", "[catorce, veinte]")
    .replace("Multiplication first.", "Primero el producto.")
    .replace("2 + 3 x 4 is 14 and (2 + 3) x 4 is 20.", "2 + 3 x 4 es 14 y (2 + 3) x 4 es 20.")
)


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def declare(book: Path, toml: str = TYPE) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write(toml)
    return book


def with_match(book: Path, translated: str = MATCH_ES) -> Path:
    declare(book)
    edit(book / N1, THEOREM, MATCH + THEOREM)
    edit(book / ES1, THEOREM, translated + THEOREM)
    return book


def test_an_exercise_type_s_fields_are_checked_translated_and_exported(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the rules below: a ``match`` with its fields, translated, a field it
    does not translate (``context``) left out of the translation and inherited."""
    book = with_match(copy_book("good"), MATCH_ES.replace("context: order-of-operations\n", ""))
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    item = next(b for b in found["blocks"] if b["id"] == "ex-match")
    assert item["declared"] == {
        "instruction": "Draw a line from each expression to its value.",
        "context": "order-of-operations",
        "meanings": ["fourteen", "twenty"],
    }
    assert "instruction" not in item["fields"]
    theirs = next(b for b in found["translations"]["es"]["blocks"] if b["id"] == "ex-match")
    assert theirs["declared"]["meanings"] == ["catorce", "veinte"]
    assert theirs["declared"]["context"] == "order-of-operations"
    assert found["book"]["exercise_types"][0]["translatable"] == ["instruction", "meanings"]


def test_another_type_has_none_of_them(copy_book: Callable[[str], Path]) -> None:
    """``block-field``: the fields are the type's: a ``multi-choice`` with an instruction
    has a field it does not have."""
    book = declare(copy_book("good"))
    edit(book / N1, "id: ex-order-multi\n", "id: ex-order-multi\ninstruction: Pick two.\n")
    assert "ex-order-multi: unknown field 'instruction'" in messages(book)


def test_a_required_field_of_the_type_is_required(copy_book: Callable[[str], Path]) -> None:
    book = with_match(copy_book("good"))
    for file in (N1, ES1):
        text = (book / file).read_text(encoding="utf-8")
        (book / file).write_text(
            "\n".join(x for x in text.split("\n") if not x.startswith("instruction:")),
            encoding="utf-8",
        )
    assert "ex-match: instruction is required" in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("[catorce, veinte]", "[catorce]", "meanings has 1 items, the book's 2"),
        (
            "context: order-of-operations",
            "context: orden",
            "context changed from the book's",
        ),
    ],
)
def test_a_translation_keeps_what_it_does_not_translate(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``translation``: a translated list keeps its length; a field the type does not
    translate is the book's."""
    book = with_match(copy_book("good"))
    edit(book / ES1, old, new)
    assert said in messages(book)


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        ('{ prompt = "text" }', "field 'prompt' is already one of the kind's own"),
        ('{ x = "date" }', "fields.x"),
    ],
)
def test_a_type_s_field_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], fields: str, said: str
) -> None:
    book = declare(copy_book("good"), f'\n[[exercise_types]]\nid = "match"\nfields = {fields}\n')
    assert said in messages(book)


def test_a_field_every_exercise_has_is_not_declared_again(copy_book: Callable[[str], Path]) -> None:
    """``book-toml``: ``[[block_fields]]`` gives every exercise ``feedback``; a type
    declaring it again would hold two types for one field."""
    book = declare(
        copy_book("good"),
        '\n[[block_fields]]\nkind = "exercise"\nfields = { "feedback?" = "text" }\n'
        '\n[[exercise_types]]\nid = "match"\nfields = { "feedback?" = "text" }\n',
    )
    assert "field 'feedback' is already one [[block_fields]] gives every exercise" in messages(book)


def test_a_view_keeps_the_type_s_fields(copy_book: Callable[[str], Path]) -> None:
    """A view rewrites ``book.toml``: without the fields, its own exercises would have
    fields their type does not."""
    book = with_match(copy_book("good"))
    meta = tomllib.loads(audience._meta(read(book), frozenset()))
    assert meta["exercise_types"][0]["fields"] == {
        "instruction": "text",
        "context?": "text",
        "meanings?": "list",
    }
    assert meta["exercise_types"][0]["translatable"] == ["instruction", "meanings"]


def test_fields_of_every_exercise_and_of_its_type_add_up(copy_book: Callable[[str], Path]) -> None:
    """``[[block_fields]]`` for every exercise and the type's own: a ``match`` has both;
    a ``multi-choice``, only the first (the control)."""
    book = with_match(copy_book("good"))
    declare(book, '\n[[block_fields]]\nkind = "exercise"\nfields = { "level_note?" = "text" }\n')
    for file in (N1, ES1):
        edit(book / file, "id: ex-match\n", "id: ex-match\nlevel_note: An easy one.\n")
        edit(book / file, "id: ex-order-multi\n", "id: ex-order-multi\nlevel_note: Harder.\n")
    assert rules(book) == []
    item = next(b for b in bundle.export(read(book))["blocks"] if b["id"] == "ex-match")
    assert set(item["declared"]) == {"instruction", "context", "meanings", "level_note"}
