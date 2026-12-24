"""An exercise that needs no hint, the texts of a book's levels, and declared fields a
translation inherits.

Each rule is refused on a mutation of a fixture book, beside its control: the same book written
right, which passes. A book with none of these checks and exports as before (the existing
suites hold that)."""

from __future__ import annotations

import re
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import audience, bundle, epub
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
EXERCISE = "```exercise\nid: ex-order-multi\n"
HINT, HINT_ES = "hint: Do the multiplication first.\n", "hint: Primero la multiplicación.\n"
LEVELS = 'levels = ["beginner", "intermediate", "advanced"]\n'
TABLES = """
[[levels]]
id = "beginner"
title = "Beginner"
objective = "Add and multiply whole numbers."
description = "The first module: place value and the order of operations."

[[levels]]
id = "intermediate"
objective = "Work with fractions."

[[levels]]
id = "advanced"
"""
LEVELS_ES = """[beginner]
title = "Principiante"
objective = "Sumar y multiplicar números enteros."
description = "El primer módulo: el valor posicional y el orden de las operaciones."

[intermediate]
objective = "Trabajar con fracciones."
"""
FIELDS = """
[[block_fields]]
kind = "exercise"
fields = { "assessments?" = "list", "feedback?" = "text" }
translatable = ["feedback"]
"""


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def declare(book: Path, toml: str) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write(toml)
    return book


def without_hint(book: Path) -> Path:
    """``ex-order-multi`` without its hint, in the book and in its translation."""
    edit(book / N1, HINT, "")
    edit(book / ES1, HINT_ES, "")
    return book


def both(book: Path, old: str, new: str) -> None:
    for file in (N1, ES1):
        edit(book / file, old, new)


def with_levels(book: Path, translated: str | None = LEVELS_ES) -> Path:
    """The good book's levels as ``[[levels]]`` tables, and the translation's texts."""
    edit(book / "book.toml", LEVELS, "")
    declare(book, TABLES)
    if translated is not None:
        (book / "translations/es/levels.toml").write_text(translated, encoding="utf-8")
    return book


def title_page(book: Path) -> str:
    built = epub.build(read(book), book.parent / "dist")
    with zipfile.ZipFile(built.epub) as z:
        return z.read("OEBPS/titlepage.xhtml").decode()


# --- an exercise that needs no hint ----------------------------------------------------------


def test_an_exam_item_may_have_no_hint(copy_book: Callable[[str], Path]) -> None:
    """``block-field``: a practice exercise without a hint is refused (the rule mock exams
    broke: 91 imported items had none); marked ``use: exam``, the same exercise passes."""
    book = without_hint(copy_book("good"))
    assert rules(book) == ["block-field", "block-field"]
    assert "ex-order-multi: hint is required" in messages(book)
    both(book, EXERCISE, EXERCISE + "use: exam\n")
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    item = next(b for b in found["blocks"] if b["id"] == "ex-order-multi")
    assert item["fields"]["use"] == "exam" and "hint" not in item["fields"]


def test_practice_written_out_still_needs_its_hint(copy_book: Callable[[str], Path]) -> None:
    """``use: practice`` is the default said aloud: it asks for the hint as before."""
    book = without_hint(copy_book("good"))
    both(book, EXERCISE, EXERCISE + "use: practice\n")
    assert "ex-order-multi: hint is required" in messages(book)


def test_an_exam_item_may_still_have_a_hint(copy_book: Callable[[str], Path]) -> None:
    """Control: ``use: exam`` makes the hint optional, not forbidden."""
    book = copy_book("good")
    both(book, EXERCISE, EXERCISE + "use: exam\n")
    assert rules(book) == []


