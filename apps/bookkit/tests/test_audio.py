"""The audiobook: the spoken text said by a local command, encoded by ffmpeg, with a
manifest a reader app syncs by.

The voice is a fake command that writes silence as long as the words it was given and
logs each call, so these tests hear nothing and need no model; ffmpeg is the real one, and
the tests that encode skip, saying so, where it is not installed."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit
from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError

from bookkit import audio, spoken
from bookkit.book import read

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
EN_LINE = "A digit's value depends on its place: in `352` the `5` stands for fifty."
ES_LINE = "El valor de una cifra depende de su posición: en `352` el `5` vale cincuenta."
FAKE = """
import argparse, json, sys, wave
p = argparse.ArgumentParser()
p.add_argument("--log"); p.add_argument("--lang"); p.add_argument("--out")
p.add_argument("--voice", default=""); p.add_argument("--mention", action="store_true")
p.add_argument("--fail", default=""); p.add_argument("--runs", action="store_true")
a = p.parse_args()
text = sys.stdin.read()
if a.fail and a.fail in text:
    open(a.out, "wb").write(b"RIFF")  # half a file, then the failure
    print("the voice cannot say that", file=sys.stderr); sys.exit(1)
with open(a.log, "a", encoding="utf-8") as log:
    said = {"lang": a.lang, "voice": a.voice, "mention": a.mention, "text": text}
    if a.runs:
        said["runs"] = True
    log.write(json.dumps(said) + "\\n")
