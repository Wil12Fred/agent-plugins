"""An answer read aloud: its words without their markup, in parts, each made sound by a voice on
this machine.

The voice is a **text-to-speech command** (``SESSIONS_API_SPEECH_COMMAND``), called as
``bookkit audio`` calls one, without a shell::

    CMD --lang en|es --out FILE.wav        # the text on stdin, in UTF-8

It exits 0 having written a WAV file. None is named here, and without one nothing is read.

An answer is cut into parts of a paragraph or so, so that the first is heard while the next is
made: a cold voice takes some seconds to start. Code is not read; a link is read by its words.
A formula is read in words (``O(n)`` is "big O of n", ``x^2`` "x squared"), by the rules of
``mathspeech``: a code span when it is wholly one they are sure of, and in the prose.
Each part's sound is kept under the hash of its words, its language and the command, in a folder
of a bounded size: the oldest go first.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from mathspeech import formulas, say, say_prose

MAX_TEXT = 20_000
"""Characters of an answer that are read; beyond them it is cut."""
PART = 600
"""Characters a part is cut at, at the end of a sentence: about half a minute heard."""
SECONDS = 90
"""What one part may take: a voice loads its model on the first, in some seconds."""
KEEP_BYTES = 300 * 10**6
"""The sound kept: about 3 hours of it."""
KNOWN = 4096
"""Parts whose words are remembered, to be made when they are asked for."""

FENCE = re.compile(r"^\s*(```|~~~)")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
URL = re.compile(r"<?https?://\S+>?")
MARKS = re.compile(r"[*_#>`|~]+")
BULLET = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
RULE = re.compile(r"^\s*(?:[-*_]\s*){3,}$|^\s*\|?[\s:|-]+\|[\s:|-]*$")
SENTENCE = re.compile(r"(?<=[.!?:;])\s+")
CODE = re.compile(r"`([^`\n]+)`")
HELD = re.compile("\ue004([^\ue005]*)\ue005")
"""A code span while the marks are taken away: its own are its words."""
WORD = re.compile(r"[a-záéíóúñü']+", re.IGNORECASE)

_ES = (
    "el la los las de del que y en un una es por con para no se lo al como pero más "
    "ya está son sus su si sí también hay muy esto esta ese esa porque cuando donde "
    "qué cómo"
)
SPANISH = frozenset(_ES.split())
_EN = (
    "the of and to in is it that for on with as are was be this by not or an at from "
    "but have has you your what which when where how there their can will would"
)
ENGLISH = frozenset(_EN.split())


class Unspoken(Exception):
    """Nothing is read: no voice is set, or it failed. The message says which."""


@dataclass(frozen=True)
class Part:
    id: str
    text: str
    lang: str


def language(text: str, fallback: str) -> str:
    """``es`` or ``en``, by the commonest short words each has; ``fallback`` when neither shows."""
    words = [word.lower() for word in WORD.findall(text)]
    spanish = sum(word in SPANISH for word in words) + 2 * sum(
        any(mark in word for mark in "ñáéíóú") for word in words
    )
    english = sum(word in ENGLISH for word in words)
    if spanish == english:
        return fallback
    return "es" if spanish > english else "en"


def paragraphs(markdown: str) -> list[str]:
    """What is said of an answer, by paragraph: no code, no table rules, no markup; a link by its
    words, an address not at all."""
    return [HELD.sub(r"\1", paragraph) for paragraph in _held(markdown)]


def spoken(paragraph: str, lang: str) -> str:
    """A paragraph as it is heard in ``lang``: its formulas in words. A code span is read as a
    formula only when the whole of it is one and the rules are sure of it (``O(n)``), and as
    written when not: code is mostly not math (``make check``, ``send(pid, keys=True)``, a path,
    a flag, a commit)."""
    codes: list[str] = []

    def hold(m: re.Match[str]) -> str:
        codes.append(m.group(1))
        return f"\ue000{len(codes) - 1}\ue001"

    def back(m: re.Match[str]) -> str:
        code = codes[int(m.group(1))]
        if formulas(code) != [(0, len(code))]:
            return code
        said = say(code, lang)
        return said.text if said.confident and said.text else code

    prose, _ = say_prose(HELD.sub(hold, paragraph), lang)
    return " ".join(re.sub("\ue000(\\d+)\ue001", back, prose).split())


def _unmarked(line: str) -> str:
    """The marks of formatting taken away, but not out of a code span."""
    pieces = re.split("(\ue004[^\ue005]*\ue005)", line)
    return "".join(one if one.startswith("\ue004") else MARKS.sub("", one) for one in pieces)


def _held(markdown: str) -> list[str]:
    said: list[str] = []
    now: list[str] = []
    fenced = False

    def close() -> None:
        line = " ".join(" ".join(now).split())
        if any(char.isalnum() for char in line):
            # A heading or an item ends where its words do: the voice pauses there too.
            said.append(line if line[-1] in ".!?:;," else f"{line}.")
        now.clear()

    for line in markdown[:MAX_TEXT].splitlines():
        if FENCE.match(line):
            fenced = not fenced
            close()
            continue
        if fenced or RULE.match(line):
            continue
        if not line.strip():
            close()
            continue
        row = CODE.sub("", line).count("|") > 1  # `|x|` is not a table
        if row or BULLET.match(line) or line.lstrip().startswith("#"):
            close()
        line = BULLET.sub("", line)
        line = LINK.sub(r"\1", line)
        line = URL.sub("", line)
        if row:  # a table's row, by its cells
            line = ", ".join(
                cell.strip() for cell in line.strip().strip("|").split("|") if cell.strip()
            )
        line = CODE.sub(lambda m: f"\ue004{m.group(1)}\ue005", line)
        now.append(_unmarked(line))
        if row:
            close()
    close()
    return said


def parts(markdown: str, lang: str = "") -> list[tuple[str, str]]:
    """``(words, language)`` of each part: a paragraph, or several short ones that are of one
    language, or a long one cut at its sentences. ``lang`` is the language when it is known."""
    whole = lang or language(markdown, "en")
    out: list[tuple[str, str]] = []
    for held in _held(markdown):
        tongue = lang or language(HELD.sub(r"\1", held), whole)
        for piece in _cut(spoken(held, tongue)):
            if out and out[-1][1] == tongue and len(out[-1][0]) + len(piece) < PART // 2:
                out[-1] = (f"{out[-1][0]} {piece}", tongue)
            else:
                out.append((piece, tongue))
    return out


def _cut(paragraph: str) -> list[str]:
    pieces: list[str] = []
    for sentence in SENTENCE.split(paragraph):
        if pieces and len(pieces[-1]) + len(sentence) < PART:
            pieces[-1] = f"{pieces[-1]} {sentence}"
        else:
            pieces.append(sentence[: PART * 2])
    return pieces


class Voice:
    """Makes and keeps the sound of parts; one at a time, since a voice fills the machine."""

    def __init__(self, command: tuple[str, ...], folder: Path, keep: int = KEEP_BYTES) -> None:
        self.command = command
        self.folder = folder
        self.keep = keep
        self.turn = threading.Lock()
        self.lock = threading.Lock()
        self.known: OrderedDict[str, Part] = OrderedDict()

    def split(self, markdown: str, lang: str = "") -> list[Part]:
        """The parts of an answer, each remembered under its id until it is asked for."""
        if not self.command:
            raise Unspoken("no voice is set here: SESSIONS_API_SPEECH_COMMAND names one")
        found = [
            Part(self._id(text, tongue), text, tongue) for text, tongue in parts(markdown, lang)
        ]
        with self.lock:
            for part in found:
                self.known[part.id] = part
                self.known.move_to_end(part.id)
            while len(self.known) > KNOWN:
                self.known.popitem(last=False)
        return found

    def sound(self, part_id: str) -> Path | None:
        """The WAV of a part, made now if it is not kept; ``None`` for an id never split here.
        :class:`Unspoken` when the voice fails."""
        kept = self.folder / f"{part_id}.wav"
        if kept.exists():
            kept.touch()
            return kept
        with self.lock:
            part = self.known.get(part_id)
        if part is None:
            return None
        with self.turn:
            if kept.exists():
                return kept
            self.folder.mkdir(parents=True, exist_ok=True)
            making = self.folder / f".{part_id}.{threading.get_ident()}.wav"
            try:
                done = subprocess.run(
                    [*self.command, "--lang", part.lang, "--out", str(making)],
                    input=part.text.encode(),
                    capture_output=True,
                    timeout=SECONDS,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as failed:
                making.unlink(missing_ok=True)
                raise Unspoken(f"the voice did not answer: {failed}") from None
            if done.returncode != 0 or not making.exists() or making.stat().st_size == 0:
                making.unlink(missing_ok=True)
                why = done.stderr.decode(errors="replace").strip().splitlines()
                raise Unspoken(f"the voice failed: {why[-1] if why else done.returncode}")
            os.replace(making, kept)
            self._trim()
        return kept

    def _id(self, text: str, lang: str) -> str:
        said = "\0".join([*self.command, lang, text])
        return hashlib.sha256(said.encode()).hexdigest()[:32]

    def _trim(self) -> None:
        kept = sorted(self.folder.glob("*.wav"), key=lambda one: one.stat().st_mtime)
        total = sum(one.stat().st_size for one in kept)
        for one in kept:
            if total <= self.keep:
                break
            total -= one.stat().st_size
            one.unlink(missing_ok=True)
