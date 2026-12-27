"""``narration-check``, the narration rules of ``check`` and ``audio-sample``.

Every rule is broken on a copy of the good fixture book beside the same narration unbroken:
a report that called everything wrong, or nothing, would fail here."""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import edit
from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError
from test_audio import FAKE
from test_cli import run
from test_narration import N1, narrate, source

from bookkit import audience, audio, narration, narration_check, spoken
from bookkit.book import read
from bookkit.rules import check

encodes = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
Copy = Callable[[str], Path]


def body(book: Path, times: float = 1.0, anchor: str = "1.1") -> str:
    """A narration ``times`` as long as the reading it replaces (its title is 4 words)."""
    return " ".join(["word"] * (round(source(book, anchor)[1] * times) - 4))


def rules_of(book: Path) -> list[tuple[str, str]]:
    return [
        (p.rule, p.message)
        for p in check(read(book)).problems
        if p.where.startswith(narration.FOLDER)
    ]


def lengthen(book: Path) -> None:
    """Make 1.1's own text long enough that the allowance for a short source is not used."""
    edit(book / N1, "stands for fifty.", "stands for fifty. " + "More words here. " * 30)


TEXT = """# <a id="1"></a>1 Numbers

## <a id="1.1"></a>1.1 Place value

A digit is worth what its place says, so the same digit may be worth five or fifty.

### <a id="1.1.1"></a>1.1.1 Reading one

Count the places from the right.
"""


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A book, and its translation, whose every word a voice can say."""
    book = tmp_path / "books" / "plain"
    (book / "translations" / "es").mkdir(parents=True)
    (book / "book.toml").write_text(
        'id = "plain"\ntitle = "Plain"\nlanguage = "en"\n', encoding="utf-8"
    )
    for folder in (book, book / "translations" / "es"):
        (folder / N1).write_text(TEXT, encoding="utf-8")
        (folder / "02-more.md").write_text(
            '# <a id="2"></a>2 More\n\nNothing else.\n', encoding="utf-8"
        )
    return book


# --- the form: `check` ---------------------------------------------------------------------


def test_a_well_formed_narration_passes_both(copy_book: Copy) -> None:
    """The control of every rule below: spans, mentions and an exercise mark, no problem."""
    book = copy_book("good")
    narrate(
        book,
        '<!-- a note -->\nIn Spanish, <span lang="es">una cifra</span>, a digit; '
        'write <span class="mention">an</span>.\n\n[[exercise ex-place-value-choice]]\n\nDone.',
        anchor="1.1.1",
        level=3,
    )
    assert rules_of(book) == []
    report = narration_check.check(read(book), "en")
    assert {p.rule for p in report.problems} <= {"narration-length"}  # a few words only
    assert [e.state for e in report.entries] == ["fresh"]


@pytest.mark.parametrize(
    ("text", "rule", "message"),
    [
        ('<span lang="español">una</span>', "lang-span", "is not a language tag"),
        ('<span lang="es">una\ncifra</span>', "lang-span", "on one line"),
        ('<span lang="es">a <span lang="en">b</span></span>', "lang-span", "inside another"),
        ("<span>una</span>", "lang-span", "a span other than"),
        ("[[exercise ex-none]]", "narration", "1.1.1 has no exercise ex-none"),
        (
            "[[exercise ex-place-value-choice]]\n\n[[exercise ex-place-value-choice]]",
            "narration",
            "twice",
        ),
        ("[[bogus]]", "narration", "unknown mark"),
        ("Now some. [[exercises]]", "narration", "a paragraph of its own"),
        ("Now some.\n[[exercises]]", "narration", "a paragraph of its own"),
        ("Words <!-- a note --> read.", "narration", "read aloud"),
        ("<!-- a note --> lost words", "narration", "is not read"),
        ("# A heading", "narration", "without the book's anchor"),
    ],
)
def test_check_refuses_a_malformed_body(
    copy_book: Copy, text: str, rule: str, message: str
) -> None:
    """Each of these would be said wrong, literally or not at all, with nothing to tell the
    writer; ``narration-check`` reports the same."""
    book = copy_book("good")
    narrate(book, text, anchor="1.1.1", level=3)
    found = rules_of(book)
    assert any(r == rule and message in m for r, m in found), found
    reported = narration_check.check(read(book), "en").problems
    assert any(p.rule == rule and message in p.message for p in reported)


def test_check_refuses_an_entry_the_book_has_no_heading_for(copy_book: Copy) -> None:
    book = copy_book("good")
    file = narrate(book, "Words.")
    edit(file, 'id="1.1"', 'id="1.99"')
    assert rules_of(book) == [("narration", f"1.99 is not a heading of {N1}")]
    assert narration_check.check(read(book), "en").entries[0].state == "unknown"


def test_check_refuses_another_level(copy_book: Copy) -> None:
    book = copy_book("good")
    narrate(book, "Words.", level=3)
    assert rules_of(book) == [("narration", "1.1 is at level 3, the book's at 2")]


def test_check_refuses_an_unstamped_entry_and_one_without_a_title(copy_book: Copy) -> None:
    book = copy_book("good")
    narrate(book, "Words.", stamp="")
    assert rules_of(book) == [("narration", "1.1 has no stamp")]
    narrate(book, "Words.", title="")
    assert rules_of(book) == [("narration", "1.1 has no title to say")]


def test_check_refuses_files_nobody_hears(copy_book: Copy) -> None:
    """A folder of a language, or a file of a chapter, the book lacks is never played."""
    book = copy_book("good")
    file = narrate(book, "Words.")
    assert rules_of(book) == []
    shutil.copy(file, file.with_name("09-none.md"))
    (book / "narration" / "fr").mkdir()
    messages = [m for _r, m in rules_of(book)]
    assert messages == ["the book has no chapter 09-none.md", "the book is not in 'fr' (en, es)"]


def test_check_lets_a_stale_entry_pass_and_the_report_does_not(copy_book: Copy) -> None:
    """Editing a narrated section must not break the book's check: the old narration is not
    played. The report is where it fails."""
    book = copy_book("good")
    narrate(book, body(book))
    assert narration_check.check(read(book), "en").problems == []
    edit(book / N1, "stands for fifty.", "stands for fifty, always.")
    assert rules_of(book) == []
    report = narration_check.check(read(book), "en")
    assert [p.rule for p in report.problems] == ["narration-stale"]
    assert [e.state for e in report.entries] == ["stale"]


# --- the report: length, what is missing, what is unsaid -------------------------------------


@pytest.mark.parametrize(
    ("words", "source_words", "fails"),
    [
        (49, 100, True),
        (50, 100, False),
        (79, 100, False),
        (80, 100, None),
        (250, 100, None),
        (251, 100, False),
        (400, 100, False),
        (401, 100, True),
        (55, 5, None),  # a heading alone: up to 50 words more
        (56, 5, True),
        (2, 5, True),  # the allowance is for a longer one only
        (10, 0, None),
    ],
)
def test_the_length_limits(words: int, source_words: int, fails: bool | None) -> None:
    found = narration_check.length_problem(words, source_words)
    assert (found[0] if found else None) is fails


@pytest.mark.parametrize(
    ("times", "errors", "warnings"), [(1.0, 0, 0), (0.7, 0, 1), (0.4, 1, 0), (3.0, 0, 1), (5, 1, 0)]
)
def test_a_length_is_measured_against_the_book(
    copy_book: Copy, times: float, errors: int, warnings: int
) -> None:
    """The stamp says 1 word, a lie: what counts is the book's reading now."""
    book = copy_book("good")
    lengthen(book)
    digest, words = source(book, "1.1")
    narrate(book, body(book, times), stamp=f"<!-- source: {digest} words: 1 -->")
    report = narration_check.check(read(book), "en")
    assert report.entries[0].source_words == words
    assert report.entries[0].ratio == pytest.approx(times, abs=0.02)
    assert [p.rule for p in report.problems] == ["narration-length"] * errors
    assert [p.rule for p in report.warnings] == ["narration-length"] * warnings


