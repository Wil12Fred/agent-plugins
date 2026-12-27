"""A book's spoken text: what a voice reads to make the audiobook.

Each chapter becomes plain text, ready for text to speech: headings as sentences, no
Markdown marks or anchors, lists and tables read in sentences, links as their text, figures
by their caption or alt text. An exercise is read as a worked explanation, all in place:
its number, prompt, options, figure and hint, then its answer and its solution (*Exercise 1
point 2. Which grows fastest? Option A: ... Option B: ...*, then *The answer is option B.*
and the solution), never as a list of answers at the chapter's end: a question read with no
answer says nothing to a listener. A code span or a formula is said in words:

1. by the book's **spoken map**, ``spoken/<lang>.json``: ``{"exact text": "words"}``, the
   text of a code span without its backticks, or text in prose as written, wherever it is;
2. else by the rules of :mod:`bookkit.speech`.

A fenced block (code, a table, a figure, a paragraph, a typed block) is given its words by a
``spoken`` block right after it; a fenced block of formulas is read line by line by the same
rules, a ``text`` block as plain text with its formulas in words. :func:`speak` also
collects everything it could not say with confidence, by locator: what ``bookkit
spoken-check`` lists, for a writer to fill the map.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlparse

import yaml  # type: ignore[import-untyped]
from mathspeech import LANGS, Said, broken_by_ipa, say, say_prose

from bookkit import narration
from bookkit.book import (
    ANCHORED,
    CODE_SPAN,
    KINDS,
    KNOWLEDGE_KINDS,
    LANG_SPAN,
    SPOKEN,
    BlockType,
    Book,
    Shape,
    chapter_files,
    front_matter,
    plain,
    shaped,
    span_of,
)
from bookkit.epub import indented_code
from bookkit.knowledge import source_text
from bookkit.markdown import LIST_ITEM, TABLE_SEP, split_row

FORMULA_FENCES = frozenset({"", "math", "text"})
"""Fenced blocks read line by line: ``math`` and a bare fence as formulas, ``text`` as plain
text with its formulas in words; any other language is code."""

FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([\w+-]*)")
INDENTED = "code"
"""The info a typed block's indented code is fenced with: code, never formulas."""
NUMBER_HEADERS = frozenset({"#", "no.", "no", "nº", "n.º", "núm.", "num."})
"""A table's number column, read as "Number"."""
EMPHASIS = (
    re.compile(r"(\*\*)(?=[^\s*])([^*]*?[^\s*])\*\*"),
    re.compile(r"(\*)(?=[^\s*])([^*]*?[^\s*(\[])\*"),
    re.compile(r"(__?)(?=[^\s_])([^_]*?[^\s_])\1"),
)
"""Strong, then emphasis, then either with underscores: each pass strips the innermost."""
RULE = re.compile(r"-{3,}|\*{3,}|_{3,}")
HEADING = re.compile(r"^#{1,6}\s")

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "chapter": "Chapter {n}: {title}.",
        "section": "Section {n}: {title}.",
        "exercise": "Exercise {n}.",
        "option": "Option {id}: {text}",
        "hint": "Hint: {text}",
        "figure": "Figure: {text}",
        "answer": "The answer is: {text}.",
        "answer-option": "The answer is option {ids}.",
        "answer-options": "The answer is options {ids}.",
        "or": "or",
        "and": "and",
        "yes": "yes",
        "no": "no",
        "definition": "Definition: {term}.",
        "theorem": "Theorem.",
        "theorem-named": "Theorem: {name}.",
        "proof": "Proof.",
        "example": "Example.",
        "solution": "Solution.",
        "mistake": "Common mistake.",
        "lesson": "Lesson.",
        "wrong": "Wrong: {text}",
        "pair-note": "Note: {text}",
        "right": "Right: {text}",
        "why": "Why: {text}",
        "blank": "blank",
        "table": "A table with {n} columns: {columns}.",
        "code": "The book shows {lines} lines of {lang} code here.",
        "code-1": "The book shows a line of {lang} code here.",
        "listing": "The book shows {lines} lines of code here.",
        "listing-1": "The book shows a line of code here.",
        "block": "The book shows a block of {lines} lines here.",
        "block-1": "The book shows a line here.",
        "link": "a link to {host}",
        "item": "Item {n}: {text}",
        "number": "Number",
        "point": "point",
        "struck": "not: {text}",
        "instead": "instead:",
        "also": "Also called: {text}.",
        "matrix": "Table: {title}.",
        "matrix-row": "{row}: {cells}.",
        "note": "Note on {row} and {column}: {text}",
        "procedure": "Procedure: {title}.",
        "preconditions": "Before you start: {text}",
        "step": "Step {n}: {text}",
        "check": "Check: {text}",
        "result": "Result: {text}",
        "pointer": "Where to look: {text}",
        "look": "Look in the {kind} {name}.",
        "how": "How: {text}",
        "given": "Source: {source}; checked on {date}.",
        "months": (
            "January February March April May June July August September October November December"
        ),
        "date": "{month} {day}, {year}",
    },
    "es": {
        "chapter": "Capítulo {n}: {title}.",
        "section": "Sección {n}: {title}.",
        "exercise": "Ejercicio {n}.",
        "option": "Opción {id}: {text}",
        "hint": "Pista: {text}",
        "figure": "Figura: {text}",
        "answer": "La respuesta es: {text}.",
        "answer-option": "La respuesta es la opción {ids}.",
        "answer-options": "La respuesta son las opciones {ids}.",
        "or": "o",
        "and": "y",
        "yes": "sí",
        "no": "no",
        "definition": "Definición: {term}.",
        "theorem": "Teorema.",
        "theorem-named": "Teorema: {name}.",
        "proof": "Demostración.",
        "example": "Ejemplo.",
        "solution": "Solución.",
        "mistake": "Error frecuente.",
        "lesson": "Lección.",
        "wrong": "Incorrecto: {text}",
        "pair-note": "Nota: {text}",
        "right": "Correcto: {text}",
        "why": "Por qué: {text}",
        "blank": "espacio en blanco",
        "table": "Una tabla de {n} columnas: {columns}.",
        "code": "Aquí el libro muestra {lines} líneas de código {lang}.",
        "code-1": "Aquí el libro muestra una línea de código {lang}.",
        "listing": "Aquí el libro muestra {lines} líneas de código.",
        "listing-1": "Aquí el libro muestra una línea de código.",
        "block": "Aquí el libro muestra un bloque de {lines} líneas.",
        "block-1": "Aquí el libro muestra una línea.",
        "link": "un enlace a {host}",
        "item": "Punto {n}: {text}",
        "number": "Número",
        "point": "punto",
        "struck": "no: {text}",
        "instead": "en su lugar:",
        "also": "También llamado: {text}.",
        "matrix": "Tabla: {title}.",
        "matrix-row": "{row}: {cells}.",
        "note": "Nota sobre {row} y {column}: {text}",
        "procedure": "Procedimiento: {title}.",
        "preconditions": "Antes de empezar: {text}",
        "step": "Paso {n}: {text}",
        "check": "Comprobación: {text}",
        "result": "Resultado: {text}",
        "pointer": "Dónde mirar: {text}",
        "look": "Mira en {kind} {name}.",
        "how": "Cómo: {text}",
        "given": "Fuente: {source}; comprobado el {date}.",
        "months": (
            "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
            "diciembre"
        ),
        "date": "{day} de {month} de {year}",
    },
}


@dataclass(frozen=True)
class Unsaid:
    """Something the spoken text could not say with confidence: where, and what it read."""

    where: str
    """``<file>:<line>``, the file as the book names it (a translation's with its folder)."""
    locator: str
    """The section it is in, ``<file>#<number>``."""
    kind: str
    """``span`` (a code span), ``formula`` (in prose), ``block`` (a fenced block),
    ``answer``, ``figure``, ``typed`` (a typed block that is not YAML), ``spoken`` (a spoken
    block with nothing before it), ``map`` (the spoken map itself)."""
    text: str
    reading: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {
            "where": self.where,
            "locator": self.locator,
            "kind": self.kind,
            "text": self.text,
            "reading": self.reading,
            "reason": self.reason,
        }

    def render(self) -> str:
        text = " ".join(self.text.split())
        text = text if len(text) <= 80 else text[:77] + "..."
        return f"{self.where} ({self.locator}) {self.kind}: {text}"


CUT_FROM, CUT_BELOW = 20, 0.6
"""A paragraph of this many words or more, and the part of them its spoken block has at
least: of some 350 in real books, those under it had all lost a part of the text."""


