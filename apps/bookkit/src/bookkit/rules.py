"""The rules a whole book must keep, beyond what reading it already found.

* every internal link (``#n`` or ``NN-file.md#n``) resolves;
* ``00-contents.md`` lists exactly the chapters, sections and subsections, in order;
* every key of ``hints/<lang>.json`` and every locator of ``concept-map.json`` resolves, and
  each hints file covers every section and subsection;
* typed blocks: the fields of their kind and no others; ids unique in the book; an
  exercise's ``concept`` in the concept map and its ``level`` among ``book.toml`` levels;
  a choice answer among the options; every exercise with a solution, and with a hint
  unless it is an exam item (``use: exam``) or of a type with ``hint = false``; the fields a book
  declares for a kind (``[[block_fields]]``) present and of their type;
* a lesson is its section's first typed block, one per section, its items blocks of the book
  that are not lessons;
* a translation (declared in ``book.toml`` ``[translations]``, else every folder under
  ``translations/``) has every chapter and the same headings: the same anchors and numbers
  at the same levels, in the same order. Section by section it keeps what is not prose: every
  code span, URL and link target of the book (it may add code spans), its code blocks byte
  for byte and its tables with as many rows. Its typed blocks are the book's (same id, kind
  and section), though it may still lack some, with the same fields; ``type``, ``level``,
  ``concept``, ``answer``, ``origin``, ``use``, ``source`` and the option ids unchanged, the
  ``figure`` too but for its captions and labels, and every code span of each text field
  kept (a declared field it does not translate it may leave out, and has the book's); its
  ``levels.toml`` translates every text the book gives a level, and nothing else; its
  ``concepts.json`` titles only concepts the book titles;
* language spans (``<span lang>``): a language tag, closed on their line, never nested;
  a translation keeps the book's;
* narrations (:func:`bookkit.narration_check.form`): well formed, of headings and exercises
  the book has; a stale one passes, since it is not played;
* audiences (:mod:`bookkit.audience`): every mark names a declared audience, nothing is
  more open than its parent, an exercise is shown only to audiences taught its concept, and
  no link leads an audience into a section it may not read;
* sources: an exercise whose ``origin`` is ``adapted`` or ``exam-style`` names its ``source``;
  with ``book.toml`` ``[require] sources``, every chapter file (``chapter``) or every section
  (``section``) holds a sources list with at least one entry (:func:`sources_list`);
* skills (``[[skills]]``, :func:`bookkit.skill.problems`): a kebab-case name unique in the
  book, a description and a ``not_for`` within the vendors' limits, a root and references
  inside it that exist, a declared audience; past 700 characters or 500 lines, a warning.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from bookkit import knowledge, narration_check
from bookkit.book import (
    BLOCK_ID,
    CHAPTER_FILE,
    CONCEPT_MAP,
    CONCEPT_TITLES,
    CONTENTS,
    FENCE_OPEN,
    INLINE_CODE,
    KINDS,
    KNOWLEDGE_KINDS,
    LEVEL_TEXTS,
    LEVELS_FILE,
    LINK,
    SPOKEN,
    USES,
    Block,
    Book,
    Problem,
    Text,
    code_spans,
    fenced_lines,
    front_matter,
    lang_span_problems,
    shaped,
    span_langs,
    unclosed_code_span,
)

EXERCISE_TYPES = ("choice", "multi-choice", "short-answer", "fill-blank")
BLANK = "___"
"""What a fill-blank prompt marks its gap with."""

FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "definition": (frozenset({"id", "term", "text"}), frozenset({"audience"})),
    "theorem": (frozenset({"id", "statement"}), frozenset({"name", "proof", "audience"})),
    "example": (frozenset({"id", "problem", "solution"}), frozenset({"audience"})),
    "exercise": (
        frozenset({"id", "type", "level", "concept", "prompt", "answer", "hint", "solution"}),
        frozenset({"options", "figure", "audience", "origin", "source", "use"}),
    ),
    "mistake": (
        frozenset({"id", "concept", "wrong", "right", "why"}),
        frozenset({"more", "audience"}),
    ),
    "lesson": (frozenset({"id", "objective"}), frozenset({"items", "parts", "audience"})),
    "figure": (frozenset({"id", "figure"}), frozenset({"audience"})),
}
"""Required and optional fields of each kind (``audience``: :mod:`bookkit.audience`)."""
FIELDS.update(knowledge.FIELDS)

TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "definition": ("term", "text"),
    "theorem": ("name", "statement", "proof"),
    "example": ("problem", "solution"),
    "exercise": ("prompt", "hint", "solution"),
    "mistake": ("wrong", "right", "why"),
    "lesson": ("objective",),
    "figure": (),
}
"""The fields that are Markdown, shown to a reader (a figure's caption is in its spec)."""
TEXT_FIELDS.update(knowledge.TEXT_FIELDS)

FIXED_FIELDS = (
    "type",
    "level",
    "concept",
    "answer",
    "audience",
    "origin",
    "use",
    "items",
    *knowledge.FIXED_FIELDS[1:],
)
"""The fields of a typed block a translation copies unchanged (with its id, its option ids
and its figure's data)."""

FIGURE_TEXT = frozenset({"caption", "alt", "title", "label", "labels", "x_label", "y_label"})
"""The keys of a figure spec whose text a translation may translate; the rest is data."""

URL = re.compile(r"\bhttps?://[^\s<>()\[\]`\"']+")

ORIGINS = ("authored", "adapted", "exam-style")
"""An exercise's ``origin``: written for the book (the default), adapted from an outside
exercise, or written to an exam's published format. The last two name their ``source``."""

SOURCES_PARAGRAPH = re.compile(r"^\*\*Sources\.\*\*(.*)$")
"""``**Sources.** ...``: a paragraph of sources."""
SOURCES_LINE = re.compile(
    r"^(?:\*\*Sources\*\*|#{1,6}\s+(?:<a id=\"[^\"]+\"></a>)?\s*(?:[\d.]+\s+)?Sources)\s*$"
)
"""``**Sources**`` on its own line, or a heading titled exactly ``Sources``: a list follows."""
LIST_ENTRY = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
HEADING_LINE = re.compile(r"^#{1,6}\s")


@dataclass(frozen=True)
class Report:
    book: str
    problems: list[Problem]
    stats: dict[str, int]
    warnings: list[Problem] = field(default_factory=list)
    """What is reported but does not fail the check (a skill past its budget)."""

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "ok": self.ok,
            "problems": [p.as_dict() for p in self.problems],
            "warnings": [p.as_dict() for p in self.warnings],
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
    from bookkit import skill
    from bookkit.audience import problems as audience_problems

    problems = list(book.problems)
    links = _links(book.text, book.text.locators, book, problems, "")
    for lang, text in book.translations.items():
        _links(text, text.locators, book, problems, book.translation_prefix(lang))
    _contents(book, problems)
    _hints(book, problems)
    _concepts(book, problems)
    _blocks(book, problems)
    _lesson_places(book, problems)
    _translations(book, problems)
    _sources(book, problems)
    _lang_spans(book, problems)
    _spoken(book, problems)
    problems += narration_check.form(book)
    problems += knowledge.book_problems(book)
    problems += audience_problems(book)
    problems += knowledge.audience_problems(book)
    refused, warnings = skill.problems(book)
    problems += refused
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
    return Report(book.meta.id, problems, stats, warnings)


def _links(
    text: Text, anchors: Mapping[str, Any], book: Book, problems: list[Problem], prefix: str
) -> int:
    count = 0
    links = list(text.links)
    if not prefix:
        contents = book.path / CONTENTS
        if contents.is_file():
            index = contents.read_text(encoding="utf-8")
            skip = front_matter(index).lines
            for number, line in enumerate(index.splitlines(), 1):
                if number <= skip:
                    continue
                links += [(CONTENTS, number, t) for t in LINK.findall(INLINE_CODE.sub("", line))]
        for block in text.blocks:
            for _, value in block_texts(block, book):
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
        for name in _translation_only(block, book):
            problems.append(
                Problem(
                    block.where,
                    "block-field",
                    f"{block.kind} {block.id or '(no id)'}: {name} is only in a translation",
                )
            )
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

    if kind in FIELDS:
        required, optional = FIELDS[kind]
    else:  # a kind the book declares: an id, an audience, and its fields
        required, optional = frozenset({"id"}), frozenset({"audience"})
    if kind == "exercise" and not needs_hint(data, book):
        required, optional = required - {"hint"}, optional | {"hint"}
    declared = shape(kind, book, data)
    if declared is not None:
        required = required | set(declared.required)
        optional = optional | set(declared.fields)
    for name in sorted(required - set(data)):
        bad(f"{name} is required", "block-solution" if name == "solution" else "block-field")
    for name in sorted(set(data) - required - optional):
        bad(f"unknown field {name!r}")
    ident = data.get("id")
    if "id" in data and not (isinstance(ident, str) and BLOCK_ID.match(ident)):
        bad("id must be text starting with a letter (letters, digits, '.', '_', '-')", "block-id")
    for name in TEXT_FIELDS.get(kind, ()):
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
    for name, spec in declared.fields.items() if declared is not None else ():
        if name in data:
            problems = field_value_problems(spec, data[name], book)
            for problem in problems:
                bad(f"{name}{problem}" + (" (quote it in YAML)" if spec == "text" else ""))
            if problems:
                continue
            texts = (
                [(name, data[name])]
                if spec == "text"
                else shape_texts(name, spec, data[name], book)
            )
            for label, value in texts:
                for offset, (line, fenced) in enumerate(fenced_lines(value)):
                    if not fenced and unclosed_code_span(line) is not None:
                        bad(f"{label}: a code span is not closed on line {offset + 1}", "code-span")
    if kind == "mistake" and "more" in data:
        found += [(f"{kind} {block.id or '(no id)'}: {m}", r) for m, r in _more(data["more"])]
    if kind == "lesson" and ("items" in data or "parts" in data):
        found += [(f"{kind} {block.id or '(no id)'}: {m}", r) for m, r in _lesson(data, book)]
    if kind in ("exercise", "mistake") and "concept" in data:
        concept = data["concept"]
        if not isinstance(concept, str) or concept not in book.concept_ids:
            bad(f"concept {concept!r} is not in {CONCEPT_MAP}", "block-concept")
    if kind == "exercise":
        found += [
            (f"{kind} {block.id or '(no id)'}: {m}", r)
            for m, r in _exercise(data, book) + _origin(data)
        ]
    if kind == "figure":
        found += [(f"{kind} {block.id or '(no id)'}: {m}", r) for m, r in _figure(data, True)]
    if kind in KNOWLEDGE_KINDS:
        found += knowledge.block_problems(block, book)
        for name, value in block_texts(block)[len([n for n in TEXT_FIELDS[kind] if n in data]) :]:
            for offset, (line, fenced) in enumerate(fenced_lines(value)):
                if not fenced and unclosed_code_span(line) is not None:
                    bad(f"{name}: a code span is not closed on line {offset + 1}", "code-span")
    return found


def needs_hint(data: Mapping[str, Any], book: Book) -> bool:
    """Whether an exercise must have a hint: one for practice (``use`` absent or
    ``practice``) of a type that asks for hints (every built-in one; a declared one unless it
    says ``hint = false``). An exam item, or a Parsons-like type, may have none."""
    if data.get("use") == "exam" or not book.meta.require_hint:
        return False
    kind = data.get("type")
    own = book.meta.exercise_type(kind) if isinstance(kind, str) else None
    return own is None or own.hint


def _value_problem(spec: str, value: Any) -> str:
    if spec == "bool":
        return "" if isinstance(value, bool) else "must be true or false"
    return knowledge.attr_value_problem(spec, value)


def field_value_problems(spec: str, value: Any, book: Book) -> list[str]:
    """How ``value`` breaks a declared field's type, each as `` must be ...`` after the
    field's name (``.sub`` or ``[k].sub`` before it for an object's field)."""
    name = shaped(spec)
    if name is None:
        problem = _value_problem(spec, value)
        return [f" {problem}"] if problem else []
    form = book.meta.shape(name)
    if form is None:  # book.toml reports it
        return []
    many = spec.startswith("list:")
    if many and not isinstance(value, list):
        return [f" must be a list of {name}"]
    found: list[str] = []
    for k, item in enumerate(value if many else [value]):
        at = f"[{k}]" if many else ""
        if not isinstance(item, dict):
            found.append(f"{at} must be a {name}: a mapping of {', '.join(form.fields)}")
            continue
        found += [f"{at}.{n} is required by {name}" for n in form.required if n not in item]
        found += [f"{at}: unknown field {n!r} of {name}" for n in item if n not in form.fields]
        for sub, kind in form.fields.items():
            if sub in item:
                problem = _value_problem(kind, item[sub])
                if problem:
                    found.append(f"{at}.{sub} {problem}")
    return found


def shape_texts(name: str, spec: str, value: Any, book: Book) -> list[tuple[str, str]]:
    """The text fields of the objects a shaped field holds, ``name[k].sub`` (``name.sub``
    for one): Markdown, held as a block's text is."""
    form = book.meta.shape(shaped(spec) or "")
    if form is None:
        return []
    many = spec.startswith("list:")
    items = value if many and isinstance(value, list) else [value]
    return [
        (f"{name}[{k}].{sub}" if many else f"{name}.{sub}", item[sub])
        for k, item in enumerate(items)
        if isinstance(item, dict)
        for sub, kind in form.fields.items()
        if kind == "text" and isinstance(item.get(sub), str)
    ]


def shape(kind: str, book: Book, data: Any = None) -> Any:
    """What ``book`` declares of a block of ``kind`` holding ``data``: the kind itself
    (``[[block_types]]``), the fields it adds to a built-in one (``[[block_fields]]``, and
    an exercise type's own), or ``None``. Each has ``fields``, ``required`` and
    ``translatable``."""
    return book.meta.shape_of(kind, data or {})


def block_texts(block: Block, book: Book | None = None) -> list[tuple[str, str]]:
    """``(field, text)`` of every Markdown text of a typed block, its kind's text fields
    first, then a procedure's steps and preconditions, a matrix's notes and a mistake's
    other pairs; with ``book``, the text fields it declares for the kind too."""
    data = block.data
    found = [(n, data[n]) for n in TEXT_FIELDS.get(block.kind, ()) if isinstance(data.get(n), str)]
    if block.kind == "mistake" and isinstance(data.get("more"), list):
        for k, pair in enumerate(data["more"]):
            if isinstance(pair, dict):
                for key in ("wrong", "right", "note"):
                    if isinstance(pair.get(key), str):
                        found.append((f"more[{k}].{key}", pair[key]))
    if block.kind == "lesson" and isinstance(data.get("parts"), list):
        for k, part in enumerate(data["parts"]):
            if isinstance(part, dict):
                for key in ("title", "text"):
                    if isinstance(part.get(key), str):
                        found.append((f"parts[{k}].{key}", part[key]))
    if block.kind == "procedure":
        for name in ("preconditions", "steps"):
            for item in data.get(name) or []:
                if isinstance(item, dict):
                    for key in ("text", "check"):
                        if isinstance(item.get(key), str):
                            found.append((f"{name}.{item.get('id')}.{key}", item[key]))
    if block.kind == "matrix" and isinstance(data.get("notes"), dict):
        found += [(f"notes.{k}", v) for k, v in data["notes"].items() if isinstance(v, str)]
    declared = shape(block.kind, book, data) if book is not None else None
    if declared is not None and book is not None:
        found += [
            (n, data[n])
            for n, spec in declared.fields.items()
            if spec == "text" and isinstance(data.get(n), str)
        ]
        for n, spec in declared.fields.items():
            if shaped(spec) is not None and n in data:
                found += shape_texts(n, spec, data[n], book)
    return found


def _more(more: Any) -> list[tuple[str, str]]:
    """A mistake's ``more``: other pairs of the same mistake, each ``{wrong, right}`` text
    and maybe a ``note``."""
    if not isinstance(more, list) or not more:
        return [("more must be a list of {wrong, right, note?}", "block-field")]
    found: list[tuple[str, str]] = []
    for k, pair in enumerate(more):
        if not (
            isinstance(pair, dict)
            and {"wrong", "right"} <= set(pair) <= {"wrong", "right", "note"}
            and all(isinstance(v, str) and v.strip() for v in pair.values())
        ):
            found.append(
                (f"more[{k}] must be {{wrong, right, note?}}, each non-empty text", "block-field")
            )
            continue
        for key, value in pair.items():
            for offset, (line, fenced) in enumerate(fenced_lines(value)):
                if not fenced and unclosed_code_span(line) is not None:
                    found.append(
                        (
                            f"more[{k}].{key}: a code span is not closed on line {offset + 1}",
                            "code-span",
                        )
                    )
    return found


def _exercise(data: Mapping[str, Any], book: Book) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    kind = data.get("type")
    own = book.meta.exercise_type(kind) if isinstance(kind, str) else None
    if "type" in data and kind not in EXERCISE_TYPES and own is None:
        types = [*EXERCISE_TYPES, *(t.id for t in book.meta.exercise_types)]
        found.append((f"type {kind!r} is not one of {', '.join(types)}", "block-field"))
    if "use" in data and data["use"] not in USES:
        found.append((f"use {data['use']!r} is not one of {', '.join(USES)}", "block-field"))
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
    if own is not None and "answer" in data:
        if own.answer == "text" and not (isinstance(answer, str) and answer.strip()):
            found.append((f"a {kind} answer is non-empty text (quote numbers)", "block-answer"))
        elif own.answer == "list" and not (
            isinstance(answer, list)
            and answer
            and all(isinstance(a, str) and a.strip() for a in answer)
        ):
            found.append((f"a {kind} answer is a list of non-empty text", "block-answer"))
        elif own.answer == "any" and not (answer not in (None, "", [], {}) and _plain_json(answer)):
            found.append(
                (f"a {kind} answer is data: text, numbers, lists and mappings", "block-answer")
            )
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
    return found + _figure(data, False)


def _figure(data: Mapping[str, Any], theory: bool) -> list[tuple[str, str]]:
    """An exercise's ``figure`` or a ``figure`` block's: a spec with a text ``kind``. A figure
    in the theory stands alone, so it also says in words what it draws (``alt``)."""
    if "figure" not in data:
        return []
    figure = data["figure"]
    if not (
        isinstance(figure, dict)
        and isinstance(figure.get("kind"), str)
        and figure["kind"].strip()
        and _plain_json(figure)
    ):
        return [
            (
                "figure must be a mapping with a text `kind`, made of text, numbers, "
                "booleans, lists and mappings",
                "block-field",
            )
        ]
    found: list[tuple[str, str]] = []
    if theory and not (isinstance(figure.get("alt"), str) and figure["alt"].strip()):
        found.append(("figure.alt must say in words what the figure draws", "block-field"))
    if (
        theory
        and "caption" in figure
        and not (isinstance(figure["caption"], str) and figure["caption"].strip())
    ):
        found.append(("figure.caption must be non-empty text", "block-field"))
    return found


def _lesson(data: Mapping[str, Any], book: Book) -> list[tuple[str, str]]:
    """A lesson's ``items`` and its ``parts``: each part ``{title, text, items?}`` in order,
    ``title`` and ``text`` non-empty text; each list of items distinct block ids, each a
    block of this book that is not a lesson (``book:id`` names another book's, checked with
    its library)."""
    found: list[tuple[str, str]] = []
    if "items" in data:
        found += _lesson_items(data["items"], "items", book)
    parts = data.get("parts")
    if "parts" in data and not (isinstance(parts, list) and parts):
        return [*found, ("parts must be a list of {title, text, items?}", "block-field")]
    for k, part in enumerate(parts or []):
        where = f"parts[{k}]"
        if not isinstance(part, dict) or not {"title", "text"} <= set(part):
            found.append((f"{where} must be {{title, text, items?}}", "block-field"))
            continue
        for key in sorted(set(part) - {"title", "text", "items"}):
            found.append((f"{where}: unknown field {key!r}", "block-field"))
        for key in ("title", "text"):
            if not isinstance(part[key], str) or not part[key].strip():
                found.append((f"{where}.{key} must be non-empty text", "block-field"))
        if "items" in part:
            found += _lesson_items(part["items"], f"{where}.items", book)
    return found


def _lesson_items(items: Any, where: str, book: Book) -> list[tuple[str, str]]:
    if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
        return [(f"{where} must be a list of block ids", "block-field")]
    found: list[tuple[str, str]] = []
    if len(set(items)) != len(items):
        found.append((f"{where} repeat an id", "block-field"))
    kinds = {b.id: b.kind for b in book.blocks if b.id}
    named = "" if where == "items" else f"{where}: "
    for item in dict.fromkeys(items):
        if not knowledge.local(item):
            continue
        if item not in kinds:
            state = knowledge.resolve(book, item)
            what = "a section, not a block" if state == knowledge.OK else f"{state} in the book"
            found.append((f"{named}item {item} is {what}", "lesson-item"))
        elif kinds[item] == "lesson":
            found.append(
                (
                    f"{named}item {item} is a lesson: a lesson holds blocks, not lessons",
                    "lesson-item",
                )
            )
    return found


def _lesson_places(book: Book, problems: list[Problem]) -> None:
    """``lesson-place``: a section holds at most one lesson, and it is its first typed
    block, so what follows it is the lesson."""
    first: dict[str, Block] = {}
    lessons: dict[str, Block] = {}
    for block in book.blocks:
        first.setdefault(block.locator, block)
        if block.kind != "lesson":
            continue
        if block.locator in lessons:
            problems.append(
                Problem(
                    block.where,
                    "lesson-place",
                    f"lesson {block.id}: section {block.locator} already is lesson "
                    f"{lessons[block.locator].id}",
                )
            )
            continue
        lessons[block.locator] = block
        if first[block.locator] is not block:
            problems.append(
                Problem(
                    block.where,
                    "lesson-place",
                    f"lesson {block.id}: it must be the first typed block of section "
                    f"{block.locator}",
                )
            )


def _origin(data: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``origin`` and ``source``: an exercise taken from elsewhere says where from."""
    found: list[tuple[str, str]] = []
    origin = data.get("origin", "authored")
    if origin not in ORIGINS:
        found.append((f"origin {origin!r} is not one of {', '.join(ORIGINS)}", "block-field"))
    source = data.get("source")
    if "source" in data and not (isinstance(source, str) and source.strip()):
        found.append(("source must be non-empty text (quote it in YAML)", "block-field"))
    elif origin in ORIGINS[1:] and "source" not in data:
        found.append((f"origin {origin!r}: the exercise must name its source", "sources"))
    return found


def sources_list(text: str) -> bool | None:
    """Whether ``text`` holds a sources list with an entry: ``True``; one without any
    entry: ``False``; none at all: ``None``. Fenced blocks are not read.

    The three forms: a ``**Sources.** ...`` paragraph (its entry the text after the marker,
    on its line or the paragraph's next), a ``**Sources**`` line or a heading titled exactly
    ``Sources`` (its entries the list items under it, up to the next heading). A heading that
    only starts with the word (``Sources of error``) is not one."""
    lines = [line for line, fenced in fenced_lines(text) if not fenced]
    found: bool | None = None
    for index, line in enumerate(lines):
        paragraph = SOURCES_PARAGRAPH.match(line)
        if not paragraph and not SOURCES_LINE.match(line):
            continue
        if paragraph and paragraph.group(1).strip():
            return True
        rest = lines[index + 1 :]
        if paragraph and rest and rest[0].strip() and not HEADING_LINE.match(rest[0]):
            return True
        for after in rest:
            if HEADING_LINE.match(after):
                break
            if LIST_ENTRY.match(after):
                return True
        found = False
    return found


def _sources(book: Book, problems: list[Problem]) -> None:
    """``[require] sources``: each chapter file, or each section with its subsections, holds
    a sources list with at least one entry."""
    mode = book.meta.require_sources
    if mode == "off":
        return
    depth = 1 if mode == "chapter" else 2
    for node in book.nodes:
        if node.depth != depth:
            continue
        inner = f"{node.anchor}."
        text = "".join(
            n.text
            for n in book.nodes
            if n.file == node.file and (n is node or n.anchor.startswith(inner))
        )
        if depth == 1:
            chapter = next((c for c in book.chapters if c.file == node.file), None)
            text = (chapter.preamble if chapter else "") + text
        found = sources_list(text)
        if found:
            continue
        what = "chapter" if depth == 1 else "section"
        problems.append(
            Problem(
                f"{node.file}:{node.line}",
                "sources",
                f"{what} {node.anchor} has "
                + ("an empty sources list" if found is False else "no sources list")
                + f" (book.toml [require] sources = {mode!r})",
            )
        )


def _plain_json(value: Any) -> bool:
    if isinstance(value, dict):
        return all(isinstance(k, str) and _plain_json(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_plain_json(v) for v in value)
    return value is None or isinstance(value, str | int | float | bool)


def _translations(book: Book, problems: list[Problem]) -> None:
    files = [c.file for c in book.chapters]
    for lang, text in book.translations.items():
        prefix = book.translation_prefix(lang)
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
            where = f"{prefix}{other.file}:{other.line}"
            for message in _section_differences(node.text, other.text, book.meta.kinds):
                problems.append(Problem(where, "translation", f"{node.locator}: {message}"))
        known = {(b.locator, b.kind, b.id): b for b in book.blocks}
        for block in text.blocks:
            source = known.get((block.locator, block.kind, block.id))
            if source is None:
                problems.append(
                    Problem(
                        prefix + block.where,
                        "translation",
                        f"{block.kind} {block.id} is not in the book under {block.locator}",
                    )
                )
                continue
            for message in _block_differences(source, block, book):
                problems.append(
                    Problem(
                        prefix + block.where, "translation", f"{block.kind} {block.id}: {message}"
                    )
                )
        for block in text.blocks:
            for message, rule in block_problems(block, book):
                problems.append(Problem(prefix + block.where, rule, message))
        _translated_levels(book, text.levels, prefix, problems)
        _translated_concepts(book, text.concept_titles, prefix, problems)


def _translated_concepts(
    book: Book, titles: dict[str, str] | None, prefix: str, problems: list[Problem]
) -> None:
    """A translation's ``concepts.json`` titles only concepts the book titles: an unknown id,
    or one the book leaves to its section's title, is an error. A concept it leaves out is
    not: its section's translated title stands for it, as the book's does."""
    where = prefix + CONCEPT_TITLES
    titled = {c.id for c in book.concepts if c.title}
    known = {c.id for c in book.concepts}
    for ident in titles or {}:
        if ident not in known:
            problems.append(Problem(where, "translation", f"{ident} is not in {CONCEPT_MAP}"))
        elif ident not in titled:
            problems.append(
                Problem(where, "translation", f"{ident} has no title in {CONCEPT_MAP} to translate")
            )


def _translated_levels(
    book: Book, levels: dict[str, dict[str, str]] | None, prefix: str, problems: list[Problem]
) -> None:
    """A translation's ``levels.toml`` has each text the book gives a level, and nothing
    else: a level the book does not describe, or a text it lacks, is an error."""
    where = prefix + LEVELS_FILE
    wanted = {v.id: v.texts() for v in book.meta.level_texts if v.texts()}
    if levels is None:
        if wanted:
            problems.append(
                Problem(
                    where, "translation", f"missing: the book describes levels {sorted(wanted)}"
                )
            )
        return
    for ident, texts in levels.items():
        if ident not in wanted:
            problems.append(
                Problem(where, "translation", f"[{ident}] is not a level the book describes")
            )
            continue
        extra = sorted(set(texts) - set(wanted[ident]))
        if extra:
            known = [k for k in LEVEL_TEXTS if k in wanted[ident]]
            problems.append(
                Problem(where, "translation", f"[{ident}] has {extra}; the book's has {known}")
            )
    for ident, texts in wanted.items():
        missing = [k for k in texts if k not in levels.get(ident, {})]
        if missing:
            problems.append(
                Problem(where, "translation", f"[{ident}] does not translate {missing}")
            )


@dataclass
class _Layout:
    """What a section's text holds that a translation keeps: everything but its prose."""

    spans: list[str]
    targets: list[str]
    """URLs and link targets, outside code."""
    code: list[str]
    """Each fenced block that is not a typed or a spoken block, its fences included."""
    tables: list[int]
    """The number of rows of each table, in order."""


def _layout(text: str, kinds: tuple[str, ...] = KINDS) -> _Layout:
    found = _Layout(code_spans(text), [], [], [])
    ticks = ""
    block: list[str] = []
    typed = False
    rows = 0
    for line in text.splitlines():
        if ticks:
            block.append(line)
            if re.match(rf"^\s*{ticks}`*\s*$", line):
                if not typed:
                    found.code.append("\n".join(block))
                ticks = ""
            continue
        opened = FENCE_OPEN.match(line)
        is_row = not opened and line.lstrip().startswith("|")
        if rows and not is_row:
            found.tables.append(rows)
            rows = 0
        if opened:
            ticks = opened.group(1)
            info = opened.group(2).strip().split()
            typed = bool(info) and info[0] in (*kinds, SPOKEN)
            block = [line]
            continue
        if is_row:
            rows += 1
        prose = INLINE_CODE.sub("", line)
        # A URL that ends a sentence carries its punctuation in the match; a translation
        # moves URLs between clause ends, so compare them without it.
        found.targets += [u.rstrip(".,;:!?") for u in URL.findall(prose)] + LINK.findall(prose)
    if rows:
        found.tables.append(rows)
    if ticks and not typed:
        found.code.append("\n".join(block))
    return found


def _lost(source: list[str], translated: list[str]) -> list[str]:
    """What ``source`` has more times than ``translated``, in a stable order."""
    return sorted((Counter(source) - Counter(translated)).elements())


def _spoken(book: Book, problems: list[Problem]) -> None:
    """``spoken``, in a book whose ``book.toml`` asks for it (``[require] spoken = true``):
    every language's spoken text says everything confidently, what ``spoken-check`` lists
    being what a voice would read wrong."""
    if not book.meta.require_spoken:
        return
    from bookkit.spoken import languages, map_path, speak

    for lang in languages(book):
        mapped = map_path(book.path, lang).relative_to(book.path)
        for item in speak(book, lang).unsaid:
            text = " ".join(item.text.split())
            text = text if len(text) <= 60 else text[:57] + "..."
            problems.append(
                Problem(
                    item.where,
                    "spoken",
                    f"{item.locator or lang} {item.kind} {text!r} is not said confidently: "
                    f"give it words in {mapped} or a spoken block",
                )
            )


def _lang_spans(book: Book, problems: list[Problem]) -> None:
    """``lang-span``: every ``<span lang>`` in prose and in a typed block's text is a
    language tag, closed on its line and not inside another (code is code: not looked at)."""
    texts = [
        ("", book.text),
        *((book.translation_prefix(g), t) for g, t in book.translations.items()),
    ]
    for prefix, text in texts:
        for node in text.nodes:
            voiced = False  # inside a spoken block: its spans are read, so they are held too
            for offset, (line, fenced) in enumerate(fenced_lines(node.text)):
                opened = FENCE_OPEN.match(line)
                if fenced and opened and not voiced:
                    voiced = opened.group(2).strip().split()[:1] == [SPOKEN]
                    continue
                if fenced and voiced and re.match(r"^\s*`{3,}\s*$", line):
                    voiced = False
                    continue
                if fenced and not voiced:
                    continue
                for message in lang_span_problems(INLINE_CODE.sub("", line)):
                    where = f"{prefix}{node.file}:{node.line + offset}"
                    problems.append(Problem(where, "lang-span", f"{node.locator}: {message}"))
        for block in text.blocks:
            for name, value in block_texts(block, book):
                for line, fenced in fenced_lines(value):
                    if fenced:
                        continue
                    for message in lang_span_problems(INLINE_CODE.sub("", line)):
                        problems.append(
                            Problem(
                                prefix + block.where,
                                "lang-span",
                                f"{block.kind} {block.id or '(no id)'}: {name}: {message}",
                            )
                        )


def _section_differences(source: str, translated: str, kinds: tuple[str, ...] = KINDS) -> list[str]:
    mine, theirs = _layout(source, kinds), _layout(translated, kinds)
    found: list[str] = []
    lost = _lost(span_langs(source), span_langs(translated))
    if lost:
        found.append(f"language spans of the book missing: {', '.join(lost[:5])}")
    lost = _lost(mine.spans, theirs.spans)
    if lost:
        found.append(f"code spans of the book missing: {', '.join(lost[:5])}")
    lost = _lost(mine.targets, theirs.targets)
    if lost:
        found.append(f"URLs or link targets of the book missing: {', '.join(lost[:5])}")
    if len(mine.code) != len(theirs.code):
        found.append(f"{len(theirs.code)} code blocks, the book has {len(mine.code)}")
    else:
        for index, (a, b) in enumerate(zip(mine.code, theirs.code, strict=True), 1):
            if a != b:
                first = next(
                    (x for x, y in zip(a.splitlines(), b.splitlines(), strict=False) if x != y),
                    "its length",
                )
                found.append(f"code block {index} differs from the book's (at {first[:60]!r})")
    if mine.tables != theirs.tables:
        found.append(f"table rows {theirs.tables}, the book has {mine.tables}")
    return found


def _block_differences(source: Block, translated: Block, book: Book) -> list[str]:
    """How a translated typed block departs from the book's: its fields, the values it must
    copy (a declared field it does not translate too), and the code spans of each text
    field."""
    a, b = source.data, translated.data
    declared = shape(source.kind, book, source.data)
    own = declared.fields if declared is not None else {}
    kept = [n for n in own if n not in (declared.translatable if declared else ())]
    found: list[str] = []
    only = set(declared.translation_only) if declared is not None else set()
    missing, extra = sorted(set(a) - set(b)), sorted(set(b) - set(a) - only)
    if missing or extra:
        found.append(f"fields differ from the book: missing {missing}, extra {extra}")
    typed = _entity_type(source, book)
    if typed is not None:
        found += _attr_differences(a.get("attrs"), b.get("attrs"), typed, book)
    for name in (*FIXED_FIELDS, *kept):
        if typed is not None and name == "attrs":
            continue
        if name in a and name in b and a[name] != b[name]:
            found.append(f"{name} changed from the book's: {a[name]!r} -> {b[name]!r}")
    if "figure" in a and "figure" in b:
        found += [f"figure{m}" for m in _figure_differences(a["figure"], b["figure"], False)]
    texts: list[tuple[str, Any, Any]] = [
        (name, a.get(name), b.get(name)) for name in TEXT_FIELDS.get(source.kind, ())
    ]
    for name in declared.translatable if declared is not None else ():
        x, y = a.get(name), b.get(name)
        if shaped(own[name]) is not None:
            found += _shape_differences(name, own[name], x, y, book)
            mine = dict(shape_texts(name, own[name], x, book))
            theirs = dict(shape_texts(name, own[name], y, book))
            form = book.meta.shape(shaped(own[name]) or "")
            translated_subs = form.translatable if form is not None else ()
            texts += [
                (n, mine[n], theirs.get(n)) for n in mine if n.rsplit(".", 1)[-1] in translated_subs
            ]
        elif own[name] == "list" and isinstance(x, list) and isinstance(y, list):
            if len(x) != len(y):
                found.append(f"{name} has {len(y)} items, the book's {len(x)}")
            else:
                texts += [(f"{name}[{i}]", p, q) for i, (p, q) in enumerate(zip(x, y, strict=True))]
        else:
            texts.append((name, x, y))
    if source.kind == "procedure":
        for name in ("preconditions", "steps"):
            ids_a = [i.get("id") for i in a.get(name) or [] if isinstance(i, dict)]
            ids_b = [i.get("id") for i in b.get(name) or [] if isinstance(i, dict)]
            if ids_a != ids_b:
                found.append(f"{name} ids {ids_b}, the book has {ids_a}")
        mine, theirs = dict(block_texts(source)), dict(block_texts(translated))
        texts += [(n, mine[n], theirs.get(n)) for n in mine if n not in TEXT_FIELDS[source.kind]]
    if source.kind == "lesson":
        parts_a, parts_b = a.get("parts"), b.get("parts")
        size_a = len(parts_a) if isinstance(parts_a, list) else 0
        size_b = len(parts_b) if isinstance(parts_b, list) else 0
        if size_a != size_b:
            found.append(f"parts has {size_b} parts, the book's {size_a}")
        else:
            for k, (x, y) in enumerate(zip(parts_a or [], parts_b or [], strict=True)):
                if isinstance(x, dict) and isinstance(y, dict) and x.get("items") != y.get("items"):
                    found.append(f"parts[{k}].items changed from the book's")
            mine, theirs = dict(block_texts(source)), dict(block_texts(translated))
            texts += [(n, mine[n], theirs.get(n)) for n in mine if n.startswith("parts[")]
    if source.kind == "mistake":
        more_a, more_b = a.get("more"), b.get("more")
        size_a = len(more_a) if isinstance(more_a, list) else 0
        size_b = len(more_b) if isinstance(more_b, list) else 0
        if size_a != size_b:
            found.append(f"more has {size_b} pairs, the book's {size_a}")
        else:
            mine, theirs = dict(block_texts(source)), dict(block_texts(translated))
            texts += [(n, mine[n], theirs.get(n)) for n in mine if n.startswith("more[")]
    options_a, options_b = a.get("options"), b.get("options")
    if isinstance(options_a, list) and isinstance(options_b, list):
        ids_a = [o.get("id") if isinstance(o, dict) else None for o in options_a]
        ids_b = [o.get("id") if isinstance(o, dict) else None for o in options_b]
        if ids_a != ids_b:
            found.append(f"option ids {ids_b}, the book has {ids_a}")
        else:
            texts += [
                (f"option {ident}", x.get("text"), y.get("text"))
                for ident, x, y in zip(ids_a, options_a, options_b, strict=True)
                if isinstance(x, dict) and isinstance(y, dict)
            ]
    for name, x, y in texts:
        if isinstance(x, str) and isinstance(y, str):
            lost = [] if _free(name, declared, book) else _lost(code_spans(x), code_spans(y))
            if lost:
                found.append(f"{name}: code spans of the book missing: {', '.join(lost[:5])}")
            lost = _lost(span_langs(x), span_langs(y))
            if lost:
                found.append(f"{name}: language spans of the book missing: {', '.join(lost)}")
    return found


def _entity_type(block: Block, book: Book) -> Any:
    """The type of an entity block whose attributes a translation translates (or may add
    to); ``None`` for any other block, whose ``attrs`` a translation copies whole."""
    if block.kind != "entity":
        return None
    kind = block.data.get("type")
    typed = next((t for t in book.meta.entity_types if t.id == kind), None)
    return typed if typed is not None and (typed.translatable or typed.translation_only) else None


def _attr_differences(a: Any, b: Any, typed: Any, book: Book) -> list[str]:
    """How a translated entity's attributes depart from the book's: the same ones (and any
    only a translation has), each it does not translate the book's, a translated list or
    shaped one with as many items, and every code span of its text unless freed."""
    a = a if isinstance(a, dict) else {}
    b = b if isinstance(b, dict) else {}
    only = set(typed.translation_only)
    found: list[str] = []
    missing, extra = sorted(set(a) - set(b)), sorted(set(b) - set(a) - only)
    if missing or extra:
        found.append(f"attrs differ from the book: missing {missing}, extra {extra}")
    for name in a:
        if name not in b:
            continue
        spec = typed.attrs.get(name, "")
        label = f"attrs.{name}"
        if name not in typed.translatable:
            if a[name] != b[name]:
                found.append(f"{label} changed from the book's: {a[name]!r} -> {b[name]!r}")
            continue
        pairs: list[tuple[str, Any, Any]] = []
        if shaped(spec) is not None:
            found += _shape_differences(label, spec, a[name], b[name], book)
            form = book.meta.shape(shaped(spec) or "")
            subs = form.translatable if form is not None else ()
            mine = dict(shape_texts(label, spec, a[name], book))
            theirs = dict(shape_texts(label, spec, b[name], book))
            pairs += [(n, mine[n], theirs.get(n)) for n in mine if n.rsplit(".", 1)[-1] in subs]
            free = form.free_code if form is not None else ()
            pairs = [p for p in pairs if p[0].rsplit(".", 1)[-1] not in free]
        elif spec == "list" and isinstance(a[name], list) and isinstance(b[name], list):
            if len(a[name]) != len(b[name]):
                found.append(f"{label} has {len(b[name])} items, the book's {len(a[name])}")
            else:
                pairs += [
                    (f"{label}[{i}]", x, y)
                    for i, (x, y) in enumerate(zip(a[name], b[name], strict=True))
                ]
        else:
            pairs.append((label, a[name], b[name]))
        if name in typed.free_code:
            pairs = []
        for shown, x, y in pairs:
            if isinstance(x, str) and isinstance(y, str):
                lost = _lost(code_spans(x), code_spans(y))
                if lost:
                    found.append(f"{shown}: code spans of the book missing: {', '.join(lost[:5])}")
    return found


def _translation_only(block: Block, book: Book) -> list[str]:
    """The fields (``name``, ``name[k].sub``) of a block of the book that its declaration
    gives only a translation."""
    typed = _entity_type(block, book)
    if typed is not None:
        attrs = block.data.get("attrs")
        return [
            f"attrs.{n}" for n in typed.translation_only if isinstance(attrs, dict) and n in attrs
        ]
    declared = shape(block.kind, book, block.data)
    if declared is None:
        return []
    found = [n for n in declared.translation_only if n in block.data]
    for name, spec in declared.fields.items():
        form = book.meta.shape(shaped(spec) or "") if shaped(spec) else None
        value = block.data.get(name)
        if form is None or not form.translation_only or value is None:
            continue
        many = spec.startswith("list:") and isinstance(value, list)
        for k, item in enumerate(value if many else [value]):
            if isinstance(item, dict):
                at = f"{name}[{k}]" if many else name
                found += [f"{at}.{s}" for s in form.translation_only if s in item]
    return found


def _free(label: str, declared: Any, book: Book) -> bool:
    """Whether a translated text (``name``, ``name[k]``, ``name.sub``, ``name[k].sub``) is
    one its declaration frees of the book's code spans (``free_code``)."""
    if declared is None:
        return False
    name = re.split(r"[.\[]", label, maxsplit=1)[0]
    if name in declared.free_code:
        return True
    spec = declared.fields.get(name, "")
    form = book.meta.shape(shaped(spec) or "") if shaped(spec) else None
    return form is not None and "." in label and label.rsplit(".", 1)[-1] in form.free_code


def _shape_differences(name: str, spec: str, a: Any, b: Any, book: Book) -> list[str]:
    """How a translated shaped field departs from the book's: as many objects, each with
    the book's fields and, but for those its shape translates, the book's values."""
    form = book.meta.shape(shaped(spec) or "")
    if form is None:
        return []
    many = spec.startswith("list:")
    xs = a if many and isinstance(a, list) else [a]
    ys = b if many and isinstance(b, list) else [b]
    if len(xs) != len(ys):
        return [f"{name} has {len(ys)} items, the book's {len(xs)}"]
    found: list[str] = []
    for k, (x, y) in enumerate(zip(xs, ys, strict=True)):
        if not (isinstance(x, dict) and isinstance(y, dict)):
            continue
        at = f"{name}[{k}]" if many else name
        if set(x) != set(y) - set(form.translation_only):
            found.append(f"{at}: fields differ from the book's: {sorted(x)} -> {sorted(y)}")
            continue
        for sub in x:
            kept = sub not in form.translatable
            if kept and x[sub] != y[sub]:
                found.append(f"{at}.{sub} changed from the book's: {x[sub]!r} -> {y[sub]!r}")
            elif not kept and isinstance(x[sub], list) and len(x[sub]) != len(y[sub] or []):
                found.append(f"{at}.{sub} has {len(y[sub] or [])} items, the book's {len(x[sub])}")
    return found


def _figure_differences(a: Any, b: Any, text: bool, path: str = "") -> list[str]:
    """Where a translated figure spec departs from the book's: the same keys and lengths, the
    same values, but for text under :data:`FIGURE_TEXT` keys (``text``)."""
    if isinstance(a, dict):
        if not isinstance(b, dict) or set(a) != set(b):
            return [f"{path}: keys differ from the book's"]
        return [
            m
            for key in sorted(a)
            for m in _figure_differences(a[key], b[key], key in FIGURE_TEXT, f"{path}.{key}")
        ]
    if isinstance(a, list):
        if not isinstance(b, list) or len(a) != len(b):
            return [f"{path}: length differs from the book's"]
        return [
            m
            for k, (x, y) in enumerate(zip(a, b, strict=True))
            for m in _figure_differences(x, y, text, f"{path}[{k}]")
        ]
    if text and isinstance(a, str) and isinstance(b, str):
        return []
    return [] if a == b else [f"{path} changed from the book's: {a!r} -> {b!r}"]
