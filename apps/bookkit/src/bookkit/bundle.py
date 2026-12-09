"""The book bundle: one book as data, described by ``bundle-v1.schema.json``.

What an application imports instead of reading the Markdown itself: the outline (locator
``<file>#<anchor>``, depth, title without ``*`` and backticks), each node's own text (its
heading line up to the next heading, byte for byte, so a chapter's file is its preamble
followed by its nodes' text), the concept map, every typed block with the locator of its
section, the hints and the translations.

Only a book that passes ``bookkit check`` is exported, and the same book always gives the
same bytes: nothing in a bundle depends on the time or the machine.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any

from opscore import jsonschema

from bookkit.book import Block, Book, Chapter, Node, Text
from bookkit.errors import BookProblems
from bookkit.rules import check

FORMAT = "bookkit.bundle"
VERSION = 1
SCHEMA_FILE = "bundle-v1.schema.json"


@cache
def schema() -> dict[str, Any]:
    """The JSON Schema shipped with the package."""
    found: dict[str, Any] = json.loads(
        resources.files("bookkit").joinpath(SCHEMA_FILE).read_text(encoding="utf-8")
    )
    return found


def validate(bundle: Any) -> list[str]:
    """Every way ``bundle`` departs from the schema; empty when it conforms."""
    return jsonschema.validate(bundle, schema())


def _chapter(chapter: Chapter) -> dict[str, Any]:
    return {
        "file": chapter.file,
        "number": chapter.number,
        "title": chapter.title,
        "preamble": chapter.preamble,
    }


def _node(node: Node) -> dict[str, Any]:
    return {
        "locator": node.locator,
        "file": node.file,
        "anchor": node.anchor,
        "depth": node.depth,
        "title": node.title,
        "parent": node.parent or None,
        "text": node.text,
    }


def _block(block: Block) -> dict[str, Any]:
    return {
        "kind": block.kind,
        "id": block.id,
        "locator": block.locator,
        "fields": {k: v for k, v in block.data.items() if k != "id"},
    }


def _translation(text: Text) -> dict[str, Any]:
    return {
        "chapters": [_chapter(c) for c in text.chapters],
        "outline": [{"locator": n.locator, "title": n.title, "text": n.text} for n in text.nodes],
        "blocks": [_block(b) for b in text.blocks],
    }


def export(book: Book) -> dict[str, Any]:
    """The bundle of ``book``; refuses a book that does not pass its check."""
    report = check(book)
    if not report.ok:
        raise BookProblems(book.meta.id, report.problems)
    order = {n.locator: k for k, n in enumerate(book.nodes)}
    return {
        "format": FORMAT,
        "version": VERSION,
        "book": book.meta.as_dict(),
        "chapters": [_chapter(c) for c in book.chapters],
        "outline": [_node(n) for n in book.nodes],
        "concepts": [c.as_dict() for c in book.concepts],
        "blocks": [_block(b) for b in book.blocks],
        "hints": {
            lang: {k: hints[k] for k in sorted(hints, key=lambda k: order.get(k, len(order)))}
            for lang, hints in sorted(book.hints.items())
        },
        "translations": {
            lang: _translation(text) for lang, text in sorted(book.translations.items())
        },
    }


def dumps(bundle: dict[str, Any]) -> str:
    """The bundle as written to a file: stable key order, UTF-8 text, a final newline."""
    return json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
