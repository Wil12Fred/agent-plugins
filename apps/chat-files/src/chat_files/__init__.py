"""What the app attaches to a message: kept on this machine, where a session can read it.

A file is stored as it came, in a folder of its own. What a model cannot take in directly is
prepared: still frames of a video, and the words of a recording when a transcriber is set. A file
lives for :data:`KEEP_SECONDS`. Any server with a chat may keep its files with this.
"""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

MAX_FILE = 200_000_000
"""Bytes of one file: some minutes of a phone's video."""
MAX_FILES = 10
"""Files with one message."""
KEEP_SECONDS = 30 * 86_400
ID = re.compile(r"^[0-9a-f]{16}$")
FRAMES = 6
"""Still frames taken of a video."""
PREPARE_SECONDS = 120
"""Seconds the frames, or the transcript, may take."""
MOST_INLINE = 50_000
"""Characters of text files put in one message to a model that opens none: with the message they
are one argument of a program, which Linux limits to 128 kB."""
MOST_SAID = 20_000
"""Characters of a transcript kept."""
PICTURES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
"""What the models take as a picture."""


class Source(Protocol):
    """Where a file's bytes come from: a request's body, or anything that reads."""

    def read(self, size: int, /) -> bytes: ...


class Refused(Exception):
    """A file that cannot be taken; the message says why."""


class Unheard(Exception):
    """A recording whose words could not be had; the message says why."""


MOST_HEARD = 25_000_000
"""Bytes of one spoken turn: minutes of speech, compressed."""
SOUNDS = {
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/3gpp": ".3gp",
}
"""What a phone or a browser records, and the ending a transcriber knows it by."""
SILENT = "no words were heard in it"


@dataclass(frozen=True)
class Kept:
    id: str
    name: str
    type: str
    size: int
    path: str
    seconds: float | None = None
    frames: tuple[str, ...] = field(default_factory=tuple)
    said: str = ""
    note: str = ""
    """What could not be prepared, in words for the person."""

    def shown(self) -> dict[str, object]:
        """For the app: where it lies stays here."""
        keys = ("id", "name", "type", "size", "seconds", "said", "note")
        return {key: getattr(self, key) for key in keys}


def safe_name(name: str) -> str:
    """The file's own name, without what would leave its folder or read as an option. Spaces go
    too: a session may put the path in a command."""
    last = re.split(r"[/\\]", name)[-1]
    cleaned = re.sub(r"[^\w.()-]+", "_", last).lstrip(".-")
    stem, dot, end = cleaned.rpartition(".")
    if not dot:
        return cleaned[:80] or "file"
    return f"{stem[:70] or 'file'}.{end[:10]}" if end else (stem[:80] or "file")


class Files:
    def __init__(self, folder: Path, transcriber: tuple[str, ...] = ()) -> None:
        self.folder, self.transcriber = folder, transcriber

    def keep(self, source: Source, size: int, name: str, kind: str) -> Kept:
        """Store ``size`` bytes of ``source`` and prepare them."""
        self.sweep()
        key = secrets.token_hex(8)
        folder = self.folder / key
        folder.mkdir(parents=True, mode=0o700)
        path = folder / safe_name(name)
        try:
            left = size
            with path.open("xb") as out:
                while left > 0 and (part := source.read(min(left, 1 << 20))):
                    out.write(part)
                    left -= len(part)
            if left:
                raise Refused("the file stopped arriving before its end")
            path.chmod(0o600)
            kind = kind.partition(";")[0].strip().lower()
            if not re.fullmatch(r"[a-z]+/[a-z0-9.+-]+", kind) or kind == "application/octet-stream":
                kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            kept = self._prepare(Kept(key, name[:200] or path.name, kind, size, str(path)), folder)
            (folder / ".about.json").write_text(json.dumps(asdict(kept)), encoding="utf-8")
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return kept

    def hear(self, source: Source, size: int, kind: str) -> str:
        """The words of a spoken turn of ``size`` bytes, ``""`` when none were heard. It is not
        kept: written for the transcriber and deleted once it has answered. Raises
        :class:`Refused` for what is no recording, :class:`Unheard` when it was not transcribed."""
        if not self.transcriber:
            raise Unheard("no transcriber is set on the PC")
        end = SOUNDS.get(kind.partition(";")[0].strip().lower())
        if end is None:
            raise Refused(f"send a recording: one of {', '.join(sorted(SOUNDS))}")
        folder = self.folder / f"hear-{secrets.token_hex(8)}"
        folder.mkdir(parents=True, mode=0o700)
        try:
            path = folder / f"turn{end}"
            left = size
            with path.open("xb") as out:
                while left > 0 and (part := source.read(min(left, 1 << 20))):
                    out.write(part)
                    left -= len(part)
            if left:
                raise Refused("the recording stopped arriving before its end")
            said, why = self._transcribed(path)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        if why and why != SILENT:
            raise Unheard(why)
        return said

    def of(self, keys: list[str]) -> list[Kept]:
        found = []
        for key in keys:
            try:
                if not ID.match(key):
                    raise ValueError
                about = json.loads((self.folder / key / ".about.json").read_text(encoding="utf-8"))
                found.append(Kept(**{**about, "frames": tuple(about["frames"])}))
            except (OSError, ValueError, TypeError, KeyError):
                raise Refused("an attached file is no longer here: attach it again") from None
        return found

    def drop(self, key: str) -> None:
        if ID.match(key):
            shutil.rmtree(self.folder / key, ignore_errors=True)

    def sweep(self) -> None:
        """Delete what is older than :data:`KEEP_SECONDS`; only folders this class made."""
        old = time.time() - KEEP_SECONDS
        for about in self.folder.glob("*/.about.json"):
            if ID.match(about.parent.name) and about.stat().st_mtime < old:
                shutil.rmtree(about.parent, ignore_errors=True)

    # --- preparing ---------------------------------------------------------------
    def _prepare(self, kept: Kept, folder: Path) -> Kept:
        family = kept.type.partition("/")[0]
        if family not in ("audio", "video"):
            return kept
        about = asdict(kept)
        seconds = about["seconds"] = _seconds(Path(kept.path))
        notes = []
        if family == "video":
            about["frames"] = tuple(_frames(Path(kept.path), folder, seconds))
            if not about["frames"]:
                notes.append("no still frames could be taken of it")
        about["said"], why = self._transcribed(Path(kept.path))
        if why:
            notes.append(why)
        about["note"] = "; ".join(notes)
        return Kept(**about)

    def _transcribed(self, path: Path) -> tuple[str, str]:
        if not self.transcriber:
            return "", "not transcribed: no transcriber is set on the PC"
        try:
            done = subprocess.run(
                [*self.transcriber, str(path)],
                capture_output=True,
                text=True,
                timeout=PREPARE_SECONDS,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "", "it could not be transcribed"
        if done.returncode:
            return "", "it could not be transcribed"
        said = done.stdout.strip()[:MOST_SAID]
        return said, "" if said else SILENT


def _run(command: list[str]) -> str:
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=PREPARE_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


def _seconds(path: Path) -> float | None:
    said = _run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    try:
        return round(float(said.strip()), 1)
    except ValueError:
        return None


def _frames(path: Path, folder: Path, seconds: float | None) -> list[str]:
    """Up to :data:`FRAMES` pictures spread over the video, at most 1280 wide."""
    every = max((seconds or FRAMES) / FRAMES, 0.5)
    _run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(path),
            "-vf",
            f"fps=1/{every:.3f},scale='min(1280,iw)':-2",
            "-frames:v",
            str(FRAMES),
            str(folder / "frame-%d.jpg"),
        ]
    )
    return [str(frame) for frame in sorted(folder.glob("frame-*.jpg"))]


