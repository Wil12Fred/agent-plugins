"""An entity's attributes with a declared field's types (``bool``, ``shape:``, ``list:``,
possibly empty) and translated as one (``translatable``, ``free_code``,
``translation_only`` on ``[[entity_types]]``).

A grammar structure has a core flag, sources as objects and confusables that may be none;
its Spanish feedback is the translation's own. Each rule is refused on a mutation of the
good fixture book, beside its control."""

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
TYPES = """
[[shapes]]
id = "form"
fields = { label = "text", formula = "text", "example?" = "text" }
translatable = ["label", "example"]

[[entity_types]]
id = "structure"
title = "Structure"
attrs = { core = "bool", forms = "list:form", confusable_with = "list", gloss = "text", \
feedback = "text" }
translatable = ["forms", "gloss"]
free_code = ["gloss"]
translation_only = ["feedback"]
"""
ENTITY = """```entity
id: st-order
type: structure
name: Order of operations
text: Multiply before you add.
attrs:
  core: true
  confusable_with: []
  gloss: "First `x`, then `+`."
  forms:
    - {label: "the rule", formula: "a + b x c", example: "`2 + 3 x 4` is 14"}
source: 01-numbers.md#1.1
checked: 2026-01-01
```

"""
ENTITY_ES = (
    ENTITY.replace("name: Order of operations", "name: Orden de las operaciones")
    .replace("text: Multiply before you add.", "text: Multiplica antes de sumar.")
    .replace('gloss: "First `x`, then `+`."', 'gloss: "Primero el producto."')
    .replace('label: "the rule"', 'label: "la regla"')
    .replace('example: "`2 + 3 x 4` is 14"', 'example: "`2 + 3 x 4` es 14"')
    .replace("  core: true\n", "  core: true\n  feedback: Fíjate en el signo.\n")
)


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_entity(book: Path, mine: str = ENTITY, theirs: str = ENTITY_ES, toml: str = TYPES) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write(toml)
    edit(book / N1, THEOREM, mine + THEOREM)
    edit(book / ES1, THEOREM, theirs + THEOREM)
    return book


def test_an_entity_s_structured_attributes_are_checked_translated_and_shown(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the attribute rules below: a bool, an empty list, a list of objects, a
    freed gloss, a Spanish-only feedback; the translation leaves ``core`` and
    ``confusable_with`` out and has the book's."""
    theirs = ENTITY_ES.replace("  core: true\n", "").replace("  confusable_with: []\n", "")
    book = with_entity(copy_book("good"), theirs=theirs)
    assert rules(book) == []
    loaded = read(book)
    found = bundle.export(loaded)
    assert bundle.validate(found) == []
    es = next(b for b in found["translations"]["es"]["blocks"] if b["id"] == "st-order")
    assert es["fields"]["attrs"]["core"] is True and es["fields"]["attrs"]["confusable_with"] == []
    assert es["fields"]["attrs"]["feedback"] == "Fíjate en el signo."
    assert found["book"]["entity_types"][0]["translation_only"] == ["feedback"]
    with zipfile.ZipFile(epub.build(loaded, book.parent / "dist").epub) as z:
        page = z.read("OEBPS/01-numbers.xhtml").decode()
    assert "<th>core</th><td>true</td>" in page
    assert "label: the rule; formula: a + b x c" in page
    said = spoken.speak(loaded).chapters[0].text
    assert "core: yes; gloss:" in said  # the empty confusable_with says nothing


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("  core: true\n", "  core: 1\n", "attrs.core: must be true or false"),
        (
            '{label: "the rule", formula: "a + b x c", example: "`2 + 3 x 4` is 14"}',
            "{label: x}",
            "attrs.forms[0].formula is required by form",
        ),
        ("  forms:\n", "  forms: none\n  other:\n", "must be a list of form"),
    ],
)
def test_an_attribute_out_of_its_type_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``knowledge-type``: each attribute of its type, an object of its shape."""
    book = with_entity(copy_book("good"), ENTITY.replace(old, new), ENTITY_ES.replace(old, new))
    assert said in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            'formula: "a + b x c"',
            'formula: "a + b"',
            "attrs.forms[0].formula changed",
        ),
        (
            'example: "`2 + 3 x 4` es 14"',
            'example: "dos más tres por cuatro"',
            "attrs.forms[0].example: code spans of the book missing",
        ),
        ("  core: true\n", "  core: false\n", "attrs.core changed from the book's"),
        ('  gloss: "Primero el producto."\n', "", "attrs differ from the book: missing ['gloss']"),
    ],
)
def test_a_translated_entity_translates_only_what_its_type_says(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``translation``: an attribute the type does not translate is the book's; a shaped
    one is translated object by object with its code spans; a translated one is not
    inherited. The freed gloss drops its spans (the control, above)."""
    book = with_entity(copy_book("good"), theirs=ENTITY_ES.replace(old, new))
    assert said in messages(book)


def test_a_translation_only_attribute_is_refused_in_the_book(
    copy_book: Callable[[str], Path],
) -> None:
    mine = ENTITY.replace("  core: true\n", "  core: true\n  feedback: Look at the sign.\n")
    book = with_entity(copy_book("good"), mine=mine)
    assert "entity st-order: attrs.feedback is only in a translation" in messages(book)


def test_without_translatable_the_attributes_are_copied_whole(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the old rule: a type that translates nothing has its attributes copied
    unchanged, so a Spanish gloss is a change."""
    toml = TYPES.replace(
        'translatable = ["forms", "gloss"]\nfree_code = ["gloss"]\n'
        'translation_only = ["feedback"]\n',
        "",
    )
    theirs = ENTITY_ES.replace("  feedback: Fíjate en el signo.\n", "")
    book = with_entity(copy_book("good"), theirs=theirs, toml=toml)
    assert "attrs changed from the book's" in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            'translatable = ["forms", "gloss"]',
            'translatable = ["core", "gloss"]',
            "translatable 'core' is not a text, list or shaped attribute",
        ),
        (
            'attrs = { core = "bool"',
            'attrs = { core = "shape:none"',
            "names no declared shape 'none'",
        ),
    ],
)
def test_an_entity_type_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    book = with_entity(copy_book("good"), toml=TYPES.replace(old, new))
    assert said in messages(book)


def test_a_view_keeps_what_an_entity_type_translates(copy_book: Callable[[str], Path]) -> None:
    book = with_entity(copy_book("good"))
    kind = tomllib.loads(audience._meta(read(book), frozenset()))["entity_types"][0]
    assert (kind["translatable"], kind["free_code"], kind["translation_only"]) == (
        ["forms", "gloss"],
        ["gloss"],
        ["feedback"],
    )


def test_a_list_of_objects_may_be_empty(copy_book: Callable[[str], Path]) -> None:
    """A structure with no forms yet: ``forms: []`` is a list of none, not a missing list."""
    old = (
        '  forms:\n    - {label: "the rule", formula: "a + b x c", example: "`2 + 3 x 4` is 14"}\n'
    )
    old_es = (
        '  forms:\n    - {label: "la regla", formula: "a + b x c", example: "`2 + 3 x 4` es 14"}\n'
    )
    book = with_entity(
        copy_book("good"),
        ENTITY.replace(old, "  forms: []\n"),
        ENTITY_ES.replace(old_es, "  forms: []\n"),
    )
    assert rules(book) == []
