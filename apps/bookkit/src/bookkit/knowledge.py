"""A book as a knowledge base: facts by entity, typed procedures, where to look, provenance.

Four typed blocks beside the teaching ones (:data:`KINDS`):

* ``entity``: a thing the knowledge is about, of a type ``book.toml`` declares
  (``[[entity_types]]``), with typed attributes;
* ``matrix``: facts between the entities of two types (a payment provider x country table), each
  cell one of the matrix's ``values``; a cell that is not written is **unknown**, never no;
* ``procedure``: preconditions and numbered steps, each with an id that a change never reuses;
* ``pointer``: where to look for something live (a table, a log, a screen), by name, never
  its data. A private extension resolves it; the book only names it.

Each carries its provenance: ``source`` (a URL, a locator or words) and ``checked`` (the date
the fact was measured), and may carry ``commit``. A matrix cell may carry its own. ``bookkit
stale`` reports what was checked too long ago; ``check`` never fails on age.

Everything here is addressable from outside the book (:func:`resolve`): a section's locator,
a block id, ``procedure/step``, ``entity.attr``, ``matrix/row/column``, and across a library
``book:`` before any of them. An id a book removed is listed in ``book.toml`` ``retired``, so
a citation of it reads ``retired`` rather than ``missing``, and ``check`` refuses its reuse.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any

from bookkit.book import BLOCK_ID, Block, Book, EntityType, Problem
from bookkit.book import KNOWLEDGE_KINDS as KINDS

PROVENANCE = frozenset({"source", "checked"})
"""What every block of these kinds must say about where its facts come from."""

FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "entity": (
        frozenset({"id", "type", "name"}) | PROVENANCE,
        frozenset({"aliases", "attrs", "text", "commit", "audience"}),
    ),
    "matrix": (
        frozenset({"id", "rows", "columns", "values", "cells"}) | PROVENANCE,
        frozenset({"title", "notes", "commit", "audience"}),
    ),
    "procedure": (
        frozenset({"id", "title", "steps"}) | PROVENANCE,
        frozenset({"applies_to", "preconditions", "result", "commit", "audience"}),
    ),
    "pointer": (
        frozenset({"id", "question", "look"}) | PROVENANCE,
        frozenset({"how", "resolver", "applies_to", "commit", "audience"}),
    ),
}

TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "entity": ("name", "text"),
    "matrix": ("title",),
    "procedure": ("title", "result"),
    "pointer": ("question", "how"),
}
"""Their Markdown fields, shown to a reader and translated (a step's and a precondition's
``text`` too, and a matrix's notes)."""

FIXED_FIELDS = (
    "type",
    "aliases",
    "attrs",
    "rows",
    "columns",
    "values",
    "cells",
    "applies_to",
    "look",
    "resolver",
    "source",
    "checked",
    "commit",
)
"""What a translation copies unchanged: data, not prose."""

ATTR_TYPES = ("text", "number", "date", "list")
"""An attribute's type: one of these, ``enum:a,b,c`` or ``ref:<entity type>``."""

LOOK_KINDS = ("table", "log", "command", "screen", "api", "file", "page")
"""What a pointer may name."""

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def attr_type_problem(spec: Any) -> str:
    """Why ``spec`` is not an attribute type; empty when it is one."""
    if not isinstance(spec, str):
        return "must be text"
    if spec in ATTR_TYPES:
        return ""
    if spec.startswith("enum:"):
        values = spec[5:].split(",")
        if not all(v.strip() for v in values) or len(set(values)) != len(values):
            return "enum: needs distinct values separated by commas"
        return ""
    if spec.startswith("ref:"):
        return "" if spec[4:].strip() else "ref: needs an entity type"
    return f"is not one of {', '.join(ATTR_TYPES)}, enum:..., ref:<type>"


# --- what a block names ------------------------------------------------------------------


def _ids(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _items(value: Any) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def cell_value(cell: Any) -> Any:
    """A matrix cell's value: the cell itself, or its ``value`` when it carries provenance."""
    return cell.get("value") if isinstance(cell, dict) else cell


def references(block: Block, types: Mapping[str, EntityType]) -> list[str]:
    """The ids ``block`` names: a ``ref:`` attribute's, a matrix's rows and columns, what a
    procedure or a pointer applies to (entities), a lesson's items (blocks). A ``book:id``
    names another book's."""
    data = block.data
    found: list[str] = []
    if block.kind == "entity":
        kind = types.get(str(data.get("type")))
        attrs = data.get("attrs")
        if kind is not None and isinstance(attrs, dict):
            for name, value in attrs.items():
                if kind.attrs.get(name, "").startswith("ref:"):
                    found += _ids(value) if isinstance(value, list) else [value]
    elif block.kind == "matrix":
        cells = data.get("cells")
        if isinstance(cells, dict):
            found += [r for r in cells if isinstance(r, str)]
            for row in cells.values():
                if isinstance(row, dict):
                    found += [c for c in row if isinstance(c, str) and c not in found]
    elif block.kind in ("procedure", "pointer"):
        found += _ids(data.get("applies_to"))
    elif block.kind == "lesson":
        found += _ids(data.get("items"))
        for part in data.get("parts") or []:
            if isinstance(part, dict):
                found += _ids(part.get("items"))
    return [f for f in dict.fromkeys(found) if isinstance(f, str)]


def local(ref: str) -> bool:
    """Whether ``ref`` names something of this book (not ``book:id``)."""
    return ":" not in ref


# --- check -------------------------------------------------------------------------------


def entities(book: Book) -> dict[str, Block]:
    """The book's entities by id."""
    return {b.id: b for b in book.blocks if b.kind == "entity" and b.id}


def block_problems(block: Block, book: Book) -> list[tuple[str, str]]:
    """``(message, rule)`` for what a knowledge block breaks beyond its fields: types,
    values, references, step ids, provenance."""
    data = block.data
    types = {t.id: t for t in book.meta.entity_types}
    found: list[tuple[str, str]] = []

    def bad(message: str, rule: str = "block-field") -> None:
        found.append((f"{block.kind} {block.id or '(no id)'}: {message}", rule))

    _provenance(data, bad, "")
    known = entities(book)

    def entity_of(ref: Any, kind: str, where: str) -> None:
        if not isinstance(ref, str) or not ref:
            bad(f"{where}: {ref!r} is not an entity id", "knowledge-ref")
        elif not local(ref):
            return  # another book's: checked by `bookkit refs` across the library
        elif ref not in known:
            bad(f"{where}: no entity {ref} in the book", "knowledge-ref")
        elif kind and known[ref].data.get("type") != kind:
            bad(f"{where}: {ref} is a {known[ref].data.get('type')}, not a {kind}", "knowledge-ref")

    if block.kind == "entity":
        kind = data.get("type")
        if kind not in types:
            declared = ", ".join(types) or "none in book.toml"
            bad(f"type {kind!r} is not declared (entity_types: {declared})", "knowledge-type")
        aliases = data.get("aliases")
        if "aliases" in data and not (
            isinstance(aliases, list) and all(isinstance(a, str) and a.strip() for a in aliases)
        ):
            bad("aliases must be a list of text")
        attrs = data.get("attrs", {})
        if not isinstance(attrs, dict):
            bad("attrs must be a mapping of attribute to value")
        elif kind in types:
            spec = types[str(kind)].attrs
            for name, value in attrs.items():
                if name not in spec:
                    bad(f"attrs: {kind} has no attribute {name!r}", "knowledge-type")
                    continue
                from bookkit.rules import field_value_problems

                problems = field_value_problems(spec[name], value, book)
                for problem in problems:
                    bad(f"attrs.{name}{problem.replace(' must', ': must', 1)}", "knowledge-type")
                if not problems and spec[name].startswith("ref:"):
                    for ref in value if isinstance(value, list) else [value]:
                        entity_of(ref, spec[name][4:], f"attrs.{name}")
    elif block.kind == "matrix":
        rows, columns = data.get("rows"), data.get("columns")
        for name, value in (("rows", rows), ("columns", columns)):
            if value not in types:
                bad(f"{name}: {value!r} is not a declared entity type", "knowledge-type")
        values = data.get("values")
        if not (
            isinstance(values, list)
            and values
            and all(isinstance(v, str) and v.strip() for v in values)
            and len(set(values)) == len(values)
        ):
            bad("values must be a list of distinct text")
            values = []
        cells = data.get("cells")
        if not isinstance(cells, dict) or not cells:
            bad("cells must map each row to its columns")
            cells = {}
        for row, line in cells.items():
            entity_of(row, str(rows), f"cells.{row}")
            if not isinstance(line, dict):
                bad(f"cells.{row} must map each column to a value")
                continue
            for column, cell in line.items():
                entity_of(column, str(columns), f"cells.{row}.{column}")
                if cell_value(cell) not in values:
                    bad(f"cells.{row}.{column}: {cell_value(cell)!r} is not one of {values}")
                if isinstance(cell, dict):
                    extra = sorted(set(cell) - {"value", "source", "checked", "commit"})
                    if extra:
                        bad(f"cells.{row}.{column}: unknown field {extra[0]!r}")
                    _provenance(cell, bad, f"cells.{row}.{column}.", required=False)
        notes = data.get("notes", {})
        if not isinstance(notes, dict) or not all(
            isinstance(v, str) and v.strip() for v in notes.values()
        ):
            bad("notes must map row.column to text")
        else:
            for key in notes:
                row, _, column = str(key).partition(".")
                if not isinstance(cells.get(row), dict) or column not in cells[row]:
                    bad(f"notes: {key} is not a cell of the matrix", "knowledge-ref")
    elif block.kind == "procedure":
        for name in ("preconditions", "steps"):
            if name not in data:
                continue
            value = data[name]
            items = _items(value)
            if not isinstance(value, list) or len(items) != len(value) or not items:
                bad(f"{name} must be a non-empty list of {{id, text}}")
                continue
            seen: set[str] = set()
            for item in items:
                ident = item.get("id")
                if "text" not in item:
                    bad(f"{name}.{ident}.text is required")
                allowed = {"id", "text", "check"} if name == "steps" else {"id", "text"}
                extra = sorted(set(item) - allowed)
                if extra:
                    bad(f"{name}: unknown field {extra[0]!r}")
                if not (isinstance(ident, str) and BLOCK_ID.match(ident)):
                    bad(f"{name}: id {ident!r} must be text starting with a letter", "block-id")
                elif ident in seen:
                    bad(f"{name}: id {ident} is used twice", "block-id")
                else:
                    seen.add(ident)
                for field in ("text", "check"):
                    if field in item and not (isinstance(item[field], str) and item[field].strip()):
                        bad(f"{name}.{ident}.{field} must be non-empty text")
        for ref in _ids(data.get("applies_to")):
            entity_of(ref, "", "applies_to")
        if "applies_to" in data and not isinstance(data["applies_to"], list):
            bad("applies_to must be a list of entity ids")
    elif block.kind == "pointer":
        look = data.get("look")
        if not isinstance(look, dict) or set(look) - {"kind", "name"}:
            bad("look must be {kind, name}")
        else:
            if look.get("kind") not in LOOK_KINDS:
                bad(f"look.kind must be one of {', '.join(LOOK_KINDS)}")
            if not (isinstance(look.get("name"), str) and look["name"].strip()):
                bad("look.name must be non-empty text")
        resolver = data.get("resolver")
        if "resolver" in data and not (isinstance(resolver, str) and resolver.strip()):
            bad("resolver must be non-empty text")
        for ref in _ids(data.get("applies_to")):
            entity_of(ref, "", "applies_to")
        if "applies_to" in data and not isinstance(data["applies_to"], list):
            bad("applies_to must be a list of entity ids")
    return found


def _provenance(data: Mapping[str, Any], bad: Any, where: str, *, required: bool = True) -> None:
    source, checked, commit = data.get("source"), data.get("checked"), data.get("commit")
    if (required or "source" in data) and not sources(source):
        bad(
            f"{where}source must be non-empty text, or a list of it: where the facts come from",
            "provenance",
        )
    if (required or "checked" in data) and not (
        isinstance(checked, str) and DATE.match(checked) and _date(checked)
    ):
        bad(f"{where}checked must be a date, YYYY-MM-DD: when they were measured", "provenance")
    if "commit" in data and not (isinstance(commit, str) and commit.strip()):
        bad(f"{where}commit must be non-empty text", "provenance")


def sources(value: Any) -> list[str]:
    """A ``source``: text, or a list of text (a fact read in several places); empty when it
    is neither."""
    found = value if isinstance(value, list) else [value]
    if found and all(isinstance(s, str) and s.strip() for s in found):
        return [s.strip() for s in found]
    return []


def source_text(value: Any) -> str:
    """A ``source`` as one line: several are joined by ``; ``."""
    return "; ".join(sources(value)) or str(value or "")


def _date(text: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def attr_value_problem(spec: str, value: Any) -> str:
    if spec == "text" or spec.startswith("ref:"):
        many = isinstance(value, list) and spec.startswith("ref:")
        ok = all(isinstance(v, str) and v.strip() for v in (value if many else [value]))
        return "" if ok else "must be non-empty text" + (" or a list of ids" if many else "")
    if spec == "number":
        ok = isinstance(value, int | float) and not isinstance(value, bool)
        return "" if ok else "must be a number"
    if spec == "date":
        return "" if isinstance(value, str) and _date(value) else "must be a date, YYYY-MM-DD"
    if spec == "list":
        ok = isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
        return "" if ok else "must be a list of text"
    choices = spec[5:].split(",")
    return "" if value in choices else f"must be one of {', '.join(choices)}"


def book_problems(book: Book) -> list[Problem]:
    """What the whole book breaks: a retired id in use."""
    retired = set(book.meta.retired)
    found: list[Problem] = []
    for block in book.blocks:
        names = [block.id] + [f"{block.id}/{i}" for i in _step_ids(block)]
        for name in names:
            if name and name in retired:
                found.append(
                    Problem(
                        block.where, "retired", f"{name} is retired in book.toml: never reuse it"
                    )
                )
    for node in book.nodes:
        if node.locator in retired:
            found.append(
                Problem(f"{node.file}:{node.line}", "retired", f"{node.locator} is retired")
            )
    return found


def _step_ids(block: Block) -> list[str]:
    if block.kind != "procedure":
        return []
    return [
        str(i["id"])
        for name in ("preconditions", "steps")
        for i in _items(block.data.get(name))
        if isinstance(i.get("id"), str)
    ]


def audience_problems(book: Book) -> list[Problem]:
    """``audience-ref``: a block may not name an entity its readers cannot see, so a view
    never holds a reference it cut."""
    from bookkit.audience import Visibility

    seen = Visibility(book)
    if not seen.declared:
        return []
    types = {t.id: t for t in book.meta.entity_types}
    known = entities(book)
    blocks = {b.id: b for b in book.blocks if b.id}
    found: list[Problem] = []
    for block in book.blocks:
        if block.kind not in (*KINDS, "lesson"):
            continue
        mine = seen.block(block)
        named = blocks if block.kind == "lesson" else known
        for ref in references(block, types):
            if not local(ref) or ref not in named:
                continue
            extra = seen.listed(mine - seen.block(named[ref]))
            if extra:
                what = named[ref].kind if block.kind == "lesson" else "entity"
                found.append(
                    Problem(
                        block.where,
                        "audience-ref",
                        f"{block.kind} {block.id} is shown to {', '.join(extra)}, who may not "
                        f"see the {what} {ref} it names",
                    )
                )
    return found


# --- outside references ------------------------------------------------------------------

OK, MISSING, RETIRED = "ok", "missing", "retired"


def resolve(book: Book, ref: str) -> str:
    """Whether ``ref`` (without its ``book:``) names something ``book`` has: ``ok``,
    ``retired`` (``book.toml`` lists it) or ``missing``."""
    if ref in book.meta.retired:
        return RETIRED
    if book.text.node(ref) is not None:
        return OK
    blocks = {b.id: b for b in book.blocks if b.id}
    if ref in blocks:
        return OK
    head, slash, rest = ref.partition("/")
    if slash and head in blocks:
        block = blocks[head]
        if block.kind == "procedure" and rest in _step_ids(block):
            return OK
        if block.kind == "matrix":
            row, _, column = rest.partition("/")
            cells = block.data.get("cells") or {}
            if isinstance(cells.get(row), dict) and (not column or column in cells[row]):
                return OK
        return RETIRED if f"{head}/{rest}" in book.meta.retired else MISSING
    head, dot, attr = ref.partition(".")
    if dot and head in blocks and blocks[head].kind == "entity":
        attrs = blocks[head].data.get("attrs") or {}
        return OK if attr in attrs else MISSING
    return MISSING


def resolve_in(books: Mapping[str, Book], ref: str, default: str | None = None) -> str:
    """``resolve`` across a library: ``book:ref``, or ``ref`` in ``default``'s book."""
    name, colon, rest = ref.partition(":")
    if not colon:
        if default is None or default not in books:
            return MISSING
        name, rest = default, ref
    if name not in books:
        return MISSING
    return resolve(books[name], rest)


def cross_problems(books: Mapping[str, Book]) -> list[Problem]:
    """Every ``book:id`` a book's blocks name that the library lacks."""
    found: list[Problem] = []
    for name, book in books.items():
        types = {t.id: t for t in book.meta.entity_types}
        for block in book.blocks:
            if block.kind not in (*KINDS, "lesson"):
                continue
            for ref in references(block, types):
                if local(ref):
                    continue
                state = resolve_in(books, ref)
                if state != OK:
                    found.append(
                        Problem(
                            f"{name}:{block.where}",
                            "knowledge-ref",
                            f"{block.kind} {block.id}: {ref} is {state} in the library",
                        )
                    )
    return found


# --- freshness ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Fact:
    """One dated fact: a knowledge block, or a matrix cell with a date of its own."""

    ref: str
    locator: str
    where: str
    checked: str
    source: str

    def as_dict(self) -> dict[str, str]:
        return {
            "ref": self.ref,
            "locator": self.locator,
            "where": self.where,
            "checked": self.checked,
            "source": self.source,
        }


def facts(book: Book) -> list[Fact]:
    """Every dated fact of the book, in its order."""
    found: list[Fact] = []
    for block in book.blocks:
        if block.kind not in KINDS:
            continue
        data = block.data
        found.append(
            Fact(
                block.id,
                block.locator,
                block.where,
                str(data.get("checked", "")),
                source_text(data.get("source")),
            )
        )
        if block.kind == "matrix" and isinstance(data.get("cells"), dict):
            for row, line in data["cells"].items():
                for column, cell in (line or {}).items() if isinstance(line, dict) else ():
                    if isinstance(cell, dict) and "checked" in cell:
                        found.append(
                            Fact(
                                f"{block.id}/{row}/{column}",
                                block.locator,
                                block.where,
                                str(cell["checked"]),
                                source_text(cell.get("source", data.get("source"))),
                            )
                        )
    return found


def stale(book: Book, days: int, today: dt.date) -> list[Fact]:
    """The facts checked more than ``days`` days before ``today``, oldest first."""
    limit = today - dt.timedelta(days=days)
    old = [f for f in facts(book) if (d := _date(f.checked)) is not None and d < limit]
    return sorted(old, key=lambda f: (f.checked, f.ref))


# --- lookup ------------------------------------------------------------------------------


def entity_entry(book: Book, block: Block) -> dict[str, Any]:
    data = block.data
    return {
        "book": book.meta.id,
        "id": block.id,
        "type": data.get("type"),
        "name": data.get("name"),
        "aliases": list(data.get("aliases") or []),
        "attrs": dict(data.get("attrs") or {}),
        "text": data.get("text", ""),
        "locator": block.locator,
        **_given(data),
    }


def _given(data: Mapping[str, Any], fallback: Mapping[str, Any] | None = None) -> dict[str, Any]:
    base = fallback or {}
    found = {
        "source": data.get("source", base.get("source")),
        "checked": data.get("checked", base.get("checked")),
    }
    commit = data.get("commit", base.get("commit"))
    if commit:
        found["commit"] = commit
    return found


def find_entities(
    books: Iterable[Book], kind: str | None = None, ident: str | None = None
) -> list[dict[str, Any]]:
    """The entities of ``books``, of one type or with one id, in book order."""
    return [
        entity_entry(book, b)
        for book in books
        for b in book.blocks
        if b.kind == "entity"
        and (kind is None or b.data.get("type") == kind)
        and (ident is None or b.id == ident)
    ]


def facts_about(
    books: Iterable[Book], owner: str, ident: str, about: str | None = None
) -> dict[str, Any]:
    """Everything the books say about the entity ``ident``: its attributes, the matrix cells
    of its row or its column (a cell not written is unknown, so it is not listed), the
    procedures and pointers that apply to it. ``about``: only matrix facts whose other side
    is of that entity type, and only procedures and pointers when it is ``procedure`` or
    ``pointer``. The entity is ``owner``'s: its own blocks name it ``ident``, another book's
    ``owner:ident``. Each fact with its locator and provenance."""
    shelf = list(books)
    found = [e for e in find_entities(shelf, ident=ident) if e["book"] == owner]
    cells: list[dict[str, Any]] = []
    applies: list[dict[str, Any]] = []
    for book in shelf:
        names = {ident} if book.meta.id == owner else {f"{owner}:{ident}"}
        for block in book.blocks:
            data = block.data
            if block.kind == "matrix" and isinstance(data.get("cells"), dict):
                rows, columns = data.get("rows"), data.get("columns")
                for row, line in data["cells"].items():
                    if not isinstance(line, dict):
                        continue
                    for column, cell in line.items():
                        if row in names:
                            other, side = column, columns
                        elif column in names:
                            other, side = row, rows
                        else:
                            continue
                        if about not in (None, side):
                            continue
                        cells.append(
                            {
                                "book": book.meta.id,
                                "matrix": block.id,
                                "title": data.get("title", ""),
                                "row": row,
                                "column": column,
                                "other": other,
                                "other_type": side,
                                "value": cell_value(cell),
                                "note": (data.get("notes") or {}).get(f"{row}.{column}", ""),
                                "locator": block.locator,
                                **_given(cell if isinstance(cell, dict) else {}, data),
                            }
                        )
            elif block.kind in ("procedure", "pointer") and names & set(
                _ids(data.get("applies_to"))
            ):
                if about not in (None, block.kind):
                    continue
                entry = {
                    "book": book.meta.id,
                    "kind": block.kind,
                    "id": block.id,
                    "title": data.get("title") or data.get("question"),
                    "locator": block.locator,
                    **_given(data),
                }
                if block.kind == "pointer":
                    entry["look"] = data.get("look")
                applies.append(entry)
    return {"entity": found[0] if found else None, "cells": cells, "applies": applies}


@contextmanager
def shelf(items: Sequence[Any]) -> Iterator[list[Book]]:
    """The books of ``items`` (:class:`bookkit.search.Served`) as each one's reader may read
    them, for as long as the ``with`` lasts."""
    from bookkit.audience import view

    with ExitStack() as stack:
        yield [stack.enter_context(view(i.book, i.reader)) for i in items]


def lookup_entities(
    items: Sequence[Any], kind: str | None = None, ident: str | None = None
) -> dict[str, Any]:
    """``book_entity``: the entities the reader may see, of a type or with an id (``book:id``
    names one book's). An entity the reader may not see is not there."""
    name, ident = _qualified(ident)
    with shelf([i for i in items if name is None or i.name == name]) as books:
        return {"entities": find_entities(books, kind, ident)}


def lookup_facts(items: Sequence[Any], ident: str, about: str | None = None) -> dict[str, Any]:
    """``book_facts``: everything the books say about one entity, as the reader may read
    them. One the reader may not see is answered as one no book has."""
    name, bare = _qualified(ident)
    with shelf(items) as books:
        owner = next(
            (
                book.meta.id
                for book in books
                if (name is None or book.meta.id == name)
                and any(b.kind == "entity" and b.id == bare for b in book.blocks)
            ),
            None,
        )
        if owner is None or bare is None:
            from opscore.errors import NotFoundError

            raise NotFoundError(f"no entity {ident} in the books served")
        return facts_about(books, owner, bare, about)


def _qualified(ident: str | None) -> tuple[str | None, str | None]:
    if ident is None or ":" not in ident:
        return None, ident
    name, _, bare = ident.partition(":")
    return name, bare
