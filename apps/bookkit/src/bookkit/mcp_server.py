"""The MCP surface: a books root's or a library's books, read, searched and extended by an
agent.

Every tool names a ``book`` by its name in the :class:`~bookkit.library.Library`: its
directory under a books root (``--root``), or its id in a library (``--library``, every book
anywhere under the directory). Nothing outside it is read or written, and a name that is not
a plain id (``..``, a slash) is refused. ``book_library`` lists the books and ``book_search``
ranks their sections and typed blocks for words (:mod:`bookkit.search`); both take the
library's one argument, ``books`` (:data:`bookkit.library.BOOKS_SCHEMA`).

Writes (``book_section_add``, ``book_exercise_add``, ``book_concept_add``) rehearse unless
``confirm`` is true: the rehearsal says which files would change. Each one refuses a book
that does not pass its check, and validates what it adds by the checker's own rules first,
so a confirmed write leaves a book that still passes ``book_check``.

Audiences: the read tools take an ``audience`` and answer only with what it may see (a
section it may not read is refused, naming who may). A server started for one audience
(``bookkit mcp --audience client``) answers every call as that audience, or one it includes;
there a hidden section or topic looks exactly like a missing one, and no audience it does
not know is named (``--referrals``: a hidden part names the audiences the reader may already
know of that may know it, and only those),
whatever the call asks; it refuses the writes and ``book_check`` (whose problems quote
the whole book), and answers a book that does not declare that audience (unless the book is
public) as a missing one, byte for byte but for the id.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, ConfigError, NotFoundError, ValidationError

from bookkit import audience, bundle, knowledge, rules, scaffold, search, spoken
from bookkit.book import Book, read, without_marks
from bookkit.errors import BookProblems, DuplicateBook, Restricted, UnknownAudience
from bookkit.library import BOOKS_SCHEMA, Library

SERVER_NAME = "bookkit"

_BOOK = {
    "type": "string",
    "description": "The book: its directory under a books root, its id in a library.",
}
_LOCATOR = {"type": "string", "description": "A section locator, <file>#<number>."}
_CONFIRM = {"type": "boolean", "description": "Really write. Without it the call rehearses."}
_AUDIENCE = {
    "type": "string",
    "description": (
        "Answer as this audience (book.toml [[audiences]]): only what it may see. A server "
        "started for one audience uses that one, or one it includes."
    ),
}

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "book_outline",
        "description": (
            "The outline of a book: every heading's locator (<file>#<number>), depth (1 "
            "chapter .. 4 item) and title, and the typed blocks (definition, theorem, "
            "example, exercise, mistake) with the locator of their section. Without `book`, "
            "the names of the books served."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "depth": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 4,
                    "description": "Only headings this deep or shallower.",
                },
                "audience": _AUDIENCE,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "book_section_get",
        "description": (
            "One section's own text (its heading up to the next heading, as Markdown), its "
            "typed blocks with every field, and its hints. `language` reads a translation. "
            "Refused when `audience` may not read it."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "locator": _LOCATOR,
                "language": {"type": "string"},
                "audience": _AUDIENCE,
            },
            "required": ["book", "locator"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_section_add",
        "description": (
            "Add a heading with the next free number: a new chapter without `parent`, "
            "otherwise the last child of `parent`. The contents file is regenerated. A "
            "section or subsection needs a hint for every hints language the book has."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "title": {"type": "string"},
                "parent": _LOCATOR,
                "body": {"type": "string", "description": "Markdown under the heading."},
                "hints": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": 'language -> hint, e.g. {"es": "..."}.',
                },
                "confirm": _CONFIRM,
            },
            "required": ["book", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_exercise_add",
        "description": (
            "Append an exercise to a section. Fields: type (choice, multi-choice, "
            "short-answer, fill-blank), level (one of book.toml levels), concept (in the "
            "concept map), prompt, options ([{id, text}], for choice kinds), answer (an "
            "option id, a list of them, or accepted text), hint, solution, figure (a spec "
            "with a `kind`, optional), audience (an audience id or a list, optional: else "
            "the section's), origin (authored, adapted or exam-style, optional: authored), "
            "source (where an adapted or exam-style exercise was taken from: required for "
            "those), id (optional: generated). Checked before writing."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "section": _LOCATOR,
                "exercise": {"type": "object"},
                "confirm": _CONFIRM,
            },
            "required": ["book", "section", "exercise"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_concept_add",
        "description": "Add a concept to the concept map, with the sections that teach it.",
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "id": {"type": "string"},
                "title": {"type": "string"},
                "level": {"type": "string"},
                "sections": {"type": "array", "items": _LOCATOR, "minItems": 1},
                "confirm": _CONFIRM,
            },
            "required": ["book", "id", "title", "sections"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_check",
        "description": (
            "Check a book: anchors, numbering, links, contents, hints, concept map, typed "
            "blocks and translations. Returns every problem; `ok` false when there is one."
        ),
        "schema": {
            "type": "object",
            "properties": {"book": _BOOK},
            "required": ["book"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_export",
        "description": (
            "The book bundle (bundle-v1.schema.json): metadata, outline with each section's "
            "text, concepts, typed blocks, hints, translations. Refused for a book that does "
            "not pass its check. With `audience`, only what it may see."
        ),
        "schema": {
            "type": "object",
            "properties": {"book": _BOOK, "audience": _AUDIENCE},
            "required": ["book"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_spoken",
        "description": (
            "The text a voice reads for one chapter (formulas in words, each exercise with its "
            "answer and solution right after it), and what it could not say confidently, by "
            "locator. `locator` names the chapter (a chapter file or any locator in it); "
            "without it, each chapter with its count of unsaid items. `language` reads a "
            "translation."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "book": _BOOK,
                "locator": _LOCATOR,
                "language": {"type": "string"},
                "audience": _AUDIENCE,
            },
            "required": ["book"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_audiences",
        "description": (
            "Who may know what. Without `topic`, the book's audiences (id, title, "
            "description, includes, and every audience each one knows). With `topic` (a "
            "locator, a block id, a concept id, or words of a title or term), the parts of "
            "the book that answer it and the audiences that may know each (null: a public "
            "book, everyone). With `audience`, each says whether it is `allowed`; one that is "
            "not shows only who may know it. On a server for one audience, what it may not "
            "know is not listed at all (with referrals: only whom to ask). Use it to refuse a "
            "question the asker's audience may not have answered."
        ),
        "schema": {
            "type": "object",
            "properties": {"book": _BOOK, "topic": {"type": "string"}, "audience": _AUDIENCE},
            "required": ["book"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_library",
        "description": (
            "The books served: each one's id (the name every tool takes), title, "
            "description, language, languages (its own, then its translations') and "
            "audiences (id, title). With an audience, only the books it may read, and only "
            "the audiences it knows."
        ),
        "schema": {
            "type": "object",
            "properties": {"books": BOOKS_SCHEMA, "audience": _AUDIENCE},
            "additionalProperties": False,
        },
    },
    {
        "name": "book_search",
        "description": (
            "The text entry point: words in, ranked locators out, over every book or "
            "`books`. Each hit has book, language, locator (its section's), heading, kind "
            "(section, definition, theorem, example, exercise, mistake), id (the typed "
            "block's, else null), snippet and score; `total` counts every match. Ranked by "
            "BM25 with heading and term boosts and English and Spanish stemming. With an "
            "audience, only what it may see is searched. Follow a hit with book_section_get."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The words to look for."},
                "books": BOOKS_SCHEMA,
                "language": {
                    "type": "string",
                    "description": "Only this language: a book's own or a translation's.",
                },
                "audience": _AUDIENCE,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": search.MAX_LIMIT,
                    "description": f"The most hits (default {search.DEFAULT_LIMIT}).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_entity",
        "description": (
            "Lookup by id, no ranking: the entities of a knowledge book (a payment provider, a "
            "country, a device client and each of its versions), of one `type` or with one `id` (a "
            "library's `book:id` names one book's). Each with its book, type, name, aliases, "
            "typed attrs, locator, source and checked date. With an audience, only what it may "
            "see. Find an id with book_search first."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "books": BOOKS_SCHEMA,
                "type": {"type": "string", "description": "Only entities of this type."},
                "id": {"type": "string", "description": "Only this entity (book:id across books)."},
                "audience": _AUDIENCE,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "book_facts",
        "description": (
            "Everything the books say about one entity, by id: the entity, every matrix cell of "
            "its row or column (in which countries a payment provider works: about=country; a "
            "cell not written is unknown, never no), and the procedures and pointers (where to "
            "look) that apply to it, across books. Each fact with its locator, source and checked "
            "date. With an audience, only what it may see; an entity it may not see is "
            "answered as one no book has."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "entity": {
                    "type": "string",
                    "description": "The entity's id (book:id across books).",
                },
                "about": {
                    "type": "string",
                    "description": (
                        "Only matrix facts whose other side is this entity type, or only "
                        "`procedure` or `pointer`."
                    ),
                },
                "books": BOOKS_SCHEMA,
                "audience": _AUDIENCE,
            },
            "required": ["entity"],
            "additionalProperties": False,
        },
    },
)


WRITES = frozenset({"book_section_add", "book_exercise_add", "book_concept_add"})
"""The tools that change a book: never served by a shared host (:func:`hosted`)."""


def _text(arguments: dict[str, Any], name: str, *, required: bool = True) -> str:
    value = arguments.get(name, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValidationError(f"`{name}` must be text" + (" and is required" if required else ""))
    return value


@dataclass(frozen=True)
class Serving:
    """Whom a server answers as: ``audience`` for every call (none: an operator's tools,
    with every detail), whether a hidden part may refer the reader to someone, and the
    books it serves."""

    audience: str | None = None
    referrals: bool = False
    library: Library | None = None
    writes: bool = True
    """False on a shared host: the writes are refused, and not listed."""


def _audience(book: Book, arguments: dict[str, Any], fixed: str | None) -> str | None:
    """The audience a call answers as (:func:`bookkit.audience.reader`)."""
    return audience.reader(book, _text(arguments, "audience", required=False) or None, fixed)


def _book(root: Path | Library, arguments: dict[str, Any]) -> Book:
    found = root if isinstance(root, Library) else Library(root)
    return read(found.path(_text(arguments, "book")))


def _served(library: Library, arguments: dict[str, Any], fixed: str | None) -> list[Any]:
    """The books a call names (``books``) or every one, as the call's reader may read them;
    under a server's audience a book that is not for it is left out of a listing."""
    books, named = library.select(arguments)
    asked = _text(arguments, "audience", required=False) or None
    return search.served(
        books,
        asked,
        fixed,
        named=named,
        missing=lambda name: NotFoundError(f"no book {name} under {library.root}"),
    )