def test_a_use_that_is_not_practice_or_exam_is_refused(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    both(book, EXERCISE, EXERCISE + "use: quiz\n")
    assert "use 'quiz' is not one of practice, exam" in messages(book)


def test_a_translation_keeps_the_use_of_the_book(copy_book: Callable[[str], Path]) -> None:
    """``translation``: ``use`` is copied like ``level``; an item that is an exam in the book
    is one in every language."""
    book = copy_book("good")
    edit(book / N1, EXERCISE, EXERCISE + "use: exam\n")
    edit(book / ES1, EXERCISE, EXERCISE + "use: practice\n")
    assert "use changed from the book's: 'exam' -> 'practice'" in messages(book)


PARSONS = """
[[exercise_types]]
id = "parsons"
answer = "list"
hint = false
"""
ORDER = """```exercise
id: ex-parsons
type: parsons
level: beginner
concept: order-of-operations
prompt: Put the steps in order.
answer: [multiply, add]
solution: Multiply first, then add.
```

"""
THEOREM = "```theorem\nid: thm-distributive\n"


def test_a_declared_type_may_say_its_exercises_need_no_hint(
    copy_book: Callable[[str], Path],
) -> None:
    """``block-field``: with ``hint = false`` a ``parsons`` exercise passes without a hint;
    the same type without that line asks for one, as every other type does."""
    book = declare(copy_book("good"), PARSONS)
    edit(book / N1, THEOREM, ORDER + THEOREM)
    edit(
        book / ES1, THEOREM, ORDER.replace("Put the steps in order.", "Ordena los pasos.") + THEOREM
    )
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    assert found["book"]["exercise_types"] == [{"id": "parsons", "answer": "list", "hint": False}]
    edit(book / "book.toml", "hint = false\n", "")
    assert "ex-parsons: hint is required" in messages(book)


def test_a_hint_switch_that_is_not_true_or_false_is_refused(
    copy_book: Callable[[str], Path],
) -> None:
    book = declare(copy_book("good"), PARSONS.replace("hint = false", 'hint = "no"'))
    assert "exercise_types 'parsons': hint must be true or false" in messages(book)


# --- the texts of a book's levels ------------------------------------------------------------


def test_levels_described_in_book_toml_are_checked_exported_and_shown(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the level rules below: tables with texts, a level with none, and the
    translation's ``levels.toml``. An exercise's ``level`` still names one of them."""
    book = with_levels(copy_book("good"))
    assert rules(book) == []
    loaded = read(book)
    assert loaded.meta.levels == ("beginner", "intermediate", "advanced")
    found = bundle.export(loaded)
    assert bundle.validate(found) == []
    assert found["book"]["levels"] == ["beginner", "intermediate", "advanced"]
    assert found["book"]["level_texts"] == [
        {
            "id": "beginner",
            "title": "Beginner",
            "objective": "Add and multiply whole numbers.",
            "description": "The first module: place value and the order of operations.",
        },
        {"id": "intermediate", "objective": "Work with fractions."},
        {"id": "advanced"},
    ]
    assert found["translations"]["es"]["levels"]["intermediate"] == {
        "objective": "Trabajar con fracciones."
    }
    page = title_page(book)
    assert "<strong>Beginner</strong>" in page and "Add and multiply whole numbers." in page
    assert "<strong>intermediate</strong>" in page and "<strong>advanced</strong>" not in page


def test_levels_given_as_text_and_as_tables_mix(copy_book: Callable[[str], Path]) -> None:
    """Control: a plain id beside a table, in one list."""
    book = copy_book("good")
    edit(
        book / "book.toml",
        LEVELS,
        'levels = ["beginner", {id = "intermediate", objective = "Work with fractions."}, '
        '"advanced"]\n',
    )
    (book / "translations/es/levels.toml").write_text(
        '[intermediate]\nobjective = "Trabajar con fracciones."\n', encoding="utf-8"
    )
    assert rules(book) == []
    assert read(book).meta.level("intermediate") is not None
    assert read(book).meta.level("beginner") is None


@pytest.mark.parametrize(
    ("table", "said"),
    [
        ('[[levels]]\nid = "x"\ngoal = "y"\n', "levels 'x': unknown key 'goal'"),
        ('[[levels]]\ntitle = "x"\n', "a [[levels]] table needs an id"),
        ('[[levels]]\nid = "x"\nobjective = 3\n', "levels 'x': objective must be text"),
    ],
)
def test_a_level_table_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], table: str, said: str
) -> None:
    """``book-toml``: what a level may hold is its id and three texts."""
    book = copy_book("good")
    edit(book / "book.toml", LEVELS, "")
    declare(book, TABLES + "\n" + table)
    (book / "translations/es/levels.toml").write_text(LEVELS_ES, encoding="utf-8")
    assert said in messages(book)


def test_a_translation_without_levels_toml_is_refused(copy_book: Callable[[str], Path]) -> None:
    """``translation``: a book that describes its levels has them described in every
    language; a translation that forgets the file says which levels it misses."""
    book = with_levels(copy_book("good"), translated=None)
    assert rules(book) == ["translation"]
    assert "missing: the book describes levels ['beginner', 'intermediate']" in messages(book)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (
            lambda t: t + '\n[expert]\nobjective = "x"\n',
            "[expert] is not a level the book describes",
        ),
        (
            lambda t: t.replace("[intermediate]\n", '[intermediate]\ntitle = "Intermedio"\n'),
            "[intermediate] has ['title']; the book's has ['objective']",
        ),
        (
            lambda t: re.sub(r'description = "[^"]*"\n', "", t),
            "[beginner] does not translate ['description']",
        ),
        (lambda t: t.replace('"Trabajar con fracciones."', '""'), "must be a table of non-empty"),
        (lambda t: t + "[broken", "not valid TOML"),
    ],
)
def test_a_translation_s_levels_toml_matches_the_book_s(
    copy_book: Callable[[str], Path], change: Callable[[str], str], said: str
) -> None:
    """``translation``: the same levels with the same texts; nothing more, nothing less."""
    book = with_levels(copy_book("good"), translated=change(LEVELS_ES))
    assert "translation" in rules(book)
    assert said in messages(book)


def test_a_book_without_level_texts_needs_no_levels_toml(copy_book: Callable[[str], Path]) -> None:
    """Control: plain ids, the format before, ask nothing of a translation."""
    assert rules(copy_book("good")) == []


def test_a_view_keeps_the_level_texts_and_the_hint_switch(
    copy_book: Callable[[str], Path],
) -> None:
    """A view rewrites ``book.toml`` and copies the translations: without the tables and
    ``levels.toml``, it would refuse its own translation, or lose the texts."""
    book = copy_book("support")
    edit(
        book / "book.toml",
        'levels = ["basic", "advanced"]\n',
        'levels = [{id = "basic", objective = "Use the app."}, "advanced"]\n',
    )
    declare(book, '\n[[exercise_types]]\nid = "parsons"\nanswer = "list"\nhint = false\n')
    (book / "translations/es/levels.toml").write_text(
        '[basic]\nobjective = "Usar la app."\n', encoding="utf-8"
    )
    assert rules(book) == []
    found = bundle.export(read(book), audience="client")
    assert bundle.validate(found) == []
    assert found["book"]["level_texts"] == [{"id": "basic", "objective": "Use the app."}]
    assert found["translations"]["es"]["levels"] == {"basic": {"objective": "Usar la app."}}
    meta = tomllib.loads(audience._meta(read(book), frozenset()))
    assert meta["exercise_types"] == [{"id": "parsons", "answer": "list", "hint": False}]


# --- declared fields a translation inherits ---------------------------------------------------


def test_a_translation_inherits_the_declared_fields_it_does_not_translate(
    copy_book: Callable[[str], Path],
) -> None:
    """A translated exercise leaves out ``assessments`` (declared, not translatable) and has
    the book's: check passes and the translation's bundle carries it."""
    book = declare(copy_book("good"), FIELDS)
    edit(book / N1, EXERCISE, EXERCISE + "assessments: [practice]\nfeedback: Look again.\n")
    edit(book / ES1, EXERCISE, EXERCISE + "feedback: Mira otra vez.\n")
    assert rules(book) == []
    found = bundle.export(read(book))
    item = next(b for b in found["translations"]["es"]["blocks"] if b["id"] == "ex-order-multi")
    assert item["declared"] == {"feedback": "Mira otra vez.", "assessments": ["practice"]}


def test_an_inherited_field_written_anyway_must_equal_the_book_s(
    copy_book: Callable[[str], Path],
) -> None:
    """``translation``: written out, it is compared as before; equal passes (control),
    different is refused."""
    book = declare(copy_book("good"), FIELDS)
    edit(book / N1, EXERCISE, EXERCISE + "assessments: [practice]\n")
    edit(book / ES1, EXERCISE, EXERCISE + "assessments: [practice]\n")
    assert rules(book) == []
    edit(book / ES1, "assessments: [practice]\n", "assessments: [exam]\n")
    assert "assessments changed from the book's" in messages(book)


def test_a_translatable_field_is_not_inherited(copy_book: Callable[[str], Path]) -> None:
    """``translation``: ``feedback`` is translated, so a translation without it is missing
    it: inheriting it would show the book's language in the translation."""
    book = declare(copy_book("good"), FIELDS)
    edit(book / N1, EXERCISE, EXERCISE + "feedback: Look again.\n")
    assert "fields differ from the book: missing ['feedback']" in messages(book)


# --- a translation's concept titles ----------------------------------------------------------

TITLES_ES = '{"place-value": "Valor posicional", "equivalent-fractions": "Fracciones equivalentes"}'


def with_titles(book: Path, titles: str = TITLES_ES) -> Path:
    (book / "translations/es/concepts.json").write_text(titles, encoding="utf-8")
    return book


def test_a_translation_titles_the_book_s_concepts(copy_book: Callable[[str], Path]) -> None:
    """Control for the title rules below: both titled concepts translated, and the bundle
    carries them under the translation. One left out is no error (its section's title)."""
    book = with_titles(copy_book("good"))
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    assert found["translations"]["es"]["concepts"] == {
        "place-value": "Valor posicional",
        "equivalent-fractions": "Fracciones equivalentes",
    }
    with_titles(book, '{"place-value": "Valor posicional"}')
    assert rules(book) == []


@pytest.mark.parametrize(
    ("titles", "said"),
    [
        ('{"place-values": "Valor"}', "place-values is not in concept-map.json"),
        ('{"order-of-operations": "Orden"}', "order-of-operations has no title in concept-map"),
        ('{"place-value": ""}', "place-value: title must be non-empty text"),
        ('["place-value"]', "must be an object of concept titles"),
        ("{", "invalid JSON"),
    ],
)
def test_a_concept_title_the_book_does_not_have_is_refused(
    copy_book: Callable[[str], Path], titles: str, said: str
) -> None:
    """``translation``: a title for a concept the map lacks, or for one the book leaves to
    its section's title, translates nothing the book says."""
    book = with_titles(copy_book("good"), titles)
    assert rules(book) == ["translation"]
    assert said in messages(book)


def test_a_view_keeps_only_the_titles_of_the_concepts_it_shows(
    copy_book: Callable[[str], Path],
) -> None:
    """A concept a client may not know keeps its title hidden in every language."""
    book = copy_book("support")
    (book / "translations/es/concepts.json").write_text(
        '{"sign-in": "Iniciar sesión", "tables": "Tablas"}', encoding="utf-8"
    )
    assert rules(book) == []
    found = bundle.export(read(book), audience="client")
    assert bundle.validate(found) == []
    assert found["translations"]["es"]["concepts"] == {"sign-in": "Iniciar sesión"}
    assert "Tablas" not in bundle.dumps(found)


# --- a book whose exercises need no hint -------------------------------------------------


def test_a_book_may_say_no_exercise_needs_a_hint(copy_book: Callable[[str], Path]) -> None:
    """``[require] hint = false``: a practice exercise without a hint passes; the same book
    without the line refuses it (the control, above). A hint written is still checked."""
    book = without_hint(copy_book("good"))
    declare(book, "\n[require]\nhint = false\n")
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    edit(book / N1, "hint: Count the places from the right.", "hint: ''")
    assert "hint must be non-empty text" in messages(book)


def test_a_view_of_a_book_without_hints_is_one_too(copy_book: Callable[[str], Path]) -> None:
    """A view rewrites ``book.toml`` and checks itself again: without the line, it would
    refuse the exercises its book passed."""
    book = copy_book("support")
    for file in ("01-basics.md", "translations/es/01-basics.md"):
        path = book / file
        path.write_text(
            "\n".join(
                x for x in path.read_text(encoding="utf-8").split("\n") if not x.startswith("hint:")
            ),
            encoding="utf-8",
        )
    assert "hint is required" in messages(book)
    declare(book, "\n[require]\nhint = false\n")
    assert rules(book) == []
    assert bundle.validate(bundle.export(read(book), audience="client")) == []


def test_require_hint_is_true_or_false(copy_book: Callable[[str], Path]) -> None:
    book = declare(copy_book("good"), '\n[require]\nhint = "no"\n')
    assert "require.hint must be true or false" in messages(book)
