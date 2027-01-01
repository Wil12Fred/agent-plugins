"""A book's audiobook: its spoken text, made sound by a voice on this machine.

bookkit names no voice and ships no model. A **text-to-speech command** (``--tts-command``,
else ``BOOKKIT_TTS``) is called once per segment of the spoken text, without a shell::

    CMD --lang en --out FILE.wav [--voice NAME] [--mention]     # the text on stdin

It exits 0 having written a WAV file. Each segment is a run in one language (a mention, a
word talked about as a word, on its own: ``--mention`` asks for its strong form). Segments
of one paragraph are joined without a pause, paragraphs with :data:`PAUSE` between them,
and ``ffmpeg`` encodes each item as Ogg Opus. Every segment's audio is kept in
``OUT/.cache`` under the hash of its text, language, mention, voice and command, so a
rebuild only says again what changed, and an item whose segments did not change is not
encoded again.

``OUT/manifest.json`` lists each item (a section by default, else a chapter or the whole
book) with its file, its length, the hash of its audio and of its text, and where each
segment starts and ends. The audio is for this machine and the devices it syncs to:
``OUT`` inside a git work tree is refused unless git ignores it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError

from bookkit.book import Book
from bookkit.spoken import Segment, SpokenSection, section_of, sections, speak

FORMAT = "bookkit.audio"
VERSION = 1
TTS_ENV = "BOOKKIT_TTS"
PERS = ("section", "chapter", "book")
BITRATE = "48k"
PAUSE = 0.4
"""Seconds of silence between paragraphs (none inside one)."""
QUOTES = ("«", "»")
"""Around a run in another language when a paragraph is said in one call (``one_voice``)."""
RATE = 48000
"""The sample rate every segment is brought to (Opus's own)."""
TIMEOUT = 600
"""Seconds one segment may take to be said before the command is given up on."""
MANIFEST = "manifest.json"
CACHE = ".cache"


@dataclass
class Item:
    """One file of the audiobook: a section, a chapter or the book."""

    locator: str
    title: str
    segments: list[Segment]
    text_sha256: str
    unsaid: int = 0
    """What the spoken text could not say confidently in it: read anyway, as best it can."""
    file: str = ""
    seconds: float = 0.0
    sha256: str = ""
    timeline: list[dict[str, Any]] = field(default_factory=list)
    runs: list[list[dict[str, Any]]] = field(default_factory=list)
    """With ``one_voice``, each segment's runs in their languages: what a reader shows."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "title": self.title,
            "file": self.file,
            "seconds": round(self.seconds, 3),
            "sha256": self.sha256,
            "text_sha256": self.text_sha256,
            "unsaid": self.unsaid,
            "segments": self.timeline,
        }


@dataclass
class Built:
    manifest: dict[str, Any]
    said: int
    """Segments the command was called for (the others came from the cache)."""
    encoded: int
    """Items encoded again (the others were unchanged)."""
    removed: list[str]


def tts_command(given: str | None) -> list[str]:
    """The command to call, from ``--tts-command`` or ``BOOKKIT_TTS``; refused when neither
    says one: there is no default voice."""
    shown = given if given is not None else os.environ.get(TTS_ENV, "")
    # Without a shell, so ~ is expanded here (~/voice/speak.py).
    argv = [os.path.expanduser(one) if one.startswith("~") else one for one in shlex.split(shown)]
    if not argv:
        raise ConfigError(
            f"no text-to-speech command: set {TTS_ENV} or pass --tts-command "
            "(called as CMD --lang L --out FILE.wav [--voice NAME] [--mention], text on stdin)"
        )
    return argv


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if not found:
        raise ConfigError("ffmpeg is not installed: it encodes the audiobook as Ogg Opus")
    return found


def guard_out(out: Path) -> None:
    """Refuse ``out`` inside a git work tree that does not ignore it: audio is never
    committed, it is built where it is heard."""
    probe = out
    while not probe.exists():
        probe = probe.parent
    git = shutil.which("git")
    if git is None:
        return
    inside = subprocess.run(
        [git, "-C", str(probe), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return
    ignored = subprocess.run(
        # With a trailing slash: an OUT not made yet is matched by a folder's pattern (out/).
        [git, "-C", str(probe), "check-ignore", "-q", str(out.resolve()) + "/"],
        capture_output=True,
        check=False,
    )
    if ignored.returncode != 0:
        raise GuardError(
            f"{out} is inside a git work tree and not ignored: audio never goes into a "
            "repository (build it elsewhere, or ignore the folder)"
        )


def items(book: Book, lang: str | None, per: str) -> list[Item]:
    """What the audiobook is made of, ``per`` section, chapter or book: each item's
    segments, the hash of what is read and how much could not be said confidently."""
    if per not in PERS:
        raise ValidationError(f"--per must be one of {', '.join(PERS)}, not {per!r}")
    found = speak(book, lang)
    parts = sections(found, book)
    unsaid: dict[str, int] = {}
    for item in found.unsaid:
        key = item.locator
        unsaid[key] = unsaid.get(key, 0) + 1
    text = book.text if found.lang == book.meta.language else book.translations[found.lang]
    titles = {c.file: c.title for c in text.chapters}
    groups: dict[str, list[SpokenSection]] = {}
    for part in parts:
        key = {
            "section": part.locator,
            "chapter": part.locator.partition("#")[0],
            "book": book.meta.id,
        }[per]
        groups.setdefault(key, []).append(part)
    out: list[Item] = []
    for key, members in groups.items():
        joined: list[Segment] = []
        for member in members:
            base = joined[-1].paragraph + 1 if joined else 0
            joined += [s._replace(paragraph=s.paragraph + base) for s in member.segments]
        title = (
            members[0].title
            if per == "section"
            else titles.get(key, "")
            if per == "chapter"
            else book.meta.title
        )
        shown = json.dumps([list(s) for s in joined], ensure_ascii=False, separators=(",", ":"))
        out.append(
            Item(
                key,
                title,
                joined,
                hashlib.sha256(shown.encode("utf-8")).hexdigest(),
                sum(n for loc, n in unsaid.items() if _within(loc, key, per)),
            )
        )
    return out


def one_voice(item: Item, language: str) -> Item:
    """``item`` said a paragraph at a time by one voice in ``language``: the runs of a paragraph
    joined into one segment, a run in another language between ``QUOTES`` (a voice that takes
    instructions is told to say those in their language), each run kept for a reader. Its
    ``text_sha256`` stays the hash of what is read."""
    segments: list[Segment] = []
    runs: list[list[dict[str, Any]]] = []
    for segment in item.segments:
        words = segment.text.strip()
        if not words:
            continue
        shown = f"{QUOTES[0]}{words}{QUOTES[1]}" if segment.lang != language else words
        run: dict[str, Any] = {"lang": segment.lang, "text": words}
        if segment.mention:
            run["mention"] = True
        if segments and segments[-1].paragraph == segment.paragraph:
            glue = "" if words[0] in ",.;:!?)]»…" else " "
            last = segments[-1]
            segments[-1] = last._replace(text=last.text + glue + shown)
            runs[-1].append(run)
        else:
            segments.append(Segment(language, shown, False, segment.paragraph))
            runs.append([run])
    return Item(item.locator, item.title, segments, item.text_sha256, item.unsaid, runs=runs)


def _within(locator: str, key: str, per: str) -> bool:
    if per == "book":
        return True
    if per == "chapter":
        return locator.partition("#")[0] == key
    return bool(locator) and section_of(locator) == key


def file_name(locator: str) -> str:
    """``01-numbers.md#1.2`` -> ``01-numbers-1.2.ogg``; ``01-numbers.md`` -> ``01-numbers.ogg``;
    a book id -> ``<id>.ogg``."""
    file, _, anchor = locator.partition("#")
    stem = file[:-3] if file.endswith(".md") else file
    return f"{stem}-{anchor}.ogg" if anchor else f"{stem}.ogg"


def _seconds(path: Path) -> float:
    """A WAV file's length: by its header, else as ffprobe reads it (a float WAV)."""
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError):
        probe = shutil.which("ffprobe")
        if probe is None:
            raise ValidationError(f"{path} is not a WAV file bookkit can read") from None
        shown = subprocess.run(
            [probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            return float(shown.stdout.strip())
        except ValueError:
            raise ValidationError(f"{path} is not audio ffprobe can read") from None


def _say(
    segment: Segment,
    argv: list[str],
    voice: str,
    cache: Path,
    runs: list[dict[str, Any]] | None = None,
) -> tuple[Path, bool]:
    """The WAV of one segment: from the cache, else from the command. ``True`` when the
    command was called. With ``runs``, the command gets them on stdin as JSON (``--runs``),
    each in its language, instead of the text with the other language between quotes."""
    key = json.dumps(
        [segment.lang, segment.text, segment.mention, voice, argv, runs], ensure_ascii=False
    )
    target = cache / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.wav"
    if target.is_file() and target.stat().st_size > 0:
        return target, False
    partial = target.with_suffix(".part.wav")
    call = [*argv, "--lang", segment.lang, "--out", str(partial)]
    if voice:
        call += ["--voice", voice]
    if segment.mention:
        call.append("--mention")
    said = segment.text
    if runs is not None:
        call.append("--runs")
        said = json.dumps({"lang": segment.lang, "runs": runs}, ensure_ascii=False)
    try:
        done = subprocess.run(
            call,
            input=said,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except FileNotFoundError:
        raise ConfigError(f"the text-to-speech command {argv[0]!r} is not found") from None
    except subprocess.TimeoutExpired:
        raise ValidationError(
            f"the text-to-speech command took over {TIMEOUT} s on {segment.text[:60]!r}"
        ) from None
    if done.returncode != 0 or not partial.is_file() or partial.stat().st_size == 0:
        reason = (done.stderr or done.stdout).strip().splitlines()
        partial.unlink(missing_ok=True)
        raise ValidationError(
            f"the text-to-speech command failed on {segment.text[:60]!r} ({segment.lang}): "
            + (reason[-1] if reason else f"exit {done.returncode}, no audio written")
        )
    partial.replace(target)
    return target, True


def _joined(wavs: list[Path], pauses: list[float], into: Path) -> bool:
    """``wavs`` and their pauses written one after the other into one WAV at ``into``, when
    they share one PCM format (else ``False``): joined here, the samples reach the encoder as
    the voice made them. Joined in ffmpeg's filter graph (concat with generated silence), the
    voice came out with a metallic edge the single files do not have."""
    shape = None
    try:
        for wav in wavs:
            with wave.open(str(wav), "rb") as w:
                params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if shape is None:
                shape = params
            elif params != shape:
                return False
    except (wave.Error, EOFError):
        return False
    if shape is None:
        return False
    channels, width, rate = shape
    with wave.open(str(into), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        for wav, pause in zip(wavs, pauses, strict=True):
            if pause > 0:
                out.writeframes(b"\0" * (int(round(rate * pause)) * channels * width))
            with wave.open(str(wav), "rb") as w:
                out.writeframes(w.readframes(w.getnframes()))
    return True


def _encode(wavs: list[Path], pauses: list[float], target: Path, bitrate: str = BITRATE) -> None:
    """``wavs`` one after the other, ``pauses[k]`` seconds of silence before the k-th, as
    Ogg Opus at ``target`` (``bitrate``, 48k by default: transparent for speech)."""
    partial = target.with_suffix(".part.ogg")
    whole = target.with_suffix(".part.wav")
    try:
        if _joined(wavs, pauses, whole):
            command = [_ffmpeg(), "-v", "error", "-y", "-i", str(whole), "-ac", "1"]
            command += ["-c:a", "libopus", "-b:a", bitrate, str(partial)]
            _run_ffmpeg(command, partial)
            partial.replace(target)
            return
    finally:
        whole.unlink(missing_ok=True)
    command = [_ffmpeg(), "-v", "error", "-y"]
    labels: list[str] = []
    filters: list[str] = []
    index = 0
    for wav, pause in zip(wavs, pauses, strict=True):
        if pause > 0:
            command += ["-f", "lavfi", "-t", f"{pause:.3f}", "-i", f"anullsrc=r={RATE}:cl=mono"]
            labels.append(f"[{index}:a]")
            index += 1
        command += ["-i", str(wav)]
        filters.append(f"[{index}:a]aresample={RATE},aformat=channel_layouts=mono[s{index}]")
        labels.append(f"[s{index}]")
        index += 1
    graph = ";".join([*filters, f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[out]"])
    command += ["-filter_complex", graph, "-map", "[out]", "-c:a", "libopus", "-b:a", bitrate]
    _run_ffmpeg([*command, str(partial)], partial)
    partial.replace(target)


def _run_ffmpeg(command: list[str], partial: Path) -> None:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        partial.unlink(missing_ok=True)
        reason = done.stderr.strip().splitlines()
        raise ValidationError(
            "ffmpeg could not encode the audio: " + (reason[-1] if reason else "")
        )


def _say_item(
    item: Item, argv: list[str], voice: str, cache: Path, runs: bool = False
) -> tuple[list[Path], list[float], int]:
    """Say each segment of ``item``, writing its timeline and length: the WAVs, the silence
    before each, and how many the command was called for."""
    wavs: list[Path] = []
    pauses: list[float] = []
    said = 0
    clock, last = 0.0, None
    for segment in item.segments:
        given = item.runs[len(item.timeline)] if runs and item.runs else None
        wav, called = _say(segment, argv, voice, cache, given)
        said += called
        pause = PAUSE if last is not None and segment.paragraph != last else 0.0
        last = segment.paragraph
        length = _seconds(wav)
        clock += pause
        entry: dict[str, Any] = {
            "lang": segment.lang,
            # What is said, so a player can show the text it reads, and where.
            "text": segment.text,
            "start": round(clock, 3),
            "end": round(clock + length, 3),
            "paragraph": segment.paragraph,
        }
        if segment.mention:
            entry["mention"] = True
        if item.runs:
            entry["runs"] = item.runs[len(item.timeline)]
        item.timeline.append(entry)
        clock += length
        wavs.append(wav)
        pauses.append(pause)
    item.seconds = clock
    return wavs, pauses, said


def sample(
    book: Book,
    locator: str,
    out: Path,
    *,
    lang: str | None = None,
    voice: str = "",
    tts: str | None = None,
) -> Item:
    """Say one section (``01-x.md#1.2``, with its subsections, or a chapter's own text,
    ``01-x.md#1``) into the file ``out``, as the audiobook would. Nothing is played, and
    only ``out`` is written."""
    argv = tts_command(tts)
    _ffmpeg()
    if out.suffix != ".ogg":
        raise ValidationError(f"--out {out}: a sample is Ogg Opus, name it .ogg")
    guard_out(out)
    made = {i.locator: i for i in items(book, lang, "section")}
    item = made.get(locator)
    if item is None:
        whole = section_of(locator)
        hint = f"; it is said in {whole}" if whole != locator and whole in made else ""
        raise NotFoundError(f"{locator} is not a section of {book.meta.id}{hint}")
    if not item.segments:
        raise ValidationError(f"{locator} says nothing: there is no audio to make")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bookkit-") as folder:
        wavs, pauses, _said = _say_item(item, argv, voice, Path(folder))
        _encode(wavs, pauses, out)
    item.file = str(out)
    item.sha256 = hashlib.sha256(out.read_bytes()).hexdigest()
    return item


def build(
    book: Book,
    out: Path,
    *,
    lang: str | None = None,
    per: str = "section",
    voice: str = "",
    tts: str | None = None,
    audience: str | None = None,
    one: bool = False,
    chapter: str | None = None,
    part: tuple[int, int] | None = None,
    sections: list[str] | None = None,
    runs: bool = False,
    bitrate: str = BITRATE,
) -> Built:
    """Write the audiobook of ``book`` (already restricted to ``audience`` when one is
    given) under ``out``, and its manifest; refuse before saying anything when the command,
    ffmpeg or a place outside git is missing."""
    argv = tts_command(tts)
    _ffmpeg()
    guard_out(out)
    made = items(book, lang, per)
    language = lang or book.meta.language
    if chapter:
        made = [i for i in made if i.locator.partition("#")[0] == chapter]
        if not made:
            raise NotFoundError(f"no item of {chapter!r} in {book.meta.id}")
    if sections:
        known = {i.locator for i in made}
        missing = [s for s in sections if s not in known]
        if missing:
            raise NotFoundError(f"no item {', '.join(missing)} in {book.meta.id}")
        wanted = set(sections)
        made = [i for i in made if i.locator in wanted]
    if part:
        k, n = part
        if not 1 <= k <= n:
            raise ValidationError(f"--part must be K/N with 1 <= K <= N, not {k}/{n}")
        size = -(-len(made) // n)
        made = made[(k - 1) * size : k * size]
    if not re.fullmatch(r"[1-9][0-9]{0,2}k", bitrate):
        raise ValidationError(f"--bitrate is like 48k or 128k, not {bitrate!r}")
    if runs and not one:
        raise ValidationError("--runs needs --one-voice: the runs are a one-voice paragraph's")
    if one:
        made = [one_voice(i, language) for i in made]
    out.mkdir(parents=True, exist_ok=True)
    cache = out / CACHE
    cache.mkdir(exist_ok=True)
    before = _previous(out / MANIFEST, voice, argv, language, one)
    said = encoded = 0

    def manifest_of(done: list[Item], complete: bool) -> dict[str, Any]:
        # While building, the items not reached yet are listed as the last build had them, when
        # their file is still there: a reader of OUT never loses a section mid-build.
        listed = [i.as_dict() for i in done if i.segments]
        if not complete:
            reached = {i.locator for i in done}
            listed += [
                old
                for i in made
                if i.locator not in reached
                and (old := before.get(i.locator)) is not None
                and (out / str(old.get("file", ""))).is_file()
            ]
        return {
            "format": FORMAT,
            "version": VERSION,
            "book": book.meta.id,
            "lang": language,
            "audience": audience,
            "per": per,
            "voice": voice,
            "command": shlex.join(argv),
            "one_voice": one,
            "complete": complete,
            "items": listed,
        }

    for index, item in enumerate(made):
        item.file = file_name(item.locator)
        wavs, pauses, called = _say_item(item, argv, voice, cache, runs)
        said += called
        target = out / item.file
        old = before.get(item.locator)
        fresh = old is not None and old.get("text_sha256") == item.text_sha256 and target.is_file()
        if wavs and not fresh:
            _encode(wavs, pauses, target, bitrate)
            encoded += 1
        item.sha256 = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else ""
        # After each item: what is made so far, with its times, so a long build can be followed
        # and published item by item; written whole to a temporary file, then put in place.
        _write_manifest(out, manifest_of(made[: index + 1], complete=False))
    files = {item.file for item in made}
    removed = []
    for old_file in sorted(out.glob("*.ogg")):
        if old_file.name not in files:
            old_file.unlink()
            removed.append(old_file.name)
    manifest = manifest_of(made, complete=True)
    _write_manifest(out, manifest)
    return Built(manifest, said, encoded, removed)


def _write_manifest(out: Path, manifest: dict[str, Any]) -> None:
    """``manifest`` as OUT's manifest.json, never half written: a temporary file, then a rename."""
    partial = out / f"{MANIFEST}.part"
    partial.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, out / MANIFEST)


def _previous(
    path: Path, voice: str, argv: list[str], lang: str, one: bool = False
) -> dict[str, dict[str, Any]]:
    """The items of the last build in ``path``, when it was made with the same voice,
    command, language and way of saying (one voice or not); none otherwise (every item is
    encoded again)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (data.get("voice"), data.get("command"), data.get("lang"), bool(data.get("one_voice"))) != (
        voice,
        shlex.join(argv),
        lang,
        one,
    ):
        return {}
    return {i["locator"]: i for i in data.get("items", []) if isinstance(i, dict)}
