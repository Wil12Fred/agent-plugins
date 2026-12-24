"""Search: words in, ranked locators out, over one book or a library, as an audience may read it.

Deterministic and stdlib only: BM25 over each section's own prose and each typed block's text,
with a section's heading and a block's title fields (a definition's term, a theorem's name)
counted :data:`TITLE_WEIGHT` times, and light English and Spanish stemming (accents folded,
plurals and the commonest endings cut). No embeddings.

What is searched is what :func:`bookkit.audience.view` gives the reader, so a part the reader
may not see is not in the index at all: it never appears, never changes a score (the
collection statistics are the reader's documents only) and never changes a count. Front
matter, audience marks, anchors and ``spoken`` blocks are not searched; a typed block is
searched as its own document, never inside its section's.

A typed block's indexed fields come from :data:`KINDS`, kind -> :class:`Fields`: a new kind
registers its own title and body fields there (:func:`register`).

The index of a book is built in memory once per reader and cached by the mtimes and sizes of
the book's files: a change to any file rebuilds it.
"""

from __future__ import annotations

import math
import os
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ValidationError

from bookkit import audience
from bookkit.book import FENCE_OPEN, SPOKEN, Block, Book, Text, read
from bookkit.errors import BookProblems, Restricted, UnknownAudience

K1 = 1.2
B = 0.75
TITLE_WEIGHT = 3
"""How many times a heading's or a block title's words count."""
DEFAULT_LIMIT = 10
MAX_LIMIT = 100
SNIPPET = 200
"""The longest snippet, in characters."""


@dataclass(frozen=True)
class Fields:
    """What of a typed block is searched: ``title`` fields (boosted, like a heading) and
    ``body`` fields. A field's value may be text, a list, or a mapping (all its text); a
    ``key.sub`` names ``sub`` of each item of a list or of a mapping (``options.text``)."""

    title: tuple[str, ...] = ()
    body: tuple[str, ...] = ()


KINDS: dict[str, Fields] = {
    "definition": Fields(("term",), ("text",)),
    "theorem": Fields(("name",), ("statement", "proof")),
    "example": Fields((), ("problem", "solution")),
    "exercise": Fields(
        (), ("prompt", "options.text", "hint", "solution", "figure.caption", "figure.alt")
    ),
    "mistake": Fields((), ("wrong", "right", "why", "more.wrong", "more.right", "more.note")),
    "lesson": Fields((), ("objective", "parts.title", "parts.text")),
    "figure": Fields((), ("figure.caption", "figure.alt")),
}
"""Each searched kind of typed block and its fields. A kind not here is not searched."""


def register(kind: str, fields: Fields) -> None:
    """Search the typed blocks of ``kind`` by ``fields`` (a new kind, or new fields)."""
    KINDS[kind] = fields


# A knowledge book's kinds (:mod:`bookkit.knowledge`): an entity by its name and aliases.
register("entity", Fields(("name", "aliases"), ("text", "attrs")))
register("matrix", Fields(("title",), ("notes",)))
register(
    "procedure", Fields(("title",), ("preconditions.text", "steps.text", "steps.check", "result"))
)
register("pointer", Fields(("question",), ("how", "look.name")))


# --- words -------------------------------------------------------------------------------


def _listed(words: str) -> tuple[str, ...]:
    return tuple(words.split())


STOP = {
    "en": frozenset(
        _listed(
            "a an and are as at be by do does for from how i in is it its of on or that the "
            "this to what when where which who why with"
        )
    ),
    "es": frozenset(
        _listed(
            "a al como con de del el en es la las lo los o para por que se su sus un una uno "
            "y cual cuando donde quien"
        )
    ),
}
_EN = (("sses", "ss"), ("ies", "y"), ("ied", "y"))
_ES = _listed(
    "amientos imientos amiento imiento aciones uciones acion ucion mente iendo ando "
    "ados idos adas idas ado ido ada ida ar er ir es os as s a o e"
)