def _library(library: Library, arguments: dict[str, Any], fixed: str | None) -> Any:
    return {"books": [search.library_entry(b) for b in _served(library, arguments, fixed)]}


def _search(library: Library, arguments: dict[str, Any], fixed: str | None) -> Any:
    query = _text(arguments, "query")
    language = _text(arguments, "language", required=False) or None
    limit = search.limit_of(arguments.get("limit"))
    return search.search(_served(library, arguments, fixed), query, language=language, limit=limit)


def _outline(root: Library, arguments: dict[str, Any], fixed: str | None) -> Any:
    if not arguments.get("book"):
        if fixed is None:
            return {"books": list(root.books())}
        return {"books": [b.name for b in _served(root, {}, fixed)]}
    whole = _book(root, arguments)
    depth = arguments.get("depth") or 4
    with audience.view(whole, _audience(whole, arguments, fixed)) as book:
        meta = book.meta.as_dict()
        if book.audience:
            knows = audience.Visibility(book).knows[book.audience]
            meta["audiences"] = [a for a in meta["audiences"] if a["id"] in knows]
        return {
            "book": meta,
            "outline": [
                {"locator": n.locator, "depth": n.depth, "title": n.title}
                for n in book.nodes
                if n.depth <= depth
            ],
            "blocks": [{"kind": b.kind, "id": b.id, "locator": b.locator} for b in book.blocks],
        }


