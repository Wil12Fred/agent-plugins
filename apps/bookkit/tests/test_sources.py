"""Sources: ``book.toml`` ``[require] sources`` and an exercise's ``origin`` and ``source``.
Each rule refused on a mutation of the good fixture book, beside its control. Off by default,
so the good book, which has no sources list, passes untouched."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit

from bookkit import bundle, epub
from bookkit.book import read
from bookkit.rules import check, sources_list

N1 = "01-numbers.md"
N2 = "02-fractions.md"
ES1 = "translations/es/01-numbers.md"
EXERCISE = "id: ex-place-value-choice\n"


def problems(book: Path) -> list[tuple[str, str]]:
    return sorted((p.where, p.rule) for p in check(read(book)).problems)


def require(book: Path, mode: str) -> None:
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write(f'\n[require]\nsources = "{mode}"\n')


def append(book: Path, file: str, text: str) -> None:
    with (book / file).open("a", encoding="utf-8") as chapter:
        chapter.write(text)


@pytest.mark.parametrize(
    "text",
    [
        "x\n\n**Sources.** Knuth, *The Art of Computer Programming*, vol. 1, 1.2.1.\n",
        "x\n\n**Sources.**\nKnuth, vol. 1.\n",
        "x\n\n**Sources.**\n\n- Knuth, vol. 1.\n",
        "x\n\n**Sources**\n\n- <https://example.org/guide>\n",
        '## <a id="3.9"></a>3.9 Sources\n\n1. A guide, chapter 2.\n',
        "### Sources\n\n* A guide.\n",
    ],
)
def test_the_three_forms_with_an_entry_are_a_sources_list(text: str) -> None:
    assert sources_list(text) is True


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("x\n\n**Sources.**\n\n## Next\n", False),
        ("x\n\n**Sources**\n\nSee the guide.\n", False),
        ('## <a id="3.9"></a>3.9 Sources\n\n## <a id="3.10"></a>3.10 Next\n\n- a\n', False),
        ('## <a id="3.9"></a>3.9 Sources of error\n\n- rounding\n', None),
        ("Sources of supply are listed below.\n\n- a\n", None),
        ("```markdown\n**Sources.** inside a fence\n```\n", None),
        ("no list here\n", None),
    ],
)
def test_an_empty_list_and_a_heading_about_sources_are_not_one(
    text: str, found: bool | None
) -> None:
    """``False``: a marker with no entry under it; ``None``: no marker at all."""
    assert sources_list(text) is found


def test_off_by_default_and_the_good_book_has_no_sources_list() -> None:
    """Control: the good book declares no ``[require]`` and passes, with no sources list."""
    book = read(FIXTURES / "good")
    assert book.meta.require_sources == "off"
    assert check(book).problems == []


def test_chapter_requires_a_sources_list_in_every_chapter_file(
    copy_book: Callable[[str], Path],
) -> None:
    book = copy_book("good")
    require(book, "chapter")
    assert problems(book) == [(f"{N1}:1", "sources"), (f"{N2}:1", "sources")]
    append(book, N1, "\n**Sources.** A school arithmetic textbook, chapter 1.\n")
    append(book, N2, "\n**Sources**\n\n- A school arithmetic textbook, chapter 2.\n")
    assert problems(book) == []


def test_chapter_reports_an_empty_list_as_empty(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    require(book, "chapter")
    append(book, N1, "\n**Sources.**\n")
    append(book, N2, "\n**Sources.** A textbook.\n")
    report = check(read(book))
    assert [(p.where, p.rule) for p in report.problems] == [(f"{N1}:1", "sources")]
    assert "an empty sources list" in report.problems[0].message


def test_section_requires_one_in_every_section_or_its_subsections(
    copy_book: Callable[[str], Path],
) -> None:
    """``section``: each depth-2 section, its subsections' text included; a list in the
    chapter's last section does not cover the others."""
    book = copy_book("good")
    require(book, "section")
    found = problems(book)
    assert [rule for _, rule in found] == ["sources"] * 3
    assert {where.split(":")[0] for where, _ in found} == {N1, N2}
    append(book, N2, "\n**Sources.** A textbook, chapter 2.\n")  # in 2.1's last subsection
    assert len(problems(book)) == 2  # 1.1 and 1.2 still lack one
    edit(
        book / N1,
        '### <a id="1.1.1"></a>',
        '**Sources.** A textbook, 1.1.\n\n### <a id="1.1.1"></a>',
    )
    edit(
        book / N1,
        "Multiplication comes before addition:",
        "**Sources**\n\n- A textbook, 1.2.\n\nMultiplication comes before addition:",
    )
    assert problems(book) == []


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('\n[require]\nsources = "always"\n', "require.sources must be one of"),
        ("\n[require]\nsources = true\n", "require.sources must be one of"),
        ('\n[require]\nexamples = "chapter"\n', "unknown key require.'examples'"),
        ('\nrequire = "sources"\n', "require must be a [require] table"),
    ],
)
def test_a_bad_require_table_is_refused(
    copy_book: Callable[[str], Path], toml: str, message: str
) -> None:
    book = copy_book("good")
    with (book / "book.toml").open("a", encoding="utf-8") as handle:
        handle.write(toml)
    report = check(read(book))
    assert [p.rule for p in report.problems] == ["book-toml"]
    assert message in report.problems[0].message