def _undoubled(m: re.Match[str], kept: list[str]) -> str:
    """A span's reading put back, without the words the prose has just said: "the power set
    `P(S)`" is not "the power set the power set of S", nor "the `|A|`" "the the size of A"."""
    said = kept[int(m.group(1))]
    lead = re.match(r"(?i)(the|el|la) (?=\w)", said)
    before = m.string[: m.start()].rstrip().lower()
    if not lead:
        return said
    of = re.match(r"((?:the|el|la) \w+(?: \w+){0,2}) (?=(?:of|de)\b)", said)
    if of and re.search(rf"(?<!\w){re.escape(of.group(1).lower())}$", before):
        return said[of.end() :]
    return said[lead.end() :] if re.search(rf"(?<!\w){lead.group(1).lower()}$", before) else said


OPEN, SEP, CLOSE = "\ue010", "\ue011", "\ue012"
MOPEN, MCLOSE = "\ue013", "\ue014"
"""A mention: a word talked about as a word (*use* "an" *before a vowel*), said in its
strong form."""
"""How the spoken text marks a run read in another language: ``OPEN lang SEP text CLOSE``.
Never in a written file: :func:`plain_text` removes them, :func:`segments` splits by them."""
WORD_EMPHASIS = re.compile(r"(?<![\w*])\*([^\s*_]+)\*(?![\w*])|(?<![\w_])_([^\s*_]+)_(?![\w_])")
"""One word in emphasis, ``*an*`` or ``_an_``: not ``**bold**``, not ``*two words*``."""
MARK = re.compile(f"{OPEN}([^{SEP}]*){SEP}|{CLOSE}|{MOPEN}|{MCLOSE}")


def plain_text(marked: str) -> str:
    """Spoken text without its language and mention marks."""
    return MARK.sub("", marked)


class Segment(NamedTuple):
    """A run a voice reads at once: in one language, a mention or not, in one paragraph."""

    lang: str
    text: str
    mention: bool = False
    paragraph: int = 0
    """Its paragraph within the text it is from, counted from 0: no pause inside one."""

    def as_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {"lang": self.lang, "text": self.text, "paragraph": self.paragraph}
        if self.mention:
            found["mention"] = True
        return found


_TOKEN = re.compile(f"{OPEN}([^{SEP}]*){SEP}|{CLOSE}|{MOPEN}|{MCLOSE}|\n{{2,}}")


_ENDS = re.compile(r"\s*([.,;:!?…)\]»”]+)(?=\s|$)")
"""Punctuation that closes what comes before it, then a space or the end."""


def segments(marked: str, lang: str) -> list[Segment]:
    """``marked`` as the runs a voice reads, in order: the text outside every mark in
    ``lang``, each marked run in its own (a run marked back inside another in that one), a
    mention on its own, and a new paragraph after each blank line. A run of only spaces is
    no segment; neighbours of one language and paragraph, neither a mention, are joined; and
    the punctuation a run starts with (the period after an English title in a Spanish
    heading) ends the run before it in its paragraph: no language says it, and the voice of
    that run pauses for it."""
    raw: list[Segment] = []
    stack, mention, paragraph, at = [lang], 0, 0, 0
    for m in _TOKEN.finditer(marked):
        raw.append(Segment(stack[-1], marked[at : m.start()], mention > 0, paragraph))
        token = m.group(0)
        if token == CLOSE:
            if len(stack) > 1:
                stack.pop()
        elif token == MOPEN:
            mention += 1
        elif token == MCLOSE:
            mention = max(0, mention - 1)
        elif token.startswith("\n"):
            paragraph += 1
        else:
            stack.append(m.group(1))
        at = m.end()
    raw.append(Segment(stack[-1], marked[at:], mention > 0, paragraph))
    joined: list[Segment] = []
    for piece in raw:
        if not piece.text.strip():
            continue
        last = joined[-1] if joined else None
        ends = _ENDS.match(piece.text)
        if ends and last is not None and last.paragraph == piece.paragraph and not last.mention:
            joined[-1] = last = last._replace(text=last.text.rstrip() + ends.group(1))
            piece = piece._replace(text=piece.text[ends.end() :])
            if not piece.text.strip():
                continue
        if (
            last is not None
            and (last.lang, last.paragraph) == (piece.lang, piece.paragraph)
            and not last.mention
            and not piece.mention
        ):
            joined[-1] = last._replace(text=last.text + " " + piece.text)
        else:
            joined.append(piece)
    found = [s._replace(text=" ".join(s.text.split())) for s in joined]
    first = {p: k for k, p in enumerate(dict.fromkeys(s.paragraph for s in found))}
    return [s._replace(paragraph=first[s.paragraph]) for s in found]


# Words only one of the two languages uses often: enough of them in a short run, and none
# of the other's, and the run is likely in the other language.
def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_ONLY = {
    "en": _words(
        "the an is are was were have had you she it we they of to in on at for with and but "
        "not do does did this that my your his her our their been will would can there what "
        "where when how here from by"
    ),
    "es": _words(
        "el la los las un una unos unas de del que en y es son por para con se lo su sus al "
        "como pero más este esta eso muy ya también porque cuando donde hay está están ser fue "
        "tiene mi tu nos les"
    ),
}
_CHUNK = re.compile(r"[^.!?:;\"“”«»()*_\n]+")


def other_language(text: str, lang: str) -> list[tuple[str, str]]:
    """The runs of ``text`` (between punctuation, quotes and emphasis) that look written in
    the other of English and Spanish: three words or more, two different ones the other's and
    none ``lang``'s. A guess for a writer to look at, never a reading."""
    if lang not in _ONLY:
        return []
    other = "es" if lang == "en" else "en"
    found: list[tuple[str, str]] = []
    for m in _CHUNK.finditer(text):
        words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ']+", m.group(0))]
        if len(words) < 3:
            continue
        theirs = len({w for w in words if w in _ONLY[other]})  # "x plus y times y": one word
        if theirs >= 2 and not any(w in _ONLY[lang] for w in words):
            found.append((other, " ".join(m.group(0).split())))
    return found


@dataclass
class SpokenChapter:
    file: str
    number: int
    text: str
    marked: str = ""
    """The text with its language marks (:func:`segments`); the same as ``text`` when it
    has none."""
    parts: list[tuple[str, str]] = field(default_factory=list)
    """Each paragraph, marked, with the locator it is read under (the chapter's file before
    its first heading): an exercise's answer is a paragraph of its exercise's section."""
    kinds: list[str | None] = field(default_factory=list)
    """For each of :attr:`parts`, the id of the exercise it reads, ``None`` for the text."""
    unread: list[tuple[str, str]] = field(default_factory=list)
    """With ``narrate`` false: the prose the voice passes over that a narration must tell
    (:meth:`_Reader.passed_over`), marked, each with its locator."""

    @property
    def name(self) -> str:
        """The text file it is written to: the chapter's name with ``.txt``."""
        return self.file[:-3] + ".txt"


