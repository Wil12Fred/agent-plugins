"""The rules a whole book must keep, beyond what reading it already found.

* every internal link (``#n`` or ``NN-file.md#n``) resolves;
* ``00-contents.md`` lists exactly the chapters, sections and subsections, in order;
* every key of ``hints/<lang>.json`` and every locator of ``concept-map.json`` resolves, and
  each hints file covers every section and subsection;
* typed blocks: the fields of their kind and no others; ids unique in the book; an
  exercise's ``concept`` in the concept map and its ``level`` among ``book.toml`` levels;
  a choice answer among the options; every exercise with a solution;
* a translation has every chapter, the same anchors in the same order and the same code
  spans in each section; its typed blocks are the book's (same id, kind and section), though
  it may still lack some.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bookkit.book import (
    BLOCK_ID,
    CHAPTER_FILE,
    CONCEPT_MAP,
    CONTENTS,
    INLINE_CODE,
    LINK,
    Block,
    Book,
    Problem,
    Text,
    code_spans,
    fenced_lines,
    unclosed_code_span,
)

EXERCISE_TYPES = ("choice", "multi-choice", "short-answer", "fill-blank")
BLANK = "___"
"""What a fill-blank prompt marks its gap with."""

FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "definition": (frozenset({"id", "term", "text"}), frozenset()),
    "theorem": (frozenset({"id", "statement"}), frozenset({"name", "proof"})),
    "example": (frozenset({"id", "problem", "solution"}), frozenset()),
    "exercise": (
        frozenset({"id", "type", "level", "concept", "prompt", "answer", "hint", "solution"}),
        frozenset({"options", "figure"}),
    ),
    "mistake": (frozenset({"id", "concept", "wrong", "right", "why"}), frozenset()),
}
"""Required and optional fields of each kind."""

TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "definition": ("term", "text"),
    "theorem": ("name", "statement", "proof"),
    "example": ("problem", "solution"),
    "exercise": ("prompt", "hint", "solution"),
    "mistake": ("wrong", "right", "why"),
}
"""The fields that are Markdown, shown to a reader."""


@dataclass(frozen=True)
class Report:
    book: str
    problems: list[Problem]
    stats: dict[str, int]

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "ok": self.ok,
            "problems": [p.as_dict() for p in self.problems],
            "stats": self.stats,
        }

    def summary(self) -> str:
        s = self.stats
        line = (
            f"{self.book}: {s['chapters']} chapters, {s['sections']} sections, "
            f"{s['subsections']} subsections, {s['items']} items; {s['links']} internal links"
        )
        line += "".join(
            f"; {k}: {v}" for k, v in s.items() if k.startswith(("hints/", CONCEPT_MAP))
        )
        blocks = {k: v for k, v in s.items() if k.startswith("blocks.")}
        if blocks:
            line += "; " + ", ".join(f"{v} {k[7:]}" for k, v in blocks.items())
        return line


def check(book: Book) -> Report:
    problems = list(book.problems)
    links = _links(book.text, book.text.locators, book, problems, "")
    for lang, text in book.translations.items():
        _links(text, text.locators, book, problems, f"translations/{lang}/")
    _contents(book, problems)
    _hints(book, problems)
    _concepts(book, problems)
    _blocks(book, problems)
    _translations(book, problems)
    depths = Counter(n.depth for n in book.nodes)
    stats = {
        "chapters": depths[1],
        "sections": depths[2],
        "subsections": depths[3],
        "items": depths[4],
        "links": links,
    }
    for lang, hints in book.hints.items():
        stats[f"hints/{lang}.json"] = len(hints)
    if (book.path / CONCEPT_MAP).is_file():
        stats[CONCEPT_MAP] = len(book.concepts)
    for kind, count in sorted(Counter(b.kind for b in book.blocks).items()):
        stats[f"blocks.{kind}"] = count
    return Report(book.meta.id, problems, stats)


def _links(
    text: Text, anchors: Mapping[str, Any], book: Book, problems: list[Problem], prefix: str
) -> int:
    count = 0
    links = list(text.links)
    if not prefix:
        contents = book.path / CONTENTS
        if contents.is_file():
            for number, line in enumerate(contents.read_text(encoding="utf-8").splitlines(), 1):
                links += [(CONTENTS, number, t) for t in LINK.findall(INLINE_CODE.sub("", line))]
        for block in text.blocks:
            for name in TEXT_FIELDS[block.kind]:
                value = block.data.get(name)
                if isinstance(value, str):
                    found = LINK.findall(INLINE_CODE.sub("", value))
                    links += [(block.file, block.line, t) for t in found]
    for file, number, target in links:
        if re.match(r"^[a-z]+:", target):
            continue  # an external URL
        file_part, _, frag = target.partition("#")
        if file_part and not CHAPTER_FILE.match(file_part):
            continue  # a link to something that is not a chapter
        count += 1
        where = f"{prefix}{file}:{number}"
        if not frag:
            if not (book.path / file_part).exists():
                problems.append(Problem(where, "link", f"link {target} does not resolve"))
            continue
        if f"{file_part or file}#{frag}" not in anchors:
            problems.append(Problem(where, "link", f"link {target} does not resolve"))
    return count


def _contents(book: Book, problems: list[Problem]) -> None:
    listed = book.contents_listed
    if listed is None:
        problems.append(
            Problem(CONTENTS, "contents", "is missing (run `bookkit contents <book> --write`)")
        )
        return
    expected = [n.locator for n in book.nodes if n.depth <= 3]
    if listed != expected:
        missing = [loc for loc in expected if loc not in listed][:3]
        extra = [loc for loc in listed if loc not in expected][:3]
        detail = f"missing {missing}, unknown {extra}" if missing or extra else "order differs"
        problems.append(
            Problem(
                CONTENTS, "contents", f"is stale (run `bookkit contents <book> --write`): {detail}"
            )
        )


def _hints(book: Book, problems: list[Problem]) -> None:
    anchors = book.text.locators
    for lang, hints in book.hints.items():
        shown = f"hints/{lang}.json"
        for key in hints:
            if key not in anchors:
                problems.append(Problem(shown, "hints", f"locator {key} does not resolve"))
        absent = [n.locator for n in book.nodes if n.depth in (2, 3) and n.locator not in hints]
        if absent:
            problems.append(
                Problem(
                    shown,
                    "hints",
                    f"{len(absent)} sections or subsections have no hint, e.g. {absent[:3]}",
                )
            )


def _concepts(book: Book, problems: list[Problem]) -> None:
    anchors = book.text.locators
    levels = set(book.meta.levels)
    for concept in book.concepts:
        for locator in concept.sections:
            if locator not in anchors:
                problems.append(
                    Problem(
                        CONCEPT_MAP, "concept-map", f"{concept.id} -> {locator} does not resolve"
                    )
                )
        if concept.level and concept.level not in levels:
            problems.append(
                Problem(
                    CONCEPT_MAP,
                    "concept-map",
                    f"{concept.id}: level {concept.level!r} is not one of book.toml levels",
                )
            )


def _blocks(book: Book, problems: list[Problem]) -> None:
    seen: dict[str, str] = {}
    for block in book.blocks:
        for message, rule in block_problems(block, book):
            problems.append(Problem(block.where, rule, message))
        if block.id:
            if block.id in seen:
                problems.append(
                    Problem(
                        block.where, "block-id", f"id {block.id} already used at {seen[block.id]}"
                    )
                )
            else:
                seen[block.id] = block.where


def block_problems(block: Block, book: Book) -> list[tuple[str, str]]:
    """``(message, rule)`` for every way ``block`` breaks its kind's rules."""
    data = block.data
    kind = block.kind
    found: list[tuple[str, str]] = []

    def bad(message: str, rule: str = "block-field") -> None:
        found.append((f"{kind} {block.id or '(no id)'}: {message}", rule))

    required, optional = FIELDS[kind]
    for name in sorted(required - set(data)):
        bad(f"{name} is required", "block-solution" if name == "solution" else "block-field")
    for name in sorted(set(data) - required - optional):
        bad(f"unknown field {name!r}")
    ident = data.get("id")
    if "id" in data and not (isinstance(ident, str) and BLOCK_ID.match(ident)):
        bad("id must be text starting with a letter (letters, digits, '.', '_', '-')", "block-id")
    for name in TEXT_FIELDS[kind]:
        if name not in data:
            continue
        value = data[name]
        if not isinstance(value, str) or not value.strip():
            bad(
                f"{name} must be non-empty text"
                + (" (quote it in YAML)" if isinstance(value, int | float | bool) else ""),
                "block-solution" if name == "solution" else "block-field",
            )
            continue
        for offset, (line, fenced) in enumerate(fenced_lines(value)):
            if not fenced and unclosed_code_span(line) is not None:
                bad(f"{name}: a code span is not closed on line {offset + 1}", "code-span")
    if kind in ("exercise", "mistake") and "concept" in data:
        concept = data["concept"]
        if not isinstance(concept, str) or concept not in book.concept_ids:
            bad(f"concept {concept!r} is not in {CONCEPT_MAP}", "block-concept")
    if kind == "exercise":
        found += [(f"{kind} {block.id or '(no id)'}: {m}", r) for m, r in _exercise(data, book)]
    return found


