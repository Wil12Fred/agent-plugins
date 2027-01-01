"""Exercises made sound: each exercise's spoken text (its spoken map) said by a local voice.

The words come from the spoken map beside the bank (``spoken/<lang>.json``, written by
``narrate-exercises``); the voice is the audiobook's: the same text-to-speech command
(``--tts-command``, else ``BOOKKIT_TTS``), called once per sentence, the same cache under
``OUT/.cache`` and the same Ogg Opus encoding (:mod:`bookkit.audio`). An option's text is said
on its own, as a word talked about (``--mention``) when it is one word, so "a" is said in
full and not as a weak "uh".

One file per exercise, ``OUT/<id>.ogg``, and ``OUT/manifest.json``: each exercise's file,
length, hashes and where each sentence starts and ends. An exercise whose text did not change
is not encoded again. As a book's audio, ``OUT`` inside a git work tree is refused unless git
ignores it.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import NotFoundError, ValidationError

from bookkit import audio, exercise_narration
from bookkit.spoken import Segment

FORMAT = "bookkit.exercise-audio"
VERSION = 1
CACHE = ".cache"
"""Each sentence's WAV, kept in OUT under its hash: a rebuild only says what changed."""
SPLIT = 2
"""How the words are cut into what the voice is given: a change says every exercise again."""
SENTENCE = re.compile(r"(?<=[.?!])\s+")
ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|vs|etc|Sra|Srta|Dra)|\b(?:[a-z]\.){1,2}[a-z])\.$",
    re.IGNORECASE,
)
"""A sentence piece ending here goes on: "Mr. Smith", "6:00 a.m. today"."""
OPTION = re.compile(r"\b(Option|Opción)\s+([A-Za-z0-9])\b\s*[:,.;]?\s*", re.IGNORECASE)
"""Where an option begins, whatever punctuation follows its letter."""
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


@dataclass
class Built:
    manifest: dict[str, Any]
    said: int
    encoded: int
    removed: list[str]


def segments(words: str, lang: str) -> list[Segment]:
    """``words`` a sentence at a time, all in one paragraph (no pause is added: the voice ends
    each clip with the pause its punctuation asks for); an option's letter and its text apart,
    the text a mention when it is one word."""
    marks = list(OPTION.finditer(words))
    head = words[: marks[0].start()] if marks else words
    found = [Segment(lang, one, False, 0) for one in _sentences(head)]
    for k, mark in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(words)
        text = words[mark.end() : end].strip().rstrip(",;").strip()
        found.append(Segment(lang, f"{mark.group(1)} {mark.group(2)}:", False, 0))
        if not text:
            continue
        if text[-1] not in ".?!":
            text += "."
        found.append(Segment(lang, text, len(text.rstrip(".?!").split()) == 1, 0))
    return found


def _sentences(text: str) -> list[str]:
    pieces: list[str] = []
    for piece in SENTENCE.split(text.strip()):
        if pieces and ABBREVIATION.search(pieces[-1]):
            pieces[-1] += " " + piece
        elif piece.strip():
            pieces.append(piece.strip())
    return pieces


def chosen(
    bank: Path, lang: str, where: dict[str, str], ids: list[str] | None = None
) -> list[audio.Item]:
    """The bank's speakable exercises matching ``where`` (or only ``ids``) that have words in
    the spoken map, in the bank's order."""
    spoken = exercise_narration.read_map(exercise_narration.map_path(bank, lang))
    if not spoken:
        raise NotFoundError(
            f"no spoken map at {exercise_narration.map_path(bank, lang)}: "
            "run narrate-exercises first"
        )
    items = exercise_narration.load(bank)
    if ids:
        known = {
            str(i["id"])
            for i in items
            if str(i["id"]) in spoken and exercise_narration.speakable(i)
        }
        missing = [one for one in ids if one not in known]
        if missing:
            raise NotFoundError(f"no speakable, spoken exercise {', '.join(missing)} in {bank}")
    made: list[audio.Item] = []
    for item in items:
        key = str(item["id"])
        words = spoken.get(key)
        if not words or (ids and key not in ids):
            continue
        if not ids and not (
            exercise_narration.matches(item, where) and exercise_narration.speakable(item)
        ):
            continue
        if not SAFE_ID.fullmatch(key) or ".." in key:
            # The id names its file: never one that leaves OUT or that two ids could share.
            raise ValidationError(f"exercise id {key!r} cannot name a file (A-Z a-z 0-9 . _ -)")
        digest = hashlib.sha256(words.encode("utf-8")).hexdigest()
        made.append(audio.Item(key, str(item.get("title") or ""), segments(words, lang), digest))
    return made


