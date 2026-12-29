"""Reading a book: its metadata, chapters, outline, typed blocks, concepts, hints, translations.

Book format v1 — a directory::

    <book>/
      book.toml            id, title, language, version, levels, description, author
      00-contents.md       generated: chapters, sections and subsections (``bookkit contents``)
      NN-<slug>.md         chapters
      concept-map.json     concepts and the sections that teach them
      hints/<lang>.json    one hint per section and subsection, in another language
      translations/<lang>/ a full translation, one file per chapter, the same anchors

A translation is declared in ``book.toml`` (``[translations]`` ``es = "translations/es"``);
a book without that table has the folders under ``translations/`` that exist, as before.

Every heading outside a fenced block carries an anchor equal to its number, and the number's
depth is the heading level::

    # <a id="3"></a>3 Chapter
    ## <a id="3.6"></a>3.6 Section
    ### <a id="3.6.1"></a>3.6.1 Subsection
    #### <a id="3.6.1.2"></a>3.6.1.2 Item

A chapter file, a translation's chapter file and ``00-contents.md`` may open with YAML
**front matter** (``---`` on the first line, ``key: value`` lines, a closing ``---``), which
a repository may require of every Markdown page. bookkit keeps it, checks only that it is
well formed, and never shows it: it is not part of the chapter's preamble nor of any node.

A **locator** is ``<file>#<number>``. A fenced block whose info string is ``definition``,
``theorem``, ``example``, ``exercise`` or ``mistake`` is a **typed block**: a YAML mapping
that belongs to the heading above it.

Reading never raises on a broken book: every problem is collected, so ``bookkit check`` can
list all of them at once. :mod:`bookkit.rules` adds the rules that need the whole book.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

TEACHING_KINDS = ("definition", "theorem", "example", "exercise", "mistake", "lesson", "figure")
"""``figure``: a drawing in the theory, its spec as an exercise's ``figure``, with its ``alt``."""
KNOWLEDGE_KINDS = ("entity", "matrix", "procedure", "pointer")
"""A knowledge base's kinds (:mod:`bookkit.knowledge`): facts by entity, where to look."""
KINDS = TEACHING_KINDS + KNOWLEDGE_KINDS
SPOKEN = "spoken"
"""A fenced block of this kind gives the block or paragraph before it the words a voice
reads (``bookkit spoken``). It is not code: the EPUB does not show it, and a translation
writes its own."""
CONTENTS = "00-contents.md"
META_FILE = "book.toml"
CONCEPT_MAP = "concept-map.json"

HEADING = re.compile(r"^(#{1,6})\s")
ANCHORED = re.compile(r'^(#{1,4}) <a id="(\d+(?:\.\d+)*)"></a>(\d+(?:\.\d+)*) (\S.*)$')
LINK = re.compile(r"\]\(([^)\s]+)\)")
INLINE_CODE = re.compile(r"`[^`]*`")
CHAPTER_FILE = re.compile(r"^(\d\d)-[a-z0-9-]+\.md$")
FENCE_OPEN = re.compile(r"^\s*(`{3,})(.*)$")
BOOK_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BLOCK_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
TRANSLATIONS = "translations"
AUDIENCES = "audiences"
ENTITY_TYPES = "entity_types"
BLOCK_FIELDS = "block_fields"
BLOCK_TYPES = "block_types"
EXERCISE_TYPES = "exercise_types"
ANSWERS = ("text", "list", "any")
"""What a declared exercise type's ``answer`` is: text, a list of text, or any data."""
BUILT_IN_EXERCISES = ("choice", "multi-choice", "short-answer", "fill-blank")
USES = ("practice", "exam")
"""An exercise's ``use``: practice (the default; it needs a hint) or exam (it may have none)."""
LEVELS_FILE = "levels.toml"
"""A translation's texts of the book's levels: ``[<level id>]`` title, objective, description."""
LEVEL_TEXTS = ("title", "objective", "description")
CONCEPT_TITLES = "concepts.json"
"""A translation's titles of the book's concepts: ``{concept id: title}``."""
FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
FIELD_TYPES = ("text", "number", "list", "bool")
FIELD_LISTS = ("free_code", "translation_only")
"""What a declaration may say of its fields beyond their types and ``translatable``."""
SHAPES = "shapes"
"""``book.toml`` ``[[shapes]]``: the objects a declared field may hold (``shape:<id>``, one,
or ``list:<id>``, a list of them), one level deep."""
"""What a declared field may be, beside ``enum:a,b,c``: a date or a reference is an
entity's (``[[entity_types]]``), not a teaching block's."""
RETIRED = "retired"
SKILLS = "skills"
"""``book.toml`` ``[[skills]]``: sections exported as agent skills (:mod:`bookkit.skill`)."""
SKILL_KEYS = ("name", "description", "not_for", "root", "references", "audience")
REQUIRE = "require"
SOURCES_MODES = ("off", "chapter", "section")
"""``book.toml`` ``[require] sources``: where a sources list is required (:mod:`bookkit.rules`)."""
AUDIENCE_ID = re.compile(r"^[a-z][a-z0-9-]*$")
AUDIENCE_MARK = re.compile(r"^\s*<!--\s*audience\s*:\s*(.*?)\s*-->\s*$", re.IGNORECASE)
"""A section's audience: the first line under its heading, ``<!-- audience: staff, cs -->``.
An HTML comment, so no Markdown viewer shows it; the EPUB and the spoken text skip it."""
AUDIENCE_START = re.compile(r"<!--\s*audience\b", re.IGNORECASE)
LANG_TAG = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
"""A language tag (BCP 47, as a book writes one): ``en``, ``es``, ``en-GB``."""
LANG_SPAN = re.compile(r'<span((?:\s+[a-z-]+="[^"]*")+)>(.*?)</span>')
"""A span the spoken text reads: ``<span lang="en">She has lived here</span>`` (in another
language than its section's), ``<span class="mention">an</span>`` (a word talked about as
a word, said in its strong form), or both; on one line, never nested."""
SPAN_ATTR = re.compile(r'([a-z-]+)="([^"]*)"')
MENTION = "mention"
SPAN_TAG = re.compile(r"</?span\b[^>]*>", re.IGNORECASE)
SPOKEN_TABLE = "spoken"
"""``book.toml`` ``[spoken]``: ``lang = { example = "en" }``, the language each kind's text
fields are read in when it is not the section's."""
UNTRANSLATED = "untranslated"
TERMS = "terms"
"""Any attempt at a mark, anywhere in a line and over as many lines as its comment takes: one
that does not parse, or stands anywhere but under its heading, is a problem, never silently
ignored (it would leave the section open)."""
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
FRONT_MATTER = "---"
"""The line that opens a file's front matter (its first line) and closes it."""


@dataclass(frozen=True)
class FrontMatter:
    """A Markdown file's YAML front matter: ``---`` on its first line, ``key: value`` lines,
    a closing ``---``. Never shown: not in the EPUB, the spoken text or a section's text."""

    text: str = ""
    """The block as written, both ``---`` lines included; empty when the file has none (or
    one never closed, which is then the file's own text)."""
    lines: int = 0
    """How many lines of the file it takes."""
    data: dict[str, Any] | None = None
    """Its mapping, when it is one."""
    error: str = ""
    """Why it is not well formed; empty when it is (or there is none)."""


def front_matter(text: str) -> FrontMatter:
    """The front matter ``text`` opens with, if any. Only its form is checked: it closes,
    and what it holds is a YAML mapping (or nothing)."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].lstrip("\ufeff").rstrip() != FRONT_MATTER:
        return FrontMatter()
    end = next((k for k in range(1, len(lines)) if lines[k].rstrip() == FRONT_MATTER), None)
    if end is None:
        return FrontMatter(
            error=f"front matter opened on line 1 is never closed with {FRONT_MATTER}"
        )
    block = "".join(lines[: end + 1])
    body = "".join(lines[1:end])
    try:
        data = yaml.safe_load(body) if body.strip() else {}
    except (yaml.YAMLError, ValueError) as exc:  # ValueError: a date like 2025-13-15
        reason = f"front matter is not valid YAML: {_yaml_reason(exc)}"
        return FrontMatter(block, end + 1, None, reason)
    if not isinstance(data, dict):
        return FrontMatter(block, end + 1, None, "front matter is not key: value lines")
    return FrontMatter(block, end + 1, data)


def without_front_matter(text: str) -> str:
    """``text`` without the front matter it opens with: what is shown and read aloud."""
    return text[len(front_matter(text).text) :]


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a book, where it is, and which rule it breaks."""

    where: str
    rule: str
    message: str

    def render(self) -> str:
        return f"{self.where}: {self.message}" if self.where else self.message

    def as_dict(self) -> dict[str, str]:
        return {"where": self.where, "rule": self.rule, "message": self.message}


