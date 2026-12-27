"""A narration: a section rewritten for the ear replaces its reading, never its exercises.

Each behaviour is shown on the good fixture book beside its control: a section without an
entry, or with a stale one, is read as before."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from conftest import edit

from bookkit import narration, spoken
from bookkit.book import read

N1 = "01-numbers.md"


def source(book: Path, anchor: str, lang: str = "en") -> tuple[str, int]:
    found = {s.locator: s for s in spoken.narration_sources(read(book), lang)}
    item = found[f"{N1}#{anchor}"]
    return item.source, item.words


def narrate(
    book: Path,
    body: str,
    anchor: str = "1.1",
    level: int = 2,
    lang: str = "en",
    title: str = "Where a digit stands",
    stamp: str | None = None,
) -> Path:
    digest, words = source(book, anchor, lang)
    stamp = stamp if stamp is not None else f"<!-- source: {digest} words: {words} -->"
    target = narration.path(book, lang, N1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f'<!-- a note -->\n\n{"#" * level} <a id="{anchor}"></a>{title}\n{stamp}\n\n{body}\n',
        encoding="utf-8",
    )
    return target


def section(book: Path, anchor: str = "1.1", lang: str = "en") -> str:
    found = spoken.speak(read(book), lang)
    chapter = found.chapters[0]
    return "\n\n".join(said for locator, said in chapter.parts if locator == f"{N1}#{anchor}")


def test_without_a_narration_a_section_is_read_as_written(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    said = section(book)
    assert said.startswith("Section 1 point 1: Place value.")
    assert "A digit's value depends on its place" in said


def test_a_fresh_narration_replaces_the_text_and_keeps_the_exercises(
    copy_book: Callable[[str], Path],
) -> None:
    book = copy_book("good")
    before = section(book, "1.1.1")
    narrate(book, "First, what a digit is worth.\n\nIt depends on where it stands.")
    said = section(book)
    assert said.startswith("Section 1 point 1: Where a digit stands.\n\nFirst, what a digit")
    assert "A digit's value depends" not in said
    assert "Definition" not in said
    assert section(book, "1.1.1") == before  # a subsection is its own entry
    found = spoken.speak(read(book))
    assert {"locator": f"{N1}#1.1", "state": "played"} in found.narration


def test_exercises_go_where_the_mark_puts_them(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(
        book,
        "Now one exercise.\n\n[[exercises]]\n\nThat is all.",
        anchor="1.1.1",
        level=3,
        title="Reading numerals",
    )
    said = section(book, "1.1.1").split("\n\n")
    assert said[0] == "Reading numerals."
    assert said[1] == "Now one exercise."
    assert said[2].startswith("Exercise 1 point 1.")
    assert said[3].startswith("The answer is option B.")
    assert said[4] == "That is all."
    assert "Numeral" not in " ".join(said)  # the table is the narration's to say


def test_exercises_no_mark_places_come_after(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, "Only words.", anchor="1.1.1", level=3, title="Reading numerals")
    said = section(book, "1.1.1").split("\n\n")
    assert said[1] == "Only words."
    assert said[2].startswith("Exercise 1 point 1.")


def test_one_exercise_by_its_id(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(
        book,
        "[[exercise ex-place-value-choice]]\n\nAfter it.",
        anchor="1.1.1",
        level=3,
        title="Reading numerals",
    )
    said = section(book, "1.1.1").split("\n\n")
    assert said[1].startswith("Exercise 1 point 1.")
    assert said[-1] == "After it."


def test_a_span_in_a_narration_is_its_languages_segment(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, 'In Spanish a digit is <span lang="es">una cifra</span>.')
    sections = {s.locator: s for s in spoken.sections(spoken.speak(read(book)), read(book))}
    pairs = [(s.lang, s.text) for s in sections[f"{N1}#1.1"].segments]
    assert ("es", "una cifra.") in pairs  # the period ends the run (README)


def test_a_stale_narration_is_not_played(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, "Words for the old text.")
    edit(book / N1, "stands for fifty.", "stands for fifty, always.")
    said = section(book)
    assert "Words for the old text" not in said
    assert "stands for fifty, always" in said
    found = spoken.speak(read(book))
    assert {"locator": f"{N1}#1.1", "state": "stale"} in found.narration


def test_an_unstamped_narration_is_not_played(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, "Never heard.", stamp="")
    assert "Never heard" not in section(book)


def test_an_exercise_edit_does_not_stale_the_narration(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, "Still heard.", anchor="1.1.1", level=3, title="Reading numerals")
    edit(book / N1, "Count the places from the right.", "Count from the right.")
    assert "Still heard." in section(book, "1.1.1")


def test_a_translation_has_its_own(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    narrate(book, "Primero, lo que vale una cifra.", lang="es", title="Dónde está una cifra")
    said = section(book, lang="es")
    assert said.startswith("Sección 1 punto 1: Dónde está una cifra.")
    assert "Where a digit" not in section(book)


def test_the_source_skips_exercises_and_their_spoken_block() -> None:
    text = (
        '## <a id="1.1"></a>1.1 A\n\nText.\n\n```exercise\nid: e\n```\n\n```spoken\nAsk.\n```\n'
        '\n```spoken\nKept.\n```\n### <a id="1.1.1"></a>1.1.1 B\n\n```\n# not a heading\n```\n'
    )
    found = narration.sources(text)
    assert set(found) == {"1.1", "1.1.1"}
    plain = (
        '## <a id="1.1"></a>1.1 A\n\nText.\n\n```spoken\nKept.\n```\n'
        '### <a id="1.1.1"></a>1.1.1 B\n\n```\n# not a heading\n```\n'
    )
    assert narration.sources(plain) == found


def test_problems_are_reported(tmp_path: Path) -> None:
    file = tmp_path / "01-x.md"
    file.write_text(
        'stray\n## <a id="1.1"></a>T\n\nNo stamp.\n\n[[bogus]]\n# plain heading\n',
        encoding="utf-8",
    )
    problems = " | ".join(p for _n, p in narration.read(file).problems)
    assert "text before the first entry" in problems
    assert "1.1 has no stamp" in problems
    assert "unknown mark" in problems
    assert "without the book's anchor" in problems


def test_narration_source_counts_words_without_the_label(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    item = {s.locator: s for s in spoken.narration_sources(read(book))}[f"{N1}#1.1.1"]
    assert item.exercises == ["ex-place-value-choice"]
    assert "Exercise" not in item.marked
    assert item.words == len(spoken.plain_text(item.marked).split())


def test_a_narration_folder_does_not_trouble_check(copy_book: Callable[[str], Path]) -> None:
    from bookkit.rules import check

    book = copy_book("good")
    before = sorted(p.rule for p in check(read(book)).problems)
    narrate(book, "Words.")
    narrate(book, "Palabras.", lang="es", title="Una cifra")
    assert sorted(p.rule for p in check(read(book)).problems) == before


def test_a_sections_words_leave_out_its_label(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    item = {s.locator: s for s in spoken.narration_sources(read(book))}[f"{N1}#1.1"]
    said = spoken.plain_text(item.marked).split()
    assert said[:4] == ["Section", "1", "point", "1:"]
    assert item.words == len(said) - 4
