"""Kinds and exercise types a book declares, a mistake's other pairs, a fact's several sources.

Each rule is refused on a mutation of a fixture book, beside its control: the same book written
right, which passes. A book with none of these checks and exports as before (the existing
suites hold that)."""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit

from bookkit import bundle, epub, knowledge, search, spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
THEOREM = "```theorem\nid: thm-distributive\n"
RULE_TYPE = """
[[block_types]]
id = "rule"
title = "Grammar rule"
fields = { statement = "text", "patterns?" = "list", level = "enum:a1,a2" }
translatable = ["statement"]
"""
RULE = (
    "```rule\nid: rule-order\nstatement: Multiply before you add.\n"
    "patterns: ['a + b x c']\nlevel: a1\n```\n\n"
)
RULE_ES = RULE.replace("Multiply before you add.", "Multiplica antes de sumar.")
EXERCISE_TYPES = """
[[exercise_types]]
id = "match"
answer = "any"

[[exercise_types]]
id = "gaps"
answer = "list"
"""
MATCH = """```exercise
id: ex-match
type: match
level: beginner
concept: order-of-operations
prompt: Match each expression with its value.
answer: {a: "14", b: "20"}
hint: Multiplication first.
solution: 2 + 3 x 4 is 14 and (2 + 3) x 4 is 20.
```

"""
MISTAKE = "why: Multiplication is done before addition, whatever the reading order.\n"
MISTAKE_ES = "why: La multiplicación va antes que la suma.\n"
MORE = (
    "more:\n"
    "  - {wrong: 1 + 2 x 3 = 9, right: 1 + 2 x 3 = 7}\n"
    "  - {wrong: 4 + 6 / 2 = 5, right: 4 + 6 / 2 = 7, note: Division counts as multiplication.}\n"
)
MORE_ES = MORE.replace("Division counts as multiplication.", "La división cuenta como un producto.")


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def declare(book: Path, toml: str) -> Path:
    with (book / "book.toml").open("a", encoding="utf-8") as file:
        file.write(toml)
    return book


def with_rule(book: Path) -> Path:
    """A declared ``rule`` in section 1.2, in the book and in its translation."""
    declare(book, RULE_TYPE)
    edit(book / N1, THEOREM, RULE + THEOREM)
    edit(book / ES1, THEOREM, RULE_ES + THEOREM)
    return book


def pages(book: Path) -> str:
    built = epub.build(read(book), book.parent / "dist")
    with zipfile.ZipFile(built.epub) as z:
        return "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))


# --- a kind the book declares ---------------------------------------------------------


def test_a_declared_kind_is_checked_exported_shown_heard_and_searched(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the kind rules below: a ``rule`` written right, translated."""
    book = with_rule(copy_book("good"))
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    rule = next(b for b in found["blocks"] if b["kind"] == "rule")
    assert rule["fields"] == {
        "statement": "Multiply before you add.",
        "patterns": ["a + b x c"],
        "level": "a1",
    }
    assert found["book"]["block_types"][0]["id"] == "rule"
    page = pages(book)
    assert 'class="block rule" id="b-rule-order"' in page
    assert "Grammar rule" in page and "Multiply before you add." in page
    assert "Grammar rule. Multiply before you add." in spoken.speak(read(book)).chapters[0].text
    loaded = read(book)
    served = [search.Served("good", loaded, None, search.index(loaded))]
    assert "rule-order" in [h["id"] for h in search.search(served, "multiply")["hits"]]


def test_without_the_declaration_the_fence_is_only_code(copy_book: Callable[[str], Path]) -> None:
    """A fence is a typed block when its kind is built-in or declared; otherwise it is code,
    so no writer's typo becomes a block."""
    book = copy_book("good")
    edit(book / N1, THEOREM, RULE + THEOREM)
    assert all(b.kind != "rule" for b in read(book).blocks)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("level: a1\n", "", "level is required"),
        ("level: a1\n", "level: c2\n", "level must be one of a1, a2"),
        ("level: a1\n", "level: a1\nnotes: x\n", "unknown field 'notes'"),
        ("id: rule-order\n", "", "id is required"),
        (
            "statement: Multiply before you add.\n",
            "statement: 3\n",
            "statement must be non-empty text",
        ),
        ("patterns: ['a + b x c']\n", "patterns: a + b\n", "patterns must be a list of text"),
    ],
)
def test_a_declared_block_of_the_wrong_shape_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, said: str
) -> None:
    """``block-field``: an id, the declared fields, each of its type, and no other."""
    book = with_rule(copy_book("good"))
    edit(book / N1, RULE, RULE.replace(old, new))
    assert "block-field" in rules(book)
    assert said in messages(book)


