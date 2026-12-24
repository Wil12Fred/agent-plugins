"""Structured values in declared fields: ``bool``, and the objects of ``[[shapes]]``,
``shape:<id>`` one, ``list:<id>`` a list, one level deep.

A word's meanings, each a word, a gloss and an example, travelled as a line of JSON no
check could read; a shape says what each object holds, and a translation translates the
shape's text, object by object. Each rule is refused on a mutation of the good fixture
book, beside its control."""

from __future__ import annotations

import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import audience, bundle, epub, spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
THEOREM = "```theorem\nid: thm-distributive\n"
SHAPES = """
[[shapes]]
id = "meaning"
fields = { word = "text", gloss = "text", "example?" = "text", common = "bool" }
translatable = ["gloss", "example"]

[[block_types]]
id = "entry"
title = "Word"
fields = { headword = "text", meanings = "list:meaning", "main?" = "shape:meaning", \
"fixed?" = "bool" }
translatable = ["meanings", "main"]
"""
ENTRY = """```entry
id: w-sum
headword: sum
fixed: true
meanings:
  - {word: sum, gloss: the result of adding, example: "The sum of `2` and `3` is 5.", common: true}
  - {word: sum, gloss: an amount of money, common: false}
main: {word: sum, gloss: the result of adding, common: true}
```

"""
ENTRY_ES = (
    ENTRY.replace("the result of adding", "el resultado de sumar")
    .replace("The sum of `2` and `3` is 5.", "La suma de `2` y `3` es 5.")
    .replace("an amount of money", "una cantidad de dinero")
)


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_entry(book: Path, entry: str = ENTRY, translated: str = ENTRY_ES) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write(SHAPES)
    edit(book / N1, THEOREM, entry + THEOREM)
    edit(book / ES1, THEOREM, translated + THEOREM)
    return book


def test_objects_of_a_shape_are_checked_translated_exported_shown_and_heard(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the shape rules below: a list of meanings, one meaning and a bool,
    translated object by object."""
    book = with_entry(copy_book("good"))
    assert rules(book) == []
    loaded = read(book)
    found = bundle.export(loaded)
    assert bundle.validate(found) == []
    assert found["book"]["shapes"][0]["translatable"] == ["gloss", "example"]
    entry = next(b for b in found["blocks"] if b["id"] == "w-sum")
    assert entry["fields"]["meanings"][1] == {
        "word": "sum",
        "gloss": "an amount of money",
        "common": False,
    }
    built = epub.build(loaded, book.parent / "dist")
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        page = z.read("OEBPS/01-numbers.xhtml").decode()
    assert "<em>gloss</em>: an amount of money" in page and "<em>common</em>: false" in page
    said = spoken.speak(loaded, "es").chapters[0].text
    assert "una cantidad de dinero" in said


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("common: false}", "common: maybe}", "meanings[1].common must be true or false"),
        (
            "{word: sum, gloss: an amount of money, common: false}",
            "{word: sum, common: false}",
            "meanings[1].gloss is required by meaning",
        ),
        (
            "common: false}",
            "common: false, note: x}",
            "meanings[1]: unknown field 'note' of meaning",
        ),
        (
            "main: {word: sum, gloss: the result of adding, common: true}",
            "main: sum",
            "main must be a meaning",
        ),
        ("fixed: true", "fixed: 'yes'", "fixed must be true or false"),
        (
            'example: "The sum of `2` and `3` is 5."',
            'example: "The sum of `2 is 5."',
            "meanings[0].example: a code span is not closed",
        ),
    ],
)
def test_an_object_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``block-field`` and ``code-span``: each object has its shape's fields, of their
    types, and no other; its text is Markdown held as a block's is."""
    book = with_entry(copy_book("good"), ENTRY.replace(old, new), ENTRY_ES.replace(old, new))
    assert said in messages(book)


def test_a_list_of_a_shape_is_a_list(copy_book: Callable[[str], Path]) -> None:
    entry = (
        ENTRY.split("meanings:")[0]
        + "meanings: one\nmain: {word: sum, gloss: g, common: true}\n```\n\n"
    )
    book = with_entry(copy_book("good"), entry, entry)
    assert "meanings must be a list of meaning" in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            "  - {word: sum, gloss: una cantidad de dinero, common: false}\n",
            "",
            "meanings has 1 items, the book's 2",
        ),
        (
            "{word: sum, gloss: una cantidad",
            "{word: suma, gloss: una cantidad",
            "meanings[1].word changed from the book's",
        ),
        (
            "La suma de `2` y `3` es 5.",
            "La suma de dos y tres es 5.",
            "meanings[0].example: code spans of the book missing",
        ),
        (
            "main: {word: sum, gloss: el resultado de sumar, common: true}",
            "main: {word: sum, gloss: el resultado de sumar, common: false}",
            "main.common changed from the book's",
        ),
    ],
)
def test_a_translation_translates_a_shape_s_text_and_keeps_the_rest(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``translation``: as many objects; the fields the shape does not translate, the
    book's; every code span of the text it translates, kept."""
    book = with_entry(copy_book("good"), translated=ENTRY_ES.replace(old, new))
    assert said in messages(book)


@pytest.mark.parametrize(
    ("toml", "said"),
    [
        ('[[shapes]]\nid = "a"\nfields = { b = "shape:meaning" }\n', "a shape holds no shape"),
        (
            '[[block_fields]]\nkind = "definition"\nfields = { x = "list:nothing" }\n',
            "names no declared shape 'nothing'",
        ),
        (
            '[[shapes]]\nid = "meaning"\nfields = { w = "text" }\n',
            "shapes 'meaning': declared twice",
        ),
        ('[[shapes]]\nid = "b"\nfields = { w = "date" }\n', "fields.w is not one of"),
    ],
)
def test_a_shape_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], toml: str, said: str
) -> None:
    """``book-toml``: one level deep, every shape a field names declared, each once."""
    book = with_entry(copy_book("good"))
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write("\n" + toml)
    assert said in messages(book)


def test_a_view_keeps_the_shapes(copy_book: Callable[[str], Path]) -> None:
    """A view rewrites ``book.toml``: without its shapes, its own blocks would name none."""
    book = with_entry(copy_book("good"))
    meta = tomllib.loads(audience._meta(read(book), frozenset()))
    assert meta["shapes"][0]["fields"] == {
        "word": "text",
        "gloss": "text",
        "example?": "text",
        "common": "bool",
    }