@dataclass
class Spoken:
    book: str
    lang: str
    chapters: list[SpokenChapter] = field(default_factory=list)
    unsaid: list[Unsaid] = field(default_factory=list)
    unsaid_exercises: list[Unsaid] = field(default_factory=list)
    """Those of :attr:`unsaid` in an exercise, which no narration replaces."""
    maybe: list[Unsaid] = field(default_factory=list)
    """Warnings, never counted as unsaid: a run that looks written in another language and is
    not marked as such (kind ``lang``, ``reading`` the language guessed), a sentence that
    needs the transcription not read (kind ``ipa``), and a paragraph whose ``spoken`` block
    says much less than it (kind ``spoken``)."""
    narration: list[dict[str, str]] = field(default_factory=list)
    """Each narration entry: its ``locator`` and ``state``, ``played``, ``stale`` (its
    section changed since it was stamped), ``unstamped`` or ``unknown`` (no such heading),
    or a ``problem`` with its ``where``. Only a played entry is heard."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "lang": self.lang,
            "unsaid": [u.as_dict() for u in self.unsaid],
            "count": len(self.unsaid),
            "distinct": len({(u.kind, u.text) for u in self.unsaid}),
            "maybe": [u.as_dict() for u in self.maybe],
            "narration": self.narration,
        }


# --- the map -----------------------------------------------------------------------------


def map_path(book: Path, lang: str) -> Path:
    return book / SPOKEN / f"{lang}.json"


def read_map(book: Path, lang: str) -> tuple[dict[str, str], list[Unsaid]]:
    """``spoken/<lang>.json``, and what is wrong with it. A book without one has an empty
    map."""
    target = map_path(book, lang)
    shown = f"{SPOKEN}/{lang}.json"
    if not target.is_file():
        return {}, []

    def bad(reason: str, text: str = "") -> Unsaid:
        return Unsaid(shown, shown, "map", text, "", reason)

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, [bad(f"invalid JSON: {exc}")]
    if not isinstance(data, dict):
        return {}, [bad('must be an object: {"exact text": "its words"}')]
    found: dict[str, str] = {}
    problems: list[Unsaid] = []
    for key, value in data.items():
        if not key.strip() or not isinstance(value, str) or not value.strip():
            problems.append(bad("a key and its words must both be non-empty text", key))
            continue
        found[key] = " ".join(value.split())
    return found, problems


# --- the walk ----------------------------------------------------------------------------


@dataclass
class _Unit:
    kind: str
    """``heading``, ``para``, ``list``, ``table``, ``code``, ``typed``, ``spoken``."""
    line: int
    lines: list[str]
    info: str = ""


def _units(lines: list[str], first: int, kinds: tuple[str, ...] = KINDS) -> Iterator[_Unit]:
    """The block-level parts of some Markdown, ``first`` the number of its first line. A
    quote is read as what it quotes; a rule is a pause and says nothing."""
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("<!--"):
            while i < n and "-->" not in lines[i]:
                i += 1  # a comment, over as many lines as it takes
            i += 1
            continue
        if not stripped or RULE.fullmatch(stripped):
            i += 1
            continue
        fence = FENCE.match(line)
        if fence:
            ticks, info = fence.group(2), fence.group(3)
            j = i + 1
            close = re.compile(rf"^\s*{re.escape(ticks)}{re.escape(ticks[0])}*\s*$")
            while j < n and not close.match(lines[j]):
                j += 1
            body = lines[i + 1 : j]
            kind = "spoken" if info == SPOKEN else "typed" if info in kinds else "code"
            yield _Unit(kind, first + i, body, info)
            i = j + 1
            continue
        if HEADING.match(stripped):
            yield _Unit("heading", first + i, [stripped])
            i += 1
            continue
        if stripped.startswith(">"):
            j = i
            quoted: list[str] = []
            while j < n and lines[j].strip().startswith(">"):
                quoted.append(re.sub(r"^\s*>\s?", "", lines[j]))
                j += 1
            yield from _units(quoted, first + i, kinds)
            i = j
            continue
        if stripped.startswith("|") and i + 1 < n and TABLE_SEP.match(lines[i + 1]):
            j = i + 2
            while j < n and lines[j].strip().startswith("|"):
                j += 1
            yield _Unit("table", first + i, lines[i:j])
            i = j
            continue
        if LIST_ITEM.match(line):
            j = i
            while j < n and lines[j].strip() and not FENCE.match(lines[j]):
                if j > i and HEADING.match(lines[j].strip()):
                    break
                j += 1
            yield _Unit("list", first + i, lines[i:j])
            i = j
            continue
        j = i
        while j < n:
            s = lines[j].strip()
            if (
                not s
                or HEADING.match(s)
                or FENCE.match(lines[j])
                or s.startswith(">")
                or (j > i and _interrupts(lines[j]))
                or RULE.fullmatch(s)
                or (s.startswith("|") and j + 1 < n and TABLE_SEP.match(lines[j + 1]))
            ):
                break
            j += 1
        yield _Unit("para", first + i, lines[i:j])
        i = j


def _interrupts(line: str) -> bool:
    """Whether a list item starts here inside a paragraph: a bullet, or a numbered item
    from 1 (CommonMark), so a line that starts "5000. " goes on the paragraph."""
    m = LIST_ITEM.match(line)
    return m is not None and m.group(2) in ("-", "*", "+", "1.")


@dataclass(frozen=True)
class _Original:
    """The book's own text, for a translation read with ``[spoken] untranslated``: each
    heading's title by locator, and every text of each typed block by kind and id."""

    lang: str
    headings: dict[str, str]
    blocks: dict[tuple[str, str], frozenset[str]]

    @classmethod
    def of(cls, book: Book) -> _Original:
        def texts(value: Any) -> Iterator[str]:
            if isinstance(value, str):
                if value.strip():
                    yield value.strip()
            elif isinstance(value, dict):
                for v in value.values():
                    yield from texts(v)
            elif isinstance(value, list):
                for v in value:
                    yield from texts(v)

        return cls(
            book.meta.language,
            {n.locator: n.heading.strip() for n in book.text.nodes},
            {(b.kind, b.id): frozenset(texts(b.data)) for b in book.text.blocks if b.id},
        )