with wave.open(a.out, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
    w.writeframes(b"\\0\\0" * int(24000 * 0.05 * len(text.split())))
"""
encodes = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


@pytest.fixture
def voice(tmp_path: Path) -> tuple[str, Path]:
    """The fake command and its log of calls."""
    script = tmp_path / "voice" / "fake.py"
    script.parent.mkdir()
    script.write_text(FAKE, encoding="utf-8")
    log = tmp_path / "voice" / "calls.jsonl"
    return f"{sys.executable} {script} --log {log}", log


def calls(log: Path) -> list[dict[str, object]]:
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def build(book: Path, out: Path, tts: str, **kw: object) -> audio.Built:
    return audio.build(read(book), out, tts=tts, **kw)  # type: ignore[arg-type]


@encodes
def test_a_book_is_said_section_by_section_with_its_manifest(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """Each section of the spoken text is an Ogg Opus file; the manifest names it with its
    length, the hash of its audio and of its text (the same as ``spoken --json``), and
    where each segment starts and ends: no pause inside a paragraph, 0.4 s between."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f'{EN_LINE}\nWrite <span class="mention">an</span> before a vowel.')
    out = tmp_path / "audio"
    built = build(book, out, voice[0], voice="calm")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == built.manifest
    assert (manifest["format"], manifest["version"], manifest["book"]) == (
        "bookkit.audio",
        1,
        "arithmetic",
    )
    loaded = read(book)
    expected = spoken.sections(spoken.speak(loaded), loaded)
    assert [i["locator"] for i in manifest["items"]] == [s.locator for s in expected]
    assert [i["text_sha256"] for i in manifest["items"]] == [s.text_sha256 for s in expected]
    first = manifest["items"][1]
    assert first["file"] == "01-numbers-1.1.ogg" and first["title"] == "Place value"
    data = (out / first["file"]).read_bytes()
    assert data[:4] == b"OggS" and b"OpusHead" in data[:200]
    import hashlib

    assert first["sha256"] == hashlib.sha256(data).hexdigest()
    timeline = first["segments"]
    paragraphs = [s["paragraph"] for s in timeline]
    assert len(paragraphs) > len(set(paragraphs))  # a paragraph of three: "Write", "an", "before"
    for a, b in zip(timeline, timeline[1:], strict=False):
        gap = round(b["start"] - a["end"], 3)
        assert gap == (0.4 if b["paragraph"] != a["paragraph"] else 0.0)
    assert first["seconds"] == pytest.approx(timeline[-1]["end"], abs=0.002)
    # Each run says what it reads, as the spoken text has it: a player shows it, and where.
    assert [s["text"] for s in timeline] == [s.text for s in expected[1].segments]
    assert {c["voice"] for c in calls(voice[1])} == {"calm"}
    assert built.said == len(calls(voice[1])) and built.encoded == len(manifest["items"])


@encodes
def test_a_rebuild_says_and_encodes_only_what_changed(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """Every segment is kept by the hash of its text: a second build calls the voice for
    nothing and encodes nothing; a changed sentence is said again, and only its section is
    encoded again. Another voice is another cache."""
    book = copy_book("good")
    out = tmp_path / "audio"
    build(book, out, voice[0])
    again = build(book, out, voice[0])
    assert (again.said, again.encoded) == (0, 0)
    edit(book / N1, EN_LINE, f"{EN_LINE}\nA new sentence to say.")
    changed = build(book, out, voice[0])
    assert changed.encoded == 1 and 1 <= changed.said <= 2
    assert calls(voice[1])[-1]["text"].endswith("A new sentence to say.") or any(
        "A new sentence to say." in str(c["text"]) for c in calls(voice[1])[-2:]
    )
    moved = build(book, out, voice[0], lang="en", per="section")
    assert moved.encoded == 0
    other = build(book, out, voice[0], voice="other")
    assert other.encoded == len(other.manifest["items"]) and other.said > 2


@encodes
def test_each_language_and_mention_is_said_by_its_own_call(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """In the Spanish text an English run is said with ``--lang en``, and a mention with
    ``--mention``; the manifest says each segment's language and marks the mention."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f'{EN_LINE}\nWe write <span class="mention">an</span> before a vowel.')
    edit(
        book / ES1,
        ES_LINE,
        f'{ES_LINE}\nSe escribe <span lang="en" class="mention">an</span> antes de vocal: '
        '<span lang="en">an apple</span>.',
    )
    out = tmp_path / "audio"
    built = build(book, out, voice[0], lang="es")
    said = calls(voice[1])
    assert {"lang": "en", "voice": "", "mention": True, "text": "an"} in said
    assert {"lang": "en", "voice": "", "mention": False, "text": "an apple."} in said
    assert {c["lang"] for c in said} == {"en", "es"}
    item = next(i for i in built.manifest["items"] if i["locator"] == f"{N1}#1.1")
    assert [s for s in item["segments"] if s.get("mention")] == [
        next(s for s in item["segments"] if s.get("mention"))
    ]
    assert built.manifest["lang"] == "es"


@encodes
def test_per_chapter_or_book_and_the_files_it_no_longer_makes_are_removed(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    book = copy_book("good")
    out = tmp_path / "audio"
    build(book, out, voice[0])
    chapters = build(book, out, voice[0], per="chapter")
    assert [i["file"] for i in chapters.manifest["items"]] == ["01-numbers.ogg", "02-fractions.ogg"]
    assert "01-numbers-1.1.ogg" in chapters.removed
    assert sorted(p.name for p in out.glob("*.ogg")) == ["01-numbers.ogg", "02-fractions.ogg"]
    whole = build(book, out, voice[0], per="book")
    assert [(i["file"], i["title"]) for i in whole.manifest["items"]] == [
        ("arithmetic.ogg", "Arithmetic")
    ]
    assert chapters.said == 0 and whole.said == 0  # the same segments, from the cache


def test_without_a_command_it_refuses_naming_the_variable(
    copy_book: Callable[[str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no default voice: unset, it says which variable sets one."""
    monkeypatch.delenv(audio.TTS_ENV, raising=False)
    with pytest.raises(ConfigError, match="BOOKKIT_TTS"):
        audio.build(read(copy_book("good")), tmp_path / "audio")


def test_the_command_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: ``BOOKKIT_TTS`` set, it is the command, split as a shell would, never run
    by one."""
    monkeypatch.setenv(audio.TTS_ENV, "speak --model 'two words'")
    assert audio.tts_command(None) == ["speak", "--model", "two words"]
    assert audio.tts_command("other") == ["other"]


def test_without_ffmpeg_it_refuses(
    copy_book: Callable[[str], Path],
    voice: tuple[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = shutil.which
    monkeypatch.setattr(audio.shutil, "which", lambda n: None if n == "ffmpeg" else real(n))
    with pytest.raises(ConfigError, match="ffmpeg is not installed"):
        build(copy_book("good"), tmp_path / "audio", voice[0])
    assert calls(voice[1]) == []  # refused before saying anything


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_audio_never_goes_into_a_repository(tmp_path: Path) -> None:
    """``GuardError`` for a folder in a git work tree that does not ignore it; one it
    ignores, and one outside any repository, are allowed (the controls)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(GuardError, match="not ignored"):
        audio.guard_out(repo / "audio")
    (repo / ".gitignore").write_text("local/\n", encoding="utf-8")
    audio.guard_out(repo / "local" / "audio")
    audio.guard_out(tmp_path / "elsewhere" / "audio")


@encodes
def test_a_command_that_fails_stops_the_build_with_its_reason(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """The command's last line of error is in the refusal, and nothing half-written is
    kept for the next build to take as said."""
    out = tmp_path / "audio"
    with pytest.raises(ValidationError, match="the voice cannot say that"):
        build(copy_book("good"), out, voice[0] + " --fail Numbers")
    assert not list((out / ".cache").glob("*.part.wav"))
    assert not list((out / ".cache").glob("*.wav"))


def test_per_must_be_section_chapter_or_book() -> None:
    with pytest.raises(ValidationError, match="--per must be one of section, chapter, book"):
        audio.items(read(FIXTURES / "good"), None, "lesson")


def test_file_names() -> None:
    assert audio.file_name("01-numbers.md#1.2") == "01-numbers-1.2.ogg"
    assert audio.file_name("01-numbers.md#1") == "01-numbers-1.ogg"
    assert audio.file_name("01-numbers.md") == "01-numbers.ogg"
    assert audio.file_name("arithmetic") == "arithmetic.ogg"


def test_an_item_counts_what_could_not_be_said() -> None:
    """A section with unsaid items is still made, and says how many: a reader app shows a
    lesson's audio as ready only when it has none."""
    found = audio.items(read(FIXTURES / "good"), None, "section")
    assert sum(i.unsaid for i in found) > 0
    assert any(i.unsaid == 0 for i in found)


@encodes
def test_bookkit_audio_on_the_command_line(
    voice: tuple[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_cli import run

    out = tmp_path / "audio"
    code, shown = run(
        capsys,
        "--json",
        "audio",
        str(FIXTURES / "good"),
        "--out",
        str(out),
        "--tts-command",
        voice[0],
        "--per",
        "chapter",
    )
    assert code == 0
    data = json.loads(shown)["data"]
    assert data["format"] == "bookkit.audio" and len(data["items"]) == 2 and data["encoded"] == 2


def test_one_voice_joins_a_paragraph_and_quotes_the_other_language() -> None:
    from bookkit.audio import Item, one_voice
    from bookkit.spoken import Segment

    item = Item(
        "01-x.md#1.1",
        "T",
        [
            Segment("es", "Lo correcto es", False, 0),
            Segment("en", "She works at a university.", False, 0),
            Segment("en", "a", True, 0),
            Segment("es", ", y sigue.", False, 0),
            Segment("es", "Otro párrafo.", False, 1),
        ],
        "f" * 64,
    )
    said = one_voice(item, "es")
    assert [s.text for s in said.segments] == [
        "Lo correcto es «She works at a university.» «a», y sigue.",
        "Otro párrafo.",
    ]
    assert {s.lang for s in said.segments} == {"es"} and not any(s.mention for s in said.segments)
    assert said.runs[0][2] == {"lang": "en", "text": "a", "mention": True}
    assert said.text_sha256 == item.text_sha256


@encodes
def test_the_manifest_is_written_after_each_item_and_marked_complete_at_the_end(
    copy_book: Callable[[str], Path],
    voice: tuple[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A long build can be followed and published item by item: after each item the manifest
    lists what is made so far, with its times, and is never half written."""
    written: list[dict[str, object]] = []
    real = audio._write_manifest

    def spy(out: Path, manifest: dict[str, object]) -> None:
        written.append(json.loads(json.dumps(manifest)))
        real(out, manifest)

    monkeypatch.setattr(audio, "_write_manifest", spy)
    out = tmp_path / "audio"
    built = build(copy_book("good"), out, voice[0])
    n = len(built.manifest["items"])
    assert [m["complete"] for m in written] == [False] * n + [True]
    assert [len(m["items"]) for m in written[:-1]] == list(range(1, n + 1))  # type: ignore[arg-type]
    assert not (out / "manifest.json.part").exists()
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["complete"] is True


@encodes
def test_parts_split_the_items_into_consecutive_runs(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """--part K/N builds the K-th of N consecutive slices, so N builds together make the whole."""
    book = copy_book("good")
    whole = [i["locator"] for i in build(book, tmp_path / "all", voice[0]).manifest["items"]]
    pieces = [
        [
            i["locator"]
            for i in build(book, tmp_path / f"p{k}", voice[0], part=(k, 2)).manifest["items"]
        ]
        for k in (1, 2)
    ]
    assert pieces[0] + pieces[1] == whole and pieces[0] and pieces[1]


@encodes
def test_sections_build_only_the_items_named(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """--section builds just the items named, so one section can be said again on its own."""
    book = copy_book("good")
    whole = [i["locator"] for i in build(book, tmp_path / "all", voice[0]).manifest["items"]]
    one = build(book, tmp_path / "one", voice[0], sections=[whole[-1]]).manifest["items"]
    assert [i["locator"] for i in one] == [whole[-1]]
    with pytest.raises(NotFoundError):
        build(book, tmp_path / "none", voice[0], sections=["99-none.md#99.1"])


@encodes
def test_runs_give_the_command_each_paragraph_s_runs_as_json(
    copy_book: Callable[[str], Path], voice: tuple[str, Path], tmp_path: Path
) -> None:
    """--runs hands the command a paragraph's runs, each in its language, instead of quotes."""
    book = copy_book("good")
    built = build(book, tmp_path / "out", voice[0], one=True, runs=True)
    made = calls(voice[1])
    assert made and all(c.get("runs") for c in made)
    for call in made:
        given = json.loads(str(call["text"]))
        assert given["lang"] == call["lang"]
        assert given["runs"] and all({"lang", "text"} <= set(r) for r in given["runs"])
    assert built.manifest["items"]
    with pytest.raises(ValidationError):
        build(book, tmp_path / "no", voice[0], runs=True)


def test_wavs_are_joined_with_their_pauses_before_encoding(tmp_path: Path) -> None:
    """The segments and their pauses are joined here into one WAV, sample for sample."""
    import wave as wav_module

    from bookkit.audio import _joined

    paths = []
    for n, frames in enumerate((240, 480)):
        path = tmp_path / f"{n}.wav"
        with wav_module.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x01\x00" * frames)
        paths.append(path)
    into = tmp_path / "whole.wav"
    assert _joined(paths, [0.0, 0.01], into)
    with wav_module.open(str(into), "rb") as w:
        data = w.readframes(w.getnframes())
    assert len(data) == 2 * (240 + 240 + 480)
    assert data[: 2 * 240] == b"\x01\x00" * 240 and data[2 * 240 : 2 * 480] == b"\0" * (2 * 240)
    other = tmp_path / "other.wav"
    with wav_module.open(str(other), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 10)
    assert not _joined([paths[0], other], [0.0, 0.0], tmp_path / "no.wav")
