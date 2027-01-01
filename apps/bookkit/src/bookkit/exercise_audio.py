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
SENTENCE = re.compile(r"(?<=[.?!])\s+")
OPTION = re.compile(r"^((?:Option|Opción)\s+[A-Za-z0-9]+:)\s+(.+)$", re.IGNORECASE)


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
    found: list[Segment] = []
    for sentence in SENTENCE.split(words.strip()):
        sentence = sentence.strip()
        if not sentence:
            continue
        option = OPTION.match(sentence)
        if option:
            label, text = option.groups()
            found.append(Segment(lang, label, False, 0))
            found.append(Segment(lang, text, len(text.rstrip(".?!").split()) == 1, 0))
        else:
            found.append(Segment(lang, sentence, False, 0))
    return found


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
        known = {str(i["id"]) for i in items if str(i["id"]) in spoken}
        missing = [one for one in ids if one not in known]
        if missing:
            raise NotFoundError(f"no spoken exercise {', '.join(missing)} in {bank}")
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
    cache = out / audio.CACHE
    cache.mkdir(exist_ok=True)
    before = audio._previous(out / audio.MANIFEST, voice, argv, lang)
    # With ids only those are said again: the others stay listed as they were.
    kept = [old for key, old in before.items() if key not in set(ids)] if ids else []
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
            # Kept so an earlier build is read back by audio._previous.
            "one_voice": False,
            "complete": complete,
            "items": sorted(listed, key=lambda e: str(e.get("locator"))),
        }

    for index, item in enumerate(made):
        item.file = audio.file_name(item.locator)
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