def test_marks_and_spans_are_not_words(copy_book: Copy) -> None:
    book = copy_book("good")
    said = 'Say <span lang="es">una cifra</span>.\n\n[[exercises]]'
    narrate(book, said, anchor="1.1.1", level=3, title="Reading numerals")
    assert narration_check.check(read(book), "en").entries[0].words == 5


def test_a_heading_not_narrated_is_listed_and_does_not_fail(plain: Path) -> None:
    narrate(plain, body(plain))
    report = narration_check.check(read(plain), "en", N1)
    assert f"{N1}#1.1" not in report.missing
    assert f"{N1}#1.1.1" in report.missing
    assert all(m.startswith(f"{N1}#") for m in report.missing)
    assert report.ok
    whole = narration_check.check(read(plain), "en")
    assert len(whole.missing) > len(report.missing)


def test_what_cannot_be_said_fails_until_it_is_narrated(copy_book: Copy) -> None:
    """The report holds ``spoken-check``: code the voice cannot say is a failure, and a
    fresh narration of its section answers it."""
    book = copy_book("good")
    edit(book / N1, "stands for fifty.", "stands for fifty.\n\n```python\nx = 1\n```\n")
    unsaid = narration_check.check(read(book), "en").unsaid
    assert f"{N1}#1.1" in [u.locator for u in unsaid]
    assert not narration_check.check(read(book), "en").ok
    narrate(book, body(book))
    after = narration_check.check(read(book), "en").unsaid
    assert f"{N1}#1.1" not in [u.locator for u in after]
    assert after == [u for u in unsaid if u.locator != f"{N1}#1.1"]


