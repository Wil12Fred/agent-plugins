"""What is wrong with a book's narration (:mod:`bookkit.narration`), at two strengths.

:func:`form` is what ``bookkit check`` holds: each file well formed, of a language and a
chapter the book has, each entry a heading of the book at its level, its exercise marks the
section's exercises, its spans languages. It says nothing of a **stale** entry: one is not
an error of the book, since the book's own reading is played instead, and a check that
failed on it would refuse every edit of a narrated section until it was narrated again
(scaffolding and export run the check too). Freshness is a report, as for a fact's
``checked`` date.

:func:`check` is that report, ``bookkit narration-check``, for whoever writes narrations:
the form, plus stale entries, an entry's length against the reading it replaces, what the
spoken text cannot say, and the headings nobody has narrated.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bookkit import narration
from bookkit.book import Book, Problem, lang_span_problems

if TYPE_CHECKING:
    from bookkit.spoken import Unsaid

WARN = (0.8, 2.5)
"""Outside these, a narration's words over its source's are a warning."""
FAIL = (0.5, 4.0)
"""Outside these, a failure: something was dropped, or invented."""
SHORT = 50
"""A source under this many words may have a narration this many words longer than it,
whatever the ratio: a heading alone still needs a sentence."""


def _folder(book: Book, lang: str) -> Path:
    if lang == book.meta.language:
        return book.path
    return book.path / book.translation_folders[lang]


def _languages(book: Book) -> list[str]:
    return [book.meta.language, *sorted(book.translations)]


def _where(lang: str, file: str, line: int = 0) -> str:
    return f"{narration.FOLDER}/{lang}/{file}" + (f":{line}" if line else "")


@dataclass
class _File:
    chapter: str
    told: narration.Narration
    sources: dict[str, tuple[int, str]]


def _files(book: Book, lang: str, chapter: str | None = None) -> Iterator[_File]:
    """Each chapter of ``book`` in ``lang``, with its narration (empty without a file)."""
    text = book.text if lang == book.meta.language else book.translations[lang]
    for one in text.chapters:
        if chapter is None or one.file == chapter:
            source = (_folder(book, lang) / one.file).read_text(encoding="utf-8")
            told = narration.read(narration.path(book.path, lang, one.file))
            yield _File(one.file, told, narration.sources(source))


def stray(book: Book) -> list[Problem]:
    """Narration files nobody will hear: of a language or a chapter the book lacks."""
    folder = book.path / narration.FOLDER
    if not folder.is_dir():
        return []
    known = _languages(book)
    found: list[Problem] = []
    for lang in sorted(p for p in folder.iterdir() if p.is_dir()):
        if lang.name not in known:
            message = f"the book is not in {lang.name!r} ({', '.join(known)})"
            found.append(Problem(f"{narration.FOLDER}/{lang.name}", "narration", message))
            continue
        text = book.text if lang.name == book.meta.language else book.translations[lang.name]
        chapters = {c.file for c in text.chapters}
        for file in sorted(lang.glob("*.md")):
            if file.name not in chapters:
                message = f"the book has no chapter {file.name}"
                found.append(Problem(_where(lang.name, file.name), "narration", message))
    return found


def _form(book: Book, lang: str, file: _File) -> list[Problem]:
    text = book.text if lang == book.meta.language else book.translations[lang]
    exercises: dict[str, list[str]] = {}
    for block in text.blocks:
        if block.kind == narration.EXERCISE:
            exercises.setdefault(block.locator, []).append(block.id)
    found = [
        Problem(_where(lang, file.chapter, line), "narration", message)
        for line, message in file.told.problems
    ]
    for entry in file.told.entries.values():
        known = file.sources.get(entry.anchor)
        at = _where(lang, file.chapter, entry.line)
        if known is None:
            message = f"{entry.anchor} is not a heading of {file.chapter}"
            found.append(Problem(at, "narration", message))
        elif known[0] != entry.level:
            message = f"{entry.anchor} is at level {entry.level}, the book's at {known[0]}"
            found.append(Problem(at, "narration", message))
        placed: set[str] = set()
        for line, written in entry.lines:
            where = _where(lang, file.chapter, line)
            for message in lang_span_problems(written):
                found.append(Problem(where, "lang-span", f"{entry.anchor}: {message}"))
            mark = narration.ONE.match(written)
            if mark is None or known is None:
                continue
            ident = mark.group(1)
            if ident not in exercises.get(f"{file.chapter}#{entry.anchor}", []):
                message = f"{entry.anchor} has no exercise {ident}"
                found.append(Problem(where, "narration", message))
            elif ident in placed:
                message = f"{entry.anchor} places the exercise {ident} twice"
                found.append(Problem(where, "narration", message))
            placed.add(ident)
    return found


def form(book: Book) -> list[Problem]:
    """How a book's narration files are malformed: what ``bookkit check`` refuses."""
    if not (book.path / narration.FOLDER).is_dir():
        return []
    found = stray(book)
    for lang in _languages(book):
        if (book.path / narration.FOLDER / lang).is_dir():
            for file in _files(book, lang):
                found += _form(book, lang, file)
    return found