@dataclass(frozen=True)
class Audience:
    """Who may read part of a book: ``book.toml`` ``[[audiences]]``, in order."""

    id: str
    title: str
    description: str = ""
    includes: tuple[str, ...] = ()
    """Audiences declared before this one whose knowledge it has too (``staff`` includes
    ``client``: staff may know everything a client may)."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "includes": list(self.includes),
        }


@dataclass(frozen=True)
class EntityType:
    """A kind of entity a knowledge book holds facts about: ``book.toml``
    ``[[entity_types]]``, each attribute with its type (:mod:`bookkit.knowledge`)."""

    id: str
    title: str = ""
    attrs: dict[str, str] = field(default_factory=dict)
    translatable: tuple[str, ...] = ()
    """Attributes a translation translates (text, list or shaped); it copies every other."""
    free_code: tuple[str, ...] = ()
    translation_only: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {"id": self.id, "title": self.title, "attrs": dict(self.attrs)}
        if self.translatable:
            found["translatable"] = list(self.translatable)
        found.update(_extras(self.free_code, self.translation_only))
        return found


@dataclass(frozen=True)
class DeclaredFields:
    """Fields a book adds to one kind of typed block: ``book.toml`` ``[[block_fields]]``.
    bookkit checks their types and carries them; what they mean is the consumer's."""

    kind: str
    fields: dict[str, str] = field(default_factory=dict)
    """Each field's type: ``text``, ``number``, ``list`` or ``enum:a,b,c``."""
    required: tuple[str, ...] = ()
    """The fields every block of the kind must have (declared without ``?``)."""
    translatable: tuple[str, ...] = ()
    """The text and list fields a translation translates; every other one it copies."""
    free_code: tuple[str, ...] = ()
    """Translated fields whose code spans a translation may drop or add (a gloss that must
    not give the answer away); in every other one it keeps the book's."""
    translation_only: tuple[str, ...] = ()
    """Fields only a translation has (a note the book's language needs not)."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "fields": dict(self.fields),
            "required": list(self.required),
            "translatable": list(self.translatable),
            **_extras(self.free_code, self.translation_only),
        }


@dataclass(frozen=True)
class BlockType:
    """A kind of typed block a book adds: ``book.toml`` ``[[block_types]]``. bookkit checks
    its fields' types and shows its text; what it means is the consumer's."""

    id: str
    title: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    translatable: tuple[str, ...] = ()
    free_code: tuple[str, ...] = ()
    """Translated fields whose code spans a translation may drop or add (a gloss that must
    not give the answer away); in every other one it keeps the book's."""
    translation_only: tuple[str, ...] = ()
    """Fields only a translation has (a note the book's language needs not)."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "fields": dict(self.fields),
            "required": list(self.required),
            "translatable": list(self.translatable),
            **_extras(self.free_code, self.translation_only),
        }


@dataclass(frozen=True)
class ExerciseType:
    """A type of exercise a book adds: ``book.toml`` ``[[exercise_types]]``, with the shape
    of its ``answer``. The built-in types keep their own, stricter checks."""

    id: str
    answer: str = "text"
    hint: bool = True
    """Whether its practice exercises need a hint (``hint = false``: none of them does)."""
    fields: dict[str, str] = field(default_factory=dict)
    """Fields only its exercises have, typed as ``[[block_fields]]`` types them."""
    required: tuple[str, ...] = ()
    translatable: tuple[str, ...] = ()
    free_code: tuple[str, ...] = ()
    translation_only: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {"id": self.id, "answer": self.answer}
        if not self.hint:
            found["hint"] = False
        if self.fields:
            found["fields"] = dict(self.fields)
            found["required"] = list(self.required)
            found["translatable"] = list(self.translatable)
            found.update(_extras(self.free_code, self.translation_only))
        return found


@dataclass(frozen=True)
class SkillDeclaration:
    """One ``book.toml`` ``[[skills]]`` table: a section exported as an agent skill. Read as
    written; :mod:`bookkit.skill` holds it to its rules."""

    index: int
    """Its place among the book's ``[[skills]]``, from 1: how a problem names one without a
    name."""
    name: str = ""
    description: str = ""
    not_for: str = ""
    root: str = ""
    references: tuple[str, ...] = ()
    audience: str | None = None
    """``None`` when the table names none: the whole book, as a reader without one sees it."""

    @property
    def where(self) -> str:
        """How a problem names it: ``book.toml [[skills]] <name>``, else its place."""
        return f"{META_FILE} [[{SKILLS}]] {self.name or f'#{self.index}'}"


@dataclass(frozen=True)
class Level:
    """A level that ``book.toml`` describes: ``[[levels]]`` id with its title, objective and
    description (each may be empty), which a translation translates in ``levels.toml``."""

    id: str
    title: str = ""
    objective: str = ""
    description: str = ""

    def texts(self) -> dict[str, str]:
        """The texts it has, by name."""
        return {k: getattr(self, k) for k in LEVEL_TEXTS if getattr(self, k)}

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, **self.texts()}


@dataclass(frozen=True)
class Meta:
    id: str
    title: str
    language: str
    version: str = ""
    levels: tuple[str, ...] = ()
    description: str = ""
    author: str = ""
    declared: bool = False
    """Whether ``book.toml`` exists. Without it the directory name and English are used."""
    translations: tuple[tuple[str, str], ...] | None = None
    """``book.toml`` ``[translations]``: ``(language, folder)`` pairs, the folder relative to
    the book; ``None`` when the table is absent (the folders under ``translations/`` count)."""
    audiences: tuple[Audience, ...] = ()
    """``book.toml`` ``[[audiences]]``; none for a book every reader may read whole."""
    audience_table: bool = False
    """Whether ``book.toml`` has ``audiences`` at all, valid or not: a book with a broken
    table is not public, it is refused until it is fixed."""
    entity_types: tuple[EntityType, ...] = ()
    """``book.toml`` ``[[entity_types]]``: what its ``entity`` blocks may be."""
    block_fields: tuple[DeclaredFields, ...] = ()
    """``book.toml`` ``[[block_fields]]``: fields the book adds to its kinds of blocks."""
    block_types: tuple[BlockType, ...] = ()
    """``book.toml`` ``[[block_types]]``: kinds of typed block the book adds."""
    exercise_types: tuple[ExerciseType, ...] = ()
    """``book.toml`` ``[[exercise_types]]``: types of exercise the book adds."""
    shapes: tuple[Shape, ...] = ()
    """``book.toml`` ``[[shapes]]``: the objects its declared fields may hold."""
    level_texts: tuple[Level, ...] = ()
    """The levels ``book.toml`` gives as tables, with their texts; ``levels`` has every id."""
    retired: tuple[str, ...] = ()
    """``book.toml`` ``retired``: ids and locators it removed, never to be used again."""
    require_sources: str = "off"
    """``book.toml`` ``[require] sources``: ``off``, ``chapter`` (every chapter file has a
    sources list) or ``section`` (every section does). Not carried in the bundle."""
    require_hint: bool = True
    """``book.toml`` ``[require] hint``: ``false``, no exercise needs a hint; ``true`` (the
    default), a practice exercise of a type that asks for one does."""
    require_spoken: bool = False
    """``book.toml`` ``[require] spoken = true``: ``check`` holds every language's spoken text
    to say everything confidently, as ``spoken-check`` does. Not carried in the bundle."""
    spoken_lang: tuple[tuple[str, str], ...] = ()
    """``book.toml`` ``[spoken] lang``: ``(kind, language)`` pairs, the language a kind's
    text fields are read in, in every language of the book."""
    spoken_mention: str = ""
    """``book.toml`` ``[spoken] mention``: ``emphasis`` makes a single emphasised word a
    mention (a word talked about as a word); ``""``, only ``<span class="mention">`` is."""
    spoken_untranslated: bool = False
    """``book.toml`` ``[spoken] untranslated = true``: in a translation, a heading's title or a
    typed block's text left exactly as the book's is the book's text, read in the book's
    language. Not carried in the bundle."""
    spoken_terms: tuple[tuple[str, str], ...] = ()
    """``book.toml`` ``[spoken] terms``: ``(language, term)`` pairs, words read in that
    language wherever another's text holds them. Not carried in the bundle."""
    skills: tuple[SkillDeclaration, ...] = ()
    """``book.toml`` ``[[skills]]``: what ``bookkit skill`` exports. Not carried in the
    bundle, nor in an audience's view (the declarations are the operator's)."""

    @property
    def public(self) -> bool:
        """Whether every reader may read the whole book: it declares no audiences."""
        return not self.audiences and not self.audience_table

    def as_dict(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "language": self.language,
            "version": self.version,
            "levels": list(self.levels),
            "description": self.description,
            "author": self.author,
        }
        if self.audiences:
            found["audiences"] = [a.as_dict() for a in self.audiences]
        if self.entity_types:
            found["entity_types"] = [t.as_dict() for t in self.entity_types]
        if self.block_fields:
            found["block_fields"] = [d.as_dict() for d in self.block_fields]
        if self.block_types:
            found["block_types"] = [d.as_dict() for d in self.block_types]
        if self.exercise_types:
            found["exercise_types"] = [d.as_dict() for d in self.exercise_types]
        if self.retired:
            found["retired"] = list(self.retired)
        if self.shapes:
            found["shapes"] = [s.as_dict() for s in self.shapes]
        if self.spoken_lang:
            found["spoken_lang"] = dict(self.spoken_lang)
        if self.spoken_mention:
            found["spoken_mention"] = self.spoken_mention
        if self.level_texts:
            found["level_texts"] = [v.as_dict() for v in self.level_texts]
        return found

    def shape(self, ident: str) -> Shape | None:
        return next((s for s in self.shapes if s.id == ident), None)

    def level(self, ident: str) -> Level | None:
        """The texts ``book.toml`` gives the level ``ident``, if it is given as a table."""
        return next((v for v in self.level_texts if v.id == ident), None)

    @property
    def kinds(self) -> tuple[str, ...]:
        """Every kind of typed block this book may hold: the built-in ones and its own."""
        return KINDS + tuple(t.id for t in self.block_types)

    def block_type(self, kind: str) -> BlockType | None:
        """The kind of block this book declares as ``kind``, if it declares it."""
        return next((t for t in self.block_types if t.id == kind), None)

    def exercise_type(self, kind: str) -> ExerciseType | None:
        return next((t for t in self.exercise_types if t.id == kind), None)

    def fields_of(self, kind: str) -> DeclaredFields | None:
        """The fields this book adds to ``kind``, if it adds any."""
        return next((d for d in self.block_fields if d.kind == kind), None)

    def shape_of(self, kind: str, data: Any) -> BlockType | DeclaredFields | None:
        """What this book declares of one block of ``kind`` holding ``data``: the kind
        itself (``[[block_types]]``), else the fields it adds to the kind
        (``[[block_fields]]``) and, for an exercise, those of its type
        (``[[exercise_types]]`` ``fields``). ``None``: nothing."""
        own = self.block_type(kind)
        if own is not None:
            return own
        base = self.fields_of(kind)
        kind_of = data.get("type") if kind == "exercise" and isinstance(data, dict) else None
        typed = self.exercise_type(kind_of) if isinstance(kind_of, str) else None
        if typed is None or not typed.fields:
            return base
        if base is None:
            return DeclaredFields(
                kind,
                typed.fields,
                typed.required,
                typed.translatable,
                typed.free_code,
                typed.translation_only,
            )
        return DeclaredFields(
            kind,
            {**base.fields, **typed.fields},
            base.required + typed.required,
            base.translatable + typed.translatable,
            base.free_code + typed.free_code,
            base.translation_only + typed.translation_only,
        )


