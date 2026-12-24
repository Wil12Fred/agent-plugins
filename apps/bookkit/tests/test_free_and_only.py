"""What a declaration says of its fields beyond their types: ``free_code``, translated
fields whose code spans a translation may drop (a gloss that must not give the answer
away), and ``translation_only``, fields only a translation has (a note its readers need).

Each rule is refused on a mutation of the good fixture book, beside its control."""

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
TYPES = """
[[shapes]]
id = "meaning"
fields = { word = "text", gloss = "text", "note?" = "text" }
translatable = ["gloss"]
free_code = ["gloss"]
translation_only = ["note"]

[[exercise_types]]
id = "match"
answer = "any"
fields = { context = "text", "meanings?" = "list:meaning", "note?" = "text" }
translatable = ["context", "meanings"]
free_code = ["context"]
translation_only = ["note"]
"""
MATCH = """```exercise
id: ex-match
type: match
level: beginner
concept: order-of-operations
prompt: Match `put` with its meaning.
context: She `put` the book down.
meanings:
  - {word: put, gloss: "to place: `put` it here"}
answer: {a: "place"}
hint: Where did it go?
solution: To `put` is to place.
```

"""
MATCH_ES = (
    MATCH.replace("Match `put` with its meaning.", "Une `put` con su significado.")
    .replace("She `put` the book down.", "Ella dejó el libro.")
    .replace("to place: `put` it here", "colocar")
    .replace("Where did it go?", "¿Dónde quedó?")
    .replace("To `put` is to place.", "Colocar se dice `put`.")
)


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_match(book: Path, mine: str = MATCH, theirs: str = MATCH_ES, toml: str = TYPES) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write(toml)
    edit(book / N1, THEOREM, mine + THEOREM)
    edit(book / ES1, THEOREM, theirs + THEOREM)
    return book


# --- free_code ----------------------------------------------------------------------------


def test_a_free_field_may_drop_the_book_s_code_spans(copy_book: Callable[[str], Path]) -> None:
    """Control: ``context`` and the meaning's ``gloss`` are free, and their Spanish leaves
    `put` out, as the answer would otherwise be given away."""
    book = with_match(copy_book("good"))
    assert rules(book) == []
    assert bundle.validate(bundle.export(read(book))) == []


def test_without_free_code_the_spans_are_kept(copy_book: Callable[[str], Path]) -> None:
    """``translation``: the same translation, the fields not freed, is refused in each."""
    book = with_match(
        copy_book("good"),
        toml=TYPES.replace('free_code = ["gloss"]\n', "").replace('free_code = ["context"]\n', ""),
    )
    said = messages(book)
    assert "context: code spans of the book missing: `put`" in said
    assert "meanings[0].gloss: code spans of the book missing: `put`" in said


def test_a_built_in_field_is_never_free(copy_book: Callable[[str], Path]) -> None:
    """``translation``: the prompt is the exercise's own; its spans are kept, freed or not."""
    book = with_match(copy_book("good"), theirs=MATCH_ES.replace("Une `put`", "Une la palabra"))
    assert "prompt: code spans of the book missing: `put`" in messages(book)


def test_a_free_field_still_keeps_its_language_spans(copy_book: Callable[[str], Path]) -> None:
    """``translation``: a free field drops code, not the book's other-language runs."""
    mine = MATCH.replace(
        "context: She `put` the book down.", 'context: <span lang="es">Ella</span> put it.'
    )
    book = with_match(copy_book("good"), mine, MATCH_ES.replace("Ella dejó el libro.", "Lo dejó."))
    assert "context: language spans of the book missing: es" in messages(book)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            'free_code = ["context"]',
            'free_code = ["note"]',
            "free_code 'note' is not one of its translatable fields",
        ),
        (
            'free_code = ["context"]',
            'free_code = "context"',
            "free_code must be a list of field names",
        ),
        (
            'translation_only = ["note"]',
            'translation_only = ["context"]',
            "translation_only 'context' must be optional",
        ),
    ],
)
def test_a_field_list_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    toml = TYPES[: TYPES.index("[[exercise_types]]")] + TYPES[
        TYPES.index("[[exercise_types]]") :
    ].replace(old, new)
    book = with_match(copy_book("good"), toml=toml)
    assert said in messages(book)


# --- translation_only ---------------------------------------------------------------------


def test_a_translation_may_have_a_field_the_book_has_not(copy_book: Callable[[str], Path]) -> None:
    """A note on the exercise and on a meaning, only in Spanish: the check passes, and the
    translation's bundle carries them."""
    theirs = MATCH_ES.replace("context: Ella", "note: Un verbo irregular.\ncontext: Ella").replace(
        'gloss: "colocar"}', 'gloss: "colocar", note: igual en pasado}'
    )
    book = with_match(copy_book("good"), theirs=theirs)
    assert rules(book) == []
    found = bundle.export(read(book))
    item = next(b for b in found["translations"]["es"]["blocks"] if b["id"] == "ex-match")
    assert item["declared"]["note"] == "Un verbo irregular."
    assert item["declared"]["meanings"][0]["note"] == "igual en pasado"


def test_the_book_may_not_have_a_translation_only_field(copy_book: Callable[[str], Path]) -> None:
    """``block-field``: in the book's language a translation-only note is a field it does
    not have, on the exercise and on a meaning."""
    mine = MATCH.replace("context: She", "note: Irregular.\ncontext: She").replace(
        'gloss: "to place: `put` it here"}', 'gloss: "to place: `put` it here", note: same}'
    )
    book = with_match(copy_book("good"), mine=mine)
    said = messages(book)
    assert "exercise ex-match: note is only in a translation" in said
    assert "exercise ex-match: meanings[0].note is only in a translation" in said


def test_a_view_keeps_what_is_free_and_what_is_only_translated(
    copy_book: Callable[[str], Path],
) -> None:
    book = with_match(copy_book("good"))
    meta = tomllib.loads(audience._meta(read(book), frozenset()))
    assert meta["exercise_types"][0]["free_code"] == ["context"]
    assert meta["exercise_types"][0]["translation_only"] == ["note"]
    assert meta["shapes"][0]["free_code"] == ["gloss"]
    assert meta["shapes"][0]["translation_only"] == ["note"]


def test_a_translation_only_field_may_hold_objects(copy_book: Callable[[str], Path]) -> None:
    """A template's Spanish slots, ``{path, text?}`` rows: a ``list:slot`` only the
    translation has, each row of its shape; a row without text stands for none."""
    toml = """
[[shapes]]
id = "meaning"
fields = { word = "text", gloss = "text" }
translatable = ["gloss"]
free_code = ["gloss"]

[[shapes]]
id = "slot"
fields = { path = "text", "text?" = "text" }

[[exercise_types]]
id = "match"
answer = "any"
fields = { context = "text", "meanings?" = "list:meaning", "slots?" = "list:slot" }
translatable = ["context", "meanings"]
free_code = ["context"]
translation_only = ["slots"]
"""
    theirs = MATCH_ES.replace(
        "context: Ella", "slots:\n  - {path: a.b, text: tener}\n  - {path: a.c}\ncontext: Ella"
    )
    book = with_match(copy_book("good"), theirs=theirs, toml=toml)
    assert rules(book) == []
    edit(book / ES1, "  - {path: a.c}", "  - {text: x}")
    assert "slots[1].path is required by slot" in messages(book)
