"""``bookkit export``: the bundle validates against the shipped schema, is deterministic, and
carries what an application imports today (locator, depth, title, each node's own text)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit
from opscore import jsonschema

from bookkit import bundle
from bookkit.book import read
from bookkit.errors import BookProblems


def test_the_shipped_schema_is_a_schema_the_validator_accepts() -> None:
    """Rule: every keyword of the schema is one the validator implements, so it never
    validates more loosely than written."""
    assert jsonschema.check(bundle.schema()) == []
    assert bundle.schema()["$id"] == "bundle-v1.schema.json"


def test_the_bundle_of_the_good_book_validates_and_is_deterministic() -> None:
    """Acceptance 3: the bundle conforms, and two exports are byte-identical."""
    data = bundle.export(read(FIXTURES / "good"))
    assert bundle.validate(data) == []
    again = bundle.dumps(bundle.export(read(FIXTURES / "good")))
    assert bundle.dumps(data) == again
    assert data["format"] == "bookkit.bundle" and data["version"] == 1


def test_a_tampered_bundle_fails_the_schema() -> None:
    """Control: the schema can fail: a block of an unknown kind, an exercise with no
    solution, a bad locator."""
    data = bundle.export(read(FIXTURES / "good"))
    for damage in (
        lambda d: d["blocks"][0].update(kind="note"),
        lambda d: d["blocks"][1]["fields"].pop("solution"),
        lambda d: d["outline"][0].update(locator="numbers#1"),
    ):
        broken = copy.deepcopy(data)
        damage(broken)
        assert bundle.validate(broken), damage


def test_the_outline_is_what_an_importer_reads_and_rebuilds_every_file() -> None:
    """Rule: a node carries ``<file>#<anchor>``, its depth and its title without ``*`` and
    backticks; a chapter's file is its preamble and its nodes' text, byte for byte."""
    data = bundle.export(read(FIXTURES / "good"))
    first = data["outline"][1]
    assert {k: first[k] for k in ("locator", "depth", "title", "parent")} == {
        "locator": "01-numbers.md#1.1",
        "depth": 2,
        "title": "Place value",
        "parent": "01-numbers.md#1",
    }
    assert first["text"].startswith('## <a id="1.1"></a>1.1 Place value\n')
    assert '<a id="1.1.1">' not in first["text"], "a node owns only the text up to the next heading"
    for chapter in data["chapters"]:
        rebuilt = chapter["preamble"] + "".join(
            n["text"] for n in data["outline"] if n["file"] == chapter["file"]
        )
        assert rebuilt == (FIXTURES / "good" / chapter["file"]).read_text(encoding="utf-8")


def test_blocks_concepts_hints_and_translations_are_carried() -> None:
    """Rule: every typed block with its section, the concept map in one shape whatever form
    the file used, the hints by language, the translation's outline and blocks."""
    data = bundle.export(read(FIXTURES / "good"))
    exercise = next(b for b in data["blocks"] if b["id"] == "ex-simplest-blank")
    assert exercise["locator"] == "02-fractions.md#2.1.1"
    assert exercise["fields"]["figure"] == {
        "kind": "fraction-bar",
        "parts": 8,
        "shaded": 6,
        "caption": "Six of eight equal parts shaded.",
    }
    concepts = {c["id"]: c for c in data["concepts"]}
    assert concepts["order-of-operations"] == {
        "id": "order-of-operations",
        "title": None,
        "level": None,
        "sections": ["01-numbers.md#1.2"],
    }
    assert concepts["place-value"]["level"] == "beginner"
    assert list(data["hints"]["es"])[0] == "01-numbers.md#1.1"
    es = data["translations"]["es"]
    assert es["outline"][0] == {
        "locator": "01-numbers.md#1",
        "title": "Números",
        "text": '# <a id="1"></a>1 Números\n\n',
    }
    assert len(es["blocks"]) == len(data["blocks"])
    for chapter in es["chapters"]:
        files = {n["locator"]: n["file"] for n in data["outline"]}
        rebuilt = chapter["preamble"] + "".join(
            n["text"] for n in es["outline"] if files[n["locator"]] == chapter["file"]
        )
        translated = FIXTURES / "good" / "translations" / "es" / chapter["file"]
        assert rebuilt == translated.read_text(encoding="utf-8"), "each section's text, verbatim"
    json.dumps(data)


def test_a_book_that_fails_its_check_is_not_exported(copy_book: Callable[[str], Path]) -> None:
    """Rule: a bundle of a broken book would be wrong data; the refusal lists the problems."""
    book = copy_book("good")
    edit(book / "01-numbers.md", "answer: b\n", "answer: z\n")
    with pytest.raises(BookProblems) as raised:
        bundle.export(read(book))
    # The translation still has the old answer, which the book no longer gives.
    assert sorted(p.rule for p in raised.value.problems) == ["block-answer", "translation"]