def test_one_chapters_report_is_the_whole_ones_part(copy_book: Copy) -> None:
    """``--chapter`` reads that chapter alone, faster; it must not read it differently."""
    book = copy_book("good")
    second = next(book.glob("02-*.md"))
    second.write_text(second.read_text(encoding="utf-8") + "\nAnd `x @@ y`.\n", encoding="utf-8")
    narrate(book, body(book, 0.7))
    whole = narration_check.check(read(book), "en")
    alone = narration_check.check(read(book), "en", N1)
    assert alone.entries == whole.entries and alone.warnings == whole.warnings
    assert alone.unsaid == [u for u in whole.unsaid if u.locator.startswith(f"{N1}#")]
    others = [u for u in whole.unsaid_exercises if u.locator.startswith(f"{N1}#")]
    assert alone.unsaid_exercises == others and alone.unsaid
    assert len(alone.unsaid) < len(whole.unsaid)


# --- the command ---------------------------------------------------------------------------


def test_the_command_reports_every_language_and_exits_non_zero(
    plain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A worker loops over the envelope: one JSON document, ``ok`` false and a non-zero
    exit on an error, zero without one."""
    file = narrate(plain, body(plain))
    code, out = run(capsys, "--json", "narration-check", str(plain))
    envelope = json.loads(out)
    assert (code, envelope["ok"]) == (0, True), out
    languages = {r["lang"]: r for r in envelope["data"]["languages"]}
    assert set(languages) == {"en", "es"}
    assert languages["en"]["entries"][0]["state"] == "fresh"
    assert languages["es"]["entries"] == []

    edit(file, "source: ", "source: 000000000000 words: 1 -->\n<!-- was: ")
    code, out = run(capsys, "--json", "narration-check", str(plain), "--lang", "en")
    envelope = json.loads(out)
    assert code != 0 and envelope["ok"] is False
    assert [r["lang"] for r in envelope["data"]["languages"]] == ["en"]
    code, out = run(capsys, "narration-check", str(plain), "--lang", "en")
    assert code != 0
    assert f"ERROR narration/en/{N1}:3: 1.1 is stale" in out
    assert f"MISSING {N1}: 1, 1.1.1\nMISSING 02-more.md: 2\n" in out
    code, _ = run(capsys, "narration-check", str(plain), "--lang", "es")
    assert code == 0


def test_the_command_refuses_what_the_book_lacks(
    plain: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown chapter or language is refused: an empty report would read as a clean one."""
    assert run(capsys, "narration-check", str(plain), "--chapter", N1)[0] == 0
    assert run(capsys, "narration-check", str(plain), "--chapter", "09-none.md")[0] != 0
    assert run(capsys, "narration-check", str(plain), "--lang", "fr")[0] != 0


# --- the sample ----------------------------------------------------------------------------


@pytest.fixture
def tts(tmp_path: Path) -> str:
    script = tmp_path / "voice" / "fake.py"
    script.parent.mkdir()
    script.write_text(FAKE, encoding="utf-8")
    return f"{sys.executable} {script} --log {script.with_name('calls.jsonl')}"


def heard(tmp_path: Path) -> str:
    log = (tmp_path / "voice" / "calls.jsonl").read_text(encoding="utf-8")
    return " ".join(json.loads(line)["text"] for line in log.splitlines())


@encodes
def test_a_sample_is_one_sections_audio_and_nothing_else(
    copy_book: Copy, tts: str, tmp_path: Path
) -> None:
    """It says the narration, as the audiobook will, and leaves one file: no manifest, no
    cache. Its text hash is the audiobook's for that section."""
    book = copy_book("good")
    narrate(book, "Only this is narrated.")
    out = tmp_path / "heard" / "one.ogg"
    item = audio.sample(read(book), f"{N1}#1.1", out, tts=tts)
    assert out.read_bytes()[:4] == b"OggS"
    assert [p.name for p in out.parent.iterdir()] == ["one.ogg"]
    assert "Only this is narrated." in heard(tmp_path)
    assert "A digit's value depends" not in heard(tmp_path)
    made = {i.locator: i for i in audio.items(read(book), None, "section")}
    assert item.text_sha256 == made[f"{N1}#1.1"].text_sha256
    assert item.seconds > 0


@encodes
def test_a_sample_refuses_before_saying_anything(copy_book: Copy, tts: str, tmp_path: Path) -> None:
    book = copy_book("good")
    out = tmp_path / "one.ogg"
    with pytest.raises(NotFoundError, match=r"it is said in 01-numbers.md#1.1$"):
        audio.sample(read(book), f"{N1}#1.1.1", out, tts=tts)
    with pytest.raises(NotFoundError, match="is not a section"):
        audio.sample(read(book), f"{N1}#9.9", out, tts=tts)
    with pytest.raises(ValidationError, match=r"name it \.ogg"):
        audio.sample(read(book), f"{N1}#1.1", tmp_path / "one.wav", tts=tts)
    with pytest.raises(ConfigError, match="BOOKKIT_TTS"):
        audio.sample(read(book), f"{N1}#1.1", out)
    with pytest.raises(GuardError):
        audio.sample(read(book), f"{N1}#1.1", Path(__file__).with_name("never.ogg"), tts=tts)
    assert not (tmp_path / "voice" / "calls.jsonl").exists() and not out.exists()


@encodes
def test_the_sample_command_needs_out(
    copy_book: Copy,
    tts: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without ``--out`` it is refused, never played; with it, the voice of ``BOOKKIT_TTS``."""
    monkeypatch.setenv(audio.TTS_ENV, tts)
    book = copy_book("good")
    asked = ["audio-sample", str(book), "--section", f"{N1}#1.1"]
    assert run(capsys, *asked)[0] != 0
    assert not (tmp_path / "voice" / "calls.jsonl").exists()
    out = tmp_path / "one.ogg"
    code, shown = run(capsys, "--json", *asked, "--out", str(out))
    data = json.loads(shown)["data"]
    assert (code, data["locator"], data["file"]) == (0, f"{N1}#1.1", str(out))
    assert out.is_file()


B1 = "01-basics.md"


def tell(book: Path, entries: dict[str, str], lang: str = "en") -> None:
    """Narrate sections of the support book, each stamped with its source in the whole book."""
    found = {s.locator: s for s in spoken.narration_sources(read(book), lang)}
    out = ["<!-- a note for the narrator only -->\n"]
    for anchor, words in entries.items():
        item = found[f"{B1}#{anchor}"]
        out.append(
            f'{"#" * item.level} <a id="{anchor}"></a>Title {anchor}\n'
            f"<!-- source: {item.source} words: {item.words} -->\n\n{words}\n"
        )
    file = narration.path(book, lang, B1)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n".join(out), encoding="utf-8")


def read_aloud(book: Any, lang: str = "en") -> str:
    return "\n".join(c.text for c in spoken.speak(book, lang).chapters)


def test_an_audiences_view_plays_what_narrates_only_what_it_holds(copy_book: Copy) -> None:
    """Rule: a view plays the narration of each section it holds whole, in each language, and
    holds nothing of the others: no word, no title, no comment. A narration carries no
    audience, so one of a section the reader does not see may not reach them."""
    book = copy_book("support")
    for lang in ("en", "es"):
        tell(book, {"1.1": f"Open words {lang}.", "1.2": f"Staff words {lang}."}, lang)
    assert check(read(book)).problems == []
    with audience.view(read(book), "client") as shown:
        for lang in ("en", "es"):
            assert f"Open words {lang}." in read_aloud(shown, lang)
            kept = narration.path(shown.path, lang, B1).read_text(encoding="utf-8")
            assert "Staff" not in kept and "Title 1.2" not in kept and "note" not in kept
    with audience.view(read(book), "staff") as shown:
        assert "Open words en." in read_aloud(shown) and "Staff words en." in read_aloud(shown)


def test_a_view_leaves_out_the_narration_of_a_section_it_cuts(copy_book: Copy) -> None:
    """Rule: a section that lost a block to the audience is read as written: its narration
    explains the block too. Control: a reader of the whole section hears it."""
    book = copy_book("support")
    edit(book / B1, "id: def-account\n", "id: def-account\naudience: staff\n")
    edit(
        book / "translations" / "es" / B1, "id: def-account\n", "id: def-account\naudience: staff\n"
    )
    tell(book, {"1.1": "An account is explained here."})
    assert check(read(book)).problems == []
    with audience.view(read(book), "client") as shown:
        assert "explained here" not in read_aloud(shown)
        assert not (shown.path / narration.FOLDER).exists()
    with audience.view(read(book), "staff") as shown:
        assert "explained here" in read_aloud(shown)


def test_a_view_drops_the_mark_of_an_exercise_it_hides(copy_book: Copy) -> None:
    """Rule: a mark placing a hidden exercise goes with it: its id would name it, and the
    view's own check would refuse it. Control: the mark of one it sees stays, in its place."""
    book = copy_book("support")
    tell(
        book,
        {"1.1": "First.\n\n[[exercise ex-sign-in]]\n\n[[exercise ex-reset-for-client]]\n\nLast."},
    )
    with audience.view(read(book), "client") as shown:
        kept = narration.path(shown.path, "en", B1).read_text(encoding="utf-8")
        assert "[[exercise ex-sign-in]]" in kept and "ex-reset-for-client" not in kept
        said = read_aloud(shown)
        assert said.index("First.") < said.index("What does a client sign in") < said.index("Last.")


def test_a_view_plays_no_stale_narration(copy_book: Copy) -> None:
    """Rule: an entry the whole book does not play is not played in a view."""
    book = copy_book("support")
    tell(book, {"1.1": "Old words."})
    edit(book / B1, "ask the\nstudio for help", "ask the\nstudio for some help")
    with audience.view(read(book), "client") as shown:
        assert "Old words." not in read_aloud(shown)


# --- runs in another language ----------------------------------------------------------------


def test_warnings_are_of_what_is_heard(copy_book: Copy) -> None:
    """Rule: a run that looks written in another language is a warning where a voice reads it:
    in the narration that is played, at its line, and no longer in the text it replaced; an
    exercise's stays, since it is read either way. A warning does not fail the report."""
    book = copy_book("good")
    edit(book / N1, "stands for fifty.", "stands for fifty. Esto es para que los niños lo vean.")
    before = spoken.speak(read(book)).maybe
    assert [(u.where.split(":")[0], u.reading) for u in before] == [(N1, "es")]
    file = narrate(book, "First words here.\nPero esto es para los niños.")
    found = spoken.speak(read(book)).maybe
    line = file.read_text(encoding="utf-8").splitlines().index("Pero esto es para los niños.") + 1
    assert [(u.where, u.locator) for u in found] == [(f"narration/en/{N1}:{line}", f"{N1}#1.1")]
    report = narration_check.check(read(book), "en")
    assert [p.rule for p in report.warnings if p.rule == "narration-lang"] == ["narration-lang"]
    assert "narration-lang" not in {p.rule for p in report.problems}
    narrate(book, 'First words here. <span lang="es">Pero esto es para los niños.</span>')
    assert spoken.speak(read(book)).maybe == []


def test_a_variable_named_y_is_not_spanish() -> None:
    """Rule: two different words of the other language, not one twice: a narrated formula
    ("x plus y times y prime") was called Spanish. Control: a Spanish run still is."""
    assert spoken.other_language("equals 2 x plus y plus x times y prime", "en") == []
    assert spoken.other_language("esto es para los niños", "en") != []


def test_what_an_exercise_cannot_say_is_the_books(copy_book: Copy) -> None:
    """Rule: an unsaid item inside an exercise is counted, not a failure: no narration can
    answer it, and a writer's batch failed on it. ``spoken-check`` still lists it. Control:
    one in the section's text fails."""
    book = copy_book("support")
    edit(book / B1, "prompt: What does a client sign in with?", "prompt: What is `x @@ y`?")
    found = spoken.speak(read(book))
    assert (
        [u.locator for u in found.unsaid]
        == [f"{B1}#1.1"]
        == [u.locator for u in found.unsaid_exercises]
    )
    report = narration_check.check(read(book), "en")
    assert report.ok and report.unsaid == [] and len(report.unsaid_exercises) == 1
    assert "1 unsaid in exercises" in report.lines()[-1]
    edit(book / B1, "A client signs in with", "A client signs `x @@ y` in with")
    report = narration_check.check(read(book), "en")
    assert not report.ok and len(report.unsaid) == 1
