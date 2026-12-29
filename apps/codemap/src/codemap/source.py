"""One JS/TS file, read so that a pattern cannot match inside a comment or a string.

Regular expressions over raw source match ``app.get(`` in a comment as readily as in code. The
scanner here walks the text once, by hand, and keeps two views of the same length as the file:

* ``code``: comments blanked (newlines kept), strings as written;
* ``skeleton``: comments blanked and every string, template and regex literal emptied, its
  quotes kept.

Offsets are the same in all three, so a pattern found in the skeleton is reported at the line
of the file, and the literal at a quote's offset is looked up rather than re-parsed. It knows
strings, template literals with ``${}`` (nested), regex literals (by the token before the
slash, the usual heuristic) and both kinds of comment; it is not a parser.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from pathlib import Path

#: After one of these, a slash opens a regex literal rather than dividing.
_REGEX_AFTER_CHARS = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORDS = {
    "return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void",
    "throw", "yield", "await", "instanceof",
}  # fmt: skip


@dataclass(frozen=True)
class Literal:
    """A string or template literal: where its opening quote is, and what it says."""

    start: int
    end: int
    quote: str
    value: str
    """Its text: escapes decoded for quotes; for a template, ``${...}`` kept as written."""

    @property
    def computed(self) -> bool:
        """A template with a ``${}`` in it: its text is not known until it runs."""
        return self.quote == "`" and "${" in self.value


@dataclass
class Source:
    """A file's text and its two masked views."""

    path: str
    text: str
    code: str = ""
    skeleton: str = ""
    literals: dict[int, Literal] = field(default_factory=dict)
    _lines: list[int] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        self.code, self.skeleton, found = _scan(self.text)
        self.literals = {lit.start: lit for lit in found}
        self._lines = [i for i, ch in enumerate(self.text) if ch == "\n"]

    @classmethod
    def read(cls, path: Path, shown: str) -> Source:
        return cls(shown, path.read_text(encoding="utf-8", errors="replace"))

    def line(self, offset: int) -> int:
        """1-based line of an offset."""
        return bisect.bisect_left(self._lines, offset) + 1

    def at(self, offset: int) -> str:
        """``file:line`` of an offset, the form every edge carries."""
        return f"{self.path}:{self.line(offset)}"

    def literal_at(self, offset: int) -> Literal | None:
        """The literal whose opening quote is at ``offset``, skipping blanks before it."""
        i = offset
        while i < len(self.skeleton) and self.skeleton[i] in " \t\r\n":
            i += 1
        return self.literals.get(i)

    def close(self, start: int) -> int:
        """Offset just past the bracket matching the one at ``start``, in the skeleton.

        Unbalanced text returns the end of the file rather than raising: a file being edited
        is still worth reading.
        """
        pairs = {"(": ")", "[": "]", "{": "}"}
        opening = self.skeleton[start]
        closing = pairs[opening]
        depth = 0
        for i in range(start, len(self.skeleton)):
            ch = self.skeleton[i]
            if ch == opening:
                depth += 1
            elif ch == closing:
                depth -= 1
                if depth == 0:
                    return i + 1
        return len(self.skeleton)

    def statement_end(self, start: int) -> int:
        """Where the statement that ``start`` is in ends: a ``;`` or an unmatched closer."""
        depth = 0
        for i in range(start, len(self.skeleton)):
            ch = self.skeleton[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    return i
                depth -= 1
            elif ch == ";" and depth == 0:
                return i
        return len(self.skeleton)


def _scan(text: str) -> tuple[str, str, list[Literal]]:
    code = list(text)
    skel = list(text)
    literals: list[Literal] = []
    n = len(text)
    i = 0
    last = ""  # the last significant token: one character, or a word

    def blank(view: list[str], a: int, b: int) -> None:
        for k in range(a, b):
            if view[k] != "\n":
                view[k] = " "

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            end = text.find("\n", i)
            end = n if end < 0 else end
            blank(code, i, end)
            blank(skel, i, end)
            i = end
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            blank(code, i, end)
            blank(skel, i, end)
            i = end
            continue
        if ch in "'\"":
            end, value = _quoted(text, i)
            literals.append(Literal(i, end, ch, value))
            blank(skel, i + 1, end - 1)
            i, last = end, "lit"
            continue
        if ch == "`":
            end = _template(text, i)
            literals.append(Literal(i, end, "`", text[i + 1 : end - 1]))
            blank(skel, i + 1, end - 1)
            i, last = end, "lit"
            continue
        if ch == "/" and (last == "" or last in _REGEX_AFTER_CHARS or last in _REGEX_AFTER_WORDS):
            end = _regex(text, i)
            blank(skel, i + 1, end - 1)
            i, last = end, "lit"
            continue
        if ch.isalnum() or ch in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            last = text[i:j]
            i = j
            continue
        if not ch.isspace():
            last = ch
        i += 1
    return "".join(code), "".join(skel), literals


def _quoted(text: str, start: int) -> tuple[int, str]:
    """End offset (past the closing quote) and the decoded value of a quoted string."""
    quote = text[start]
    out: list[str] = []
    i = start + 1
    escapes = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            out.append(escapes.get(text[i + 1], text[i + 1]))
            i += 2
            continue
        if ch == quote or ch == "\n":  # a newline ends an unterminated string
            return i + 1, "".join(out)
        out.append(ch)
        i += 1
    return len(text), "".join(out)


def _template(text: str, start: int) -> int:
    """End offset past the closing backtick, with ``${}`` expressions nested."""
    i = start + 1
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "`":
            return i + 1
        if ch == "$" and text[i + 1 : i + 2] == "{":
            i = _expression(text, i + 2)
            continue
        i += 1
    return len(text)


def _expression(text: str, start: int) -> int:
    """Offset past the ``}`` closing a template expression opened just before ``start``."""
    depth = 1
    i = start
    while i < len(text):
        ch = text[i]
        if ch in "'\"":
            i, _ = _quoted(text, i)
            continue
        if ch == "`":
            i = _template(text, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _regex(text: str, start: int) -> int:
    """Offset past a regex literal's flags; a character class may hold a slash."""
    i = start + 1
    in_class = False
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "\n":
            return i
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            i += 1
            while i < len(text) and text[i].isalpha():
                i += 1
            return i
        i += 1
    return len(text)


def template_text(value: str) -> tuple[str, list[str]]:
    """A template's text with each ``${expr}`` as ``{expr}``, and the expressions."""
    out: list[str] = []
    exprs: list[str] = []
    i = 0
    while i < len(value):
        if value.startswith("${", i):
            end = _expression(value, i + 2)
            expr = value[i + 2 : end - 1].strip()
            exprs.append(expr)
            out.append("{" + expr + "}")
            i = end
            continue
        out.append(value[i])
        i += 1
    return "".join(out), exprs
