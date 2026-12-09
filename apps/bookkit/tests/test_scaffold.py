"""Scaffolding: a new book and what is added to one keep the book passing its check, take the
next free number, and write nothing when refused or rehearsed."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import GuardError, NotFoundError, ValidationError

from bookkit import scaffold
from bookkit.book import read
from bookkit.errors import BookProblems
from bookkit.rules import check

EXERCISE = {
    "type": "short-answer",
    "level": "beginner",
    "concept": "place-value",
    "prompt": "What does the `3` stand for in `352`?",
    "answer": ["300", "three hundred"],
    "hint": "It is in the hundreds place.",
    "solution": "The `3` is in the hundreds place:\n\n3 x 100 = 300.",
}


def snapshot(book: Path) -> dict[str, bytes]:
    return {str(p.relative_to(book)): p.read_bytes() for p in book.rglob("*") if p.is_file()}


def test_a_new_book_passes_its_check(tmp_path: Path) -> None:
    """Rule: what new-book writes is a valid book from the start."""
    change = scaffold.new_book(
        tmp_path / "geometry",
        book_id="geometry",
        title="Geometry",
        language="en",
        levels=["beginner"],
        chapter="Points and lines",
    )
    assert sorted(change.files) == [
        "00-contents.md",
        "01-points-and-lines.md",
        "book.toml",
        "concept-map.json",
    ]
    book = read(tmp_path / "geometry")
    assert check(book).problems == []
    assert book.meta.levels == ("beginner",)


def test_a_new_book_refuses_a_directory_in_use(tmp_path: Path) -> None:
    """Rule: new-book never writes over files that are there."""
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "notes.md").write_text("mine")
    with pytest.raises(ValidationError):
        scaffold.new_book(
            tmp_path / "x", book_id="x", title="X", language="en", levels=[], chapter="One"
        )
    assert (tmp_path / "x" / "notes.md").read_text() == "mine"


def test_a_section_takes_the_next_number_and_keeps_the_book_valid(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: the new heading is the parent's last child with the next number, the contents
    are regenerated, the hint is written, and the book still passes."""
    book = copy_book("good")
    shutil.rmtree(book / "translations")
    with pytest.raises(ValidationError, match="give a hint for es"):
        scaffold.add_section(book, title="Rounding", parent="01-numbers.md#1.1")
    change = scaffold.add_section(
        book,
        title="Rounding",
        parent="01-numbers.md#1.1",
        body="Round to the nearest ten.",
        hints={"es": "Redondear a la decena más cercana."},
    )
    assert change.locator == "01-numbers.md#1.1.2"
    assert sorted(change.files) == ["00-contents.md", "01-numbers.md", "hints/es.json"]
    found = read(book)
    assert check(found).problems == []
    order = [n.locator for n in found.nodes if n.file == "01-numbers.md"]
    assert order.index("01-numbers.md#1.1.2") == order.index("01-numbers.md#1.1.1") + 1


def test_a_new_chapter_gets_the_next_file(copy_book: Callable[[str], Path]) -> None:
    """Rule: without a parent the section is a chapter in the next ``NN-slug.md``."""
    book = copy_book("good")
    shutil.rmtree(book / "translations")
    change = scaffold.add_section(book, title="Décimales y más")
    assert change.locator == "03-decimales-y-mas.md#3"
    assert check(read(book)).problems == []


def test_a_section_is_refused_in_a_translated_book(copy_book: Callable[[str], Path]) -> None:
    """Rule: a translation must keep the same anchors, which scaffolding cannot write for it:
    it refuses rather than leave the book failing."""
    book = copy_book("good")
    before = snapshot(book)
    with pytest.raises(ValidationError, match="translations"):
        scaffold.add_section(book, title="X", parent="01-numbers.md#1.1", hints={"es": "x"})
    assert snapshot(book) == before


def test_an_exercise_is_added_and_the_book_still_passes(copy_book: Callable[[str], Path]) -> None:
    """Rule: the exercise lands at the end of its section with a generated id, and the book
    passes its check (a field with a code span and a paragraph break included). A translation
    may lack it."""
    book = copy_book("good")
    change = scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=EXERCISE)
    assert change.id == "ex-1-1-1"
    found = read(book)
    assert check(found).problems == []
    added = next(b for b in found.blocks if b.id == "ex-1-1-1")
    assert added.locator == "01-numbers.md#1.1"
    assert added.data == {"id": "ex-1-1-1", **EXERCISE}, "the fields read back as given"


