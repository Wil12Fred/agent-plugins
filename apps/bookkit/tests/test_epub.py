"""``bookkit epub``: the EPUB of a book, typed blocks rendered, solutions at each chapter's end,
and the checks of a built EPUB, each shown to fail."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit

from bookkit import epub
from bookkit.book import read
from bookkit.markdown import inline, render_blocks


def build(tmp_path: Path, book: Path = FIXTURES / "good") -> epub.Built:
    return epub.build(read(book), tmp_path / "dist")


def page(built: epub.Built, name: str) -> str:
    with zipfile.ZipFile(built.epub) as z:
        return z.read(f"OEBPS/{name}").decode()


def test_the_good_book_builds_and_passes_every_check(tmp_path: Path) -> None:
    """Control: the fixture's EPUB and its HTML copy are written, and no check objects."""
    built = build(tmp_path)
    assert built.problems == []
    assert built.epub == tmp_path / "dist" / "arithmetic.epub"
    assert sorted(p.name for p in built.html.iterdir()) == [
        "01-numbers.xhtml",
        "02-fractions.xhtml",
        "nav.xhtml",
        "style.css",
        "titlepage.xhtml",
    ]
    opf = page(built, "content.opf")
    assert "<dc:title>Arithmetic</dc:title>" in opf and "<dc:language>en</dc:language>" in opf
    assert "dc:creator" not in opf, "no author is declared, so none is invented"


def test_solutions_are_collected_at_the_chapter_end_and_linked_both_ways(tmp_path: Path) -> None:
    """Rule: an exercise shows its prompt, options and hint; its answer and solution move to
    the chapter's Solutions, each linking to the other."""
    text = page(build(tmp_path), "01-numbers.xhtml")
    exercise = text.index('id="b-ex-place-value-choice"')
    solutions = text.index('<section class="solutions" id="solutions"><h2>Solutions</h2>')
    assert exercise < solutions
    assert '<a href="#sol-ex-place-value-choice">Solution</a>' in text[exercise:solutions]
    assert '<a href="#b-ex-place-value-choice">Exercise 1.1</a>' in text[solutions:]
    assert "<em>Answer:</em> (b)" in text[solutions:]
    assert "tens place" not in text[:solutions], "the solution is not shown with the prompt"
    assert "<li>(b) fifty</li>" in text


def test_every_block_kind_and_a_figure_are_rendered(tmp_path: Path) -> None:
    """Rule: each kind has its own box; a figure spec is named by its caption; literal answers
    are code, never read as Markdown; indented code in a field becomes a code block."""
    built = build(tmp_path)
    one, two = page(built, "01-numbers.xhtml"), page(built, "02-fractions.xhtml")
    for kind in ("definition", "theorem", "example", "mistake", "exercise"):
        assert f'class="block {kind}"' in one
    assert '<p class="figure"><em>Figure:</em> Six of eight equal parts shaded.</p>' in two
    assert "<code>2/4</code> / <code>2 / 4</code>" in two
    assert "<pre><code>print(2 + 3 * 4)</code></pre>" in one.split('class="block exercise"')[2]


def test_two_builds_with_a_fixed_date_are_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: with SOURCE_DATE_EPOCH the EPUB is reproducible byte for byte; the date is the
    only thing that varies otherwise."""
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    first = build(tmp_path / "a").epub.read_bytes()
    second = build(tmp_path / "b").epub.read_bytes()
    assert first == second
    assert "2023-11-14" in page(build(tmp_path / "c"), "titlepage.xhtml")


def test_a_book_without_typed_blocks_keeps_the_original_style_sheet(
    tmp_path: Path, copy_book: Callable[[str], Path]
) -> None:
    """Rule: the block styles are added only when a book has blocks, so an EPUB of a book from
    before format v1 is what the previous builder produced."""
    assert ".block" in page(build(tmp_path / "x"), "style.css")
    book = tmp_path / "plain"
    book.mkdir()
    (book / "01-a.md").write_text('# <a id="1"></a>1 A\n\n' + "Text. " * 60 + "\n")
    assert page(build(tmp_path / "y", book), "style.css") == epub.CSS


@pytest.mark.parametrize(
    ("mutate", "problem"),
    [
        (
            lambda b: (b / "01-numbers.md").write_text(
                (b / "01-numbers.md").read_text().replace("A digit's value", "A **digit's value")
            ),
            "bold markers left in text",
        ),
        (
            lambda b: (b / "01-numbers.md").write_text(
                (b / "01-numbers.md").read_text().replace("(#1.2)", "(#1.9)")
            ),
            "01-numbers.xhtml: link to missing anchor #s1.9",
        ),
        (
            lambda b: (b / "02-fractions.md").write_text('# <a id="2"></a>2 Fractions\n\nShort.\n'),
            "02-fractions.xhtml: near-empty page",
        ),
        (
            lambda b: (b / "01-numbers.md").write_text(
                (b / "01-numbers.md").read_text().replace("### <a id", "#### <a id")
            ),
            "heading h4 follows h2",
        ),
    ],
    ids=["leftover markdown", "broken link", "near-empty page", "skipped heading level"],
)
def test_each_epub_check_fails_on_its_defect(
    tmp_path: Path,
    copy_book: Callable[[str], Path],
    mutate: Callable[[Path], object],
    problem: str,
) -> None:
    """Rule: a defect in the source surfaces as a named problem of the built EPUB."""
    book = copy_book("good")
    mutate(book)
    problems = build(tmp_path, book).problems
    assert any(problem in p for p in problems), problems


def test_the_source_counts_ignore_typed_blocks(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Rule: a typed block is not a code block: the count of code blocks against the Markdown
    holds with blocks present, and still catches a fence the EPUB lost."""
    built = build(tmp_path)
    assert built.stats["pre"] == 1
    _, fences, tables = epub.source_counts(FIXTURES / "good")
    assert (fences, tables) == (1, 1)
    book = copy_book("good")
    edit(book / "01-numbers.md", "```python\nprint(2 + 3 * 4)\n```\n", "")
    problems, _ = epub.check(built.epub, read(book))
    assert "source: 0 pre blocks in Markdown, 1 in the EPUB" in problems


