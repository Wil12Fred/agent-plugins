"""The book bundle: one book as data, described by ``bundle-v1.schema.json``.

What an application imports instead of reading the Markdown itself: the outline (locator
``<file>#<anchor>``, depth, title without ``*`` and backticks), each node's own text (its
heading line up to the next heading, byte for byte, so a chapter's file is its front
matter, if any, its preamble and its nodes' text; the front matter is carried as each
chapter's ``front_matter`` mapping, never as text), the concept map, every typed block with
the locator of its section, the hints and the translations.

Only a book that passes ``bookkit check`` is exported, and the same book always gives the
same bytes: nothing in a bundle depends on the time or the machine.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any

from opscore import jsonschema

from bookkit.audience import Visibility, view
from bookkit.book import BUILT_IN_EXERCISES, KINDS, Block, Book, Chapter, Node, Text, without_marks
from bookkit.errors import BookProblems
from bookkit.rules import check
from bookkit.spoken import languages, speak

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
    """Every way ``bundle`` departs from the schema; empty when it conforms. Beyond what a
    schema can say: a block's kind and an exercise's type are built-in or the book's."""
    found = jsonschema.validate(bundle, schema())
    if found or not isinstance(bundle, dict):
        return found
    book = bundle.get("book") or {}
    kinds = set(KINDS) | {t.get("id") for t in book.get("block_types") or []}
    types = set(BUILT_IN_EXERCISES) | {t.get("id") for t in book.get("exercise_types") or []}
    places = [("", bundle.get("blocks") or [])]
    places += [
        (f"translations/{lang}/", t.get("blocks") or [])
        for lang, t in (bundle.get("translations") or {}).items()
    ]
    for where, blocks in places:
        for k, block in enumerate(blocks):
            if block.get("kind") not in kinds:
                found.append(f"{where}blocks/{k}: kind {block.get('kind')!r} is not declared")
            elif block.get("kind") == "exercise" and block["fields"].get("type") not in types:
                kind = block["fields"].get("type")
                found.append(f"{where}blocks/{k}: exercise type {kind!r} is not declared")
    return found


def _chapter(chapter: Chapter) -> dict[str, Any]:
    found: dict[str, Any] = {
        "file": chapter.file,
        "number": chapter.number,
        "title": chapter.title,
        "preamble": chapter.preamble,
    }
    if chapter.front_matter:
        # metadata, never text: a value YAML reads as a date or the like is given as a string
        found["front_matter"] = json.loads(json.dumps(chapter.front_data or {}, default=str))
    return found


def _node(node: Node) -> dict[str, Any]:
    return {
        "locator": node.locator,
        "file": node.file,
        "anchor": node.anchor,
        "depth": node.depth,
        "title": node.title,
        "parent": node.parent or None,
        "text": without_marks(node.text),
    }


def _block(block: Block, book: Book) -> dict[str, Any]:
    """A typed block: its kind's own fields in ``fields``, and the fields the book declares
    for the kind (``[[block_fields]]``) apart in ``declared``, so ``fields`` keeps v1's shape."""
    shape = None if book.meta.block_type(block.kind) else book.meta.shape_of(block.kind, block.data)
    mine = shape.fields if shape is not None else {}
    found: dict[str, Any] = {
        "kind": block.kind,
        "id": block.id,
        "locator": block.locator,
        "fields": {k: v for k, v in block.data.items() if k != "id" and k not in mine},
    }
    declared = {k: v for k, v in block.data.items() if k in mine}
    if declared:
        found["declared"] = declared
    return found


class _Who:
    """Each part's ``audiences`` in a book that declares them: who may see it, in the book's
    order; and its ``lowest_audience``, the one of them that includes no other (None when
    there is not one). A view restricted to one audience names only the audiences it knows
    (itself and those it includes): what the others may see is none of its business."""

    def __init__(self, book: Book) -> None:
        self.seen = Visibility(book)
        self.knows = self.seen.knows.get(book.audience) if book.audience else None

    def __call__(self, item: dict[str, Any], seen: frozenset[str]) -> dict[str, Any]:
        if self.seen.declared:
            shown = seen if self.knows is None else seen & self.knows
            item["audiences"] = self.seen.listed(shown)
            item["lowest_audience"] = self.seen.lowest(shown)
        return item

    def node(self, item: dict[str, Any], node: Node) -> dict[str, Any]:
        return self(item, self.seen.node(node.locator))

    def block(self, item: dict[str, Any], block: Block) -> dict[str, Any]:
        return self(item, self.seen.block(block))


def _translation(text: Text, who: _Who, book: Book) -> dict[str, Any]:
    found: dict[str, Any] = {
        "chapters": [_chapter(c) for c in text.chapters],
        "outline": [
            who.node({"locator": n.locator, "title": n.title, "text": without_marks(n.text)}, n)
            for n in text.nodes
        ],
        "blocks": [who.block(_block(b, book), b) for b in text.blocks],
    }
    if text.levels is not None:
        found["levels"] = text.levels
    if text.concept_titles is not None:
        found["concepts"] = text.concept_titles
    return found


def export(book: Book, *, spoken: bool = False, audience: str | None = None) -> dict[str, Any]:
    """The bundle of ``book``; refuses a book that does not pass its check. ``spoken`` adds
    each language's spoken text (an optional field: without it the bytes are as before).
    ``audience`` exports only what that audience may see (:func:`bookkit.audience.view`);
    a book that declares audiences records, on each section and block, who may see it."""
    if audience and not book.audience:
        with view(book, audience) as shown:
            if shown is not book:
                return export(shown, spoken=spoken)
            # a public book, checked: every reader sees all of it
    report = check(book)
    if not report.ok:
        raise BookProblems(book.meta.id, report.problems)
    order = {n.locator: k for k, n in enumerate(book.nodes)}
    who = _Who(book)
    meta = book.meta.as_dict()
    if who.knows is not None:
        meta["audiences"] = [a for a in meta["audiences"] if a["id"] in who.knows]
    found: dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "book": meta,
        "chapters": [_chapter(c) for c in book.chapters],
        "outline": [who.node(_node(n), n) for n in book.nodes],
        "concepts": [who(c.as_dict(), who.seen.concept(c.id)) for c in book.concepts],
        "blocks": [who.block(_block(b, book), b) for b in book.blocks],
        "hints": {
            lang: {k: hints[k] for k in sorted(hints, key=lambda k: order.get(k, len(order)))}
            for lang, hints in sorted(book.hints.items())
        },
        "translations": {
            lang: _translation(text, who, book) for lang, text in sorted(book.translations.items())
        },
    }
    if book.audience:
        found["audience"] = book.audience
    if spoken:
        found["spoken"] = {lang: _spoken(book, lang) for lang in languages(book)}
    return found


def _spoken(book: Book, lang: str) -> dict[str, Any]:
    said = speak(book, lang)
    return {
        "chapters": [{"file": c.file, "text": c.text} for c in said.chapters],
        "unsaid": len(said.unsaid),
    }


def dumps(bundle: dict[str, Any]) -> str:
    """The bundle as written to a file: stable key order, UTF-8 text, a final newline."""
    return json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