def _exercise(data: Mapping[str, Any], book: Book) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    kind = data.get("type")
    if "type" in data and kind not in EXERCISE_TYPES:
        found.append((f"type {kind!r} is not one of {', '.join(EXERCISE_TYPES)}", "block-field"))
    if "level" in data:
        level = data["level"]
        if not book.meta.levels:
            found.append(("book.toml declares no levels", "block-level"))
        elif level not in book.meta.levels:
            found.append(
                (f"level {level!r} is not one of {', '.join(book.meta.levels)}", "block-level")
            )
    options = data.get("options")
    ids: list[str] = []
    if options is not None:
        if not isinstance(options, list) or not all(
            isinstance(o, dict)
            and set(o) == {"id", "text"}
            and isinstance(o["id"], str)
            and o["id"]
            and isinstance(o["text"], str)
            and o["text"].strip()
            for o in options
        ):
            found.append(("options must be a list of {id, text}, both text", "block-field"))
        else:
            ids = [o["id"] for o in options]
            if len(set(ids)) != len(ids):
                found.append(("option ids repeat", "block-field"))
    answer = data.get("answer")
    if kind in ("choice", "multi-choice"):
        if len(ids) < 2:
            found.append((f"a {kind} exercise needs at least two options", "block-answer"))
        elif kind == "choice" and (not isinstance(answer, str) or answer not in ids):
            found.append((f"answer {answer!r} is not one of the options {ids}", "block-answer"))
        elif kind == "multi-choice" and (
            not isinstance(answer, list)
            or not answer
            or len(set(map(str, answer))) != len(answer)
            or not all(isinstance(a, str) and a in ids for a in answer)
        ):
            found.append(
                (f"answer {answer!r} must be a list of distinct options of {ids}", "block-answer")
            )
    elif kind in ("short-answer", "fill-blank"):
        if options is not None:
            found.append((f"a {kind} exercise has no options", "block-field"))
        accepted = answer if isinstance(answer, list) else [answer]
        if "answer" in data and (
            not accepted or not all(isinstance(a, str) and a.strip() for a in accepted)
        ):
            found.append(
                ("answer must be text or a list of accepted text (quote numbers)", "block-answer")
            )
        prompt = data.get("prompt")
        if kind == "fill-blank" and isinstance(prompt, str) and BLANK not in prompt:
            found.append((f"a fill-blank prompt marks its gap with {BLANK}", "block-field"))
    figure = data.get("figure")
    if "figure" in data and not (
        isinstance(figure, dict)
        and isinstance(figure.get("kind"), str)
        and figure["kind"].strip()
        and _plain_json(figure)
    ):
        found.append(
            (
                "figure must be a mapping with a text `kind`, made of text, numbers, "
                "booleans, lists and mappings",
                "block-field",
            )
        )
    return found