def _fold(text: str) -> str:
    """Case and accents folded: ``Sesión`` -> ``sesion``."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _stem_en(word: str) -> str:
    if len(word) <= 3:
        return word
    for end, put in _EN:
        if word.endswith(end):
            return word[: -len(end)] + put
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for end in ("ing", "ed"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            word = word[: -len(end)]
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":
                word = word[:-1]
            break
    for end in ("ion", "ly"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            word = word[: -len(end)]
            break
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def _stem_es(word: str) -> str:
    for end in _ES:
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)]
    return word


def _family(language: str) -> str:
    return language.split("-")[0].lower()


def terms(text: str, language: str) -> list[str]:
    """The searched terms of ``text``: words (letters and digits; ``_`` splits), folded,
    stop words dropped and stemmed for English and Spanish; other languages only folded."""
    family = _family(language)
    stop = STOP.get(family, frozenset())
    stem = {"en": _stem_en, "es": _stem_es}.get(family, lambda w: w)
    return [stem(w) for w in re.findall(r"[^\W_]+", _fold(text)) if w not in stop]


# --- documents ---------------------------------------------------------------------------

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ANCHOR = re.compile(r'<a id="[^"]*"></a>')
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINKED = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_AUTOLINK = re.compile(r"<(https?://[^>]+)>")
_MARKUP = re.compile(r"[*`|>#~]+")


def plain(markdown: str, *, skip: Sequence[str] = ()) -> str:
    """The searched text of Markdown: no ``spoken`` block nor a fenced block whose kind is
    in ``skip`` (a typed block, searched on its own), no comments, anchors or markup; a
    link is its text. Other fenced blocks keep their lines (code is searched)."""
    kept: list[str] = []
    ticks = ""
    dropping = False
    for line in markdown.splitlines():
        if ticks:
            if re.match(rf"^\s*{ticks}`*\s*$", line):
                ticks = ""
            elif not dropping:
                kept.append(line)
            continue
        opened = FENCE_OPEN.match(line)
        if opened:
            ticks = opened.group(1)
            info = opened.group(2).strip().split()
            dropping = bool(info) and (info[0] == SPOKEN or info[0] in skip)
            continue
        kept.append(line)
    text = _COMMENT.sub(" ", "\n".join(kept))
    text = _ANCHOR.sub("", text)
    text = _IMAGE.sub(r"\1", text)
    text = _LINKED.sub(r"\1", text)
    text = _AUTOLINK.sub(r"\1", text)
    text = _MARKUP.sub(" ", text)
    return " ".join(text.split())


def _values(value: Any, path: Sequence[str]) -> Iterator[str]:
    """Every text at ``path`` (``options.text``) in a block's value, however deep."""
    if path:
        if isinstance(value, dict):
            yield from _values(value.get(path[0]), path[1:])
        elif isinstance(value, list):
            for item in value:
                yield from _values(item, path)
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _values(item, ())
    elif isinstance(value, list):
        for item in value:
            yield from _values(item, ())


def _field_text(block: Block, names: Sequence[str]) -> str:
    return " ".join(
        plain(v) for name in names for v in _values(block.data, name.split("."))
    ).strip()


@dataclass(frozen=True)
class Doc:
    """One searched unit: a section's own prose, or one typed block."""

    language: str
    locator: str
    heading: str
    kind: str
    id: str | None
    text: str
    """What a snippet is cut from."""
    weights: dict[str, int]
    """Each term's count, title words counted :data:`TITLE_WEIGHT` times."""
    length: int
    audiences: tuple[str, ...] | None = None
    """Who may see it, in a book that declares audiences, for an operator's index only."""


@dataclass
class Index:
    """A book's documents in each of its languages, with each term's postings."""

    docs: list[Doc] = field(default_factory=list)
    postings: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    """language -> term -> the documents that hold it."""
    sizes: dict[str, tuple[int, int]] = field(default_factory=dict)
    """language -> how many documents it has and their total length."""

    def add(self, doc: Doc) -> None:
        number = len(self.docs)
        self.docs.append(doc)
        lang = self.postings.setdefault(doc.language, {})
        for term in doc.weights:
            lang.setdefault(term, []).append(number)
        count, total = self.sizes.get(doc.language, (0, 0))
        self.sizes[doc.language] = (count + 1, total + doc.length)


def _doc(
    language: str,
    locator: str,
    heading: str,
    kind: str,
    ident: str | None,
    title: str,
    body: str,
    audiences: tuple[str, ...] | None,
) -> Doc:
    head, rest = terms(title, language), terms(body, language)
    weights = Counter(rest)
    for term in head:
        weights[term] += TITLE_WEIGHT
    text = f"{title}. {body}" if title and kind != "section" else body
    return Doc(
        language,
        locator,
        heading,
        kind,
        ident,
        text,
        dict(weights),
        len(head) + len(rest),
        audiences,
    )