@dataclass
class Node:
    """One anchored heading and the text it owns, up to the next heading."""

    locator: str
    file: str
    anchor: str
    depth: int
    title: str
    """Without ``*`` and backticks: what an outline shows."""
    heading: str
    """The heading's text after its number, as written."""
    line: int
    text: str = ""
    """The Markdown from this heading's line up to the next heading, byte for byte."""
    mark: tuple[str, ...] | None = None
    """The audiences its ``<!-- audience: ... -->`` line names; ``None`` without one (it
    inherits its parent's)."""

    @property
    def parent(self) -> str:
        if self.depth == 1:
            return ""
        return f"{self.file}#{self.anchor.rsplit('.', 1)[0]}"


@dataclass
class Block:
    """A typed block: a fenced YAML mapping under a heading."""

    kind: str
    file: str
    line: int
    locator: str
    data: dict[str, Any]
    body: str

    @property
    def id(self) -> str:
        found = self.data.get("id")
        return found if isinstance(found, str) else ""

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass
class Chapter:
    file: str
    number: int
    title: str
    preamble: str
    """Text before the chapter heading, after the front matter. The file is the front matter,
    this and every node's text."""
    front_matter: str = ""
    """The file's front matter as written (:class:`FrontMatter`); empty without one."""
    front_data: dict[str, Any] | None = None
    """Its mapping, when well formed."""


@dataclass
class Concept:
    id: str
    title: str
    level: str
    sections: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title or None,
            "level": self.level or None,
            "sections": list(self.sections),
        }


@dataclass
class Text:
    """The chapters of one language: the book itself, or one translation."""

    chapters: list[Chapter] = field(default_factory=list)
    nodes: list[Node] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    links: list[tuple[str, int, str]] = field(default_factory=list)
    """``(file, line, target)`` of every internal link outside fenced blocks."""
    levels: dict[str, dict[str, str]] | None = None
    """A translation's ``levels.toml``: each level id and its translated texts; ``None`` when
    the file is absent (and for the book itself, whose texts are in ``book.toml``)."""
    concept_titles: dict[str, str] | None = None
    """A translation's ``concepts.json``: each concept's translated title; ``None`` when the
    file is absent. A concept it leaves out is titled by its section's translated title."""

    def node(self, locator: str) -> Node | None:
        return next((n for n in self.nodes if n.locator == locator), None)

    @property
    def locators(self) -> dict[str, Node]:
        return {n.locator: n for n in self.nodes}


@dataclass
class Book:
    path: Path
    meta: Meta
    text: Text
    concepts: list[Concept]
    hints: dict[str, dict[str, str]]
    translations: dict[str, Text]
    problems: list[Problem]
    contents_listed: list[str] | None
    """Locators ``00-contents.md`` links to, in order; ``None`` when it does not exist."""
    translation_folders: dict[str, str] = field(default_factory=dict)
    """Each translation's folder, relative to the book (``translations/<lang>`` by default)."""
    audience: str = ""
    """The audience this book was restricted to (:func:`bookkit.audience.restrict`); empty
    for the whole book."""

    def translation_prefix(self, lang: str) -> str:
        """How problems name a file of the ``lang`` translation: its folder and a slash."""
        return self.translation_folders.get(lang, f"{TRANSLATIONS}/{lang}") + "/"

    @property
    def nodes(self) -> list[Node]:
        return self.text.nodes

    @property
    def blocks(self) -> list[Block]:
        return self.text.blocks

    @property
    def chapters(self) -> list[Chapter]:
        return self.text.chapters

    @property
    def concept_ids(self) -> set[str]:
        return {c.id for c in self.concepts}


def chapter_files(folder: Path) -> list[Path]:
    """``NN-*.md`` in name order, the contents file excluded."""
    return sorted(p for p in folder.glob("[0-9][0-9]-*.md") if not p.name.startswith("00-"))


def clean_title(text: str) -> str:
    """An outline's title: the heading without ``*`` and backticks."""
    return re.sub(r"[*`]", "", text).strip()


def code_spans(text: str) -> list[str]:
    """Every inline code span outside fenced blocks, as written."""
    found: list[str] = []
    for line, fenced in fenced_lines(text):
        if not fenced:
            found += [m.group(0) for m in CODE_SPAN.finditer(line)]
    return found


def unclosed_code_span(line: str) -> int | None:
    """The column where a code span opens and is not closed on the same line, if any.

    The rule for a typed block's text and for hints: a consuming app may render them line by
    line, and there a span left open prints the backtick and the rest of the text as code.
    """
    left_open, column = span_state(line)
    return column if left_open else None


def span_state(line: str, open_size: int = 0) -> tuple[int, int | None]:
    """Code spans through one line: the size of the backtick run still open at its end (0 for
    none), and the column where that span opened on this line (``None`` when it opened on an
    earlier line). ``open_size`` is the run left open by the previous line."""
    i = 0
    opened_at: int | None = None
    if open_size:
        closing = _closing_run(line, 0, open_size)
        if closing is None:
            return open_size, None
        i = closing
    while i < len(line):
        c = line[i]
        if c == "\\":
            i += 2
            continue
        if c != "`":
            i += 1
            continue
        j = i
        while j < len(line) and line[j] == "`":
            j += 1
        closing = _closing_run(line, j, j - i)
        if closing is None:
            opened_at = i
            return j - i, opened_at
        i = closing
    return 0, None


def _closing_run(line: str, start: int, size: int) -> int | None:
    """Where the first run of exactly ``size`` backticks from ``start`` ends, if there is one."""
    k = start
    while k < len(line):
        if line[k] != "`":
            k += 1
            continue
        m = k
        while m < len(line) and line[m] == "`":
            m += 1
        if m - k == size:
            return m
        k = m
    return None


def fenced_lines(text: str) -> list[tuple[str, bool]]:
    """Every line and whether it is inside (or is) a fenced block. A fence opens with three
    or more backticks and closes on a line of only backticks, at least as many (CommonMark)."""
    out: list[tuple[str, bool]] = []
    ticks = ""
    for line in text.splitlines():
        if ticks:
            out.append((line, True))
            if re.match(rf"^\s*{ticks}`*\s*$", line):
                ticks = ""
            continue
        opened = FENCE_OPEN.match(line)
        if opened:
            ticks = opened.group(1)
            out.append((line, True))
            continue
        out.append((line, False))
    return out


def without_marks(text: str) -> str:
    """``text`` without its audience marks: a reader sees the section, not who may see it
    (the bundle and the MCP tools give that apart). A mark in a fenced block is code, kept."""
    lines = text.splitlines(keepends=True)
    return "".join(
        line
        for line, (bare, fenced) in zip(lines, fenced_lines(text), strict=True)
        if fenced or not AUDIENCE_MARK.match(bare)
    )


def read_text(
    folder: Path, problems: list[Problem], *, prefix: str = "", kinds: tuple[str, ...] = KINDS
) -> Text:
    """Read the chapters of ``folder``; ``prefix`` names a translation's folder in problems,
    and ``kinds`` are the typed blocks it may hold (its book's own too)."""
    found = Text()
    seen: dict[str, str] = {}
    for path in chapter_files(folder):
        _read_chapter(path, found, seen, problems, prefix, kinds)
    return found


