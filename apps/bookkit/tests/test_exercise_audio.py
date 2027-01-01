"""Exercises made sound: the spoken map said by the audiobook's voice, one file per exercise.

The voice is test_audio's fake command (silence as long as the words, each call logged);
ffmpeg is the real one, and the tests that encode skip where it is not installed."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from opscore.errors import NotFoundError, ValidationError
from test_audio import voice  # noqa: F401  (the fixture)

from bookkit import exercise_audio

encodes = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
BANK = [
    {
        "id": "ex-a",
        "type": "choice",
        "cefr": "A1",
        "prompt": "I have ___ idea.",
        "options": [{"id": "A", "text": "a"}, {"id": "B", "text": "an"}],
    },
    {"id": "ex-b", "type": "fill-blank", "cefr": "A1", "prompt": "I ___ from Peru."},
    {"id": "ex-c", "type": "choice", "cefr": "A2", "prompt": "She ___ here."},
    {"id": "ex-d", "type": "choice", "cefr": "A1", "prompt": "Look.", "media": {"image": "x"}},
]
SPOKEN = {
    "ex-a": "Complete the sentence: I have blank idea. Option A: a. Option B: an.",
    "ex-b": "Complete the sentence: I blank from Peru.",
    "ex-c": "Complete the sentence: She blank here.",
    "ex-d": "Look at the picture.",
}


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    path = tmp_path / "content" / "bank.json"
    (path.parent / "spoken").mkdir(parents=True)
    path.write_text(json.dumps(BANK), encoding="utf-8")
    (path.parent / "spoken" / "en.json").write_text(json.dumps(SPOKEN), encoding="utf-8")
    return path


def calls(log: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_an_option_is_said_apart_and_one_word_as_a_mention() -> None:
    said = exercise_audio.segments(SPOKEN["ex-a"], "en")
    assert [(s.text, s.mention) for s in said] == [
        ("Complete the sentence: I have blank idea.", False),
        ("Option A:", False),
        ("a.", True),
        ("Option B:", False),
        ("an.", True),
    ]
    assert {s.paragraph for s in said} == {0}


def test_only_the_matching_speakable_exercises_are_chosen(bank: Path) -> None:
    chosen = exercise_audio.chosen(bank, "en", {"cefr": "A1"})
    assert [i.locator for i in chosen] == ["ex-a", "ex-b"]


def test_without_a_spoken_map_it_refuses(tmp_path: Path) -> None:
    path = tmp_path / "bank.json"
    path.write_text(json.dumps(BANK), encoding="utf-8")
    with pytest.raises(NotFoundError, match="narrate-exercises"):
        exercise_audio.chosen(path, "en", {})


@encodes
def test_one_file_per_exercise_and_only_changes_said_again(
    bank: Path,
    tmp_path: Path,
    voice: tuple[str, Path],  # noqa: F811
) -> None:
    command, log = voice
    out = tmp_path / "audio"
    built = exercise_audio.build(bank, out, lang="en", where={"cefr": "A1"}, tts=command)
    assert sorted(p.name for p in out.glob("*.ogg")) == ["ex-a.ogg", "ex-b.ogg"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["complete"] and [i["id"] for i in manifest["items"]] == ["ex-a", "ex-b"]
    assert all(i["seconds"] > 0 and i["segments"] for i in manifest["items"])
    assert built.said == 6 and built.encoded == 2
    assert [c["text"] for c in calls(log) if c["mention"]] == ["a.", "an."]

    again = exercise_audio.build(bank, out, lang="en", where={"cefr": "A1"}, tts=command)
    assert (again.said, again.encoded) == (0, 0)

    changed = dict(SPOKEN, **{"ex-b": "Complete the sentence: I blank from Lima."})
    (bank.parent / "spoken" / "en.json").write_text(json.dumps(changed), encoding="utf-8")
    redone = exercise_audio.build(bank, out, lang="en", ids=["ex-b"], where={}, tts=command)
    assert (redone.said, redone.encoded) == (1, 1)
    listed = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]
    assert [i["id"] for i in listed] == ["ex-a", "ex-b"]


@pytest.mark.parametrize(
    "words",
    [
        "Choose: Option A: a, Option B: an.",
        "Choose. Option A: a; Option B: an.",
        "Choose. Option A, a. Option B, an.",
    ],
)
def test_an_option_is_found_whatever_follows_its_letter(words: str) -> None:
    said = exercise_audio.segments(words, "en")
    assert [(s.text, s.mention) for s in said] == [
        ("Choose:" if words.startswith("Choose:") else "Choose.", False),
        ("Option A:", False),
        ("a.", True),
        ("Option B:", False),
        ("an.", True),
    ]


def test_an_abbreviation_does_not_end_a_sentence_nor_an_option() -> None:
    said = exercise_audio.segments("Meet Mr. Smith at 6:00 a.m. today. Option A: Mr. Smith.", "en")
    assert [(s.text, s.mention) for s in said] == [
        ("Meet Mr. Smith at 6:00 a.m. today.", False),
        ("Option A:", False),
        ("Mr. Smith.", False),
    ]


@pytest.mark.parametrize("bad", ["../x", "a/b", "a#b"])
def test_an_id_that_cannot_name_a_file_is_refused(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "bank.json"
    (tmp_path / "spoken").mkdir()
    path.write_text(json.dumps([dict(BANK[1], id=bad)]), encoding="utf-8")
    (tmp_path / "spoken" / "en.json").write_text(json.dumps({bad: "Say it."}), encoding="utf-8")
    with pytest.raises(ValidationError, match="cannot name a file"):
        exercise_audio.chosen(path, "en", {})


def test_an_id_that_cannot_be_said_is_refused(bank: Path) -> None:
    with pytest.raises(NotFoundError, match="ex-d"):
        exercise_audio.chosen(bank, "en", {}, ["ex-d"])


@encodes
def test_only_some_after_a_change_of_voice_is_refused(
    bank: Path,
    tmp_path: Path,
    voice: tuple[str, Path],  # noqa: F811
) -> None:
    command, _log = voice
    out = tmp_path / "audio"
    exercise_audio.build(bank, out, lang="en", where={"cefr": "A1"}, tts=command)
    with pytest.raises(ValidationError, match="build it whole again"):
        exercise_audio.build(bank, out, lang="en", where={}, ids=["ex-b"], voice="Y", tts=command)
    again = exercise_audio.build(
        bank, out, lang="en", where={"cefr": "A1"}, bitrate="64k", tts=command
    )
    assert (again.said, again.encoded) == (0, 2)
