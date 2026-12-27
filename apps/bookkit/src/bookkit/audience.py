"""Audiences: who may know each part of a book, the rules that keep it from leaking, and the
view of a book one audience may read.

A book declares its audiences in ``book.toml``, in order::

    [[audiences]]
    id = "client"
    title = "Client of a studio"
    description = "Uses a studio's services."

    [[audiences]]
    id = "staff"
    title = "Owner or staff of a studio"
    includes = ["client"]

``includes`` names audiences declared before it whose knowledge it has too, so an audience
**knows** itself and, transitively, everything it includes. A section names its audiences on
the first line under its heading, ``<!-- audience: staff -->``, and a typed block in its
``audience`` field (``audience: staff`` or ``audience: [staff, cs]``). Whatever names no
audience inherits its parent's (a chapter's parent is the whole book: every audience). A
mark opens a part to every audience that knows one of the ids it names, and never wider
than its parent: an audience **sees** a part when it sees the parent and knows one of the
mark's ids.

A book that declares no audiences is public: every reader sees all of it, as before.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bookkit import narration
from bookkit.book import (
    AUDIENCE_START,
    AUDIENCES,
    CHAPTER_FILE,
    CONCEPT_MAP,
    CONCEPT_TITLES,
    CONTENTS,
    FENCE_OPEN,
    INLINE_CODE,
    LEVELS_FILE,
    LINK,
    META_FILE,
    SPOKEN,
    Audience,
    Block,
    Book,
    Node,
    Problem,
    Text,
    chapter_files,
    read,
)
from bookkit.errors import BookProblems, Restricted, UnknownAudience

FIELD = "audience"
"""A typed block's field naming its audiences."""

NOBODY: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Mark:
    """What a section or block names: its audience ids, ``None`` when it names none."""

    ids: tuple[str, ...] | None
    valid: bool = True


def block_mark(block: Block) -> Mark:
    """A typed block's ``audience`` field: text or a non-empty list of text."""
    if FIELD not in block.data:
        return Mark(None)
    value = block.data[FIELD]
    if isinstance(value, str) and value.strip():
        return Mark((value.strip(),))
    if isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value):
        return Mark(tuple(v.strip() for v in value))
    return Mark((), valid=False)


class Visibility:
    """Which audiences see each section and each typed block of a book (and its
    translations, by the book's own locators and block ids)."""

    def __init__(self, book: Book) -> None:
        self.book = book
        self.audiences: tuple[Audience, ...] = book.meta.audiences
        self.ids = tuple(a.id for a in self.audiences)
        self.everyone = frozenset(self.ids)
        self.knows: dict[str, frozenset[str]] = {}
        for audience in self.audiences:  # an audience includes only earlier ones
            known = {audience.id}
            for other in audience.includes:
                known |= self.knows.get(other, frozenset())
            self.knows[audience.id] = frozenset(known)
        self.nodes: dict[str, frozenset[str]] = {}
        for node in book.nodes:
            parent = self.everyone if node.depth == 1 else self.nodes.get(node.parent, NOBODY)
            self.nodes[node.locator] = self._narrow(parent, node.mark)
        self._blocks: dict[tuple[str, str, str], frozenset[str]] = {}
        for block in book.blocks:
            key = (block.locator, block.kind, block.id)
            seen = self._narrow(self.node(block.locator), block_mark(block).ids)
            # two blocks sharing an id (a problem of its own): the narrower wins
            self._blocks[key] = self._blocks.get(key, seen) & seen

    @property
    def declared(self) -> bool:
        return bool(self.ids)

    def seen_by(self, ids: Sequence[str]) -> frozenset[str]:
        """The audiences that know one of ``ids``."""
        named = set(ids)
        return frozenset(a for a in self.ids if self.knows[a] & named)

    def _narrow(self, parent: frozenset[str], ids: tuple[str, ...] | None) -> frozenset[str]:
        return parent if ids is None else parent & self.seen_by(ids)

    def node(self, locator: str) -> frozenset[str]:
        """Who sees a section; nobody for a locator the book does not have."""
        return self.nodes.get(locator, NOBODY)

    def block(self, block: Block) -> frozenset[str]:
        """Who sees a typed block of the book or of a translation (by the book's block of
        the same section, kind and id; nobody when the book has no such block)."""
        return self._blocks.get((block.locator, block.kind, block.id), NOBODY)

    def concept(self, concept: str) -> frozenset[str]:
        """Who is taught a concept: whoever sees one of the sections it maps to."""
        found: frozenset[str] = NOBODY
        for item in self.book.concepts:
            if item.id == concept:
                for locator in item.sections:
                    found |= self.node(locator)
        return found

    def listed(self, seen: frozenset[str]) -> list[str]:
        """``seen`` in the book's order of audiences."""
        return [a for a in self.ids if a in seen]

    def lowest(self, seen: frozenset[str]) -> str | None:
        """The audience of ``seen`` that includes no other of them: where a reader who climbs
        the audiences meets the part first. ``None`` when several do (the audiences are not
        one chain there) or nobody sees it: never a guess."""
        found = [a for a in self.listed(seen) if not (self.knows[a] - {a}) & seen]
        return found[0] if len(found) == 1 else None

    def require(self, audience: str) -> Audience:
        found = next((a for a in self.audiences if a.id == audience), None)
        if found is None:
            known = ", ".join(self.ids) or "none"
            raise UnknownAudience(
                f"{self.book.meta.id} has no audience {audience!r} (it declares: {known})"
            )
        return found