def _read_chapter(
    path: Path,
    found: Text,
    seen: dict[str, str],
    problems: list[Problem],
    prefix: str,
    kinds: tuple[str, ...] = KINDS,
) -> None:
    name = path.name
    shown = prefix + name

    def problem(line: int, rule: str, message: str) -> None:
        problems.append(Problem(f"{shown}:{line}" if line else shown, rule, message))

    matched = CHAPTER_FILE.match(name)
    if not matched:
        problem(0, "file-name", "file name is not NN-slug.md")
        return
    chapter = str(int(matched.group(1)))
    whole = path.read_text(encoding="utf-8")
    front = front_matter(whole)
    if front.error:
        problem(1, "front-matter", front.error)
    raw_lines = whole.splitlines(keepends=True)
    preamble: list[str] = []
    current: Node | None = None
    own: list[str] = []
    last_child: dict[str, tuple[int, ...]] = {}
    chapter_title = ""
    first = True
    ticks = ""
    fence_line = 0
    fence_kind = ""
    fence_body: list[str] = []
    span_open = span_line = span_column = 0
    awaiting_mark = False
    """Whether no line but blank ones has followed the current heading yet."""

    def close_node() -> None:
        if current is not None:
            current.text = "".join(own)

    for number, raw in enumerate(raw_lines, 1):
        if number <= front.lines:
            continue
        line = raw.rstrip("\r\n")
        if ticks:
            (own if current else preamble).append(raw)
            if re.match(rf"^\s*{ticks}`*\s*$", line):
                if fence_kind:
                    _typed_block(fence_kind, fence_body, name, fence_line, current, found, problem)
                ticks = ""
            else:
                fence_body.append(line)
            continue
        opened = FENCE_OPEN.match(line)
        if opened:
            if span_open:
                problem(
                    span_line,
                    "code-span",
                    f"a code span opened at column {span_column} is not closed in its paragraph",
                )
                span_open = 0
            awaiting_mark = False
            ticks = opened.group(1)
            info = opened.group(2).strip().split()
            fence_kind = info[0] if info and info[0] in kinds else ""
            fence_line = number
            fence_body = []
            (own if current else preamble).append(raw)
            continue
        if not line.strip() or HEADING.match(line):
            if span_open:
                problem(
                    span_line,
                    "code-span",
                    f"a code span opened at column {span_column} is not closed in its paragraph",
                )
            span_open = 0
        else:
            span_open, column = span_state(line, span_open)
            if column is not None:
                span_line, span_column = number, column + 1
        for target in LINK.findall(INLINE_CODE.sub("", line)):
            found.links.append((name, number, target))
        if not HEADING.match(line):
            if line.strip():
                if names_audience(raw_lines, number - 1):
                    _audience_mark(line, number, current if awaiting_mark else None, problem)
                awaiting_mark = False
            (own if current else preamble).append(raw)
            continue
        heading = ANCHORED.match(line)
        if not heading:
            problem(number, "heading-anchor", f"heading without a valid anchor: {line[:70]}")
            (own if current else preamble).append(raw)
            continue
        hashes, anchor, written, title = heading.groups()
        depth = len(hashes)
        if anchor != written:
            problem(number, "anchor-number", f"anchor {anchor} differs from number {written}")
        parts = anchor.split(".")
        if len(parts) != depth:
            problem(number, "depth", f"{anchor} has {len(parts)} parts but heading level {depth}")
        if parts[0] != chapter:
            problem(number, "chapter", f"{anchor} does not belong to chapter {chapter}")
        if first and anchor != chapter:
            problem(
                number,
                "first-heading",
                f'first heading must be the chapter # <a id="{chapter}"></a>',
            )
        first = False
        where = f"{shown}:{number}"
        if anchor in seen:
            problem(number, "duplicate-number", f"number {anchor} already used at {seen[anchor]}")
            (own if current else preamble).append(raw)
            continue
        seen[anchor] = where
        parent = ".".join(parts[:-1]) if depth > 1 else ""
        if depth > 1 and parent not in seen:
            problem(number, "parent", f"parent {parent} of {anchor} is missing or comes later")
        key = tuple(int(x) for x in parts)
        if parent in last_child and key <= last_child[parent]:
            problem(
                number,
                "order",
                f"{anchor} is out of order after {'.'.join(map(str, last_child[parent]))}",
            )
        last_child[parent] = key
        close_node()
        current = Node(f"{name}#{anchor}", name, anchor, depth, clean_title(title), title, number)
        own = [raw]
        awaiting_mark = True
        found.nodes.append(current)
        if depth == 1 and not chapter_title:
            chapter_title = clean_title(title)
    close_node()
    if span_open:
        problem(
            span_line,
            "code-span",
            f"a code span opened at column {span_column} is not closed in its paragraph",
        )
    if first:
        problem(0, "first-heading", "no chapter heading")
    if ticks:
        problem(fence_line, "fence", "a code fence is never closed")
    if front.text and "".join(preamble).strip():
        after = next(k for k in range(front.lines, len(raw_lines)) if raw_lines[k].strip())
        problem(
            after + 1,
            "first-heading",
            "the chapter heading must be the first line after the front matter",
        )
    found.chapters.append(
        Chapter(name, int(chapter), chapter_title, "".join(preamble), front.text, front.data)
    )


def names_audience(lines: list[str], index: int) -> bool:
    """Whether a comment opened on ``lines[index]`` names an audience, read up to its end."""
    line = INLINE_CODE.sub("", lines[index])  # a mark shown as code is not one
    start = line.find("<!--")
    if start < 0:
        return False
    text = line[start:]
    k = index
    while "-->" not in text and k + 1 < len(lines) and k - index < 20:
        k += 1
        text += "\n" + lines[k]
    return bool(AUDIENCE_START.search(text))


def _audience_mark(line: str, number: int, node: Node | None, problem: Any) -> None:
    """Read a section's audience mark into ``node``; ``None`` when it is not the first line
    under a heading, which is a problem: a mark anywhere else marks nothing."""
    if node is None:
        problem(
            number,
            "audience-mark",
            "an audience mark must be the first line under its heading",
        )
        return
    matched = AUDIENCE_MARK.match(line)
    ids = tuple(re.split(r"[,\s]+", matched.group(1).strip())) if matched else ()
    if not matched or not ids or not all(ids):
        problem(
            number,
            "audience-mark",
            "an audience mark is one line: <!-- audience: id[, id...] -->",
        )
        node.mark = ()  # broken: open to nobody until it is fixed
        return
    node.mark = ids


def _typed_block(
    kind: str,
    body: list[str],
    name: str,
    line: int,
    current: Node | None,
    found: Text,
    problem: Any,
) -> None:
    if current is None:
        problem(line, "block-location", f"{kind} block comes before the chapter heading")
        return
    text = "\n".join(body)
    try:
        data = yaml.safe_load(text) if text.strip() else None
    except (yaml.YAMLError, ValueError) as exc:  # ValueError: a date like 2025-13-15
        problem(line, "block-yaml", f"{kind} block is not valid YAML: {_yaml_reason(exc)}")
        return
    if not isinstance(data, dict):
        problem(line, "block-yaml", f"{kind} block is not a YAML mapping")
        return
    if kind in KNOWLEDGE_KINDS:
        data = plain(data)  # YAML reads a date as one: a block's data is JSON
    found.blocks.append(Block(kind, name, line, current.locator, data, text))


def plain(value: Any) -> Any:
    """``value`` with every date YAML read made its ISO text."""
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def _yaml_reason(exc: Exception) -> str:
    return " ".join(str(exc).split())


