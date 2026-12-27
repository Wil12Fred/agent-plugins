"""The spoken text section by section, and a book that requires it said confidently.

A section is what an audiobook makes one file of (a lesson is one per section): its text, its
subsections', then the answers of its exercises. Each section carries the hash of what a
voice reads, so a reader knows a file made from other text is stale."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit

from bookkit import spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
EN_LINE = "A digit's value depends on its place: in `352` the `5` stands for fifty."


def sections(book: Path, lang: str | None = None) -> list[spoken.SpokenSection]:
    loaded = read(book)
    return spoken.sections(spoken.speak(loaded, lang), loaded)


def test_a_chapter_is_read_section_by_section_with_each_exercise_answered_in_place() -> None:
    """Every paragraph of the chapter's text is in one section, in order; a subsection is
    in its section; each exercise's answer is in its own section, right after it."""
    found = sections(FIXTURES / "good")
    assert [s.locator for s in found][:3] == [
        "01-numbers.md#1",
        "01-numbers.md#1.1",
        "01-numbers.md#1.2",
    ]
    assert found[1].title == "Place value" and found[0].title == "Numbers"
    whole = spoken.speak(read(FIXTURES / "good")).chapters[0].text
    mine = [s for s in found if s.locator.startswith(N1)]
    assert "\n\n".join(spoken.plain_text(s.marked).strip() for s in mine) == whole.strip()
    place = spoken.plain_text(found[1].marked)
    assert "Reading numerals." in place  # its subsection 1.1.1
    assert "Answers and solutions" not in whole
    assert place.endswith(
        "Hint: Count the places from the right.\n\nThe answer is option B. The 5 is in the "
        "tens place, so it stands for 5 times 10 equals 50.\n"
    )
    assert "Exercise 1 point 2." not in place  # 1.2's exercise and answer are 1.2's
    assert spoken.plain_text(found[2].marked).endswith(
        "Hint: Do the multiplication first.\n\nThe answer is options A and C. "
        "the quantity 2 plus 3, times 4 is 20; the other two are 14.\n"
    )


def test_a_section_s_hash_follows_what_a_voice_reads(copy_book: Callable[[str], Path]) -> None:
    """The same text gives the same hash; other words, or the same words in another
    language, another hash; a section that did not change keeps its own."""
    book = copy_book("good")
    before = {s.locator: s.text_sha256 for s in sections(book)}
    assert before == {s.locator: s.text_sha256 for s in sections(book)}
    edit(book / N1, EN_LINE, f"{EN_LINE}\nA digit is una cifra.")
    words = {s.locator: s.text_sha256 for s in sections(book)}
    assert words[f"{N1}#1.1"] != before[f"{N1}#1.1"]
    assert words[f"{N1}#1.2"] == before[f"{N1}#1.2"]
    edit(book / N1, "A digit is una cifra.", 'A digit is <span lang="es">una cifra</span>.')
    marked = {s.locator: s for s in sections(book)}
    assert marked[f"{N1}#1.1"].text_sha256 != words[f"{N1}#1.1"]
    assert ("es", "una cifra.") in [(s.lang, s.text) for s in marked[f"{N1}#1.1"].segments]


def test_spoken_json_gives_each_section_its_segments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``bookkit --json spoken`` carries the sections, each with its locator, title, hash
    and ``[{lang, text}]``: what ``bookkit audio`` and a reader app read."""
    from test_cli import run

    code, out = run(
        capsys, "--json", "spoken", str(FIXTURES / "good"), "--out", str(tmp_path), "--lang", "es"
    )
    assert code == 0
    found = json.loads(out)["data"]["sections"]
    assert found[1]["locator"] == "01-numbers.md#1.1" and found[1]["title"] == "Valor posicional"
    assert {s["lang"] for s in found[1]["segments"]} == {"es"}
    assert len(found[1]["text_sha256"]) == 64


def test_a_book_that_requires_its_spoken_text_fails_its_check_until_it_is_said(
    copy_book: Callable[[str], Path],
) -> None:
    """``spoken``: with ``[require] spoken = true`` what ``spoken-check`` lists fails the
    check, in every language; given its words in the map, the check passes. Without the
    line (the control), the same book passes as before."""
    book = copy_book("support")
    assert check(read(book)).ok
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write("\n[require]\nspoken = true\n")
    found = check(read(book)).problems
    assert [p.rule for p in found] == ["spoken"]
    assert "SELECT count(*) FROM club_sites" in found[0].message
    assert "spoken/es.json" in found[0].message and found[0].where.startswith("translations/es/")
    (book / "spoken" / "es.json").write_text(
        '{"SELECT count(*) FROM club_sites": "una consulta que cuenta las sedes"}', encoding="utf-8"
    )
    assert check(read(book)).ok


def test_require_spoken_is_true_or_false(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("support")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[require]\nspoken = "yes"\n')
    assert "require.spoken must be true or false" in "\n".join(
        p.message for p in check(read(book)).problems
    )