class _Reader:
    """Reads one chapter: its text, each exercise answered in place, what it could not say."""

    def __init__(
        self,
        lang: str,
        words: dict[str, str],
        shown: str,
        file: str,
        chapter: int,
        names: dict[str, str] | None = None,
        types: dict[str, BlockType] | None = None,
        kind_lang: dict[str, str] | None = None,
    ) -> None:
        self.kind_lang = kind_lang or {}
        self.original: _Original | None = None
        """``[spoken] untranslated``, in a translation: the book's own headings and blocks,
        and its language. A text left as the book's is read in the book's language."""
        self.copied: frozenset[str] = frozenset()
        """Every text of the book's own copy of the typed block being read."""
        self.maps: dict[str, dict[str, str]] = {}
        """Each language's spoken map: a run in another language is read by its own first."""
        self.terms: tuple[tuple[str, str], ...] = ()
        """``[spoken] terms``: ``(language, term)``, words read in it wherever they stand."""
        self.mention_emphasis = False
        """``[spoken] mention = "emphasis"``: a single emphasised word is a mention."""
        """``[spoken] lang``: the language a kind's text fields are read in."""
        self.field_lang: str | None = None
        """The language of the typed block being read, when the book gives its kind one."""
        self.maybe: list[Unsaid] = []
        self.unread: list[tuple[str, str]] | None = None
        """What the voice passes over (:meth:`passed_over`), when it is asked for."""
        self.prose_fields: dict[str, dict[str, Shape]] = {}
        """For each kind, its declared fields that hold objects of translated text."""
        self.maybe_exercise: list[bool] = []
        """For each of :attr:`maybe`, whether it is in an exercise."""
        self.depth = 0
        """How deep in :meth:`markdown`: 1 is the chapter's own text, more a block's field."""
        self.parts: list[tuple[str, str]] = []
        """Each paragraph of the chapter's text and the locator it is read under."""
        self.part_exercise: list[str | None] = []
        """For each of :attr:`parts`, the id of the exercise it reads (its asking, its spoken
        block or its answer; ``""`` for one without an id), ``None`` for the text: what a
        narration replaces and what it keeps."""
        self.reading_exercise: str | None = None
        self.unsaid_exercise: list[bool] = []
        """For each of :attr:`unsaid`, whether it is in an exercise."""
        self.answering: list[str] = []
        """The answer of the exercise just read, its own paragraph right after it (after its
        spoken block when it has one)."""
        self.types = types or {}
        self.shapes: dict[str, Shape] = {}
        """The book's ``[[shapes]]``: a declared kind's objects are read by their text."""
        """The kinds of block the book declares, by id: read by their text fields."""
        self.names = names or {}
        """An entity's name by its id: a matrix is read by names, not ids."""
        self.lang = lang
        self.labels = LABELS.get(lang, LABELS["en"])  # another language is unsaid in speak
        self.words = words
        self.shown = shown
        self.file = file
        self.chapter = chapter
        self.locator = file
        self.exercises = 0
        self.unsaid: list[Unsaid] = []
        self.paragraph: tuple[int, list[str]] | None = None
        """The first line and the lines of the paragraph being read."""
        self.silenced = 0
        """How many spoken blocks speak for what is being read: its unsaid items are not."""
        self.floor = 0
        """The silence an exercise's answer is read under: a spoken block after an exercise
        speaks for its asking, not for its answer and solution, read after that block."""

    def label(self, key: str, **values: str) -> str:
        return self.labels[key].format(**values)

    def in_lang(self, lang: str, read: Callable[[], str]) -> str:
        """``read()`` in ``lang``: its formulas and labels in that language, its spoken map
        before the section's (``=`` is *means* in an English run of a Spanish text, not
        *significa*), and the words marked so a voice reads them in it. In the language
        already read, only ``read()``."""
        if lang == self.lang:
            return read()
        saved = self.lang, self.labels, self.words
        self.lang, self.labels = lang, LABELS.get(lang, LABELS["en"])
        if self.maps.get(lang):
            self.words = {**self.words, **self.maps[lang]}
        try:
            said = read()
        finally:
            self.lang, self.labels, self.words = saved
        return f"{OPEN}{lang}{SEP}{said}{CLOSE}" if said.strip() else said

    def _line_of(self, text: str, line: int) -> int:
        """The line ``text`` is on, when it is in the paragraph being read: a span in its
        fourth line is reported there, not at the paragraph's first."""
        if self.paragraph is None or line != self.paragraph[0]:
            return line
        first, lines = self.paragraph
        for k, written in enumerate(lines):
            if text in written:
                return first + k
        return line

    def miss(self, line: int, kind: str, text: str, said: Said | str, reason: str = "") -> None:
        if self.silenced > self.floor:
            return
        reading = said.text if isinstance(said, Said) else said
        line = self._line_of(text, line)
        why = said.reason if isinstance(said, Said) else reason
        self.unsaid.append(Unsaid(f"{self.shown}:{line}", self.locator, kind, text, reading, why))
        self.unsaid_exercise.append(self.reading_exercise is not None)

    def doubt(self, item: Unsaid) -> None:
        """A warning about the text being read (:attr:`Spoken.maybe`)."""
        self.maybe.append(item)
        self.maybe_exercise.append(self.reading_exercise is not None)

    # inline ------------------------------------------------------------------------------

    def formula(self, text: str, line: int, kind: str = "span") -> str:
        """One code span or literal answer: the map's words, else the rules'; one the book
        declares (``[spoken] terms``) in its term's language."""
        if text in self.words:
            return self.words[text]
        term = next((t for t in self.terms if t[1] == text and t[0] != self.lang), None)
        if term:
            return self.in_lang(term[0], lambda: self.formula(text, line, kind))
        said = say(text, self.lang)
        if not said.confident:
            self.miss(line, kind, text, said)
        return said.text

    def terms_in(self, text: str, keep: Callable[[str], str], line: int) -> str:
        """``text`` with each term the book declares for another language kept as a run read
        in it: whole words, exactly as declared, the longest first; one the spoken map has
        words for is the map's."""
        terms = {t: lang for lang, t in self.terms if lang != self.lang and t not in self.words}
        if not terms:
            return text
        longest = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        return re.sub(
            rf"(?<![\w.-])(?:{longest})(?![\w-]|\.\w)",
            lambda m: keep(self.in_lang(terms[m.group(0)], lambda: self.inline(m.group(0), line))),
            text,
        )

    def inline(self, text: str, line: int) -> str:
        """A run of Markdown prose as plain words."""
        kept: list[str] = []

        def keep(value: str) -> str:
            kept.append(value)
            return f"\ue000{len(kept) - 1}\ue001"

        def span(m: re.Match[str]) -> str:
            body = m.group(2)
            if len(body) > 1 and body.startswith(" ") and body.endswith(" ") and body.strip():
                body = body[1:-1]
            return keep(self.formula(body, line))

        if not self.silenced > self.floor:
            for guess, run in other_language(
                CODE_SPAN.sub(" ", LANG_SPAN.sub(" ", text)), self.lang
            ):
                self.doubt(
                    Unsaid(
                        f"{self.shown}:{self._line_of(run.split()[0], line)}",
                        self.locator,
                        "lang",
                        run,
                        guess,
                        f'looks {guess}: mark it <span lang="{guess}">...</span>',
                    )
                )

        def other(m: re.Match[str]) -> str:
            lang, mention, problem = span_of(m)
            if problem:  # check refuses it; read as the text it is
                return m.group(2)
            said = self.in_lang(lang or self.lang, lambda: self.inline(m.group(2), line))
            return keep(f"{MOPEN}{said}{MCLOSE}" if mention and said.strip() else said)

        text = LANG_SPAN.sub(other, text)
        text = CODE_SPAN.sub(span, text)
        text = re.sub(r"\\([!-/:-@\[-`{-~])", lambda m: keep(m.group(1)), text)
        text = re.sub(r'<a id="[^"]*"></a>', "", text)

        def image(m: re.Match[str]) -> str:
            alt = m.group(1).strip()
            if not alt:
                self.miss(line, "figure", m.group(0), "", "an image without alt text")
                return ""
            return keep(self.label("figure", text=self.inline(alt, line)) + ".")

        text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", image, text)
        text = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", text)

        def url(m: re.Match[str]) -> str:
            host = urlparse(m.group(1)).netloc or m.group(1)
            return keep(self.label("link", host=host.removeprefix("www.")))

        text = re.sub(r"<((?:https?|mailto):[^\s<>]+)>", url, text)
        text = re.sub(r"\b(https?://[^\s<>()\[\]`\"']+[^\s<>()\[\]`\"'.,;:!?])", url, text)
        text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
        text = html.unescape(text)  # &lt;b&gt; is the text <b>

        def struck(m: re.Match[str]) -> str:
            said = self.label("struck", text=m.group(1))
            return f"{said}, {self.label('instead')} " if m.group(2) else said

        text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~(\s*(?:→|->)\s*)?", struck, text)
        text = re.sub(r"_{3,}", self.label("blank"), text)
        if self.mention_emphasis:  # [spoken] mention = "emphasis": *an* is the word "an"
            text = WORD_EMPHASIS.sub(
                lambda m: keep(f"{MOPEN}{m.group(1) or m.group(2)}{MCLOSE}"), text
            )
        text = _emphasis(text)
        text = self.terms_in(text, keep, line)
        if not self.silenced > self.floor:
            for broken in broken_by_ipa(text, self.words):
                self.doubt(
                    Unsaid(
                        f"{self.shown}:{line}",
                        self.locator,
                        "ipa",
                        re.sub("\ue000\\d+\ue001", "…", broken),
                        "",
                        "a transcription is not read, and its sentence needs it: give the "
                        "sentence a spoken block, or the transcription words in the map",
                    )
                )
        text, found = say_prose(text, self.lang, self.words)
        for formula, said in found:
            if not said.confident:
                self.miss(line, "formula", formula, said)
        while "\ue000" in text:
            text = re.sub("\ue000(\\d+)\ue001", lambda m: _undoubled(m, kept), text)
        return " ".join(text.split())

    def sentence(self, text: str, line: int) -> str:
        said = self.inline(text, line)
        return said if not said or said[-1] in ".!?:;" else said + "."

    # blocks ------------------------------------------------------------------------------

    def markdown(self, lines: list[str], first: int) -> list[str]:
        """Markdown as paragraphs of spoken text. A ``spoken`` block gives the unit right
        before it its words: that unit is still read (for its locator, its exercise number
        and its answer), but what it could not say is not unsaid. An exercise's answer is
        the paragraph right after it, or after its spoken block."""
        self.depth += 1
        try:
            return self._markdown(lines, first)
        finally:
            self.depth -= 1

    def spoken_block(self, lines: list[str]) -> str:
        """A spoken block's words, as written: its paragraphs, each on one line. Its spans
        are the voice's too: ``<span lang>`` is read in that language, ``class="mention"``
        on its own; nothing else in it is Markdown."""

        def one(m: re.Match[str]) -> str:
            lang, mention, problem = span_of(m)
            if problem:  # check refuses it; read as the text it is
                return m.group(2)
            body = " ".join(m.group(2).split())
            if lang and lang != self.lang and body:
                body = f"{OPEN}{lang}{SEP}{body}{CLOSE}"
            return f"{MOPEN}{body}{MCLOSE}" if mention and body else body

        return LANG_SPAN.sub(one, _spoken_block(lines))

    def _cut(self, unit: _Unit, spoken: _Unit) -> None:
        """Warn of a spoken block that says much less than the paragraph it replaces: it was
        written for a formula or a name in it, and the rest is heard by nobody. An empty one
        silences the paragraph on purpose."""
        if unit.kind != "para" or self.depth != 1:
            return
        text = " ".join(" ".join(unit.lines).split())
        heard, written = len(" ".join(spoken.lines).split()), len(text.split())
        if heard and written >= CUT_FROM and heard < CUT_BELOW * written:
            why = (
                f"its spoken block says {heard} words in place of these {written}: it "
                "replaces the whole paragraph, so say all of it there"
            )
            self.doubt(Unsaid(f"{self.shown}:{unit.line}", self.locator, "spoken", text, "", why))

    def passed_over(self, unit: _Unit) -> None:
        """Gather the prose of a typed block that its reading leaves out: the texts a book
        translates in the objects of a field it declares (a lesson's explained sections),
        which are the reader app's to show. A narration replaces the whole block, so it tells
        them too. Not an exercise's, never narrated, nor those of a block with a ``spoken``
        block, whose words already are all there is to say of it."""
        fields = self.prose_fields.get(unit.info) if unit.kind == "typed" else None
        if self.unread is None or self.depth != 1 or not fields or unit.info == "exercise":
            return
        try:
            data = yaml.safe_load("\n".join(unit.lines))
        except yaml.YAMLError:
            return
        if not isinstance(data, dict):
            return
        said: list[str] = []
        self.silenced += 1  # nobody hears it: nothing in it is unsaid
        for name, form in fields.items():
            value = data.get(name)
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict):
                    for key in form.translatable:
                        text = item.get(key)
                        for one in text if isinstance(text, list) else [text]:
                            if isinstance(one, str) and one.strip():
                                said.append(self.field(one, unit.line))
        self.silenced -= 1
        if said:
            self.unread.append((self.locator, "\n".join(said)))

    def _put(self, out: list[str], said: str, exercise: str | None = None) -> None:
        """A paragraph of the text, and, for the chapter's own (not a block's field), the
        section it is read in: what :func:`sections` groups."""
        out.append(said)
        if self.depth == 1 and said:
            self.parts.append((self.locator, said))
            self.part_exercise.append(exercise)

    def _markdown(self, lines: list[str], first: int) -> list[str]:
        units = list(_units(lines, first, KINDS + tuple(self.types)))
        out: list[str] = []
        for k, unit in enumerate(units):
            if unit.kind == "spoken":
                if k == 0 or units[k - 1].kind == "spoken":
                    said = self.spoken_block(unit.lines)
                    self.miss(
                        unit.line,
                        "spoken",
                        "\n".join(unit.lines),
                        said,
                        "a spoken block follows nothing it could speak for",
                    )
                    self._put(out, said)
                continue
            exercise = None
            if self.depth == 1 and unit.kind == "typed" and unit.info == "exercise":
                exercise = _exercise_id(unit.lines)
                self.reading_exercise = exercise
            if k + 1 < len(units) and units[k + 1].kind == "spoken":
                self.silenced += 1
                self._unit(unit)
                self.silenced -= 1
                self._cut(unit, units[k + 1])
                self._put(out, self.spoken_block(units[k + 1].lines), exercise)
            else:
                self._put(out, self._unit(unit), exercise)
                self.passed_over(unit)
            answer, self.answering = self.answering, []
            for said in answer:
                self._put(out, said, exercise)
            if self.depth == 1:
                self.reading_exercise = None
        return [p for p in out if p]

    def _unit(self, unit: _Unit) -> str:
        if unit.kind == "heading":
            return self.heading(unit)
        if unit.kind == "para":
            self.paragraph = (unit.line, unit.lines)
            said = self.sentence(" ".join(s.strip() for s in unit.lines), unit.line)
            self.paragraph = None
            return said
        if unit.kind == "list":
            return self.items(unit)
        if unit.kind == "table":
            return self.table(unit)
        if unit.kind == "typed":
            return self.typed(unit)
        return self.code(unit)

    def number(self, dotted: str) -> str:
        """``3.10`` as "3 point 10", never a decimal a voice reads "three point one zero"."""
        return f" {self.label('point')} ".join(dotted.split("."))

    def heading(self, unit: _Unit) -> str:
        matched = ANCHORED.match(unit.lines[0])
        if not matched:
            return self.sentence(re.sub(r"^#+\s*", "", unit.lines[0]), unit.line)
        hashes, anchor, _, title = matched.groups()
        self.locator = f"{self.file}#{anchor}"
        said = self.as_book(
            title.strip(),
            {self.original.headings.get(self.locator, "")} if self.original else frozenset(),
            lambda: self.inline(title, unit.line),
        ).rstrip(".")
        if len(hashes) == 1:
            return self.label("chapter", n=self.number(anchor), title=said)
        if len(hashes) == 2:
            return self.label("section", n=self.number(anchor), title=said)
        return f"{said}."

    def items(self, unit: _Unit) -> str:
        entries: list[tuple[str, str, int]] = []
        for k, line in enumerate(unit.lines):
            m = LIST_ITEM.match(line)
            if m:
                entries.append((m.group(2), m.group(3), unit.line + k))
            elif entries:
                marker, text, first = entries[-1]
                entries[-1] = (marker, f"{text} {line.strip()}", first)
        out = []
        for marker, text, first in entries:
            said = self.sentence(text, first)
            if marker.endswith("."):
                said = self.label("item", n=marker[:-1], text=said)
            out.append(said)
        return "\n".join(out)

    def table(self, unit: _Unit) -> str:
        header = [
            self.label("number") if c.strip().lower() in NUMBER_HEADERS else self.inline(c, line)
            for line, c in ((unit.line, c) for c in split_row(unit.lines[0]))
        ]
        joined = _series(header, self.label("and"))
        out = [self.label("table", n=str(len(header)), columns=joined)]
        for k, row in enumerate(unit.lines[2:], start=2):
            cells = [self.inline(c, unit.line + k) for c in split_row(row)]
            parts = [
                f"{h}: {c}" if h else c
                for h, c in zip(header + [""] * len(cells), cells, strict=False)
                if c
            ]
            if parts:
                out.append("; ".join(parts) + ".")
        return "\n".join(out)

    def code(self, unit: _Unit) -> str:
        body = [line for line in unit.lines if line.strip()]
        text = "\n".join(unit.lines)
        if unit.info in FORMULA_FENCES and body:
            said: list[str] = []
            sure = True
            for line in body:
                reading = self.line(line.strip(), unit.info)
                sure = sure and reading.confident
                said.append(reading.text)
            if sure:
                return "\n".join(s if s[-1:] in ".!?" else s + "." for s in said if s)
            fallback = self.label("block-1" if len(body) == 1 else "block", lines=str(len(body)))
            self.miss(unit.line, "block", text, fallback, "a block the rules cannot read")
            return fallback
        if unit.info in FORMULA_FENCES:
            return ""
        lang = unit.info.upper() if len(unit.info) == 1 else unit.info.capitalize()
        key = "code-1" if len(body) == 1 else "code"
        if unit.info == INDENTED:  # code a typed block indents: no language named
            key = "listing-1" if len(body) == 1 else "listing"
        fallback = self.label(key, lines=str(len(body)), lang=lang)
        self.miss(unit.line, "block", text, fallback, f"{unit.info} code")
        return fallback

    def line(self, line: str, info: str) -> Said:
        """One line of a fenced block of formulas or text. A ``text`` line is prose with its
        formulas in words; a formula line is read column by column (``T(1) = 1   the base``)
        and a ``math`` line whole. Sure only when every formula in it is, and no symbol is
        left."""
        if line in self.words:
            return Said(self.words[line], True)
        numbered = re.match(r"(\d+)\.\s+(.*)", line)
        written = numbered.group(2) if numbered else line
        if info == "text":
            words, found = say_prose(written, self.lang, self.words)
            sure = all(s.confident for _, s in found)
            reading = Said(" ".join(words.split()), sure)
        else:
            columns = [written] if info == "math" else _columns(written)
            readings = [
                (Said(self.words[c], True) if c in self.words else say(c, self.lang), c)
                for c in (" ".join(c.split()) for c in columns)
                if c
            ]
            said = ""
            for k, (r, _) in enumerate(readings):
                joined = k and readings[k - 1][1].endswith(":")  # a label: its formula
                said += (" " if joined else "; " if k else "") + r.text
            # "w" is not "W": a formula keeps its case
            reading = Said(said, all(r.confident for r, _ in readings))
        if numbered:
            said = self.label("item", n=numbered.group(1), text=reading.text)
            return Said(said, reading.confident)
        return reading

    def field(self, value: Any, line: int) -> str:
        """A typed block's text field: Markdown, maybe with code indented by four spaces."""
        if not isinstance(value, str) or not value.strip():
            return ""
        lines = indented_code(value.splitlines(), INDENTED)
        if self.field_lang:
            return self.in_lang(self.field_lang, lambda: " ".join(self.markdown(lines, line)))
        return self.as_book(value, self.copied, lambda: " ".join(self.markdown(lines, line)))

    def as_book(self, text: str, book: Any, read: Callable[[], str]) -> str:
        """``read()``, in the book's language when ``text`` is one of ``book``'s texts as the
        book has it (``[spoken] untranslated``, in a translation): a text left untranslated."""
        if self.original and text.strip() and text.strip() in book:
            return self.in_lang(self.original.lang, read)
        return read()

    def typed(self, unit: _Unit) -> str:
        saved, self.field_lang = self.field_lang, self.kind_lang.get(unit.info)
        copied = self.copied
        try:
            return self._typed(unit)
        finally:
            self.field_lang, self.copied = saved, copied

    def _typed(self, unit: _Unit) -> str:
        try:
            data = yaml.safe_load("\n".join(unit.lines))
        except (yaml.YAMLError, ValueError):  # ValueError: an impossible date
            data = None
        if not isinstance(data, dict):
            self.miss(unit.line, "typed", "\n".join(unit.lines), "", "not a YAML mapping")
            return ""
        line = unit.line
        f = self.field
        if self.original:
            self.copied = self.original.blocks.get(
                (unit.info, str(data.get("id", ""))), frozenset()
            )
        if unit.info == "definition":
            term = self.inline(str(data.get("term", "")), line)
            return f"{self.label('definition', term=term)} {f(data.get('text'), line)}"
        if unit.info == "theorem":
            name = data.get("name")
            head = (
                self.label("theorem-named", name=self.inline(name, line))
                if isinstance(name, str) and name.strip()
                else self.label("theorem")
            )
            said = f"{head} {f(data.get('statement'), line)}"
            if data.get("proof"):
                said += f" {self.label('proof')} {f(data['proof'], line)}"
            return said
        if unit.info == "example":
            return (
                f"{self.label('example')} {f(data.get('problem'), line)} "
                f"{self.label('solution')} {f(data.get('solution'), line)}"
            )
        if unit.info in KNOWLEDGE_KINDS:
            return self.knowledge(unit.info, data, line)
        if unit.info in self.types:
            kind = self.types[unit.info]
            title = kind.title or kind.id  # book.toml's: in the book's language
            parts = [self.as_book(title, {title}, lambda: self.sentence(title, line))]
            for name, spec in kind.fields.items():
                value = data.get(name)
                if spec == "text" and isinstance(value, str):
                    parts.append(f(value, line))
                elif shaped(spec) in self.shapes and value is not None:
                    form = self.shapes[shaped(spec) or ""]
                    many = spec.startswith("list:") and isinstance(value, list)
                    for item in value if many else [value]:
                        if isinstance(item, dict):
                            parts += [
                                f(item[n], line)
                                for n, kind_of in form.fields.items()
                                if kind_of == "text" and isinstance(item.get(n), str)
                            ]
            return " ".join(s for s in parts if s)
        if unit.info == "lesson":
            lesson = [self.label("lesson"), f(data.get("objective"), line)]
            pieces = data.get("parts")
            for piece in pieces if isinstance(pieces, list) else []:
                if isinstance(piece, dict) and isinstance(piece.get("title"), str):
                    lesson += [self.sentence(piece["title"], line), f(piece.get("text"), line)]
            return " ".join(s for s in lesson if s)
        if unit.info == "figure":
            figure = data.get("figure")
            return self.figure(figure if isinstance(figure, dict) else {}, line, theory=True)
        if unit.info == "mistake":
            parts = [self.label("mistake")]
            parts += [self.label(k, text=f(data.get(k), line)) for k in ("wrong", "right", "why")]
            more = data.get("more")
            for pair in more if isinstance(more, list) else []:
                if isinstance(pair, dict):
                    parts += [
                        self.label("pair-note" if k == "note" else k, text=f(pair[k], line))
                        for k in ("wrong", "right", "note")
                        if isinstance(pair.get(k), str)
                    ]
            return " ".join(parts)
        return self.exercise(data, line)

    def figure(self, figure: dict[str, Any], line: int, theory: bool = False) -> str:
        """A figure by its words: an exercise's by its caption, else its alt; one in the theory,
        which stands alone, by its alt and then its caption."""
        keys = ("alt", "caption") if theory else ("caption", "alt")
        said = [
            self.as_book(figure[k], self.copied, partial(self.sentence, figure[k], line))
            for k in keys
            if isinstance(figure.get(k), str) and figure[k].strip()
        ]
        if said:
            return self.label("figure", text=" ".join(said if theory else said[:1]))
        kind = str(figure.get("kind", "")).replace("-", " ").replace("_", " ")
        self.miss(
            line,
            "figure",
            json.dumps(figure, ensure_ascii=False),
            kind,
            "a figure without a caption or alt text",
        )
        return self.label("figure", text=f"{kind}.")

    def knowledge(self, kind: str, data: dict[str, Any], line: int) -> str:
        """An entity, a matrix, a procedure or a pointer, and where its facts come from."""
        data = plain(data)  # YAML reads a date as one
        f, s = self.field, self.inline
        said: list[str] = []
        if kind == "entity":
            said.append(f"{self.kept(str(data.get('name', '')), line)}.")
            said.append(f(data.get("text"), line))
            aliases = [self.kept(str(a), line) for a in data.get("aliases") or []]
            if aliases:
                said.append(self.label("also", text=_series(aliases, self.label("and"))))
            attrs = data.get("attrs") or {}
            if isinstance(attrs, dict) and attrs:
                said.append(
                    "; ".join(
                        f"{s(str(k), line)}: {self._value(v, line)}"
                        for k, v in attrs.items()
                        if v not in ([], "", {})  # an empty list says nothing
                    )
                    + "."
                )
        elif kind == "matrix":
            said.append(self.label("matrix", title=s(str(data.get("title", "")), line)))
            cells = data.get("cells") or {}
            for row, values in cells.items() if isinstance(cells, dict) else ():
                if not isinstance(values, dict):
                    continue
                shown = ", ".join(
                    f"{self._name(column, line)} {s(str(_cell(cell)), line)}"
                    for column, cell in values.items()
                )
                said.append(self.label("matrix-row", row=self._name(row, line), cells=shown))
            notes = data.get("notes") or {}
            for key, note in notes.items() if isinstance(notes, dict) else ():
                row, _, column = str(key).partition(".")
                said.append(
                    self.label(
                        "note",
                        row=self._name(row, line),
                        column=self._name(column, line),
                        text=f(note, line),
                    )
                )
        elif kind == "procedure":
            said.append(self.label("procedure", title=s(str(data.get("title", "")), line)))
            before = [
                f(i.get("text"), line)
                for i in data.get("preconditions") or []
                if isinstance(i, dict)
            ]
            if before:
                said.append(self.label("preconditions", text=" ".join(before)))
            steps = [i for i in data.get("steps") or [] if isinstance(i, dict)]
            for number, item in enumerate(steps, 1):
                said.append(self.label("step", n=str(number), text=f(item.get("text"), line)))
                if item.get("check"):
                    said.append(self.label("check", text=f(item["check"], line)))
            if data.get("result"):
                said.append(self.label("result", text=f(data["result"], line)))
        else:
            said.append(self.label("pointer", text=f(data.get("question"), line)))
            look = data["look"] if isinstance(data.get("look"), dict) else {}
            said.append(
                self.label(
                    "look",
                    kind=s(str(look.get("kind", "")), line),
                    name=s(str(look.get("name", "")), line),
                )
            )
            if data.get("how"):
                said.append(self.label("how", text=f(data["how"], line)))
        said.append(
            self.label(
                "given",
                source=s(source_text(data.get("source")), line),
                date=self._date(str(data.get("checked", ""))),
            )
        )
        return " ".join(x for x in said if x)

    def _name(self, ident: Any, line: int) -> str:
        return self.inline(self.names.get(str(ident), str(ident)), line)

    def _value(self, value: Any, line: int) -> str:
        if isinstance(value, bool):
            return self.label("yes") if value else self.label("no")
        if isinstance(value, dict):
            return "; ".join(
                f"{self.inline(str(k), line)}: {self._value(v, line)}" for k, v in value.items()
            )
        if isinstance(value, list) and any(isinstance(v, dict) for v in value):
            return ". ".join(self._value(v, line) for v in value)
        if isinstance(value, list):
            return _series([self.kept(str(v), line) for v in value], self.label("and"))
        if isinstance(value, str) and len(value) == 10 and value[4] == "-" and value[7] == "-":
            return self._date(value)
        return self.kept(str(value), line)

    def kept(self, text: str, line: int) -> str:
        """A name, an alias or an attribute's value: in the book's language when the
        translation left it as the book has it (``[spoken] untranslated``), like a field."""
        return self.as_book(text, self.copied, lambda: self.inline(text, line))

    def _date(self, text: str) -> str:
        """``2026-11-30`` as words: a date is never read as a subtraction."""
        try:
            year, month, day = (int(p) for p in text.split("-"))
            name = self.label("months").split()[month - 1]
        except (ValueError, IndexError):
            return self.inline(text, 0)
        return self.label("date", month=name, day=str(day), year=str(year))

    def exercise(self, data: dict[str, Any], line: int) -> str:
        self.exercises += 1
        number = self.number(f"{self.chapter}.{self.exercises}")
        out = [self.label("exercise", n=number), self.field(data.get("prompt"), line)]
        options = data.get("options")
        for option in options if isinstance(options, list) else []:
            if isinstance(option, dict):
                text = self.field(option.get("text"), line)
                out.append(self.label("option", id=_option(option.get("id")), text=text))
        figure = data.get("figure")
        if isinstance(figure, dict):
            out.append(self.figure(figure, line))
        if isinstance(data.get("hint"), str):  # the nudge, before the answer it leads to
            out.append(self.label("hint", text=self.field(data["hint"], line)))
        saved, self.floor = self.floor, self.silenced  # a spoken block asks; this answers
        self.answering = [self.answer(data, line)]
        self.floor = saved
        return " ".join(p for p in out if p)

    def answer(self, data: dict[str, Any], line: int) -> str:
        """*The answer is option B.* (*options A and C*, or *The answer is:* and the accepted
        text), then the solution; a declared type's data answer is said by its solution
        alone, and an exercise without a solution by its answer alone."""
        answer = data.get("answer")
        accepted = answer if isinstance(answer, list) else [answer]
        if data.get("type") in ("choice", "multi-choice"):
            ids = [_option(a) for a in accepted]
            key = "answer-option" if len(ids) == 1 else "answer-options"
            shown = self.label(key, ids=_series(ids, self.label("and")))
        elif all(isinstance(a, str) for a in accepted):
            spoken = [self._answer_text(str(a), line) for a in accepted]
            said = f" {self.label('or')} ".join(spoken).rstrip(".")
            shown = self.label("answer", text=said) if said else ""
        else:  # a declared type's data: its solution says it in words
            shown = ""
        return " ".join(s for s in (shown, self.field(data.get("solution"), line)) if s)

    def _answer_text(self, text: str, line: int) -> str:
        """An accepted answer, in the language of its block's kind when the book gives one."""
        if not self.field_lang:
            return self.as_book(text, self.copied, lambda: self.formula(text, line, "answer"))
        return self.in_lang(self.field_lang, lambda: self.formula(text, line, "answer"))