def folder_id(name: str) -> str:
    """A folder's name made a book id: ``Intro_Course`` -> ``intro-course``; ``book`` when
    nothing of it is left."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-") or "book"


def read_meta(book: Path, problems: list[Problem]) -> Meta:
    """``book.toml``. Without a valid ``id`` (none, or one reported as not a book id) the id
    is the book folder's name made a book id (:func:`folder_id`): it names files under the
    build's output folder, so it is never anything else."""
    target = book / META_FILE
    folder = folder_id(book.resolve().name)  # "." has no name of its own
    fallback = Meta(folder, folder.replace("-", " ").title(), "en")
    if not target.is_file():
        return fallback
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        problems.append(Problem(META_FILE, "book-toml", f"not valid TOML: {exc}"))
        return fallback
    known = {
        "id",
        "title",
        "language",
        "version",
        "levels",
        "description",
        "author",
        TRANSLATIONS,
        AUDIENCES,
        ENTITY_TYPES,
        BLOCK_FIELDS,
        BLOCK_TYPES,
        EXERCISE_TYPES,
        RETIRED,
        REQUIRE,
        SPOKEN_TABLE,
        SHAPES,
        SKILLS,
    }
    for key in sorted(set(data) - known):
        problems.append(Problem(META_FILE, "book-toml", f"unknown key {key!r}"))
    values: dict[str, str] = {}
    for key in ("id", "title", "language", "version", "description", "author"):
        value = data.get(key, "")
        if not isinstance(value, str):
            problems.append(Problem(META_FILE, "book-toml", f"{key} must be text"))
            value = ""
        values[key] = value.strip()
        if key in ("id", "title", "language") and not values[key]:
            problems.append(Problem(META_FILE, "book-toml", f"{key} is required"))
    if values["id"] and not BOOK_ID.match(values["id"]):
        problems.append(
            Problem(
                META_FILE,
                "book-toml",
                f"id {values['id']!r} is not lowercase letters, digits and -",
            )
        )
        values["id"] = ""  # reported, never used: the id names files under --out
    levels, level_texts = _declared_levels(data, problems)
    if len(set(levels)) != len(levels):
        problems.append(Problem(META_FILE, "book-toml", "levels repeats a level"))
    translations = _declared_translations(data, values["language"], problems)
    audiences = _declared_audiences(data, problems)
    shapes = _declared_shapes(data, problems)
    shape_ids = frozenset(s.id for s in shapes)
    entity_types = _declared_entity_types(data, problems, shape_ids)
    block_fields = _declared_block_fields(data, problems, shape_ids)
    block_types = _declared_block_types(data, problems, shape_ids)
    exercise_types = _declared_exercise_types(data, problems, shape_ids)
    every = {n for d in block_fields if d.kind == "exercise" for n in d.fields}
    for typed in exercise_types:
        for name in sorted(every & set(typed.fields)):
            problems.append(
                Problem(
                    META_FILE,
                    "book-toml",
                    f"{EXERCISE_TYPES} {typed.id!r}: field {name!r} is already one "
                    "[[block_fields]] gives every exercise",
                )
            )
    retired = data.get(RETIRED, [])
    if not isinstance(retired, list) or not all(isinstance(r, str) and r for r in retired):
        problems.append(Problem(META_FILE, "book-toml", f"{RETIRED} must be a list of ids"))
        retired = []
    require_sources = _declared_require(data, problems)
    spoken_lang, spoken_mention, spoken_untranslated = _declared_spoken(
        data, KINDS + tuple(t.id for t in block_types), problems
    )
    return Meta(
        values["id"] or fallback.id,
        values["title"] or fallback.title,
        values["language"] or fallback.language,
        values["version"],
        tuple(levels),
        values["description"],
        values["author"],
        declared=True,
        translations=translations,
        audiences=audiences,
        audience_table=AUDIENCES in data,
        entity_types=entity_types,
        block_fields=block_fields,
        block_types=block_types,
        exercise_types=exercise_types,
        shapes=shapes,
        level_texts=level_texts,
        retired=tuple(retired),
        require_sources=require_sources,
        require_spoken=_required_spoken(data),
        require_hint=_required_hint(data),
        spoken_lang=spoken_lang,
        spoken_mention=spoken_mention,
        spoken_untranslated=spoken_untranslated,
        spoken_terms=_declared_terms(data, problems),
        skills=_declared_skills(data, problems),
    )


def _declared_levels(
    data: dict[str, Any], problems: list[Problem]
) -> tuple[list[str], tuple[Level, ...]]:
    """``levels``: each a level id, or a ``[[levels]]`` table of ``id`` and optional
    ``title``, ``objective`` and ``description``. Returns every id, and the tables."""
    levels = data.get("levels", [])
    if not isinstance(levels, list):
        problems.append(Problem(META_FILE, "book-toml", "levels must be a list"))
        return [], ()
    ids: list[str] = []
    found: list[Level] = []
    for item in levels:
        if isinstance(item, str) and item:
            ids.append(item)
            continue
        if not isinstance(item, dict):
            problems.append(
                Problem(META_FILE, "book-toml", "a level is text or a table with an id")
            )
            continue
        ident = item.get("id")
        if not (isinstance(ident, str) and ident):
            problems.append(Problem(META_FILE, "book-toml", "a [[levels]] table needs an id"))
            continue
        for key in sorted(set(item) - {"id", *LEVEL_TEXTS}):
            problems.append(
                Problem(META_FILE, "book-toml", f"levels {ident!r}: unknown key {key!r}")
            )
        texts: dict[str, str] = {}
        for key in LEVEL_TEXTS:
            value = item.get(key, "")
            if not isinstance(value, str):
                problems.append(
                    Problem(META_FILE, "book-toml", f"levels {ident!r}: {key} must be text")
                )
                value = ""
            texts[key] = value.strip()
        ids.append(ident)
        found.append(Level(ident, **texts))
    return ids, tuple(found)


def read_levels(
    folder: Path, prefix: str, problems: list[Problem]
) -> dict[str, dict[str, str]] | None:
    """A translation's ``levels.toml``: ``{level id: {text name: text}}``, ``None`` when it is
    absent. Its shape is checked here; whether it matches the book's levels, in ``check``."""
    target = folder / LEVELS_FILE
    if not target.is_file():
        return None
    where = prefix + LEVELS_FILE
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        problems.append(Problem(where, "translation", f"not valid TOML: {exc}"))
        return {}
    found: dict[str, dict[str, str]] = {}
    for ident, texts in data.items():
        if not isinstance(texts, dict) or not all(
            isinstance(v, str) and v.strip() for v in texts.values()
        ):
            problems.append(
                Problem(where, "translation", f"[{ident}] must be a table of non-empty text")
            )
            continue
        found[ident] = {k: v.strip() for k, v in texts.items()}
    return found


def _declared_spoken(
    data: dict[str, Any], kinds: tuple[str, ...], problems: list[Problem]
) -> tuple[tuple[tuple[str, str], ...], str, bool]:
    """``[spoken]``: ``lang``, a table of kind = language tag (a kind the book cannot hold,
    or a tag that is not one, is refused), and ``mention``, ``emphasis`` or absent."""
    table = data.get(SPOKEN_TABLE, {})

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    if not isinstance(table, dict):
        bad(f"{SPOKEN_TABLE} must be a [{SPOKEN_TABLE}] table")
        return (), "", False
    for key in sorted(set(table) - {"lang", MENTION, UNTRANSLATED, TERMS}):
        bad(f"unknown key {SPOKEN_TABLE}.{key!r}")
    mention = table.get(MENTION, "")
    if mention not in ("", "emphasis"):
        bad(f'{SPOKEN_TABLE}.{MENTION} must be "emphasis", not {mention!r}')
        mention = ""
    untranslated = table.get(UNTRANSLATED, False)
    if not isinstance(untranslated, bool):
        bad(f"{SPOKEN_TABLE}.{UNTRANSLATED} must be true or false, not {untranslated!r}")
        untranslated = False
    langs = table.get("lang", {})
    if not isinstance(langs, dict):
        bad(f"{SPOKEN_TABLE}.lang must be a table of kind = language")
        return (), str(mention), untranslated
    found: list[tuple[str, str]] = []
    for kind, lang in langs.items():
        if kind not in kinds:
            bad(f"{SPOKEN_TABLE}.lang: {kind!r} is not a kind of block this book may hold")
        elif not (isinstance(lang, str) and LANG_TAG.match(lang)):
            bad(f"{SPOKEN_TABLE}.lang.{kind}: {lang!r} is not a language tag (en, es, en-GB)")
        else:
            found.append((kind, lang))
    return tuple(found), str(mention), untranslated


def _declared_terms(data: dict[str, Any], problems: list[Problem]) -> tuple[tuple[str, str], ...]:
    """``[spoken] terms``: a table of language tag = list of the exact words read in it; a
    term in two languages is refused, since one text has one voice."""
    table = data.get(SPOKEN_TABLE, {})
    terms = table.get(TERMS, {}) if isinstance(table, dict) else {}
    where = f"{SPOKEN_TABLE}.{TERMS}"

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    if not isinstance(terms, dict):
        bad(f"{where} must be a table of language = list of words")
        return ()
    found: dict[str, str] = {}
    for lang, words in terms.items():
        if not LANG_TAG.match(lang):
            bad(f"{where}: {lang!r} is not a language tag (en, es, en-GB)")
        elif not isinstance(words, list) or not all(
            isinstance(w, str) and w.strip() and w == w.strip() for w in words
        ):
            bad(f"{where}.{lang} must be a list of non-empty text, without spaces around it")
        else:
            for w in words:
                if found.setdefault(w, lang) != lang:
                    bad(f"{where}: {w!r} is in both {found[w]} and {lang}")
    return tuple((lang, w) for w, lang in found.items())


def span_of(m: re.Match[str]) -> tuple[str | None, bool, str]:
    """A span's language (``None``: the text's own), whether it is a mention, and what is
    wrong with it (``""``: nothing)."""
    attrs = dict(SPAN_ATTR.findall(m.group(1)))
    lang, kind = attrs.get("lang"), attrs.get("class")
    if set(attrs) - {"lang", "class"} or (kind is not None and kind != MENTION):
        return (
            lang,
            False,
            ('a span other than <span lang="xx">, <span class="mention"> or both, on one line'),
        )
    if lang is not None and not LANG_TAG.match(lang):
        return None, kind == MENTION, f"span lang {lang!r} is not a language tag (en, es, en-GB)"
    return lang, kind == MENTION, ""


def lang_span_problems(line: str) -> list[str]:
    """How a line of prose misuses spans: a tag that is not a language, a span not closed on
    its line, one inside another, or a ``<span>`` that is neither a language nor a mention."""
    found: list[str] = []
    for m in LANG_SPAN.finditer(line):
        problem = span_of(m)[2]
        if problem:
            found.append(problem)
        if SPAN_TAG.search(m.group(2)):
            found.append("a span inside another")
    if SPAN_TAG.search(LANG_SPAN.sub("", line)) and not found:
        found.append(
            'a span other than <span lang="xx">, <span class="mention"> or both, on one line'
        )
    return found


def span_langs(text: str) -> list[str]:
    """The language of each span in ``text``, in order, outside code."""
    return [
        lang
        for line, fenced in fenced_lines(text)
        if not fenced
        for m in LANG_SPAN.finditer(INLINE_CODE.sub("", line))
        if (lang := span_of(m)[0]) is not None
    ]