def test_not_a_zip_is_one_problem(tmp_path: Path) -> None:
    """Rule: a file that is not an EPUB is reported, not raised."""
    target = tmp_path / "x.epub"
    target.write_text("not a zip")
    problems, _ = epub.check(target)
    assert problems and problems[0].startswith("not a zip file")


def test_the_renderer_keeps_the_markdown_subset() -> None:
    """Rule: the renderer is the previous builder's: code spans are literal, a pipe escaped in
    a table cell stays a pipe, unpaired stars stay stars, a superscript is a superscript."""
    assert inline("`[x](y)` and **b**") == "<code>[x](y)</code> and <strong>b</strong>"
    assert inline("2 * 3 and a*") == "2 * 3 and a*"
    assert inline("x^2") == "x<sup>2</sup>"
    table = render_blocks(["| a | b |", "|---|---|", "| `P(A \\| B)` | c |"])
    assert "<td><code>P(A | B)</code></td>" in table
    assert render_blocks(["- one", "  - two", "- three"]) == (
        "<ul><li>one<ul><li>two</li></ul></li><li>three</li></ul>"
    )


def test_a_hostile_book_id_never_reaches_outside_the_output_folder(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Failure: an ``id`` of ``../../..`` was reported but still used, so the build removed
    ``out/html/../../..``, a folder outside ``--out``. Rule: an id that is not a book id falls
    back to the folder name. Control: a sibling of ``out`` is untouched."""
    book = copy_book("good")
    edit(book / "book.toml", 'id = "arithmetic"', 'id = "../../victim"')
    victim = tmp_path / "work" / "victim"
    victim.mkdir(parents=True)
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    loaded = read(book)
    assert loaded.meta.id == "good"
    out = tmp_path / "work" / "dist"
    built = epub.build(loaded, out)
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert built.epub == out / "good.epub" and built.html == out / "html" / "good"


def test_the_build_refuses_an_output_path_outside_out(tmp_path: Path) -> None:
    """Rule: whatever the id, the build writes and removes only inside ``out``."""
    import dataclasses

    loaded = read(FIXTURES / "good")
    hostile = dataclasses.replace(loaded, meta=dataclasses.replace(loaded.meta, id="../x"))
    with pytest.raises(ValueError, match="not lowercase"):
        epub.build(hostile, tmp_path / "dist")
    assert not (tmp_path / "x").exists() and not (tmp_path / "x.epub").exists()


def test_a_book_read_as_dot_is_named_after_its_folder(
    copy_book: Callable[[str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure: read as ``.`` with no valid id, the fallback id was ``Path('.').name``, empty,
    so the build removed ``out/html`` - every book's HTML - and wrote ``out/.epub``. Rule: the
    fallback is the resolved folder's name; an empty id or one that is not a book id is
    refused, and the HTML folder is strictly below ``out/html``."""
    import dataclasses

    book = copy_book("good")
    edit(book / "book.toml", 'id = "arithmetic"\n', "")
    out = tmp_path / "dist"
    other = out / "html" / "other"
    other.mkdir(parents=True)
    (other / "keep.xhtml").write_text("keep", encoding="utf-8")
    monkeypatch.chdir(book)
    loaded = read(Path("."))
    assert loaded.meta.id == "good"
    for bad in ("", "Not An Id", "."):
        hostile = dataclasses.replace(loaded, meta=dataclasses.replace(loaded.meta, id=bad))
        with pytest.raises(ValueError):
            epub.build(hostile, out)
    assert (other / "keep.xhtml").read_text(encoding="utf-8") == "keep"
    assert not (out / ".epub").exists()