# --- in a message -----------------------------------------------------------------


def _line(one: Kept) -> str:
    size = f"{one.size / 1e6:.1f} MB" if one.size >= 1e6 else f"{max(one.size / 1e3, 0.1):.1f} kB"
    length = f", {one.seconds:g} s" if one.seconds else ""
    return f"({one.type}, {size}{length})"


def _words(one: Kept) -> list[str]:
    if one.said:
        return [f"  What is said in it: {one.said}"]
    return (
        [f"  ({one.note})"] if one.note and one.type.partition("/")[0] in ("audio", "video") else []
    )


def for_session(text: str, files: list[Kept]) -> str:
    """The message to a session, which opens files itself: each by its path."""
    if not files:
        return text
    lines = ["Attached files, on this computer:"]
    for one in files:
        lines.append(f"- {one.path} {_line(one)}")
        if one.frames:
            lines.append(f"  Still frames of it: {', '.join(one.frames)}")
        lines += _words(one)
    return "\n".join([*([text, ""] if text else []), *lines])


def for_chat(text: str, files: list[Kept]) -> str:
    """The message to a chat, which opens none: texts are put in it, and pictures named with the
    ``@`` that makes the model's own program send them along."""
    if not files:
        return text
    lines, left = ["Attached by the user:"], MOST_INLINE
    for one in files:
        path = Path(one.path)
        if one.type in PICTURES:
            lines.append(f"- a picture: @{path}")
        elif one.frames:
            lines.append(
                f"- still frames of a video {_line(one)}: {' '.join('@' + f for f in one.frames)}"
            )
            lines += _words(one)
        elif one.said or one.type.startswith("audio/"):
            lines += [f"- a recording {_line(one)}", *_words(one)]
        else:
            inside = _text(path, left)
            if inside is None:
                raise Refused(f"a chat cannot open {one.name}: attach it in a session of the PC")
            left = max(0, left - len(inside))
            lines += [f"- {path.name}:", "", "~~~~", inside, "~~~~"]
    return "\n".join([*([text, ""] if text else []), *lines])


def needs_sight(files: list[Kept]) -> bool:
    return any(one.type in PICTURES or one.frames for one in files)


def _text(path: Path, most: int) -> str | None:
    """A text file's words, at most ``most`` of them; None when it is not text."""
    try:
        with path.open("rb") as opened:
            raw = opened.read(MOST_INLINE * 4)
    except OSError:
        return None
    if b"\0" in raw:
        return None
    words = raw.decode("utf-8", errors="replace")
    if words.count("�") > max(3, len(words) // 100):
        return None
    cut = len(words) > most or path.stat().st_size > len(raw)
    return words[:most] + ("\n[cut here: the file goes on]" if cut else "")