def _required_hint(data: dict[str, Any]) -> bool:
    table = data.get(REQUIRE, {})
    return not (isinstance(table, dict) and table.get("hint") is False)


def _required_spoken(data: dict[str, Any]) -> bool:
    table = data.get(REQUIRE, {})
    return isinstance(table, dict) and table.get("spoken") is True


def _declared_require(data: dict[str, Any], problems: list[Problem]) -> str:
    """``[require]``: what a book asks ``check`` to demand of it beyond v1. Today only
    ``sources``; absent, everything is ``off``."""
    table = data.get(REQUIRE, {})
    if not isinstance(table, dict):
        problems.append(Problem(META_FILE, "book-toml", f"{REQUIRE} must be a [{REQUIRE}] table"))
        return "off"
    for key in sorted(set(table) - {"sources", "spoken", "hint"}):
        problems.append(Problem(META_FILE, "book-toml", f"unknown key {REQUIRE}.{key!r}"))
    for key in ("spoken", "hint"):
        if not isinstance(table.get(key, False), bool):
            problems.append(
                Problem(META_FILE, "book-toml", f"{REQUIRE}.{key} must be true or false")
            )
    mode = table.get("sources", "off")
    if mode not in SOURCES_MODES:
        problems.append(
            Problem(
                META_FILE,
                "book-toml",
                f"{REQUIRE}.sources must be one of {', '.join(SOURCES_MODES)}, not {mode!r}",
            )
        )
        return "off"
    return str(mode)