# --- the rules ---------------------------------------------------------------------------


def _owner(text: Text, file: str, line: int) -> Node | None:
    """The section whose text holds ``line`` of ``file``: the last heading at or before it,
    else (the chapter's preamble) the chapter."""
    found: Node | None = None
    for node in text.nodes:
        if node.file != file:
            continue
        if node.line <= line:
            found = node
        elif found is None and node.depth == 1:
            return node
    return found


def _target(text: Text, file: str, target: str) -> Node | None:
    """The section an internal link points to, if it is one of the book's."""
    if re.match(r"^[a-z]+:", target):
        return None
    file_part, _, frag = target.partition("#")
    if file_part and not CHAPTER_FILE.match(file_part):
        return None
    name = file_part or file
    if frag:
        return text.node(f"{name}#{frag}")
    return next((n for n in text.nodes if n.file == name and n.depth == 1), None)


def _strings(value: Any) -> Iterator[str]:
    """Every text in a block's fields, however deep (option texts, a figure's captions)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _block_links(block: Block) -> list[str]:
    return [
        t
        for value in _strings({k: v for k, v in block.data.items() if k != "id"})
        for t in LINK.findall(INLINE_CODE.sub("", value))
    ]


def problems(book: Book) -> list[Problem]:
    """Every way the book's audiences are wrong or would leak:

    * ``audience-unknown``: a mark names an id ``book.toml`` does not declare (or the book
      declares none);
    * ``audience-wider``: a section or block is open to an audience its parent is not;
    * ``audience-concept``: an exercise or mistake is shown to an audience that is never
      taught its concept;
    * ``audience-link``: a link from text an audience sees into a section it does not;
    * ``audience-translation``: a translated heading's mark differs from the book's.
    """
    seen = Visibility(book)
    found: list[Problem] = []
    known = set(seen.ids)

    def unknown(where: str, what: str, ids: Sequence[str]) -> None:
        missing = [i for i in ids if i not in known]
        if missing:
            declared = ", ".join(seen.ids) if seen.ids else f"none in {META_FILE}"
            found.append(
                Problem(
                    where,
                    "audience-unknown",
                    f"{what}: unknown audience {', '.join(missing)} (declared: {declared})",
                )
            )

    def wider(where: str, what: str, mine: frozenset[str], parent: frozenset[str], of: str) -> None:
        extra = seen.listed(mine - parent)
        if extra:
            found.append(
                Problem(
                    where,
                    "audience-wider",
                    f"{what} is open to {', '.join(extra)}, which {of} is not",
                )
            )

    texts: list[tuple[str, Text]] = [("", book.text)]
    texts += [(book.translation_prefix(lang), t) for lang, t in sorted(book.translations.items())]
    for prefix, text in texts:
        for node in text.nodes:
            where = f"{prefix}{node.file}:{node.line}"
            if prefix:
                original = book.text.node(node.locator)
                if original is not None and original.mark != node.mark:
                    found.append(
                        Problem(
                            where,
                            "audience-translation",
                            f"{node.locator}: audience mark {_shown(node.mark)} differs from "
                            f"the book's {_shown(original.mark)}",
                        )
                    )
                continue
            if node.mark is None:
                continue
            unknown(where, node.locator, node.mark)
            parent = seen.everyone if node.depth == 1 else seen.node(node.parent)
            mine = seen.seen_by(node.mark)
            wider(where, node.locator, mine, parent, f"its parent {node.parent}")
        for block in text.blocks:
            where = f"{prefix}{block.where}"
            what = f"{block.kind} {block.id or '(no id)'}"
            mark = block_mark(block)
            if prefix:
                continue  # its fields are the book's: the translation rules compare them
            if any(AUDIENCE_START.search(INLINE_CODE.sub("", v)) for v in _strings(block.data)):
                found.append(
                    Problem(
                        where,
                        "audience-mark",
                        f"{what}: a mark in a block's text marks nothing; give the block an "
                        "audience field",
                    )
                )
            if not mark.valid:
                found.append(
                    Problem(
                        where,
                        "audience-unknown",
                        f"{what}: audience must be an audience id or a list of them",
                    )
                )
            elif mark.ids is not None:
                unknown(where, what, mark.ids)
                wider(
                    where,
                    what,
                    seen.seen_by(mark.ids),
                    seen.node(block.locator),
                    f"its section {block.locator}",
                )
            concept = block.data.get("concept")
            if (
                block.kind in ("exercise", "mistake")
                and isinstance(concept, str)
                and seen.declared
                and concept in book.concept_ids
            ):
                extra = seen.listed(seen.block(block) - seen.concept(concept))
                if extra:
                    found.append(
                        Problem(
                            where,
                            "audience-concept",
                            f"{what} is shown to {', '.join(extra)}, who are never taught "
                            f"its concept {concept}",
                        )
                    )
        if not seen.declared:
            continue
        links: list[tuple[str, int, str, Node | Block | None]] = [
            (f, n, t, _owner(text, f, n)) for f, n, t in text.links
        ]
        for block in text.blocks:
            links += [(block.file, block.line, t, block) for t in _block_links(block)]
        if not prefix:  # a hint is its section's, in every language
            for lang, hints in sorted(book.hints.items()):
                for locator, hint in hints.items():
                    section = book.text.node(locator)
                    links += [
                        (f"hints/{lang}.json", 0, t, section)
                        for t in LINK.findall(INLINE_CODE.sub("", hint))
                    ]
        for file, number, target_text, owner in links:
            if owner is None:
                continue
            reader = seen.block(owner) if isinstance(owner, Block) else seen.node(owner.locator)
            base = owner.file if file.startswith("hints/") else file
            target = _target(book.text, base, target_text)
            if target is None:
                continue
            extra = seen.listed(reader - seen.node(target.locator))
            if extra:
                found.append(
                    Problem(
                        f"{prefix}{file}:{number}" if number else f"{file} {owner.locator}",
                        "audience-link",
                        f"link {target_text} leads {', '.join(extra)} into {target.locator}, "
                        "which they may not read",
                    )
                )
    return found


def _shown(mark: tuple[str, ...] | None) -> str:
    return "(none)" if mark is None else ", ".join(mark) or "(empty)"


# --- the view of one audience ------------------------------------------------------------


def _fence_end(lines: list[str], start: int) -> int:
    """The index of the line closing the fence opened at ``lines[start]`` (the last line
    when it is never closed)."""
    opened = FENCE_OPEN.match(lines[start])
    ticks = opened.group(1) if opened else "```"
    for index in range(start + 1, len(lines)):
        if re.match(rf"^\s*{ticks}`*\s*$", lines[index].rstrip("\r\n")):
            return index
    return len(lines) - 1


def _is_spoken(line: str) -> bool:
    opened = FENCE_OPEN.match(line)
    info = opened.group(2).strip().split() if opened else []
    return bool(info) and info[0] == SPOKEN


def _chapter(path: Path, text: Text, seen: Visibility, audience: str) -> str | None:
    """The chapter file as ``audience`` may read it: without the sections and typed blocks it
    may not see, nor the ``spoken`` block that speaks for a block it may not see. ``None``
    when it may not see the chapter."""
    name = path.name
    nodes = {n.line: n for n in text.nodes if n.file == name}
    chapter = next((n for n in text.nodes if n.file == name and n.depth == 1), None)
    if chapter is None or audience not in seen.node(chapter.locator):
        return None
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    hidden: set[int] = set()
    for block in text.blocks:
        if block.file == name and audience not in seen.block(block):
            start = block.line - 1
            end = _fence_end(lines, start)
            hidden.update(range(start, end + 1))
            after = end + 1
            while after < len(lines) and not lines[after].strip():
                after += 1
            if after < len(lines) and _is_spoken(lines[after]):
                hidden.update(range(after, _fence_end(lines, after) + 1))
    out: list[str] = []
    visible = True
    for index, line in enumerate(lines):
        node = nodes.get(index + 1)
        if node is not None:
            visible = audience in seen.node(node.locator)
        if visible and index not in hidden:
            out.append(line)
    return "".join(out)


def _text_of(folder: Path) -> str:
    return "".join(p.read_text(encoding="utf-8") for p in chapter_files(folder))


def restrict(book: Book, audience: str, into: Path) -> Book:
    """Write under ``into`` (a folder that does not exist yet) the book as ``audience`` may
    read it, and read it back: its chapters, translations, concept map, hints and spoken maps
    hold only what it sees, and its contents are regenerated. Only a book that passes its
    check is restricted: the rules against leaks are part of it."""
    from bookkit import contents
    from bookkit.rules import check

    report = check(book)
    if not report.ok:
        raise BookProblems(book.meta.id, report.problems)
    seen = Visibility(book)
    seen.require(audience)
    into.mkdir(parents=True)
    folders = [("", book.text, book.path, into, book.meta.language)]
    for lang, text in sorted(book.translations.items()):
        where = book.translation_folders[lang]
        folders.append((where, text, book.path / where, into / where, lang))
    for where, text, source, target, _ in folders:
        target.mkdir(parents=True, exist_ok=True)
        if where and (source / LEVELS_FILE).is_file():
            shutil.copyfile(source / LEVELS_FILE, target / LEVELS_FILE)
        for path in chapter_files(source):
            kept = _chapter(path, text, seen, audience)
            if kept is not None:
                (target / path.name).write_text(kept, encoding="utf-8")
    if not chapter_files(into):
        shutil.rmtree(into)
        raise Restricted(f"nothing in {book.meta.id} is for the audience {audience}")
    told = {lang: _narrations(book, seen, audience, into, lang) for *_, lang in folders}
    held = "".join(_text_of(target) + told[lang] for _, _, _, target, lang in folders)
    (into / META_FILE).write_text(_meta(book, seen.knows[audience], held), encoding="utf-8")
    visible = {loc for loc, who in seen.nodes.items() if audience in who}
    if (book.path / CONCEPT_MAP).is_file():
        concepts: dict[str, Any] = {}
        for concept in book.concepts:
            sections = [s for s in concept.sections if s in visible]
            if sections:
                entry: dict[str, Any] = {}
                if concept.title:
                    entry["title"] = concept.title
                if concept.level:
                    entry["level"] = concept.level
                concepts[concept.id] = {**entry, "sections": sections}
        _dump(into / CONCEPT_MAP, concepts)
        for lang, text in book.translations.items():  # a hidden concept's title stays hidden
            if text.concept_titles is not None:
                _dump(
                    into / book.translation_folders[lang] / CONCEPT_TITLES,
                    {k: v for k, v in text.concept_titles.items() if k in concepts},
                )
    for lang, hints in book.hints.items():
        _dump(into / "hints" / f"{lang}.json", {k: v for k, v in hints.items() if k in visible})
    for _, _, _, target, lang in folders:
        words = SPOKEN + f"/{lang}.json"
        _spoken_map(book.path / words, into / words, _text_of(target) + told[lang])
    if (book.path / CONTENTS).is_file():
        shutil.copyfile(book.path / CONTENTS, into / CONTENTS)  # its Studied marks
    contents.write(read(into))
    found = read(into)
    found.audience = audience
    again = check(found)
    if not again.ok:  # a restriction must never break a book that passed: a bug, not a book
        raise BookProblems(f"{book.meta.id} ({audience})", again.problems)
    return found


def _narrations(book: Book, seen: Visibility, audience: str, into: Path, lang: str) -> str:
    """Write the narration of ``lang`` a view keeps, and return its text. A narration carries
    no audience, so an entry is kept only where the view holds everything it narrates: its
    stamp is the source of the section as the view has it (:func:`narration.sources`). One
    whose section lost a block or the whole of its text is left out, and what is left is read
    as written. A mark placing an exercise the audience does not see goes; so do comments."""
    folder = into if lang == book.meta.language else into / book.translation_folders[lang]
    kept: list[str] = []
    for path in chapter_files(folder):
        told = narration.read(narration.path(book.path, lang, path.name))
        sources = narration.sources(path.read_text(encoding="utf-8"))
        entries: list[str] = []
        for entry in told.entries.values():
            if not entry.source or sources.get(entry.anchor) != (entry.level, entry.source):
                continue
            shown = {
                block.id
                for block in book.blocks
                if block.locator == f"{path.name}#{entry.anchor}" and audience in seen.block(block)
            }
            body = [
                p
                for p in entry.paragraphs
                if (mark := narration.ONE.match(p)) is None or mark.group(1) in shown
            ]
            heading = f'{"#" * entry.level} <a id="{entry.anchor}"></a>{entry.title}'
            stamp = f"<!-- source: {entry.source} words: {entry.words} -->"
            entries.append("\n\n".join([f"{heading}\n{stamp}", *body]) + "\n")
        if entries:
            target = narration.path(into, lang, path.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("\n".join(entries), encoding="utf-8")
            kept += entries
    return "".join(kept)


def _toml(value: Any) -> str:
    """A TOML value: text (a JSON string is a TOML basic string) or a list of text."""
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_toml(k)} = {_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)


def _meta(book: Book, knows: frozenset[str], held: str = "") -> str:
    """``book.toml`` of a view: the book's, but for an audience it does not know only the id
    (a visible mark may still name it), never its title or description; and only the spoken
    terms that ``held``, the view's text, has: another would show a word of a hidden part."""
    meta = book.meta
    # a level's texts name no secret: they are the book's, for every reader
    levels = [
        {"id": v, **found.texts()} if (found := meta.level(v)) is not None else v
        for v in meta.levels
    ]
    lines = [
        f"{key} = {_toml(levels if key == 'levels' else getattr(meta, key))}"
        for key in ("id", "title", "language", "version", "levels", "description", "author")
        if getattr(meta, key)
    ]
    # no ``retired``: it may name what the audience does not see, and a view is never edited
    if not meta.require_hint:  # its exercises without a hint are the book's, and pass
        lines += ["", "[require]", "hint = false"]
    terms: dict[str, list[str]] = {}
    for lang, term in meta.spoken_terms:
        if term in held:
            terms.setdefault(lang, []).append(term)
    if meta.spoken_lang or meta.spoken_mention or meta.spoken_untranslated or terms:
        lines += ["", "[spoken]"]  # how the voice reads what is left: a kind and a language
        if meta.spoken_lang:
            lines.append(f"lang = {_toml(dict(meta.spoken_lang))}")
        if meta.spoken_mention:
            lines.append(f"mention = {_toml(meta.spoken_mention)}")
        if meta.spoken_untranslated:
            lines.append("untranslated = true")
        if terms:
            lines.append(f"terms = {_toml(terms)}")
    if meta.translations is not None:
        lines += ["", "[translations]"]
        lines += [f"{lang} = {_toml(folder)}" for lang, folder in meta.translations]
    for item in meta.audiences:
        lines += ["", f"[[{AUDIENCES}]]", f"id = {_toml(item.id)}"]
        if item.id in knows:
            lines.append(f"title = {_toml(item.title)}")
            if item.description:
                lines.append(f"description = {_toml(item.description)}")
            if item.includes:
                lines.append(f"includes = {_toml(item.includes)}")
        else:
            lines.append(f"title = {_toml(item.id)}")
    for kind in meta.entity_types:  # what a visible entity may be; a type names no secret
        lines += ["", "[[entity_types]]", f"id = {_toml(kind.id)}"]
        if kind.title:
            lines.append(f"title = {_toml(kind.title)}")
        if kind.attrs:
            lines.append(f"attrs = {_toml(kind.attrs)}")
        for key in ("translatable", "free_code", "translation_only"):
            if getattr(kind, key):
                lines.append(f"{key} = {_toml(getattr(kind, key))}")
    for form in meta.shapes:  # the shape of an object names no secret
        fields = {(n if n in form.required else f"{n}?"): s for n, s in form.fields.items()}
        lines += ["", "[[shapes]]", f"id = {_toml(form.id)}", f"fields = {_toml(fields)}"]
        if form.translatable:
            lines.append(f"translatable = {_toml(form.translatable)}")
        for key in ("free_code", "translation_only"):
            if getattr(form, key):
                lines.append(f"{key} = {_toml(getattr(form, key))}")
    for own in meta.block_types:  # a kind of block names no secret
        fields = {(n if n in own.required else f"{n}?"): s for n, s in own.fields.items()}
        lines += ["", "[[block_types]]", f"id = {_toml(own.id)}"]
        if own.title:
            lines.append(f"title = {_toml(own.title)}")
        lines.append(f"fields = {_toml(fields)}")
        if own.translatable:
            lines.append(f"translatable = {_toml(own.translatable)}")
        for key in ("free_code", "translation_only"):
            if getattr(own, key):
                lines.append(f"{key} = {_toml(getattr(own, key))}")
    for exercise in meta.exercise_types:
        lines += ["", "[[exercise_types]]", f"id = {_toml(exercise.id)}"]
        lines.append(f"answer = {_toml(exercise.answer)}")
        if not exercise.hint:
            lines.append("hint = false")
        if exercise.fields:
            fields = {
                (n if n in exercise.required else f"{n}?"): s for n, s in exercise.fields.items()
            }
            lines.append(f"fields = {_toml(fields)}")
            if exercise.translatable:
                lines.append(f"translatable = {_toml(exercise.translatable)}")
            for key in ("free_code", "translation_only"):
                if getattr(exercise, key):
                    lines.append(f"{key} = {_toml(getattr(exercise, key))}")
    for shape in meta.block_fields:  # the shape of a block's fields names no secret either
        fields = {(n if n in shape.required else f"{n}?"): t for n, t in shape.fields.items()}
        lines += ["", "[[block_fields]]", f"kind = {_toml(shape.kind)}"]
        lines.append(f"fields = {_toml(fields)}")
        if shape.translatable:
            lines.append(f"translatable = {_toml(shape.translatable)}")
        for key in ("free_code", "translation_only"):
            if getattr(shape, key):
                lines.append(f"{key} = {_toml(getattr(shape, key))}")
    return "\n".join(lines) + "\n"


