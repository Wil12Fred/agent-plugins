"""A ``figure`` block: a drawing in the theory, outside any exercise (STUDY-0200 of the
StudyTutor repository). Checked, exported, shown by the EPUB, said by the spoken text and
searched, with the good book and one figure added to it as the control."""

from __future__ import annotations

import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path

from conftest import edit

from bookkit import bundle, epub, search, spoken
from bookkit.book import read
from bookkit.rules import check

ANCHOR = "The greatest common divisor is the largest number that divides both."
BLOCK = """

```figure
id: fig-common-factors
figure:
  kind: fraction-bar
  parts: 8
  shaded: 6
  alt: A bar of eight equal parts, six of them shaded.
  caption: Six eighths, which is three quarters.
```
"""


def with_figure(copy_book: Callable[[str], Path], block: str = BLOCK) -> Path:
    book = copy_book("good")
    edit(book / "02-fractions.md", ANCHOR, ANCHOR + block)
    return book


def test_a_figure_block_passes_and_is_counted(copy_book: Callable[[str], Path]) -> None:
    report = check(read(with_figure(copy_book)))
    assert report.problems == []
    assert report.stats["blocks.figure"] == 1


def test_a_figure_block_says_what_it_draws(copy_book: Callable[[str], Path]) -> None:
    """Rule: a figure in the theory stands alone, so it needs its alt; and a kind, as every spec."""
    for old, new in (
        ("  alt: A bar of eight equal parts, six of them shaded.\n", ""),
        ("  kind: fraction-bar\n", ""),
        ("  caption: Six eighths, which is three quarters.", "  caption: ''"),
        ("id: fig-common-factors\n", "id: fig-common-factors\ntitle: extra\n"),
    ):
        book = with_figure(copy_book, BLOCK.replace(old, new))
        problems = check(read(book)).problems
        assert [p.rule for p in problems] == ["block-field"], (old, problems)
        shutil.rmtree(book)  # a fresh copy each time


def test_the_bundle_carries_it_and_validates(copy_book: Callable[[str], Path]) -> None:
    data = bundle.export(read(with_figure(copy_book)))
    assert bundle.validate(data) == []
    found = [b for b in data["blocks"] if b["kind"] == "figure"]
    assert len(found) == 1
    assert found[0]["id"] == "fig-common-factors"
    assert found[0]["fields"]["figure"]["alt"].startswith("A bar of eight")
    broken = [b for b in data["blocks"] if b["kind"] == "figure"][0]
    del broken["fields"]["figure"]["alt"]
    assert bundle.validate(data) != []


def test_the_epub_names_it_by_its_caption(copy_book: Callable[[str], Path], tmp_path: Path) -> None:
    built = epub.build(read(with_figure(copy_book)), tmp_path / "dist")
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        page = next(z.read(n).decode() for n in z.namelist() if n.endswith("02-fractions.xhtml"))
    assert (
        '<p id="b-fig-common-factors" class="figure"><em>Figure:</em> '
        "Six eighths, which is three quarters.</p>"
    ) in page


def test_the_spoken_text_says_its_alt_then_its_caption(copy_book: Callable[[str], Path]) -> None:
    chapters = spoken.speak(read(with_figure(copy_book)), "en").chapters
    said = next(c for c in chapters if "fractions" in c.file)
    assert (
        "Figure: A bar of eight equal parts, six of them shaded. "
        "Six eighths, which is three quarters." in said.text
    )


def test_it_is_found_by_its_words(copy_book: Callable[[str], Path]) -> None:
    assert "figure" in search.KINDS
    assert search.KINDS["figure"].body == ("figure.caption", "figure.alt")