@pytest.mark.parametrize(
    ("toml", "said"),
    [
        ('id = "exercise"\nfields = { x = "text" }', "exercise is a kind of its own already"),
        ('id = "spoken"\nfields = { x = "text" }', "spoken is a kind of its own already"),
        ('id = "Rule"\nfields = { x = "text" }', "id must be lowercase letters, digits and -"),
        ('id = "rule"\nfields = { id = "text" }', "field 'id' is already one of the kind's own"),
        ('id = "rule"\nfields = { audience = "text" }', "field 'audience' is already one of"),
        ('id = "rule"\nfields = {}', "fields must be a table of name = type"),
        ('id = "rule"\nfields = { x = "date" }', "fields.x is not one of text, number, list"),
        ('id = "rule"\nfields = { x = "text" }\nshow = 1', "unknown key 'show'"),
    ],
)
def test_a_kind_that_is_not_one_is_refused(
    copy_book: Callable[[str], Path], toml: str, said: str
) -> None:
    """``book-toml``: a declared kind is a new name, and its fields leave ``id`` and
    ``audience`` to bookkit."""
    book = declare(copy_book("good"), f"\n[[block_types]]\n{toml}\n")
    assert "book-toml" in rules(book)
    assert said in messages(book)


def test_a_translation_copies_what_is_not_translatable(copy_book: Callable[[str], Path]) -> None:
    """``translation``: ``statement`` is translated (the control), ``patterns`` copied."""
    book = with_rule(copy_book("good"))
    edit(book / ES1, "patterns: ['a + b x c']", "patterns: ['a + b por c']")
    assert rules(book) == ["translation"]
    assert "patterns changed from the book's" in messages(book)


def test_a_bundle_holds_only_kinds_and_types_its_book_declares(
    copy_book: Callable[[str], Path],
) -> None:
    """The schema takes any kind's name; :func:`bundle.validate` holds it to the book's."""
    book = with_rule(copy_book("good"))
    declare(book, EXERCISE_TYPES)
    edit(book / N1, THEOREM, MATCH + THEOREM)
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    lost = {**found, "book": {k: v for k, v in found["book"].items() if k != "block_types"}}
    assert any("kind 'rule' is not declared" in m for m in bundle.validate(lost))
    lost = {**found, "book": {k: v for k, v in found["book"].items() if k != "exercise_types"}}
    assert any("exercise type 'match' is not declared" in m for m in bundle.validate(lost))


def test_a_view_for_one_audience_keeps_its_kinds_and_types(
    copy_book: Callable[[str], Path],
) -> None:
    """A view rewrites ``book.toml``; without the declarations its own blocks would be code
    and its exercises refused."""
    book = copy_book("support")
    declare(book, '\n[[block_types]]\nid = "note"\nfields = { text = "text" }\n' + EXERCISE_TYPES)
    for file in ("01-basics.md", "translations/es/01-basics.md"):
        edit(
            book / file,
            "```definition\nid: def-account\n",
            "```note\nid: n-1\ntext: Hello.\n```\n\n```definition\nid: def-account\n",
        )
    assert rules(book) == []
    found = bundle.export(read(book), audience="client")
    assert bundle.validate(found) == []
    assert [b["id"] for b in found["blocks"] if b["kind"] == "note"] == ["n-1"]
    assert [t["id"] for t in found["book"]["exercise_types"]] == ["match", "gaps"]


# --- an exercise type the book declares -------------------------------------------------