def _exercise_id(lines: list[str]) -> str:
    """An exercise block's id, ``""`` when it has none or is not YAML."""
    for line in lines:
        m = re.match(r"^id:\s*[\"']?([^\"'\s]+)", line)
        if m:
            return m.group(1)
    return ""


_BEFORE_EMPHASIS = "([{\"'“‘«¿¡—–-/*>\ue001"
_AFTER_EMPHASIS = ".,;:!?…)]}\"'”’»—–-/*<\ue000"
"""What may stand outside an underscore's emphasis, beside a space."""


def _emphasis(text: str) -> str:
    """``text`` without its emphasis marks, innermost first: ``*cheap**er** (than)*`` is
    "cheaper (than)", ``***Have** you?*`` "Have you?". A star inside a word marks emphasis
    unless a digit is next to it or it holds one character between two (``x**2 and y**2``
    and ``a*b*c`` are math), or a star opens on a formula (``S*(x) = V*(x)``); an underscore
    marks it only with a space or prose's punctuation outside it (``∑_(i,j) w_(i,j)`` holds
    subscripts)."""

    def strip(m: re.Match[str]) -> str:
        mark, inner, whole = m.group(1), m.group(2), m.string
        before = whole[m.start() - 1] if m.start() else " "
        after = whole[m.end()] if m.end() < len(whole) else " "
        if mark[0] == "_":
            opens = before.isspace() or before in _BEFORE_EMPHASIS
            closes = after.isspace() or after in _AFTER_EMPHASIS
            return inner if opens and closes else m.group(0)  # ∑_(i,j) w_(i,j): subscripts
        if mark == "*" and (before == "^" or (before.isalnum() and inner[0] in "(,;:.)]=+-−/<>")):
            return m.group(0)  # S*(x) = V*(x), x^*(t): a star of the formula's
        if before.isalnum() and after.isalnum() and mark == "*" and " " in inner:
            return m.group(0)  # a*b + c*d: two products
        if before.isdigit() or after.isdigit():
            return m.group(0)
        if (before.isalnum() and inner[0].isdigit()) or (after.isalnum() and inner[-1].isdigit()):
            return m.group(0)
        if before.isalnum() and after.isalnum() and len(inner) == 1:
            return m.group(0)
        if mark == "*" and _inside_run(whole, m.start(), m.end()):
            return m.group(0)  # one star of x**2: never a mark of its own
        return inner

    while True:
        stripped = text
        for pattern in EMPHASIS:
            stripped = pattern.sub(strip, stripped)
        if stripped == text:
            return text
        text = stripped