def _dump(target: Path, data: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _spoken_map(source: Path, target: Path, text: str) -> None:
    """A language's spoken map, with only the entries ``text``, the view's, holds: a key is the
    text it gives words to, so one from a section the audience does not see would show it."""
    if not source.is_file():
        return
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        data = None
    if not isinstance(data, dict):
        _dump(target, {})  # unreadable: the restricted view reads it as empty
        return
    _dump(target, {k: v for k, v in data.items() if isinstance(k, str) and k in text})


@contextmanager
def view(book: Book, audience: str | None) -> Iterator[Book]:
    """The book as ``audience`` may read it, for as long as the ``with`` lasts; the book
    itself without an audience. A book is shown to an audience only when it passes its
    check (a broken ``book.toml`` must not make a book public); a public one, whole."""
    if not audience:
        yield book
        return
    if book.meta.public:
        from bookkit.rules import check

        report = check(book)
        if not report.ok:
            raise BookProblems(book.meta.id, report.problems)
        yield book
        return
    with tempfile.TemporaryDirectory(prefix="bookkit-") as folder:
        yield restrict(book, audience, Path(folder) / "book")


# --- questions ---------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def who_may_know(book: Book, topic: str) -> list[dict[str, Any]]:
    """For a question's topic, the parts of the book that answer it and the audiences that
    may know each: ``topic`` is a locator, a block id or a concept id, else words every one
    of which a section's title, a definition's term, a theorem's name or a concept's title
    holds (in the book's language or a translation's). ``audiences`` is ``None`` in a book
    that declares none: everyone may know it."""
    seen = Visibility(book)

    def shown(who: frozenset[str]) -> list[str] | None:
        return seen.listed(who) if seen.declared else None

    def section(node: Node) -> dict[str, Any]:
        return {
            "kind": "section",
            "ref": node.locator,
            "title": node.title,
            "audiences": shown(seen.node(node.locator)),
        }

    def block(item: Block) -> dict[str, Any]:
        title = item.data.get("term") or item.data.get("name") or item.id
        return {
            "kind": item.kind,
            "ref": item.id,
            "title": str(title),
            "locator": item.locator,
            "audiences": shown(seen.block(item)),
        }

    def concept(ident: str) -> dict[str, Any]:
        found = next(c for c in book.concepts if c.id == ident)
        return {
            "kind": "concept",
            "ref": ident,
            "title": found.title or ident,
            "audiences": shown(seen.concept(ident)),
        }

    exact = book.text.node(topic)
    if exact is not None:
        return [section(exact)]
    if topic in {b.id for b in book.blocks}:
        return [block(b) for b in book.blocks if b.id == topic][:1]
    if topic in book.concept_ids:
        return [concept(topic)]
    wanted = _words(topic)
    if not wanted:
        return []

    def holds(*texts: Any) -> bool:
        words = set(_words(" ".join(t for t in texts if isinstance(t, str))))
        return all(w in words for w in wanted)

    found: dict[tuple[str, str], dict[str, Any]] = {}
    texts = [book.text, *(t for _, t in sorted(book.translations.items()))]
    for text in texts:
        for node in text.nodes:
            original = book.text.node(node.locator)
            if original is not None and holds(node.title):
                found.setdefault(("section", original.locator), section(original))
        for item in text.blocks:
            if item.kind in ("definition", "theorem") and holds(
                item.data.get("term"), item.data.get("name")
            ):
                own = next((b for b in book.blocks if (b.kind, b.id) == (item.kind, item.id)), None)
                if own is not None:
                    found.setdefault((own.kind, own.id), block(own))
    for idea in book.concepts:
        if holds(idea.title, idea.id.replace("-", " ")):
            found.setdefault(("concept", idea.id), concept(idea.id))
    return list(found.values())


def may_know(book: Book, audience: str, locator: str) -> bool:
    """Whether ``audience`` may read the section ``locator`` (any reader, in a public book)."""
    if book.meta.public:
        return True
    seen = Visibility(book)
    seen.require(audience)
    return audience in seen.node(locator)


def reader(book: Book, asked: str | None, fixed: str | None) -> str | None:
    """The audience a call answers as: the server's (``fixed``), or the one the call names
    (``asked``), which under a server's audience must be that one or one it includes.
    ``None``: the whole book. A book that does not declare the server's audience is refused
    without naming the audiences it declares."""
    if book.meta.public:
        return asked or fixed  # every reader sees all of it, once it passes its check
    seen = Visibility(book)
    if fixed is not None:
        if fixed not in seen.ids:  # never list the book's audiences to an outsider
            raise UnknownAudience(f"{book.meta.id} is not written for the audience {fixed}")
        if asked is not None and asked not in seen.knows[fixed]:
            raise Restricted(f"this server answers as {fixed}, which does not include {asked}")
        return asked or fixed
    if asked is not None:
        seen.require(asked)
    return asked


def referrals(book: Book, reader: str, seen: frozenset[str]) -> list[dict[str, str]]:
    """Whom ``reader`` may be sent to for a part only ``seen`` may know: the audiences among
    ``seen`` that name the reader in their own ``includes`` (a client is sent to its studio's
    staff), never one further up the chain (customer success, developers) nor outside it
    (a partner). Empty: nobody it may be told of, and the part looks missing."""
    return [
        {"id": a.id, "title": a.title}
        for a in book.meta.audiences
        if a.id in seen and reader in a.includes
    ]


def refuse(book: Book, audience: str, locator: str) -> None:
    """Raise :class:`Restricted` when ``audience`` may not read ``locator``, naming the
    audiences that may (never its text)."""
    if may_know(book, audience, locator):
        return
    who = Visibility(book).listed(Visibility(book).node(locator))
    raise Restricted(
        f"{locator} is not for the audience {audience}",
        detail=f"it needs one of: {', '.join(who) or 'nobody'}",
    )


__all__ = [
    "AUDIENCES",
    "FIELD",
    "Visibility",
    "may_know",
    "problems",
    "reader",
    "referrals",
    "refuse",
    "restrict",
    "view",
    "who_may_know",
]