def _section(root: Library, arguments: dict[str, Any], serving: Serving) -> Any:
    whole = _book(root, arguments)
    reader = _audience(whole, arguments, serving.audience)
    locator = _text(arguments, "locator")
    hidden = (
        reader is not None
        and not whole.meta.public
        and whole.text.node(locator) is not None
        and not audience.may_know(whole, reader, locator)
    )
    if hidden and reader is not None and serving.audience is None:
        audience.refuse(whole, reader, locator)  # an operator: who may know it
    if hidden and reader is not None and serving.referrals:
        ask = audience.referrals(whole, reader, audience.Visibility(whole).node(locator))
        if ask:
            raise Restricted(
                f"{locator} is not for the audience {reader}",
                detail="ask: " + ", ".join(f"{a['title']} ({a['id']})" for a in ask),
            )
    # an audience's server: hidden reads as missing, from the view that lacks it
    with audience.view(whole, reader) as book:
        return _section_of(book, locator, _text(arguments, "language", required=False))


def _section_of(book: Book, locator: str, language: str) -> Any:
    text = book.text
    if language and language != book.meta.language:
        if language not in book.translations:
            raise NotFoundError(f"{book.meta.id} has no {language} translation")
        text = book.translations[language]
    node = text.node(locator)
    if node is None:
        raise NotFoundError(f"no section {locator} in {book.meta.id}")
    return {
        "locator": node.locator,
        "depth": node.depth,
        "title": node.title,
        "parent": node.parent or None,
        "text": without_marks(node.text),
        "blocks": [
            {"kind": b.kind, "id": b.id, "fields": {k: v for k, v in b.data.items() if k != "id"}}
            for b in text.blocks
            if b.locator == locator
        ],
        "hints": {lang: h[locator] for lang, h in book.hints.items() if locator in h},
    }