def _extras(free: tuple[str, ...], only: tuple[str, ...]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    if free:
        found["free_code"] = list(free)
    if only:
        found["translation_only"] = list(only)
    return found


def _field_lists(
    where: str,
    item: dict[str, Any],
    kept: dict[str, str],
    required: tuple[str, ...],
    shown: tuple[str, ...],
    bad: Any,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """A declaration's ``free_code`` (of its translated fields) and ``translation_only``
    (optional text or list fields), each checked."""

    def names(key: str) -> list[str]:
        value = item.get(key, [])
        if not isinstance(value, list) or not all(isinstance(n, str) for n in value):
            bad(f"{where}: {key} must be a list of field names")
            return []
        return value

    free = []
    for name in names("free_code"):
        if name in shown:
            free.append(name)
        else:
            bad(f"{where}: free_code {name!r} is not one of its translatable fields")
    only = []
    for name in names("translation_only"):
        if kept.get(name) not in ("text", "list") and shaped(kept.get(name, "")) is None:
            bad(f"{where}: translation_only {name!r} is not a declared text, list or shaped field")
        elif name in required:
            bad(f'{where}: translation_only {name!r} must be optional ("{name}?")')
        else:
            only.append(name)
    return tuple(free), tuple(only)


def shaped(spec: str) -> str | None:
    """The shape a field type names (``shape:x`` or ``list:x``), else ``None``."""
    kind, _, name = spec.partition(":")
    return name if kind in ("shape", "list") and name else None


def _field_type_problem(spec: Any, shapes: frozenset[str] | None) -> str:
    """Why ``spec`` is not a declared field's type; ``shapes`` the ids a field may name,
    ``None`` inside a shape (which holds no shape)."""
    from bookkit.knowledge import attr_type_problem

    if not isinstance(spec, str):
        return "must be text"
    if spec in FIELD_TYPES:
        return ""
    if spec.startswith("enum:"):
        return attr_type_problem(spec)
    name = shaped(spec)
    if name is not None:
        if shapes is None:
            return "is a shape: a shape holds no shape (one level deep)"
        return "" if name in shapes else f"names no declared shape {name!r} ([[{SHAPES}]])"
    return f"is not one of {', '.join(FIELD_TYPES)}, enum:..., shape:<id>, list:<id>"


def _typed_fields(
    where: str,
    fields: dict[str, Any],
    translatable: Any,
    own: set[str] | frozenset[str],
    bad: Any,
    shapes: frozenset[str] | None = frozenset(),
) -> tuple[dict[str, str], tuple[str, ...], tuple[str, ...]]:
    """A declaration's ``fields`` (``name = type``, ``"name?"`` when optional) and its
    ``translatable``: the types kept, the required names and the translated ones. A field
    may hold a declared shape (``shapes``), but not inside a shape (``None``)."""

    kept: dict[str, str] = {}
    required: list[str] = []
    for key, spec in fields.items():
        name = key[:-1] if key.endswith("?") else key
        if not FIELD_NAME.match(name):
            bad(f"{where}: field {key!r} is not lowercase letters, digits and _")
            continue
        if name in own:
            bad(f"{where}: field {name!r} is already one of the kind's own")
            continue
        if name in kept:
            bad(f"{where}: field {name!r} is declared twice")
            continue
        problem = _field_type_problem(spec, shapes)
        if problem:
            bad(f"{where}: fields.{name} {problem}")
            continue
        kept[name] = spec
        if not key.endswith("?"):
            required.append(name)
    if not isinstance(translatable, list) or not all(isinstance(n, str) for n in translatable):
        bad(f"{where}: translatable must be a list of field names")
        translatable = []

    def translated(name: str) -> bool:
        spec = kept.get(name, "")
        return spec in ("text", "list") or shaped(spec) is not None

    for name in translatable:
        if not translated(name):
            bad(f"{where}: translatable {name!r} is not a declared text, list or shape field")
    return kept, tuple(required), tuple(n for n in translatable if translated(n))


@dataclass(frozen=True)
class Shape:
    """An object a declared field may hold: ``[[shapes]]`` id, its fields (text, number,
    bool, list or enum, never another shape) and those a translation translates."""

    id: str
    fields: dict[str, str] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    translatable: tuple[str, ...] = ()
    free_code: tuple[str, ...] = ()
    """Translated fields whose code spans a translation may drop or add (a gloss that must
    not give the answer away); in every other one it keeps the book's."""
    translation_only: tuple[str, ...] = ()
    """Fields only a translation has (a note the book's language needs not)."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "fields": dict(self.fields),
            "required": list(self.required),
            "translatable": list(self.translatable),
            **_extras(self.free_code, self.translation_only),
        }


def _declared_shapes(data: dict[str, Any], problems: list[Problem]) -> tuple[Shape, ...]:
    """``[[shapes]]``: ``id``, ``fields`` and ``translatable``, as in ``[[block_fields]]``,
    one level deep."""

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    table = data.get(SHAPES, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        bad(f"{SHAPES} must be [[{SHAPES}]] tables")
        return ()
    found: list[Shape] = []
    for item in table:
        ident, fields = item.get("id"), item.get("fields", {})
        where = f"{SHAPES} {ident!r}"
        for key in sorted(set(item) - {"id", "fields", "translatable", *FIELD_LISTS}):
            bad(f"{where}: unknown key {key!r}")
        if not (isinstance(ident, str) and AUDIENCE_ID.match(ident)):
            bad(f"{where}: id must be lowercase letters, digits and -")
            continue
        if any(s.id == ident for s in found):
            bad(f"{where}: declared twice")
            continue
        if not isinstance(fields, dict) or not fields:
            bad(f"{where}: fields must be a table of name = type")
            continue
        kept, required, shown = _typed_fields(
            where, fields, item.get("translatable", []), frozenset(), bad, None
        )
        found.append(
            Shape(
                ident, kept, required, shown, *_field_lists(where, item, kept, required, shown, bad)
            )
        )
    return tuple(found)


def _declared_block_types(
    data: dict[str, Any], problems: list[Problem], shapes: frozenset[str] = frozenset()
) -> tuple[BlockType, ...]:
    """``[[block_types]]``: ``id`` (a kind no built-in one is), ``title``, ``fields`` and
    ``translatable``, as in ``[[block_fields]]``; every block of it has an ``id`` and may
    have an ``audience``."""

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    table = data.get(BLOCK_TYPES, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        bad(f"{BLOCK_TYPES} must be [[{BLOCK_TYPES}]] tables")
        return ()
    found: list[BlockType] = []
    for item in table:
        ident, title, fields = item.get("id"), item.get("title", ""), item.get("fields", {})
        where = f"{BLOCK_TYPES} {ident!r}"
        for key in sorted(set(item) - {"id", "title", "fields", "translatable", *FIELD_LISTS}):
            bad(f"{where}: unknown key {key!r}")
        if not (isinstance(ident, str) and AUDIENCE_ID.match(ident)):
            bad(f"{where}: id must be lowercase letters, digits and -")
            continue
        if ident in (*KINDS, SPOKEN):
            bad(f"{where}: {ident} is a kind of its own already")
            continue
        if any(t.id == ident for t in found):
            bad(f"{where}: declared twice")
            continue
        if not isinstance(title, str):
            bad(f"{where}: title must be text")
            title = ""
        if not isinstance(fields, dict) or not fields:
            bad(f"{where}: fields must be a table of name = type")
            continue
        kept, required, shown = _typed_fields(
            where, fields, item.get("translatable", []), {"id", "audience"}, bad, shapes
        )
        found.append(
            BlockType(
                ident,
                title.strip(),
                kept,
                required,
                shown,
                *_field_lists(where, item, kept, required, shown, bad),
            )
        )
    return tuple(found)


def _declared_exercise_types(
    data: dict[str, Any], problems: list[Problem], shapes: frozenset[str] = frozenset()
) -> tuple[ExerciseType, ...]:
    """``[[exercise_types]]``: ``id`` (not a built-in type), ``answer`` (``text``, the
    default, ``list`` or ``any``), ``hint`` and ``fields`` and ``translatable``, as in
    ``[[block_fields]]``, which only its exercises have."""

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    from bookkit.rules import FIELDS

    table = data.get(EXERCISE_TYPES, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        bad(f"{EXERCISE_TYPES} must be [[{EXERCISE_TYPES}]] tables")
        return ()
    exercise_own = FIELDS["exercise"][0] | FIELDS["exercise"][1]
    found: list[ExerciseType] = []
    for item in table:
        ident, answer = item.get("id"), item.get("answer", "text")
        hint = item.get("hint", True)
        where = f"{EXERCISE_TYPES} {ident!r}"
        for key in sorted(
            set(item) - {"id", "answer", "hint", "fields", "translatable", *FIELD_LISTS}
        ):
            bad(f"{where}: unknown key {key!r}")
        if not (isinstance(ident, str) and AUDIENCE_ID.match(ident)):
            bad(f"{where}: id must be lowercase letters, digits and -")
            continue
        if ident in BUILT_IN_EXERCISES:
            bad(f"{where}: {ident} is a built-in type")
            continue
        if any(t.id == ident for t in found):
            bad(f"{where}: declared twice")
            continue
        if answer not in ANSWERS:
            bad(f"{where}: answer must be one of {', '.join(ANSWERS)}")
            continue
        if not isinstance(hint, bool):
            bad(f"{where}: hint must be true or false")
            hint = True
        fields = item.get("fields", {})
        if not isinstance(fields, dict):
            bad(f"{where}: fields must be a table of name = type")
            fields = {}
        kept, required, shown = (
            _typed_fields(where, fields, item.get("translatable", []), exercise_own, bad, shapes)
            if fields or "translatable" in item
            else ({}, (), ())
        )
        found.append(
            ExerciseType(
                ident,
                answer,
                hint,
                kept,
                required,
                shown,
                *_field_lists(where, item, kept, required, shown, bad),
            )
        )
    return tuple(found)


def _declared_block_fields(
    data: dict[str, Any], problems: list[Problem], shapes: frozenset[str] = frozenset()
) -> tuple[DeclaredFields, ...]:
    """``[[block_fields]]``: ``kind``, ``fields`` (``name = type``, ``"name?" = type`` when
    optional) and ``translatable``. A field may not be one the kind already has."""
    from bookkit.rules import FIELDS

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", message))

    table = data.get(BLOCK_FIELDS, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        bad(f"{BLOCK_FIELDS} must be [[{BLOCK_FIELDS}]] tables")
        return ()
    found: list[DeclaredFields] = []
    for item in table:
        kind, fields, translatable = (
            item.get("kind"),
            item.get("fields", {}),
            item.get("translatable", []),
        )
        where = f"{BLOCK_FIELDS} {kind!r}"
        for key in sorted(set(item) - {"kind", "fields", "translatable", *FIELD_LISTS}):
            bad(f"{where}: unknown key {key!r}")
        if kind not in FIELDS or kind == "entity":
            choices = ", ".join(k for k in FIELDS if k != "entity")
            bad(f"{where}: kind must be one of {choices} (an entity's are its type's attrs)")
            continue
        if any(d.kind == kind for d in found):
            bad(f"{where}: declared twice")
            continue
        if not isinstance(fields, dict) or not fields:
            bad(f"{where}: fields must be a table of name = type")
            continue
        own = FIELDS[kind][0] | FIELDS[kind][1] | {"id"}
        kept, required, shown = _typed_fields(where, fields, translatable, own, bad, shapes)
        found.append(
            DeclaredFields(
                kind, kept, required, shown, *_field_lists(where, item, kept, required, shown, bad)
            )
        )
    return tuple(found)


def _declared_entity_types(
    data: dict[str, Any], problems: list[Problem], shapes: frozenset[str] = frozenset()
) -> tuple[EntityType, ...]:
    """``[[entity_types]]``: ``id``, ``title``, ``attrs`` (each a type: text, number, date,
    list, bool, enum:..., ref:<type>, shape:<id>, list:<id>), and ``translatable``,
    ``free_code`` and ``translation_only`` of its attributes."""
    from bookkit.knowledge import attr_type_problem

    table = data.get(ENTITY_TYPES, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        problems.append(
            Problem(META_FILE, "book-toml", f"{ENTITY_TYPES} must be [[{ENTITY_TYPES}]] tables")
        )
        return ()
    found: list[EntityType] = []
    for item in table:
        ident, title, attrs = item.get("id"), item.get("title", ""), item.get("attrs", {})
        where = f"{ENTITY_TYPES} {ident!r}"
        for key in sorted(set(item) - {"id", "title", "attrs", "translatable", *FIELD_LISTS}):
            problems.append(Problem(META_FILE, "book-toml", f"{where}: unknown key {key!r}"))
        if not (isinstance(ident, str) and AUDIENCE_ID.match(ident)):
            problems.append(
                Problem(
                    META_FILE, "book-toml", f"{where}: id must be lowercase letters, digits and -"
                )
            )
            continue
        if any(t.id == ident for t in found):
            problems.append(Problem(META_FILE, "book-toml", f"{where}: declared twice"))
            continue
        if not isinstance(title, str):
            problems.append(Problem(META_FILE, "book-toml", f"{where}: title must be text"))
            title = ""
        if not isinstance(attrs, dict):
            problems.append(Problem(META_FILE, "book-toml", f"{where}: attrs must be a table"))
            attrs = {}
        kept: dict[str, str] = {}
        for name, spec in attrs.items():
            problem = (
                _field_type_problem(spec, shapes)
                if spec == "bool" or (isinstance(spec, str) and shaped(spec) is not None)
                else attr_type_problem(spec)
            )
            if problem:
                problems.append(Problem(META_FILE, "book-toml", f"{where}: attrs.{name} {problem}"))
            else:
                kept[name] = spec

        def bad(message: str) -> None:
            problems.append(Problem(META_FILE, "book-toml", message))

        translatable = item.get("translatable", [])
        if not isinstance(translatable, list) or not all(isinstance(n, str) for n in translatable):
            bad(f"{where}: translatable must be a list of attribute names")
            translatable = []
        shown = []
        for name in translatable:
            spec = kept.get(name, "")
            if spec in ("text", "list") or shaped(spec) is not None:
                shown.append(name)
            else:
                bad(f"{where}: translatable {name!r} is not a text, list or shaped attribute")
        found.append(
            EntityType(
                ident,
                title.strip(),
                kept,
                tuple(shown),
                *_field_lists(where, item, kept, (), tuple(shown), bad),
            )
        )
    names = {t.id for t in found}
    for kind in found:
        for name, spec in kind.attrs.items():
            if spec.startswith("ref:") and spec[4:] not in names:
                problems.append(
                    Problem(
                        META_FILE,
                        "book-toml",
                        f"{ENTITY_TYPES} {kind.id!r}: attrs.{name} refers to no declared "
                        f"type {spec[4:]!r}",
                    )
                )
    return tuple(found)


def _declared_audiences(data: dict[str, Any], problems: list[Problem]) -> tuple[Audience, ...]:
    """``[[audiences]]``: each with an ``id``, a ``title``, an optional ``description`` and
    ``includes``, a list of audiences declared before it (so there is never a cycle)."""
    table = data.get(AUDIENCES, [])

    def bad(message: str) -> None:
        problems.append(Problem(META_FILE, "book-toml", f"audiences: {message}"))

    if not isinstance(table, list) or not all(isinstance(a, dict) for a in table):
        bad('must be [[audiences]] tables: id = "client", title = "..."')
        return ()
    found: list[Audience] = []
    for entry in table:
        for key in sorted(set(entry) - {"id", "title", "description", "includes"}):
            bad(f"unknown key {key!r}")
        ident, title = entry.get("id"), entry.get("title")
        description, includes = entry.get("description", ""), entry.get("includes", [])
        if not isinstance(ident, str) or not AUDIENCE_ID.match(ident):
            bad(f"id {ident!r} is not lowercase letters, digits and -, starting with a letter")
            continue
        if any(a.id == ident for a in found):
            bad(f"{ident} is declared twice")
            continue
        if not isinstance(title, str) or not title.strip():
            bad(f"{ident}: title is required text")
            title = ident
        if not isinstance(description, str):
            bad(f"{ident}: description must be text")
            description = ""
        if not isinstance(includes, list) or not all(isinstance(i, str) for i in includes):
            bad(f"{ident}: includes must be a list of audience ids")
            includes = []
        earlier = {a.id for a in found}
        for other in includes:
            if other not in earlier:
                bad(f"{ident}: includes {other!r}, which is not an audience declared before it")
        found.append(
            Audience(
                ident,
                title.strip(),
                description.strip(),
                tuple(i for i in dict.fromkeys(includes) if i in earlier),
            )
        )
    return tuple(found)


def _declared_skills(data: dict[str, Any], problems: list[Problem]) -> tuple[SkillDeclaration, ...]:
    """``[[skills]]``: each table's keys read as written, text where text is expected (a
    value of another type is a problem, and read as absent); the rules of what they say are
    :func:`bookkit.skill.problems`."""
    table = data.get(SKILLS, [])
    if not isinstance(table, list) or not all(isinstance(t, dict) for t in table):
        problems.append(
            Problem(META_FILE, "skill-field", 'skills must be [[skills]] tables: name = "..."')
        )
        return ()
    found: list[SkillDeclaration] = []
    for index, entry in enumerate(table, 1):
        where = f"{META_FILE} [[{SKILLS}]] {entry.get('name') or f'#{index}'}"
        for key in sorted(set(entry) - set(SKILL_KEYS)):
            problems.append(Problem(where, "skill-field", f"unknown key {key!r}"))
        values: dict[str, str] = {}
        for key in ("name", "description", "not_for", "root"):
            value = entry.get(key, "")
            if not isinstance(value, str):
                problems.append(Problem(where, "skill-field", f"{key} must be text"))
                value = ""
            values[key] = value
        references = entry.get("references", [])
        if not isinstance(references, list) or not all(isinstance(r, str) for r in references):
            problems.append(Problem(where, "skill-field", "references must be a list of locators"))
            references = []
        audience = entry.get("audience")
        if audience is not None and not isinstance(audience, str):
            problems.append(Problem(where, "skill-field", "audience must be an audience id"))
            audience = None
        found.append(
            SkillDeclaration(
                index,
                values["name"],
                values["description"],
                values["not_for"],
                values["root"],
                tuple(references),
                audience,
            )
        )
    return tuple(found)


def _declared_translations(
    data: dict[str, Any], language: str, problems: list[Problem]
) -> tuple[tuple[str, str], ...] | None:
    """``[translations]``: each language code to its folder, a relative path inside the book."""
    if TRANSLATIONS not in data:
        return None
    table = data[TRANSLATIONS]
    if not isinstance(table, dict):
        problems.append(
            Problem(META_FILE, "book-toml", 'translations must be a table: es = "translations/es"')
        )
        return ()
    found: list[tuple[str, str]] = []
    for lang, folder in sorted(table.items()):
        if not LANGUAGE.match(lang):
            problems.append(
                Problem(META_FILE, "book-toml", f"translations: {lang!r} is not a language code")
            )
            continue
        if lang == language:
            problems.append(
                Problem(META_FILE, "book-toml", f"translations: {lang} is the book's own language")
            )
            continue
        parts = Path(folder).parts if isinstance(folder, str) else ()
        if not parts or Path(folder).is_absolute() or ".." in parts:
            problems.append(
                Problem(
                    META_FILE,
                    "book-toml",
                    f"translations: {lang} must name a folder inside the book, "
                    f'e.g. "translations/{lang}"',
                )
            )
            continue
        where = Path(folder).as_posix().rstrip("/")
        if any(where == seen for _, seen in found):
            problems.append(
                Problem(META_FILE, "book-toml", f"translations: {lang} shares its folder {where}")
            )
            continue
        found.append((lang, where))
    return tuple(found)


def read_concepts(book: Path, problems: list[Problem]) -> list[Concept]:
    """``concept-map.json``: ``{id: [locator, ...]}`` or ``{id: {title, level, sections}}``.

    The list form is the one books written before format v1 carry; both may be mixed.
    """
    target = book / CONCEPT_MAP
    if not target.is_file():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        problems.append(Problem(CONCEPT_MAP, "concept-map", f"invalid JSON: {exc}"))
        return []
    if not isinstance(data, dict):
        problems.append(Problem(CONCEPT_MAP, "concept-map", "must be an object of concepts"))
        return []
    found: list[Concept] = []
    for concept, value in data.items():
        title = level = ""
        if isinstance(value, dict):
            extra = sorted(set(value) - {"title", "level", "sections"})
            if extra:
                problems.append(
                    Problem(CONCEPT_MAP, "concept-map", f"{concept} has unknown keys {extra}")
                )
            title = value.get("title", "")
            level = value.get("level", "")
            if not isinstance(title, str) or not isinstance(level, str):
                problems.append(
                    Problem(CONCEPT_MAP, "concept-map", f"{concept}: title and level must be text")
                )
                title = level = ""
            sections = value.get("sections")
        else:
            sections = value
        if not isinstance(sections, list) or not sections:
            problems.append(Problem(CONCEPT_MAP, "concept-map", f"{concept} maps to no locator"))
            sections = []
        found.append(Concept(concept, title, level, [str(s) for s in sections]))
    return found


def read_concept_titles(
    folder: Path, prefix: str, problems: list[Problem]
) -> dict[str, str] | None:
    """A translation's ``concepts.json``: ``{concept id: title}``, ``None`` when it is
    absent. Its shape is checked here; whether each id is a titled concept, in ``check``."""
    target = folder / CONCEPT_TITLES
    if not target.is_file():
        return None
    where = prefix + CONCEPT_TITLES
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        problems.append(Problem(where, "translation", f"invalid JSON: {exc}"))
        return {}
    if not isinstance(data, dict):
        problems.append(Problem(where, "translation", "must be an object of concept titles"))
        return {}
    found: dict[str, str] = {}
    for ident, title in data.items():
        if not isinstance(title, str) or not title.strip():
            problems.append(Problem(where, "translation", f"{ident}: title must be non-empty text"))
            continue
        found[ident] = title.strip()
    return found


def read_hints(book: Path, problems: list[Problem]) -> dict[str, dict[str, str]]:
    folder = book / "hints"
    found: dict[str, dict[str, str]] = {}
    for target in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        shown = f"hints/{target.name}"
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(Problem(shown, "hints", f"invalid JSON: {exc}"))
            continue
        if not isinstance(data, dict):
            problems.append(Problem(shown, "hints", "must be an object of locators"))
            continue
        for key, value in data.items():
            if not isinstance(value, str) or not value.strip():
                problems.append(Problem(shown, "hints", f"{key} has no text"))
        found[target.stem] = {k: v for k, v in data.items() if isinstance(v, str)}
    return found


def read_contents(book: Path, problems: list[Problem] | None = None) -> list[str] | None:
    """The locators ``00-contents.md`` links to, in order, after its front matter (a
    malformed one is a problem)."""
    target = book / CONTENTS
    if not target.is_file():
        return None
    text = target.read_text(encoding="utf-8")
    front = front_matter(text)
    if front.error and problems is not None:
        problems.append(Problem(f"{CONTENTS}:1", "front-matter", front.error))
    return re.findall(r"\]\((\d\d-[a-z0-9-]+\.md#[\d.]+)\)", text[len(front.text) :])


def _inherit(book: Text, translated: Text, meta: Meta) -> None:
    """A translated block leaves out the fields the book declares and does not translate:
    it has the book's (same locator, kind and id). One it writes anyway, ``check`` compares."""
    known = {(b.locator, b.kind, b.id): b for b in book.blocks}
    for block in translated.blocks:
        source = known.get((block.locator, block.kind, block.id))
        typed = next(
            (
                t
                for t in meta.entity_types
                if block.kind == "entity" and t.id == block.data.get("type")
            ),
            None,
        )
        if (
            source is not None
            and typed is not None
            and (typed.translatable or typed.translation_only)
        ):
            mine, theirs = source.data.get("attrs"), block.data.get("attrs")
            if isinstance(mine, dict) and (theirs is None or isinstance(theirs, dict)):
                inherited = dict(theirs or {})
                for name, value in mine.items():
                    if name not in typed.translatable and name not in inherited:
                        inherited[name] = value
                block.data["attrs"] = inherited
            continue
        shape = meta.shape_of(block.kind, source.data if source is not None else {})
        if source is None or shape is None:
            continue
        for name in shape.fields:
            if name not in shape.translatable and name in source.data and name not in block.data:
                block.data[name] = source.data[name]


def read(book: Path) -> Book:
    """Everything in ``book``, and every problem met while reading it."""
    problems: list[Problem] = []
    meta = read_meta(book, problems)
    text = read_text(book, problems, kinds=meta.kinds)
    translations: dict[str, Text] = {}
    folder = book / TRANSLATIONS
    present = sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []
    folders: dict[str, str] = {}
    declared = meta.translations
    if declared is None:
        declared = tuple((lang, f"{TRANSLATIONS}/{lang}") for lang in present)
    else:
        named = {where for _, where in declared}
        for lang in present:
            if f"{TRANSLATIONS}/{lang}" not in named:
                problems.append(
                    Problem(
                        f"{TRANSLATIONS}/{lang}/",
                        "translation",
                        f"not declared in {META_FILE} ([translations] {lang} = "
                        f'"{TRANSLATIONS}/{lang}")',
                    )
                )
    for lang, where in declared:
        target = book / where
        if not target.is_dir():
            problems.append(
                Problem(
                    META_FILE, "translation", f"translations: {lang} -> {where} is not a folder"
                )
            )
            continue
        translated = read_text(target, problems, prefix=f"{where}/", kinds=meta.kinds)
        translated.levels = read_levels(target, f"{where}/", problems)
        translated.concept_titles = read_concept_titles(target, f"{where}/", problems)
        _inherit(text, translated, meta)
        translations[lang] = translated
        folders[lang] = where
    return Book(
        path=book,
        meta=meta,
        text=text,
        concepts=read_concepts(book, problems),
        hints=read_hints(book, problems),
        translations=translations,
        problems=problems,
        contents_listed=read_contents(book, problems),
        translation_folders=folders,
    )