def test_a_field_holding_a_code_fence_does_not_close_the_block(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Failure: the block was always fenced with three backticks, so a solution holding
    ```` ``` ```` closed it early and the rest of the YAML spilled into the chapter. Rule: the
    fence is longer than the longest backtick run in the block, and the block reads back as
    given; the EPUB renders it as one block."""
    from bookkit import epub

    book = copy_book("good")
    fields = {**EXERCISE, "solution": "Run:\n```\nx = 1\n```"}
    change = scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=fields)
    text = (book / "01-numbers.md").read_text(encoding="utf-8")
    assert "````exercise\n" in text and "\n````\n" in text
    found = read(book)
    assert check(found).problems == []
    added = next(b for b in found.blocks if b.id == change.id)
    assert added.data == {"id": change.id, **fields}
    built = epub.build(found, tmp_path / "dist")
    assert built.problems == []
    page = (built.html / "01-numbers.xhtml").read_text(encoding="utf-8")
    assert "solution:" not in page and "x = 1" in page


def test_a_block_is_added_to_a_book_given_as_dot_or_holding_a_dangling_link(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Failure: the read-back copy was named ``path.name``, so a book given as ``.`` was
    copied onto the scratch folder itself (FileExistsError), and a dangling symlink in the
    book made the copy raise. Rule: both add the block; the copy never writes through a
    link; a copy that fails is reported as a problem, not a traceback."""
    book = copy_book("good")
    os.symlink(tmp_path / "nowhere", book / "stale-link")
    monkeypatch.chdir(book)
    change = scaffold.add_block(Path("."), "exercise", section="01-numbers.md#1.1", fields=EXERCISE)
    assert change.id in (book / "01-numbers.md").read_text(encoding="utf-8")
    assert check(read(book)).problems == []

    def broken(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(scaffold.shutil, "copytree", broken)
    with pytest.raises(BookProblems) as raised:
        scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=EXERCISE)
    assert "disk full" in raised.value.problems[0].message


def test_a_book_whose_chapters_link_to_a_shared_folder_takes_a_block(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Failure: the read-back copy kept links as links, so a chapter that is a relative link
    to a shared folder outside the book dangled in the scratch copy and a valid book was
    refused. Rule: the copy follows links; the block is added and the linked chapter is
    left as it was."""
    book = copy_book("good")
    shared = tmp_path / "shared"
    shared.mkdir()
    (book / "02-fractions.md").rename(shared / "02-fractions.md")
    os.symlink(Path("..") / ".." / "shared" / "02-fractions.md", book / "02-fractions.md")
    before = (shared / "02-fractions.md").read_text(encoding="utf-8")
    change = scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=EXERCISE)
    assert change.id in (book / "01-numbers.md").read_text(encoding="utf-8")
    assert (book / "02-fractions.md").is_symlink()
    assert (shared / "02-fractions.md").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("link", ["assets", "self"])
def test_a_book_holding_a_directory_link_takes_a_block(
    copy_book: Callable[[str], Path], tmp_path: Path, link: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure: the read-back copy followed every link, so ``self -> .`` sent it round a loop
    and a valid book was refused. Rule: a directory link is kept as a link (pointing where
    it pointed), never walked into; ``assets -> ../shared`` and ``self -> .`` both take a
    block."""
    book = copy_book("good")
    if link == "assets":
        shared = tmp_path / "shared"
        shared.mkdir()
        (shared / "figure.svg").write_text("<svg/>", encoding="utf-8")
        os.symlink(Path("..") / ".." / "shared", book / "assets")
    else:
        os.symlink(".", book / "self")
    copies: list[tuple[bool, int]] = []
    original = scaffold.read

    def seen(path: Path) -> Any:
        if path != book:  # the read-back copy
            copies.append((path.joinpath(link).is_symlink(), sum(1 for _ in path.rglob("*"))))
        return original(path)

    monkeypatch.setattr(scaffold, "read", seen)
    change = scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=EXERCISE)
    assert change.id in (book / "01-numbers.md").read_text(encoding="utf-8")
    assert (book / link).is_symlink()
    [(kept, files)] = copies
    assert kept, "the directory link was walked into instead of kept"
    assert files <= sum(1 for _ in book.rglob("*"))


def test_an_invalid_exercise_is_refused_and_nothing_is_written(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: the exercise is checked by the book's rules before writing; a refusal names the
    rules and leaves the files as they were."""
    book = copy_book("good")
    before = snapshot(book)
    bad = {**EXERCISE, "concept": "nothing", "level": "expert", "answer": 300}
    with pytest.raises(BookProblems) as raised:
        scaffold.add_block(book, "exercise", section="01-numbers.md#1.1", fields=bad)
    assert {p.rule for p in raised.value.problems} == {
        "block-concept",
        "block-level",
        "block-answer",
    }
    assert snapshot(book) == before
    with pytest.raises(NotFoundError):
        scaffold.add_block(book, "exercise", section="01-numbers.md#9.9", fields=EXERCISE)


def test_a_concept_is_added(copy_book: Callable[[str], Path]) -> None:
    """Rule: a concept with a title, a level of the book and sections that exist."""
    book = copy_book("good")
    scaffold.add_concept(
        book, concept="rounding", title="Rounding", level="beginner", sections=["01-numbers.md#1.1"]
    )
    assert "rounding" in read(book).concept_ids
    assert check(read(book)).problems == []
    with pytest.raises(ValidationError):
        scaffold.add_concept(book, concept="rounding", title="Again", sections=["01-numbers.md#1"])
    with pytest.raises(NotFoundError):
        scaffold.add_concept(book, concept="x", title="X", sections=["01-numbers.md#7"])


def test_a_dry_run_writes_nothing(copy_book: Callable[[str], Path]) -> None:
    """Rule: a rehearsal returns the change and leaves every file as it was."""
    book = copy_book("good")
    before = snapshot(book)
    change = scaffold.add_block(
        book, "exercise", section="01-numbers.md#1.1", fields=EXERCISE, dry_run=True
    )
    assert change.dry_run and change.files
    assert snapshot(book) == before


def test_writes_stay_inside_the_root(tmp_path: Path, copy_book: Callable[[str], Path]) -> None:
    """Rule: a book id that climbs out of the root is refused, and so is a chapter file that
    is a link to somewhere outside it."""
    root = tmp_path / "books"
    copy_book("good")
    for bad in ("../x", "a/b", "", ".."):
        with pytest.raises((ValidationError, GuardError)):
            scaffold.book_path(root, bad)
    outside = tmp_path / "elsewhere.md"
    target = root / "good" / "01-numbers.md"
    outside.write_text(target.read_text())
    target.unlink()
    os.symlink(outside, target)
    with pytest.raises(GuardError, match="outside"):
        scaffold.add_block(
            root / "good", "exercise", section="01-numbers.md#1.1", fields=EXERCISE, root=root
        )
    assert "ex-1-1-1" not in outside.read_text()
    assert scaffold.book_path(root, "good") == root / "good"