@dataclass
class Checked:
    """One entry, measured against the section it narrates."""

    locator: str
    state: str
    """``fresh``, ``stale``, ``unstamped`` or ``unknown`` (no such heading, or its level)."""
    words: int
    source_words: int | None
    """The words of the reading it replaces, counted in the book now, never the stamp's."""
    ratio: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "state": self.state,
            "words": self.words,
            "source_words": self.source_words,
            "ratio": self.ratio,
        }


@dataclass
class Report:
    book: str
    lang: str
    entries: list[Checked] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    """Headings without an entry, read as written."""
    unsaid: list[Unsaid] = field(default_factory=list)
    """What the spoken text cannot say and a narration of its section would answer."""
    unsaid_exercises: list[Unsaid] = field(default_factory=list)
    """What it cannot say in an exercise, which is never narrated: the book's to put right
    (``spoken-check`` fails on it), so counted and no failure here."""

    @property
    def ok(self) -> bool:
        return not self.problems and not self.unsaid

    def as_dict(self) -> dict[str, Any]:
        return {
            "lang": self.lang,
            "ok": self.ok,
            "entries": [e.as_dict() for e in self.entries],
            "problems": [p.as_dict() for p in self.problems],
            "warnings": [p.as_dict() for p in self.warnings],
            "missing": self.missing,
            "unsaid": [u.as_dict() for u in self.unsaid],
            "unsaid_exercises": [u.as_dict() for u in self.unsaid_exercises],
        }

    def lines(self) -> list[str]:
        """The report for a person: one problem per line, the headings missing by chapter."""
        out = [f"ERROR {p.render()}" for p in self.problems]
        out += [f"UNSAID {u.render()}" for u in self.unsaid]
        out += [f"WARN {p.render()}" for p in self.warnings]
        by_file: dict[str, list[str]] = {}
        for locator in self.missing:
            file, _, anchor = locator.partition("#")
            by_file.setdefault(file, []).append(anchor)
        out += [f"MISSING {file}: {', '.join(anchors)}" for file, anchors in by_file.items()]
        out.append(
            f"{self.book} ({self.lang}): {len(self.entries)} narrated, {len(self.missing)} not, "
            f"{len(self.problems)} error(s), {len(self.unsaid)} unsaid, "
            f"{len(self.warnings)} warning(s)"
            + (
                f"; {len(self.unsaid_exercises)} unsaid in exercises, the book's: "
                "bookkit spoken-check"
                if self.unsaid_exercises
                else ""
            )
        )
        return out


def length_problem(words: int, source: int) -> tuple[bool, str] | None:
    """Whether a narration's length fails (``True``) or only warns, and why; ``None`` when
    it is in range or its source says nothing."""
    if source <= 0:
        return None
    ratio = words / source
    shown = f"{words} words for the {source} it replaces ({ratio:.2f} times)"
    longer = words > source + SHORT if source < SHORT else True
    if ratio < FAIL[0] or (ratio > FAIL[1] and longer):
        return True, f"{shown}: outside {FAIL[0]} to {FAIL[1]}"
    if ratio < WARN[0] or (ratio > WARN[1] and longer):
        return False, f"{shown}: outside {WARN[0]} to {WARN[1]}"
    return None


def check(book: Book, lang: str, chapter: str | None = None) -> Report:
    """Everything to say of ``book``'s narration in ``lang`` (of one ``chapter``, if given).
    ``ValueError`` for a language the book is not in."""
    from bookkit.spoken import narration_sources, speak

    replaced = {s.locator: s for s in narration_sources(book, lang, chapter)}
    report = Report(book.meta.id, lang)
    said = speak(book, lang, chapter=chapter)
    here = [u for u in said.unsaid if chapter is None or u.locator.partition("#")[0] == chapter]
    report.unsaid = [u for u in here if u not in said.unsaid_exercises]
    report.unsaid_exercises = [u for u in here if u in said.unsaid_exercises]
    for run in said.maybe:  # the book's own are spoken-check's; these are the narrator's
        if run.where.startswith(f"{narration.FOLDER}/"):
            message = f"{run.text!r} {run.reason}"
            report.warnings.append(Problem(run.where, "narration-lang", message))
    for file in _files(book, lang, chapter):
        report.problems += _form(book, lang, file)
        for entry in file.told.entries.values():
            locator = f"{file.chapter}#{entry.anchor}"
            known = file.sources.get(entry.anchor)
            at = _where(lang, file.chapter, entry.line)
            if known is None or known[0] != entry.level:
                report.entries.append(Checked(locator, "unknown", entry.length, None, None))
                continue
            state = (
                "unstamped"  # a problem of its form already
                if not entry.source
                else "fresh"
                if entry.source == known[1]
                else "stale"
            )
            if state == "stale":
                message = f"{entry.anchor} is stale: its section changed since it was narrated"
                report.problems.append(Problem(at, "narration-stale", message))
            source = replaced[locator].words
            ratio = round(entry.length / source, 2) if source else None
            report.entries.append(Checked(locator, state, entry.length, source, ratio))
            length = length_problem(entry.length, source)
            if length:
                fails, message = length
                problem = Problem(at, "narration-length", f"{entry.anchor}: {message}")
                (report.problems if fails else report.warnings).append(problem)
        report.missing += [
            f"{file.chapter}#{anchor}" for anchor in file.sources if anchor not in file.told.entries
        ]
    return report