def test_an_adapted_or_exam_style_exercise_names_its_source(
    copy_book: Callable[[str], Path],
) -> None:
    """Always, ``[require]`` or not: ``origin`` says an exercise was taken from elsewhere, so
    it says from where. ``authored`` (the default) needs no source."""
    book = copy_book("good")
    edit(book / N1, EXERCISE, EXERCISE + "origin: authored\n")
    edit(book / ES1, EXERCISE, EXERCISE + "origin: authored\n")
    assert problems(book) == []
    for origin in ("adapted", "exam-style"):
        edit(book / N1, "origin: authored\n", f"origin: {origin}\n")
        edit(book / ES1, "origin: authored\n", f"origin: {origin}\n")
        report = check(read(book))
        assert {(p.where.split(":")[0], p.rule) for p in report.problems} == {
            (N1, "sources"),
            (ES1, "sources"),
        }
        assert "must name its source" in report.problems[0].message
        edit(book / N1, f"origin: {origin}\n", "origin: authored\n")
        edit(book / ES1, f"origin: {origin}\n", "origin: authored\n")


def test_origin_and_source_are_checked_and_kept_by_a_translation(
    copy_book: Callable[[str], Path],
) -> None:
    book = copy_book("good")
    source = 'source: "A school arithmetic textbook, exercise 1.4"\n'
    edit(book / N1, EXERCISE, EXERCISE + "origin: adapted\n" + source)
    edit(book / ES1, EXERCISE, EXERCISE + "origin: adapted\n" + source)
    assert problems(book) == []
    edit(book / ES1, "exercise 1.4", "ejercicio 1.4")
    assert {p.rule for p in check(read(book)).problems} == {"translation"}
    edit(book / ES1, "ejercicio 1.4", "exercise 1.4")
    edit(book / ES1, "origin: adapted", "origin: authored")
    assert {p.rule for p in check(read(book)).problems} == {"translation"}
    edit(book / ES1, "origin: authored", "origin: adapted")
    edit(book / N1, "origin: adapted", "origin: copied")
    edit(book / ES1, "origin: adapted", "origin: copied")
    assert {p.rule for p in check(read(book)).problems} == {"block-field"}
    edit(book / N1, "origin: copied", "origin: adapted")
    edit(book / ES1, "origin: copied", "origin: adapted")
    edit(book / N1, source, 'source: ""\n')
    edit(book / ES1, source, 'source: ""\n')
    assert {p.rule for p in check(read(book)).problems} == {"block-field"}


def test_the_bundle_and_the_epub_carry_the_source(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    book = copy_book("good")
    source = 'source: "A school arithmetic textbook, exercise 1.4"\n'
    for file in (N1, ES1):
        edit(book / file, EXERCISE, EXERCISE + "origin: adapted\n" + source)
    data = bundle.export(read(book))
    assert bundle.validate(data) == []
    fields = next(b["fields"] for b in data["blocks"] if b["id"] == "ex-place-value-choice")
    assert fields["origin"] == "adapted"
    assert fields["source"] == "A school arithmetic textbook, exercise 1.4"
    built = epub.build(read(book), tmp_path / "dist")
    assert built.problems == []
    text = "".join(p.read_text(encoding="utf-8") for p in built.html.glob("*.xhtml"))
    assert "<em>Source:</em> A school arithmetic textbook, exercise 1.4" in text