def _plain_json(value: Any) -> bool:
    if isinstance(value, dict):
        return all(isinstance(k, str) and _plain_json(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_plain_json(v) for v in value)
    return value is None or isinstance(value, str | int | float | bool)


def _translations(book: Book, problems: list[Problem]) -> None:
    files = [c.file for c in book.chapters]
    for lang, text in book.translations.items():
        prefix = f"translations/{lang}/"
        theirs = [c.file for c in text.chapters]
        for name in files:
            if name not in theirs:
                problems.append(Problem(prefix + name, "translation", "chapter is not translated"))
        for name in theirs:
            if name not in files:
                problems.append(
                    Problem(prefix + name, "translation", "no such chapter in the book")
                )
        mine = [(n.locator, n.depth) for n in book.nodes if n.file in theirs]
        if [(n.locator, n.depth) for n in text.nodes] != mine:
            original = {loc for loc, _ in mine}
            translated = {n.locator for n in text.nodes}
            missing = sorted(original - translated)[:3]
            extra = sorted(translated - original)[:3]
            detail = f"missing {missing}, unknown {extra}" if missing or extra else "order differs"
            problems.append(Problem(prefix, "translation", f"anchors differ: {detail}"))
        own = text.locators
        for node in book.nodes:
            other = own.get(node.locator)
            if other is None:
                continue
            if sorted(code_spans(node.text)) != sorted(code_spans(other.text)):
                problems.append(
                    Problem(
                        f"{prefix}{other.file}:{other.line}",
                        "translation",
                        f"{node.locator}: code spans differ from the book",
                    )
                )
        known = {(b.locator, b.kind, b.id) for b in book.blocks}
        for block in text.blocks:
            if (block.locator, block.kind, block.id) not in known:
                problems.append(
                    Problem(
                        prefix + block.where,
                        "translation",
                        f"{block.kind} {block.id} is not in the book under {block.locator}",
                    )
                )
        for block in text.blocks:
            for message, rule in block_problems(block, book):
                problems.append(Problem(prefix + block.where, rule, message))