def build(
    bank: Path,
    out: Path,
    *,
    lang: str,
    where: dict[str, str],
    ids: list[str] | None = None,
    voice: str = "",
    tts: str | None = None,
    bitrate: str = audio.BITRATE,
    log: Callable[[str], None] | None = None,
) -> Built:
    """Write each chosen exercise's audio under ``out`` and its manifest. With ``ids``, only
    those, and no other file is removed; else a file of an exercise no longer chosen is."""
    argv = audio.tts_command(tts)
    audio._ffmpeg()
    audio.guard_out(out)
    if not re.fullmatch(r"[1-9][0-9]{0,2}k", bitrate):
        raise ValidationError(f"--bitrate is like 48k or 128k, not {bitrate!r}")
    made = chosen(bank, lang, where, ids)
    if not made:
        raise NotFoundError(f"no exercise of {bank} matches and has spoken words in {lang}")
    out.mkdir(parents=True, exist_ok=True)
    cache = out / CACHE
    cache.mkdir(exist_ok=True)
    before, last = _previous(out, voice, argv, lang, bitrate)
    if ids and last is not None and not before:
        raise ValidationError(
            f"{out} was built with another voice, command, language, bitrate or way of cutting "
            "the words: build it whole again, not only --id"
        )
    # With ids only those are said again: the others stay listed as they were, as does what
    # chose them.
    kept = [old for key, old in before.items() if key not in set(ids)] if ids else []
    if ids and last is not None:
        where = dict(last.get("where") or {})
    said = encoded = 0

    def manifest_of(done: list[audio.Item], complete: bool) -> dict[str, Any]:
        listed = [i.as_dict() for i in done]
        reached = {i.locator for i in done}
        if not complete:
            listed += [
                old
                for i in made
                if i.locator not in reached
                and (old := before.get(i.locator)) is not None
                and (out / str(old.get("file", ""))).is_file()
            ]
        listed += [old for old in kept if (out / str(old.get("file", ""))).is_file()]
        for entry in listed:
            entry["id"] = entry.get("locator")
        return {
            "format": FORMAT,
            "version": VERSION,
            "bank": bank.name,
            "lang": lang,
            "where": where,
            "voice": voice,
            "command": shlex.join(argv),
            "bitrate": bitrate,
            "split": SPLIT,
            # Kept so an earlier build is read back by audio._previous.
            "one_voice": False,
            "complete": complete,
            "items": sorted(listed, key=lambda e: str(e.get("locator"))),
        }

    for index, item in enumerate(made):
        item.file = f"{item.locator}.ogg"
        wavs, pauses, called = audio._say_item(item, argv, voice, cache)
        said += called
        target = out / item.file
        old = before.get(item.locator)
        fresh = old is not None and old.get("text_sha256") == item.text_sha256 and target.is_file()
        if not fresh:
            audio._encode(wavs, pauses, target, bitrate)
            encoded += 1
        item.sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
        audio._write_manifest(out, manifest_of(made[: index + 1], complete=False))
        if log and (index + 1) % 50 == 0:
            log(f"{index + 1}/{len(made)} exercises, {said} sentence(s) said")
    removed: list[str] = []
    if not ids:
        files = {item.file for item in made}
        for old_file in sorted(out.glob("*.ogg")):
            if old_file.name not in files:
                old_file.unlink()
                removed.append(old_file.name)
    manifest = manifest_of(made, complete=True)
    audio._write_manifest(out, manifest)
    return Built(manifest, said, encoded, removed)


def _previous(
    out: Path, voice: str, argv: list[str], lang: str, bitrate: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """The last build's items, when it was made the same way (else none: all is encoded
    again), and its manifest, when there is one."""
    path = out / audio.MANIFEST
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, None
    if not isinstance(last, dict):
        return {}, None
    same = (last.get("bitrate"), last.get("split")) == (bitrate, SPLIT)
    return (audio._previous(path, voice, argv, lang) if same else {}), last