def _spoken(root: Library, arguments: dict[str, Any], fixed: str | None) -> Any:
    whole = _book(root, arguments)
    with audience.view(whole, _audience(whole, arguments, fixed)) as book:
        return _spoken_of(book, arguments)


def _audiences(root: Library, arguments: dict[str, Any], serving: Serving) -> Any:
    whole = _book(root, arguments)
    reader = _audience(whole, arguments, serving.audience)
    if reader is not None:  # an audience is answered only from a book that passes its check
        report = rules.check(whole)
        if not report.ok:
            raise BookProblems(whole.meta.id, report.problems)
    if whole.meta.public:
        reader = None
    book = whole
    seen = audience.Visibility(book)
    topic = _text(arguments, "topic", required=False)
    if not topic:
        shown = [a for a in book.meta.audiences if reader is None or a.id in seen.knows[reader]]
        return {
            "book": book.meta.id,
            "audiences": [{**a.as_dict(), "knows": seen.listed(seen.knows[a.id])} for a in shown],
        }
    matches = audience.who_may_know(book, topic)
    if reader is not None and serving.audience is None:  # an operator: every detail
        for index, match in enumerate(matches):
            allowed = reader in (match["audiences"] or [])
            matches[index] = (
                {**match, "allowed": True}
                if allowed
                else {"allowed": False, "audiences": match["audiences"]}
            )
    elif reader is not None:  # an audience's server: what it may not know does not exist
        known = seen.knows[reader]
        listed: list[dict[str, Any]] = []
        for match in matches:
            who = frozenset(match["audiences"] or [])
            if reader in who:
                listed.append({**match, "allowed": True, "audiences": seen.listed(who & known)})
            elif serving.referrals:
                ask = audience.referrals(book, reader, who)
                if ask:
                    listed.append({"allowed": False, "ask": ask})
        matches = listed
    return {"book": book.meta.id, "topic": topic, "audience": reader, "matches": matches}