def test_a_declared_exercise_type_is_checked_shown_and_heard(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the type rules below: a ``match`` exercise whose answer is data. The
    EPUB shows it as JSON; the voice reads its solution, not a mapping."""
    book = declare(copy_book("good"), EXERCISE_TYPES)
    edit(book / N1, THEOREM, MATCH + THEOREM)
    assert rules(book) == []
    assert bundle.validate(bundle.export(read(book))) == []
    assert '<code>{"a": "14", "b": "20"}</code>' in pages(book)
    said = spoken.speak(read(book)).chapters[0].text
    answer = said[said.index("Match each expression") :]
    assert "is 14 and" in answer  # its solution
    assert "{" not in said and '"a"' not in said  # never the mapping


@pytest.mark.parametrize(
    ("old", "new", "rule", "said"),
    [
        ("type: match", "type: dialogue", "block-field", "type 'dialogue' is not one of choice"),
        ('answer: {a: "14", b: "20"}', "answer: {}", "block-answer", "a match answer is data"),
        ("type: match", "type: gaps", "block-answer", "a gaps answer is a list of non-empty text"),
    ],
)
def test_an_exercise_of_an_undeclared_type_or_the_wrong_answer_is_refused(
    copy_book: Callable[[str], Path], old: str, new: str, rule: str, said: str
) -> None:
    """``block-field`` and ``block-answer``: the type is the book's, the answer its shape."""
    book = declare(copy_book("good"), EXERCISE_TYPES)
    edit(book / N1, THEOREM, MATCH.replace(old, new) + THEOREM)
    assert rule in rules(book)
    assert said in messages(book)


@pytest.mark.parametrize(
    ("toml", "said"),
    [
        ('id = "choice"', "choice is a built-in type"),
        ('id = "match"\nanswer = "number"', "answer must be one of text, list, any"),
        ('id = "match"\nanswer = "any"\n\n[[exercise_types]]\nid = "match"', "declared twice"),
    ],
)
def test_an_exercise_type_that_is_not_one_is_refused(
    copy_book: Callable[[str], Path], toml: str, said: str
) -> None:
    book = declare(copy_book("good"), f"\n[[exercise_types]]\n{toml}\n")
    assert "book-toml" in rules(book)
    assert said in messages(book)


# --- a mistake's other pairs ------------------------------------------------------------


def test_a_mistakes_other_pairs_are_checked_shown_and_heard(
    copy_book: Callable[[str], Path],
) -> None:
    """Control for the pair rules below: two more pairs, one with a note, translated."""
    book = copy_book("good")
    edit(book / N1, MISTAKE, MISTAKE + MORE)
    edit(book / ES1, MISTAKE_ES, MISTAKE_ES + MORE_ES)
    assert rules(book) == []
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    mistake = next(b for b in found["blocks"] if b["id"] == "mis-left-to-right")
    assert len(mistake["fields"]["more"]) == 2
    assert "Division counts as multiplication." in pages(book)
    said = spoken.speak(read(book)).chapters[0].text
    assert "Note: Division counts as multiplication." in said
    es = spoken.speak(read(book), "es").chapters[0].text
    assert "Nota: La división cuenta como un producto." in es


@pytest.mark.parametrize(
    ("more", "rule", "said"),
    [
        ("more: []\n", "block-field", "more must be a list of {wrong, right, note?}"),
        ("more:\n  - {wrong: a}\n", "block-field", "more[0] must be {wrong, right, note?}"),
        ("more:\n  - {wrong: a, right: b, why: c}\n", "block-field", "more[0] must be"),
        ("more:\n  - {wrong: a, right: 3}\n", "block-field", "each non-empty text"),
        ("more:\n  - {wrong: '`a', right: b}\n", "code-span", "more[0].wrong: a code span"),
    ],
)
def test_a_pair_that_is_not_one_is_refused(
    copy_book: Callable[[str], Path], more: str, rule: str, said: str
) -> None:
    book = copy_book("good")
    edit(book / N1, MISTAKE, MISTAKE + more)
    assert rule in rules(book)
    assert said in messages(book)


def test_a_translation_keeps_as_many_pairs(copy_book: Callable[[str], Path]) -> None:
    """``translation``: a pair translated is the book's pair; a pair dropped is not."""
    book = copy_book("good")
    edit(book / N1, MISTAKE, MISTAKE + MORE)
    edit(book / ES1, MISTAKE_ES, MISTAKE_ES + MORE_ES.split("  - {wrong: 4")[0])
    assert rules(book) == ["translation"]
    assert "more has 1 pairs, the book's 2" in messages(book)


# --- a fact read in several places -------------------------------------------------------


@pytest.fixture
def payments(tmp_path: Path) -> Path:
    target = tmp_path / "library"
    shutil.copytree(FIXTURES.parent / "library", target)
    return target / "payments"


def test_a_source_may_be_a_list(payments: Path) -> None:
    """A fact may come from several places; a report joins them."""
    edit(
        payments / "01-gateways.md",
        "source: https://gateway-a.example/docs\n",
        "source: [https://gateway-a.example/docs, 02-integration.md#2.1]\n",
    )
    assert rules(payments) == []
    fact = next(f for f in knowledge.facts(read(payments)) if f.ref == "gw-a")
    assert fact.source == "https://gateway-a.example/docs; 02-integration.md#2.1"
    assert bundle.validate(bundle.export(read(payments))) == []


@pytest.mark.parametrize("source", ["[]", "[docs, '']", "{a: b}"])
def test_an_empty_or_odd_source_is_refused(payments: Path, source: str) -> None:
    """``provenance``: a list holds at least one source, each non-empty text."""
    edit(
        payments / "01-gateways.md",
        "source: https://gateway-a.example/docs\n",
        f"source: {source}\n",
    )
    assert "provenance" in rules(payments)