def index(book: Book, *, operator: bool = False) -> Index:
    """The index of ``book`` as given (a view, for an audience). ``operator``: each document
    of a book that declares audiences records who may see it."""
    seen = audience.Visibility(book) if operator and book.meta.audiences else None
    found = Index()
    texts: list[tuple[str, Text]] = [(book.meta.language, book.text)]
    texts += sorted(book.translations.items())
    for language, text in texts:
        titles = {n.locator: n.title for n in text.nodes}
        for node in text.nodes:
            body = node.text.split("\n", 1)[1] if "\n" in node.text else ""
            who = tuple(seen.listed(seen.node(node.locator))) if seen else None
            found.add(
                _doc(
                    language,
                    node.locator,
                    node.title,
                    "section",
                    None,
                    node.title,
                    plain(body, skip=book.meta.kinds),
                    who,
                )
            )
        own = {
            t.id: Fields((), tuple(n for n, s in t.fields.items() if s == "text"))
            for t in book.meta.block_types
        }  # a kind the book declares is searched by its text fields
        for block in text.blocks:
            fields = KINDS.get(block.kind) or own.get(block.kind)
            if fields is None:
                continue
            who = tuple(seen.listed(seen.block(block))) if seen else None
            found.add(
                _doc(
                    language,
                    block.locator,
                    titles.get(block.locator, ""),
                    block.kind,
                    block.id or None,
                    _field_text(block, fields.title),
                    _field_text(block, fields.body),
                    who,
                )
            )
    return found


# --- the cache ---------------------------------------------------------------------------


def signature(folder: Path) -> tuple[tuple[str, int, int], ...]:
    """Every file of a book with its mtime and size: what its index is cached by."""
    found: list[tuple[str, int, int]] = []
    for here, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            path = Path(here) / name
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append((str(path.relative_to(folder)), stat.st_mtime_ns, stat.st_size))
    return tuple(found)


_LOCK = threading.Lock()
_BOOKS: dict[Path, tuple[Any, Book]] = {}
_INDEXES: dict[tuple[Path, str | None], tuple[Any, Index | Exception]] = {}


def cached_book(folder: Path) -> Book:
    """The book in ``folder``, read again only when one of its files changed."""
    key, sig = folder.resolve(), signature(folder)
    with _LOCK:
        held = _BOOKS.get(key)
    if held is not None and held[0] == sig:
        return held[1]
    book = read(folder)
    with _LOCK:
        _BOOKS[key] = (sig, book)
    return book


def cached_index(folder: Path, book: Book, reader: str | None) -> Index:
    """The index of ``book`` as ``reader`` may read it (``None``: the whole book, an
    operator's), cached by its files. Raises what the view raises: a book that fails its
    check (:class:`BookProblems`), or holds nothing for the reader (:class:`Restricted`)."""
    key, sig = (folder.resolve(), reader), signature(folder)
    with _LOCK:
        held = _INDEXES.get(key)
    if held is None or held[0] != sig:
        built: Index | Exception
        try:
            if reader is None:
                built = index(book, operator=True)
            else:
                with audience.view(book, reader) as shown:
                    built = index(shown)
        except (BookProblems, Restricted) as exc:
            built = exc
        with _LOCK:
            _INDEXES[key] = held = (sig, built)
    if isinstance(held[1], Exception):
        raise held[1].with_traceback(None)  # cached: never grow its traceback
    return held[1]


def clear() -> None:
    """Forget every cached book and index."""
    with _LOCK:
        _BOOKS.clear()
        _INDEXES.clear()


# --- serving -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Served:
    """A book as a call's reader may read it."""

    name: str
    book: Book
    reader: str | None
    index: Index


def served(
    books: Sequence[tuple[str, Path]],
    asked: str | None,
    fixed: str | None,
    *,
    named: bool,
    missing: Callable[[str], Exception] | None = None,
) -> list[Served]:
    """The books a call may read, as its reader (:func:`bookkit.audience.reader`). A book
    the call did not name is left out, silently, when it is not for the reader (it does not
    declare it, fails its check, holds nothing for it); one it named is refused as every
    other tool refuses it, or, under a server's audience (``fixed``) when it is not written
    for that audience, as ``missing(name)``: as a book the library lacks. A wider audience
    than the server's is always refused."""
    found: list[Served] = []
    for name, folder in books:
        whole = cached_book(folder)
        try:
            reader = audience.reader(whole, asked, fixed)  # a wider audience: Restricted
        except UnknownAudience:
            if named and fixed is not None and missing is not None:
                raise missing(name) from None
            if named:
                raise
            continue
        try:
            built = cached_index(folder, whole, reader)
        except (BookProblems, Restricted):
            if named:
                raise
            continue
        found.append(Served(name, whole, reader, built))
    return found