def _spoken_of(book: Book, arguments: dict[str, Any]) -> Any:
    language = _text(arguments, "language", required=False) or None
    try:
        said = spoken.speak(book, language)
    except ValueError as exc:
        raise NotFoundError(str(exc)) from None
    locator = _text(arguments, "locator", required=False)
    if not locator:
        return {
            "book": said.book,
            "language": said.lang,
            "chapters": [
                {
                    "file": c.file,
                    "unsaid": sum(1 for u in said.unsaid if u.locator.partition("#")[0] == c.file),
                }
                for c in said.chapters
            ],
            "unsaid": len(said.unsaid),
        }
    file = locator.partition("#")[0]
    chapter = next((c for c in said.chapters if c.file == file), None)
    if chapter is None:
        raise NotFoundError(f"no chapter {file} in {book.meta.id}")
    return {
        "book": said.book,
        "language": said.lang,
        "file": chapter.file,
        "text": chapter.text,
        "unsaid": [u.as_dict() for u in said.unsaid if u.locator.partition("#")[0] == file],
    }


def _write(arguments: dict[str, Any], change: Callable[[bool], scaffold.Change]) -> Any:
    confirm = arguments.get("confirm") is True
    done = change(not confirm)
    return {**done.as_dict(), "written": confirm}


def _call(name: str, arguments: dict[str, Any], root: Path, serving: Serving | None = None) -> Any:
    serving = serving or Serving()
    fixed = serving.audience
    books = serving.library or Library(root)
    if name == "book_library":
        return _library(books, arguments, fixed)
    if name == "book_search":
        return _search(books, arguments, fixed)
    if name == "book_entity":
        return knowledge.lookup_entities(
            _served(books, arguments, fixed),
            _text(arguments, "type", required=False) or None,
            _text(arguments, "id", required=False) or None,
        )
    if name == "book_facts":
        return knowledge.lookup_facts(
            _served(books, arguments, fixed),
            _text(arguments, "entity"),
            _text(arguments, "about", required=False) or None,
        )
    if name == "book_outline":
        return _outline(books, arguments, fixed)
    if name == "book_section_get":
        return _section(books, arguments, serving)
    if name == "book_export":
        whole = _book(books, arguments)
        return bundle.export(whole, audience=_audience(whole, arguments, fixed))
    if name == "book_spoken":
        return _spoken(books, arguments, fixed)
    if name == "book_audiences":
        return _audiences(books, arguments, serving)
    if fixed is not None and any(t["name"] == name for t in TOOLS):
        raise Restricted(f"{name} is not served to an audience (this server answers as {fixed})")
    if not serving.writes and name in WRITES:
        raise Restricted(f"{name} is not served here: writes stay with `bookkit mcp`")
    if name == "book_check":
        return rules.check(_book(books, arguments)).as_dict()
    path = books.path(_text(arguments, "book"))
    if name == "book_section_add":
        hints = arguments.get("hints") or {}
        if not isinstance(hints, dict) or not all(isinstance(v, str) for v in hints.values()):
            raise ValidationError("`hints` maps a language to its hint text")
        return _write(
            arguments,
            lambda dry: scaffold.add_section(
                path,
                title=_text(arguments, "title"),
                parent=_text(arguments, "parent", required=False),
                body=_text(arguments, "body", required=False),
                hints=hints,
                root=root,
                dry_run=dry,
            ),
        )
    if name == "book_exercise_add":
        fields = arguments.get("exercise")
        if not isinstance(fields, dict):
            raise ValidationError("`exercise` is an object of the exercise's fields")
        return _write(
            arguments,
            lambda dry: scaffold.add_block(
                path,
                "exercise",
                section=_text(arguments, "section"),
                fields=fields,
                root=root,
                dry_run=dry,
            ),
        )
    if name == "book_concept_add":
        sections = arguments.get("sections")
        if not isinstance(sections, list) or not all(isinstance(s, str) for s in sections):
            raise ValidationError("`sections` is a list of locators")
        return _write(
            arguments,
            lambda dry: scaffold.add_concept(
                path,
                concept=_text(arguments, "id"),
                title=_text(arguments, "title"),
                sections=sections,
                level=_text(arguments, "level", required=False),
                root=root,
                dry_run=dry,
            ),
        )
    raise ValidationError(f"no tool {name}")