def _columns(line: str) -> list[str]:
    """A line of a formula block split where two or more spaces part its columns
    (``T(1) = 1    the base case``), but not where an operator goes on across the gap
    (``sigmoid(z)  = 1 / (1 + e^(-z))``)."""
    columns: list[str] = []
    for piece in re.split(r"\s{2,}|\t", line.strip()):
        if columns and (
            re.search(r"[-=<>+*/,(:^]$", columns[-1])
            and not columns[-1].endswith(":")
            or re.match(r"[-=<>+*/,)^]|=>|->", piece)
        ):
            columns[-1] += f" {piece}"
        else:
            columns.append(piece)
    return columns


def _inside_run(text: str, start: int, end: int) -> bool:
    """Whether a star at ``start`` or ``end`` belongs to a run of stars a letter or a digit
    touches from outside (``x**2``), not to one that opens or closes emphasis
    (``***enough* goes**``)."""
    k = start
    while k > 0 and text[k - 1] == "*":
        k -= 1
    if k < start and k > 0 and text[k - 1].isalnum():
        return True
    k = end
    while k < len(text) and text[k] == "*":
        k += 1
    return k > end and k < len(text) and text[k].isalnum()


def _cell(cell: Any) -> Any:
    return cell.get("value") if isinstance(cell, dict) else cell