def limit_of(value: Any) -> int:
    if value is None:
        return DEFAULT_LIMIT
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_LIMIT:
        raise ValidationError(f"`limit` is a whole number from 1 to {MAX_LIMIT}")
    return value


def _snippet(doc: Doc, wanted: set[str]) -> str:
    text = doc.text
    start = 0
    for match in re.finditer(r"[^\W_]+", text):
        if set(terms(match.group(0), doc.language)) & wanted:
            start = match.start()
            break
    if len(text) <= SNIPPET:
        return text
    begin = max(0, min(start - SNIPPET // 3, len(text) - SNIPPET))
    if begin:
        space = text.find(" ", begin)
        begin = space + 1 if 0 <= space < start else begin
    end = begin + SNIPPET
    if end < len(text):
        space = text.rfind(" ", begin, end)
        end = space if space > begin else end
    return ("…" if begin else "") + text[begin:end].strip() + ("…" if end < len(text) else "")


def search(
    books: Sequence[Served],
    query: str,
    *,
    language: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """The documents of ``books`` that hold a word of ``query``, best first:
    ``{"hits": [...], "total": n}``, each hit with ``book``, ``language``, ``locator`` (the
    section's), ``heading``, ``kind``, ``id`` (the block's, for a typed block), ``snippet``
    and ``score``; ``total`` counts every matching document, before ``limit``. The
    collection statistics (document count, average length, each term's document frequency)
    are those of the documents searched, per language: the reader's only."""
    docs: dict[str, int] = {}
    lengths: dict[str, int] = {}
    for item in books:
        for lang in item.index.postings:
            if language and lang != language:
                continue
            count, total = item.index.sizes[lang]
            docs[lang] = docs.get(lang, 0) + count
            lengths[lang] = lengths.get(lang, 0) + total
    wanted = {lang: sorted(set(terms(query, lang))) for lang in docs}
    frequency: dict[tuple[str, str], int] = Counter()
    for item in books:
        for lang, words in wanted.items():
            postings = item.index.postings.get(lang, {})
            for word in words:
                frequency[(lang, word)] += len(postings.get(word, ()))
    scored: list[tuple[float, int, int, Served, Doc]] = []
    for order, item in enumerate(books):
        for number, doc in enumerate(item.index.docs):
            if language and doc.language != language:
                continue
            words = wanted.get(doc.language, [])
            count, average = docs[doc.language], lengths[doc.language] / docs[doc.language]
            score = 0.0
            for word in words:
                weight = doc.weights.get(word, 0)
                if not weight:
                    continue
                df = frequency[(doc.language, word)]
                idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
                norm = K1 * (1 - B + B * doc.length / (average or 1))
                score += idf * weight * (K1 + 1) / (weight + norm)
            if score > 0:
                scored.append((round(score, 4), order, number, item, doc))
    scored.sort(key=lambda s: (-s[0], s[1], s[2]))
    hits = []
    for score, _, _, item, doc in scored[:limit]:
        hit: dict[str, Any] = {
            "book": item.name,
            "language": doc.language,
            "locator": doc.locator,
            "heading": doc.heading,
            "kind": doc.kind,
            "id": doc.id,
            "snippet": _snippet(doc, set(wanted.get(doc.language, []))),
            "score": score,
        }
        if doc.audiences is not None:
            hit["audiences"] = list(doc.audiences)
        hits.append(hit)
    return {"hits": hits, "total": len(scored)}


def library_entry(item: Served) -> dict[str, Any]:
    """A served book as ``book_library`` lists it: the audiences it declares, only those
    its reader knows."""
    meta = item.book.meta
    shown = meta.audiences
    if item.reader is not None and not meta.public:
        knows = audience.Visibility(item.book).knows[item.reader]
        shown = tuple(a for a in shown if a.id in knows)
    return {
        "id": item.name,
        "title": meta.title,
        "description": meta.description,
        "language": meta.language,
        "languages": [meta.language, *sorted(item.book.translations)],
        "audiences": [{"id": a.id, "title": a.title} for a in shown],
    }