def call(
    name: str,
    arguments: dict[str, Any],
    root: Path,
    audience: str | None = None,
    *,
    referrals: bool = False,
    library: bool = False,
    writes: bool = True,
) -> tuple[str, bool]:
    """Run one tool: ``(JSON payload, is_error)``. Our own failures are an error payload.
    ``audience``: the server's, which every call answers as; ``referrals``: a hidden part
    names whom the reader may ask (:func:`bookkit.audience.referrals`); ``library``: ``root``
    is a library (books anywhere under it, by id), not a books root."""
    books = Library(root, nested=library)
    serving = Serving(audience, referrals, books, writes)
    try:
        try:
            data = _call(name, arguments, root, serving)
        except UnknownAudience as exc:
            asked = arguments.get("book")
            if audience is None or not isinstance(asked, str):
                raise
            # a book not written for the server's audience is, to it, a book the library lacks
            raise NotFoundError(f"no book {asked} under {books.root}") from exc
        except DuplicateBook as exc:
            if audience is None:
                raise
            # its message names the library's folders: not for an audience's server
            raise ValidationError(
                "two books of the library share an id: it is served to no audience until "
                "they do not"
            ) from exc
        except BookProblems as exc:
            if audience is None:
                raise
            # its problems quote the whole book: not for an audience's server
            raise ValidationError(
                f"{exc.book} does not pass its check: it is served to no audience until it does"
            ) from exc
    except BridgeError as exc:
        return json.dumps({"ok": False, **exc.as_dict()}, ensure_ascii=False), True
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, indent=2), False


def build_server(
    root: Path,
    audience: str | None = None,
    *,
    referrals: bool = False,
    library: bool = False,
    writes: bool = True,
) -> Any:
    """The MCP server over ``root``, for any transport."""
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server(SERVER_NAME)

    async def handle_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t["name"], description=t["description"], input_schema=t["schema"])
                for t in TOOLS
                if writes or t["name"] not in WRITES
            ]
        )

    async def handle_call_tool(_ctx: Any, params: Any) -> Any:
        payload, is_error = await asyncio.to_thread(
            lambda: call(
                params.name,
                params.arguments or {},
                root,
                audience,
                referrals=referrals,
                library=library,
                writes=writes,
            )
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=payload)], is_error=is_error
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def hosted(library: str | None = None, audience: str | None = None, referrals: bool = False) -> Any:
    """What a shared host (``mcp-hub``) serves: one library's books, read-only, as one
    audience when given. The library comes from the host's mount and nothing else: a books
    server with a guessed directory answers "no such book" for books that exist."""
    if not library:
        raise ConfigError(
            "a books server on a host needs its library",
            detail='mount it: [[mounts]] name = "…", server = "books", '
            'options = { library = "<books dir>", audience = "<audience>" }',
        )
    if referrals and not audience:
        raise ValidationError("referrals are for a server of one audience: give audience")
    found = Path(library).expanduser().resolve()
    if not found.is_dir():
        raise NotFoundError(f"the books library {found} is not a directory")
    Library(found, nested=True).books()  # two books with one id: refused before serving
    return build_server(found, audience, referrals=referrals, library=True, writes=False)


def serve(
    root: Path, audience: str | None = None, *, referrals: bool = False, library: bool = False
) -> None:
    """Run the server on stdio until the client disconnects."""
    try:
        from mcp.server.stdio import stdio_server
    except ImportError as exc:  # pragma: no cover - the dependency is declared
        print(f"the MCP SDK is not installed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    server = build_server(root, audience, referrals=referrals, library=library)

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())
