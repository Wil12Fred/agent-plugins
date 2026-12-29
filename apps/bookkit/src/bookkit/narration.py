"""A book's narration: what a narrator reads aloud and explains, section by section.

A book is read aloud as written by :mod:`bookkit.spoken`; a narration rewrites a section for
the ear, in each language, and replaces that reading. It lives beside the book, one file per
chapter and language, ``narration/<lang>/<NN-slug>.md``::

    ## <a id="1.11"></a>Los verbos <span lang="en">have</span> y <span lang="en">has</span>
    <!-- source: 3f2a9c1b07de words: 412 -->

    En esta lección aprendes a decir qué tienes…

    [[exercises]]

An entry is a heading of the book's level with the book's anchor and the title to say; its
**stamp**, the line after it, holds the first 12 hex digits of the SHA-256 of what it
narrates (:func:`sources`) and the length of the reading it replaces. Its body is
paragraphs of words, read as a ``spoken`` block is (``<span lang>`` and mentions, nothing
else); ``[[exercises]]`` and ``[[exercise <id>]]`` say where the section's exercises are
read, each as the book reads it, answered in place. An entry whose stamp is not its
section's source (the section changed since it was narrated) is **stale** and not played:
the book's own reading is.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

FOLDER = "narration"
HEADING = re.compile(r'^(#{1,4}) <a id="(\d+(?:\.\d+)*)"></a>(.*)$')
STAMP = re.compile(r"^<!--\s*source:\s*([0-9a-f]{12})\s+words:\s*(\d+)\s*-->$")
ALL = "[[exercises]]"
ONE = re.compile(r"^\[\[exercise\s+(\S+)\]\]$")
BOOK_HEADING = re.compile(r'^(#{1,6}) <a id="(\d+(?:\.\d+)*)"></a>')
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")
TAG = re.compile(r"</?span\b[^>]*>")
EXERCISE, SPOKEN = "exercise", "spoken"


@dataclass
class Entry:
    anchor: str
    level: int
    title: str
    line: int
    source: str = ""
    """The stamp's source hash; ``""`` without a stamp."""
    words: int = 0
    paragraphs: list[str] = field(default_factory=list)
    """The body: paragraphs of words, and the exercise marks, each a paragraph."""
    lines: list[tuple[int, str]] = field(default_factory=list)
    """The title and each line of the body, as written, with its line number."""

    @property
    def length(self) -> int:
        """How many words a voice reads of it: its title and body, without marks or spans."""
        said = " ".join([self.title, *(p for p in self.paragraphs if not p.startswith("[["))])
        return len(TAG.sub("", said).split())


@dataclass
class Narration:
    file: str
    entries: dict[str, Entry] = field(default_factory=dict)
    problems: list[tuple[int, str]] = field(default_factory=list)


def path(book: Path, lang: str, chapter: str) -> Path:
    return book / FOLDER / lang / chapter


def read(file: Path) -> Narration:
    """The entries of one narration file, and what is wrong with it, by line."""
    found = Narration(file.name)
    if not file.is_file():
        return found
    entry: Entry | None = None
    para: list[str] = []
    in_comment = False

    def close() -> None:
        if entry is not None and para:
            entry.paragraphs.append(" ".join(para))
        para.clear()

    for n, raw in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if in_comment:
            in_comment = "-->" not in line
            continue
        m = HEADING.match(line)
        if m:
            close()
            hashes, anchor, title = m.groups()
            if anchor in found.entries:
                found.problems.append((n, f"{anchor} is narrated twice"))
            entry = Entry(anchor, len(hashes), title.strip(), n, lines=[(n, title.strip())])
            if not entry.title:
                found.problems.append((n, f"{anchor} has no title to say"))
            found.entries[anchor] = entry
            continue
        if entry is not None and not entry.paragraphs and not para and STAMP.match(line):
            s = STAMP.match(line)
            assert s
            if entry.source:
                found.problems.append((n, f"{entry.anchor} has two stamps"))
            entry.source, entry.words = s.group(1), int(s.group(2))
            continue
        if line.startswith("<!--"):
            close()
            in_comment = "-->" not in line
            if not in_comment and not line.endswith("-->"):
                found.problems.append((n, "text after a comment on its line is not read"))
            continue
        if line.startswith("#"):
            found.problems.append((n, "a heading without the book's anchor"))
            continue
        if not line:
            close()
            continue
        if entry is None:
            found.problems.append((n, "text before the first entry"))
            continue
        if "<!--" in line:
            found.problems.append((n, "a comment inside a line of text would be read aloud"))
        if "[[" in line and (para or not (line.startswith("[[") and line.endswith("]]"))):
            found.problems.append((n, "an exercise mark is a paragraph of its own"))
        entry.lines.append((n, line))
        para.append(line)
    close()
    for entry in found.entries.values():
        if not entry.source:
            found.problems.append((entry.line, f"{entry.anchor} has no stamp"))
        for p in entry.paragraphs:
            if p.startswith("[[") and p != ALL and not ONE.match(p):
                found.problems.append((entry.line, f"{entry.anchor}: unknown mark {p}"))
    return found


def sources(text: str) -> dict[str, tuple[int, str]]:
    """Each anchored heading of a chapter's Markdown: its level and its **source**, the hash
    of what a narration of it replaces. That is its heading line and every line up to the
    next heading, outside fences, without each ``exercise`` fence and the ``spoken`` fence
    right after one; each line stripped, empty lines dropped, joined by newlines, SHA-256,
    first 12 hex digits."""
    out: dict[str, tuple[int, str]] = {}
    current: tuple[str, int] | None = None
    kept: list[str] = []
    lines = text.splitlines()

    def close() -> None:
        if current is not None:
            digest = hashlib.sha256("\n".join(kept).encode("utf-8")).hexdigest()[:12]
            out[current[0]] = (current[1], digest)
        kept.clear()

    i, n = 0, len(lines)
    after_exercise = False
    while i < n:
        line = lines[i]
        fence = FENCE.match(line)
        if fence:
            ticks, info = fence.group(1), fence.group(2)
            close_fence = re.compile(rf"^\s*{re.escape(ticks)}{re.escape(ticks[0])}*\s*$")
            j = i + 1
            while j < n and not close_fence.match(lines[j]):
                j += 1
            block = lines[i : j + 1]
            skip = info == EXERCISE or (info == SPOKEN and after_exercise)
            after_exercise = info == EXERCISE
            if not skip and current is not None:
                kept.extend(s.strip() for s in block if s.strip())
            i = j + 1
            continue
        m = BOOK_HEADING.match(line.strip())
        if m:
            close()
            current = (m.group(2), len(m.group(1)))
        if line.strip():
            after_exercise = False
            if current is not None:
                kept.append(line.strip())
        i += 1
    close()
    return out