def _spoken_block(lines: list[str]) -> str:
    """A spoken block's words: its paragraphs, each on one line."""
    paragraphs = re.split(r"\n\s*\n", "\n".join(lines))
    return "\n".join(" ".join(p.split()) for p in paragraphs if p.strip())


def _option(ident: Any) -> str:
    """An option's id as a voice reads it: a single letter in capitals, so ``a`` is not
    read as the article."""
    text = str(ident)
    return text.upper() if len(text) == 1 else text


def _series(items: list[str], conjunction: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


# --- the book ----------------------------------------------------------------------------


def languages(book: Book) -> list[str]:
    return [book.meta.language, *sorted(book.translations)]


def speak(
    book: Book, lang: str | None = None, narrate: bool = True, chapter: str | None = None
) -> Spoken:
    """The spoken text of ``book`` in ``lang`` (the book's own language by default, else a
    translation's), chapter by chapter, and everything it could not say confidently. A
    section with a fresh narration (:mod:`bookkit.narration`) is read by it, unless
    ``narrate`` is false. ``chapter`` (a file's name) reads that one alone."""
    lang = lang or book.meta.language
    if lang == book.meta.language:
        folder, prefix = book.path, ""
    elif lang in book.translations:
        folder = book.path / book.translation_folders[lang]
        prefix = book.translation_prefix(lang)
    else:
        raise ValueError(
            f"{book.meta.id} is written in {book.meta.language} and has no {lang} translation"
        )
    words, problems = read_map(book.path, lang)
    maps = {other: read_map(book.path, other)[0] for other in languages(book) if other != lang}
    original = (
        _Original.of(book) if book.meta.spoken_untranslated and lang != book.meta.language else None
    )
    found = Spoken(book.meta.id, lang, unsaid=list(problems))
    if lang not in LANGS:
        found.unsaid.append(
            Unsaid(
                prefix or ".",
                "",
                "map",
                lang,
                "",
                f"the rules and the labels (Chapter, Exercise, Answer) speak only "
                f"{', '.join(LANGS)}: every label is read in English",
            )
        )
    for path in chapter_files(folder):
        if chapter is not None and path.name != chapter:
            continue
        number = int(path.name[:2])
        text_of = book.text if lang == book.meta.language else book.translations[lang]
        names = {
            b.id: str(b.data.get("name"))
            for b in text_of.blocks
            if b.kind == "entity" and isinstance(b.data.get("name"), str)
        }
        types = {t.id: t for t in book.meta.block_types}
        reader = _Reader(
            lang,
            words,
            prefix + path.name,
            path.name,
            number,
            names,
            types,
            dict(book.meta.spoken_lang),
        )
        reader.mention_emphasis = book.meta.spoken_mention == "emphasis"
        reader.original = original
        reader.maps = maps
        reader.terms = book.meta.spoken_terms
        reader.shapes = {s.id: s for s in book.meta.shapes}
        if not narrate:
            reader.unread = []
            for declared in book.meta.block_fields:
                reader.prose_fields[declared.kind] = {
                    name: form
                    for name in declared.translatable
                    if (form := reader.shapes.get(shaped(declared.fields.get(name, "")) or ""))
                }
        whole = path.read_text(encoding="utf-8")
        front = front_matter(whole)  # never read aloud
        lines = whole[len(front.text) :].splitlines()
        paragraphs = reader.markdown(lines, front.lines + 1)
        if narrate:
            told = narration.read(narration.path(book.path, lang, path.name))
            if told.entries or told.problems:
                _narrate(reader, told, narration.sources(whole), found)
                paragraphs = [said for _locator, said in reader.parts]
        marked = "\n\n".join(p.strip() for p in paragraphs if p.strip()) + "\n"
        found.chapters.append(
            SpokenChapter(
                path.name,
                number,
                plain_text(marked),
                marked,
                reader.parts,
                reader.part_exercise,
                reader.unread or [],
            )
        )
        found.unsaid += reader.unsaid
        found.unsaid_exercises += [
            u for u, e in zip(reader.unsaid, reader.unsaid_exercise, strict=True) if e
        ]
        found.maybe += reader.maybe
    return found


def _narrate(
    reader: _Reader, told: narration.Narration, sources: dict[str, tuple[int, str]], found: Spoken
) -> None:
    """Replace, in ``reader``'s parts, the reading of each section with a fresh entry by the
    entry's words: its title under the book's label, its paragraphs, its section's exercises
    where its marks put them (the rest after it). What the replaced text could not say is
    no longer unsaid, nor a warning; an exercise's still is, and the entry's own runs in
    another language are warnings of the narration's file."""
    where = f"{narration.FOLDER}/{found.lang}/{told.file}"
    for line, problem in told.problems:
        found.narration.append(
            {"locator": "", "state": "problem", "where": f"{where}:{line}", "problem": problem}
        )
    fresh: dict[str, narration.Entry] = {}
    for anchor, entry in told.entries.items():
        locator = f"{reader.file}#{anchor}"
        known = sources.get(anchor)
        state = (
            "unknown"
            if known is None or known[0] != entry.level
            else "unstamped"
            if not entry.source
            else "stale"
            if entry.source != known[1]
            else "played"
        )
        found.narration.append({"locator": locator, "state": state})
        if state == "played":
            fresh[locator] = entry
    if not fresh:
        return
    parts: list[tuple[str, str]] = []
    kinds: list[str | None] = []
    i, n = 0, len(reader.parts)
    while i < n:
        locator = reader.parts[i][0]
        j = i
        while j < n and reader.parts[j][0] == locator:
            j += 1
        told_here = fresh.get(locator)
        if told_here is None:
            parts += reader.parts[i:j]
            kinds += reader.part_exercise[i:j]
        else:
            said, said_kinds = _told(reader, told_here, locator, i, j)
            parts += said
            kinds += said_kinds
        i = j
    reader.parts, reader.part_exercise = parts, kinds
    keep = [
        (u, e)
        for u, e in zip(reader.unsaid, reader.unsaid_exercise, strict=True)
        if e or u.locator not in fresh
    ]
    reader.unsaid = [u for u, _e in keep]
    reader.unsaid_exercise = [e for _u, e in keep]
    reader.maybe = [
        u
        for u, e in zip(reader.maybe, reader.maybe_exercise, strict=True)
        if e or u.locator not in fresh
    ]
    for locator, entry in fresh.items():
        reader.maybe += _unmarked(entry, locator, where, found.lang)


def _unmarked(entry: narration.Entry, locator: str, where: str, lang: str) -> list[Unsaid]:
    """The runs of a narration that look written in another language and are not marked."""
    out: list[Unsaid] = []
    for text in (entry.title, *(p for p in entry.paragraphs if not p.startswith("[["))):
        for guess, run in other_language(LANG_SPAN.sub(" ", text), lang):
            start = run.split()[0]
            line = next(
                (n for n, written in entry.lines if written in text and start in written),
                entry.line,
            )
            reason = f'looks {guess}: mark it <span lang="{guess}">...</span>'
            out.append(Unsaid(f"{where}:{line}", locator, "lang", run, guess, reason))
    return out


def _told(
    reader: _Reader, entry: narration.Entry, locator: str, start: int, end: int
) -> tuple[list[tuple[str, str]], list[str | None]]:
    """One entry's words for ``reader.parts[start:end]``: its heading under the book's label,
    its paragraphs, and the section's exercises where its marks put them, the rest after."""
    exercises = [
        (reader.parts[k], reader.part_exercise[k])
        for k in range(start, end)
        if reader.part_exercise[k] is not None
    ]
    placed: set[int] = set()
    parts: list[tuple[str, str]] = []
    kinds: list[str | None] = []

    def place(wanted: str | None) -> None:
        for k, (part, ident) in enumerate(exercises):
            if k not in placed and (wanted is None or ident == wanted):
                placed.add(k)
                parts.append(part)
                kinds.append(ident)

    title = reader.spoken_block([entry.title]).rstrip(".")
    number = reader.number(entry.anchor)
    if entry.level == 1:
        heading = reader.label("chapter", n=number, title=title)
    elif entry.level == 2:
        heading = reader.label("section", n=number, title=title)
    else:
        heading = f"{title}."
    parts.append((locator, heading))
    kinds.append(None)
    for paragraph in entry.paragraphs:
        one = narration.ONE.match(paragraph)
        if paragraph == narration.ALL:
            place(None)
        elif one:
            place(one.group(1))
        elif not paragraph.startswith("[["):
            said = reader.spoken_block([paragraph])
            if said:
                parts.append((locator, said))
                kinds.append(None)
    place(None)
    return parts, kinds


@dataclass
class NarrationSource:
    """What a narration of one heading replaces: the player's reading of its heading and its
    own text, without its exercises, and the stamp a narration of it carries."""

    locator: str
    level: int
    title: str
    source: str
    words: int
    marked: str
    exercises: list[str]
    unread: str = ""
    """What its blocks say that the player passes over (marked): a narration tells it."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "level": self.level,
            "title": self.title,
            "source": self.source,
            "words": self.words,
            "text": html_marks(self.marked),
            "unread": html_marks(self.unread),
            "exercises": self.exercises,
        }


def html_marks(marked: str) -> str:
    """Marked text with its runs as ``<span lang>`` and mentions as ``class="mention"``:
    what a narrator copies from."""
    out = re.sub(f"{OPEN}([^{SEP}]*){SEP}", r'<span lang="\1">', marked)
    out = out.replace(CLOSE, "</span>")
    out = out.replace(MOPEN, '<span class="mention">').replace(MCLOSE, "</span>")
    return out


def narration_sources(
    book: Book, lang: str | None = None, chapter: str | None = None
) -> list[NarrationSource]:
    """For each anchored heading of the book in ``lang`` (of one ``chapter``, if given), what
    a narration replaces."""
    found = speak(book, lang, narrate=False, chapter=chapter)
    lang = found.lang
    folder = (
        book.path if lang == book.meta.language else (book.path / book.translation_folders[lang])
    )
    text = book.text if lang == book.meta.language else book.translations[lang]
    titles = {n.locator: n.title for n in text.nodes}
    labels = LABELS.get(lang, LABELS["en"])
    out: list[NarrationSource] = []
    for told in found.chapters:
        known = narration.sources((folder / told.file).read_text(encoding="utf-8"))
        reader_kinds = told.kinds
        grouped: dict[str, list[int]] = {}
        for k, (locator, _said) in enumerate(told.parts):
            grouped.setdefault(locator, []).append(k)
        for anchor, (level, digest) in known.items():
            locator = f"{told.file}#{anchor}"
            ks = grouped.get(locator, [])
            said = [told.parts[k][1] for k in ks if reader_kinds[k] is None]
            ids = []
            for k in ks:
                ident = reader_kinds[k]
                if ident is not None and ident not in ids:
                    ids.append(ident)
            marked = "\n\n".join(said)
            words = len(plain_text(marked).split())
            if said and level <= 2:  # the label is the player's, not the narration's
                key = "chapter" if level == 1 else "section"
                number = f" {labels['point']} ".join(anchor.split("."))
                words -= len(labels[key].format(n=number, title="x").split()) - 1
            unread = "\n".join(text for at, text in told.unread if at == locator)
            words += len(plain_text(unread).split())
            out.append(
                NarrationSource(
                    locator,
                    level,
                    titles.get(locator, ""),
                    digest,
                    max(words, 0),
                    marked,
                    ids,
                    unread,
                )
            )
    return out


@dataclass
class SpokenSection:
    """What one section of the book says aloud: its text and its subsections', each exercise
    answered right after it; the unit an audiobook makes one file of."""

    locator: str
    title: str
    lang: str
    marked: str

    @property
    def segments(self) -> list[Segment]:
        return segments(self.marked, self.lang)

    @property
    def text_sha256(self) -> str:
        """What a voice reads, and in which language: a file made from other text is stale."""
        shown = json.dumps(self.segments, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(shown.encode("utf-8")).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "title": self.title,
            "text_sha256": self.text_sha256,
            "segments": [s.as_dict() for s in self.segments],
        }


def section_of(locator: str) -> str:
    """The section a locator is read in: ``01-x.md#1.2.3`` is in ``01-x.md#1.2``; a
    chapter's heading and its text before the first section are the chapter's own."""
    file, _, anchor = locator.partition("#")
    return f"{file}#{'.'.join(anchor.split('.')[:2])}" if anchor else locator


def sections(found: Spoken, book: Book) -> list[SpokenSection]:
    """The spoken text of ``found`` section by section, in its order: each chapter's own text
    (its heading, its preamble) and each section with its subsections, each exercise with its
    answer and solution in place."""
    text = book.text if found.lang == book.meta.language else book.translations[found.lang]
    titles = {n.locator: n.title for n in text.nodes}
    out: list[SpokenSection] = []
    for chapter in found.chapters:
        first = next((n.locator for n in text.nodes if n.file == chapter.file), chapter.file)

        def key(locator: str, first: str = first) -> str:
            return section_of(locator if "#" in locator else first)

        said: dict[str, list[str]] = {}
        for locator, part in chapter.parts:
            said.setdefault(key(locator), []).append(part)
        for locator, parts in said.items():
            marked = "\n\n".join(p.strip() for p in parts if p.strip()) + "\n"
            out.append(SpokenSection(locator, titles.get(locator, ""), found.lang, marked))
    return out


def write(spoken: Spoken, out: Path) -> list[Path]:
    """One ``NN-slug.txt`` per chapter under ``out``; a chapter file the book no longer has
    (renamed, removed) is removed."""
    out.mkdir(parents=True, exist_ok=True)
    names = {chapter.name for chapter in spoken.chapters}
    for old in out.glob("[0-9][0-9]-*.txt"):
        if old.name not in names:
            old.unlink()
    written = []
    for chapter in spoken.chapters:
        target = out / chapter.name
        target.write_text(chapter.text, encoding="utf-8")
        written.append(target)
    return written
