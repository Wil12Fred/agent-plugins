"""A book's spoken text: plain text a voice reads, the map and the spoken blocks that give
words to what the rules cannot say, and `spoken-check`, which lists what is left."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES, edit
from test_cli import run

from bookkit import bundle, epub, mcp_server, rules, spoken
from bookkit.book import read

BOOK = FIXTURES / "spoken"


def chapter(lang: str = "en") -> str:
    return spoken.speak(read(BOOK), lang).chapters[0].text


def test_the_fixture_passes_its_check() -> None:
    """Rule: spoken blocks and the spoken map are part of format v1 and break no rule of
    `check`: the translation writes its own spoken block where the book has one."""
    assert rules.check(read(BOOK)).problems == []


def test_a_chapter_is_plain_text_a_voice_can_read() -> None:
    """Rule: no Markdown mark, anchor, URL or symbol is left: headings are sentences, a link
    is its text, a table and a list are sentences, a formula is words."""
    text = chapter()
    for mark in ("#", "**", "`", "](", "<a ", "|", "https://", "^", "Θ", "Φ", "- "):
        assert mark not in text, mark
    assert "A step over file number names a place" in text  # unsaid: the best effort
    assert "Chapter 1: Growth." in text
    assert "Section 1.1: Orders of growth." in text
    assert "costs big O of n; three nested loops cost n cubed" in text
    assert "binary search costs theta of log n" in text
    assert "With the potential phi equals 2 n minus c the bound holds." in text
    assert "The words are in section 1.2 and at a link to example.org." in text
    assert "A constant step is cheap." in text
    assert "A table with 2 columns: Cost and Name." in text
    assert "Cost: big O of n squared; Name: quadratic." in text
    assert "\nthe derivative with respect to x of x cubed equals 3 x squared.\n" in text


def test_an_image_is_read_by_its_alt_text(copy_book: Callable[[str], Path]) -> None:
    """Rule: an image is its alt text; one without alt text is unsaid."""
    book = copy_book("spoken")
    edit(
        book / "01-growth.md",
        "1. First come",
        "![A curve that bends upward](g.png)\n\n1. First come",
    )
    edit(book / "01-growth.md", "1. First come", "![](h.png)\n\n1. First come")
    found = spoken.speak(read(book), "en")
    assert "Figure: A curve that bends upward." in found.chapters[0].text
    assert [u.text for u in found.unsaid if u.kind == "figure"][0] == "![](h.png)"


def test_the_map_wins_over_the_rules() -> None:
    """Rule: spoken/<lang>.json gives a span its words before the rules do: `O(1)` is
    "constant time" in English, where the map says so, and "O grande de 1" in Spanish,
    which has no map."""
    assert "Cost: constant time; Name: constant." in chapter()
    assert "Coste: O grande de 1; Nombre: constante." in chapter("es")


def test_a_spoken_block_gives_the_block_before_it_its_words() -> None:
    """Rule: a `spoken` block replaces the reading of the block right before it, and that
    block is not unsaid; the next code block, without one, is read by a sentence and
    listed."""
    found = spoken.speak(read(BOOK), "en")
    text = found.chapters[0].text
    assert "A function total that returns the sum of its list." in text
    assert "def total" not in text and "return sum" not in text
    assert "The book shows a line of Python code here." in text
    blocks = [u for u in found.unsaid if u.kind == "block"]
    assert [(u.where, u.text) for u in blocks] == [("01-growth.md:34", "print(total([1, 2]))")]


def test_exercises_are_read_with_their_options_and_answered_at_the_end() -> None:
    """Rule: an exercise is read in place with its number, prompt, options, figure and hint;
    its answer and solution come under "Answers and solutions" at the chapter's end, in
    order."""
    text = chapter()
    asked = text.index(
        "Exercise 1.1. Which cost grows fastest? Option A: big O of n. Option B: n cubed."
    )
    answers = text.index("Answers and solutions.")
    assert asked < answers
    tail = text[answers:]
    assert "Exercise 1.1. Answer: option B. A cube outgrows a line" in tail
    assert "Exercise 1.2. Answer: big O of n squared or n squared. n times n is n squared." in tail
    assert "cost blank." in text  # the gap of a fill-blank
    assert text.index("Exercise 1.1. Answer") < text.index("Exercise 1.2. Answer")


def test_a_translation_is_read_in_its_language() -> None:
    """Rule: --lang reads a translation's chapters, with its labels and the Spanish rules."""
    text = chapter("es")
    assert "Capítulo 1: Crecimiento." in text
    assert "cuesta O grande de n; tres bucles anidados cuestan n al cubo" in text
    assert "Una función total que devuelve la suma de su lista." in text
    assert "Respuestas y soluciones." in text
    assert "Ejercicio 1.2. Respuesta: O grande de n al cuadrado o n al cuadrado." in text


def test_a_language_the_book_lacks_is_refused() -> None:
    """Rule: a language that is neither the book's nor a translation's is refused, never read
    from the book's own chapters."""
    with pytest.raises(ValueError, match="no fr translation"):
        spoken.speak(read(BOOK), "fr")


def test_spoken_check_lists_what_is_unsaid_by_locator(capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: spoken-check lists each span, block and figure it cannot say, with its line and
    its section's locator, and exits non-zero."""
    code, out = run(capsys, "spoken-check", str(BOOK), "--lang", "en")
    assert code == 7
    assert out.splitlines() == [
        "UNSAID 01-growth.md:12 (01-growth.md#1.1) span: file#number",
        "UNSAID 01-growth.md:34 (01-growth.md#1.1) block: print(total([1, 2]))",
        'UNSAID 01-growth.md:54 (01-growth.md#1.2) figure: {"kind": "loop-grid", "rows": 3}',
        "growth (en): 1 chapters, 3 unsaid (3 distinct)",
    ]
    code, out = run(capsys, "--json", "spoken-check", str(BOOK))
    envelope = json.loads(out)
    assert code == 7 and envelope["ok"] is False
    assert [(b["lang"], b["count"]) for b in envelope["data"]["books"]] == [("en", 3), ("es", 3)]
    item = envelope["data"]["books"][1]["unsaid"][0]
    assert item["where"] == "translations/es/01-growth.md:12"
    assert item["locator"] == "01-growth.md#1.1"


def test_spoken_check_passes_once_the_writer_fills_the_gaps(
    copy_book: Callable[[str], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: a map entry, a spoken block and a figure caption clear the three items, and the
    book then passes spoken-check and still passes check."""
    book = copy_book("spoken")
    (book / "spoken" / "en.json").write_text(
        json.dumps({"O(1)": "constant time", "file#number": "file hash number"}), "utf-8"
    )
    edit(
        book / "01-growth.md",
        "print(total([1, 2]))\n```\n",
        "print(total([1, 2]))\n```\n\n```spoken\nIt prints 3.\n```\n",
    )
    edit(book / "01-growth.md", "  rows: 3\n", "  rows: 3\n  caption: A three by three grid.\n")
    code, out = run(capsys, "spoken-check", str(book), "--lang", "en")
    assert code == 0, out
    assert out.splitlines() == ["growth (en): 1 chapters, 0 unsaid (0 distinct)"]
    text = spoken.speak(read(book), "en").chapters[0].text
    assert "A step over file hash number names" in text and "It prints 3." in text
    assert "Figure: A three by three grid." in text
    assert rules.check(read(book)).problems[0].rule == "translation"  # the caption, below
    edit(
        book / "translations/es/01-growth.md",
        "  rows: 3\n",
        "  rows: 3\n  caption: Una cuadrícula de tres por tres.\n",
    )
    assert rules.check(read(book)).problems == []


def test_a_broken_map_is_reported(copy_book: Callable[[str], Path]) -> None:
    """Rule: a map that is not an object of text, or a key without words, is an unsaid item
    of kind map, never silently ignored."""
    book = copy_book("spoken")
    (book / "spoken" / "en.json").write_text('{"O(1)": ""}', "utf-8")
    found = spoken.speak(read(book), "en")
    assert [(u.kind, u.where) for u in found.unsaid if u.kind == "map"] == [
        ("map", "spoken/en.json")
    ]
    (book / "spoken" / "en.json").write_text("[1]", "utf-8")
    assert any(u.kind == "map" for u in spoken.speak(read(book), "en").unsaid)


def test_an_empty_spoken_block_silences_the_block_before_it(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: an empty spoken block says nothing for its block, and that block is not
    unsaid: a writer may choose to skip a listing."""
    book = copy_book("spoken")
    edit(
        book / "01-growth.md",
        "print(total([1, 2]))\n```\n",
        "print(total([1, 2]))\n```\n\n```spoken\n```\n",
    )
    found = spoken.speak(read(book), "en")
    assert "Python code" not in found.chapters[0].text
    assert [u.kind for u in found.unsaid] == ["span", "figure"]


def test_a_spoken_block_with_nothing_before_it_is_unsaid(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a spoken block right after another speaks for nothing: it is read, and listed."""
    book = copy_book("spoken")
    edit(
        book / "01-growth.md",
        "```spoken\nA function",
        "```spoken\nTwice.\n```\n\n```spoken\nA function",
    )
    found = spoken.speak(read(book), "en")
    assert [u.text for u in found.unsaid if u.kind == "spoken"] == [
        "A function total that returns the sum of its list."
    ]


def test_the_spoken_command_writes_one_file_per_chapter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: `spoken <book> --out DIR [--lang xx]` writes NN-slug.txt per chapter; a
    language the book lacks exits non-zero."""
    code, out = run(capsys, "--json", "spoken", str(BOOK), "--out", str(tmp_path / "en"))
    assert code == 0
    data = json.loads(out)["data"]
    assert data["unsaid"] == 3 and data["written"] == [str(tmp_path / "en" / "01-growth.txt")]
    assert (tmp_path / "en" / "01-growth.txt").read_text("utf-8") == chapter()
    code, _ = run(capsys, "spoken", str(BOOK), "--out", str(tmp_path / "es"), "--lang", "es")
    assert code == 0 and "Capítulo 1" in (tmp_path / "es" / "01-growth.txt").read_text("utf-8")
    code, _ = run(capsys, "spoken", str(BOOK), "--out", str(tmp_path / "fr"), "--lang", "fr")
    assert code != 0 and not (tmp_path / "fr").exists()


def test_the_epub_does_not_show_a_spoken_block(tmp_path: Path) -> None:
    """Rule: a spoken block is for the voice: the EPUB and its HTML leave it out, and the
    EPUB's check counts it as no code block."""
    built = epub.build(read(BOOK), tmp_path)
    assert built.problems == []
    page = (tmp_path / "html" / "growth" / "01-growth.xhtml").read_text("utf-8")
    assert "def total" in page and "returns the sum of its list" not in page


def test_a_translation_keeps_its_code_but_not_the_books_spoken_words(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: the translation rule compares code blocks byte for byte, but a spoken block is
    not code: the Spanish one differs from the English and the book passes; a changed code
    block still fails (the control)."""
    book = copy_book("spoken")
    assert rules.check(read(book)).problems == []
    edit(book / "translations/es/01-growth.md", "return sum(xs)", "return sum(xs) + 0")
    problems = rules.check(read(book)).problems
    assert [p.rule for p in problems] == ["translation"]
    assert "code block 2 differs" in problems[0].message


def test_the_bundle_carries_the_spoken_text_only_when_asked() -> None:
    """Rule: `export --spoken` adds each language's spoken text, valid against the schema;
    without it the bundle has no `spoken` key, so its bytes are as before."""
    plain = bundle.export(read(BOOK))
    assert "spoken" not in plain and bundle.validate(plain) == []
    with_spoken = bundle.export(read(BOOK), spoken=True)
    assert bundle.validate(with_spoken) == []
    assert sorted(with_spoken["spoken"]) == ["en", "es"]
    assert with_spoken["spoken"]["en"]["chapters"][0]["text"] == chapter()
    assert with_spoken["spoken"]["es"]["unsaid"] == 3
    broken = json.loads(json.dumps(with_spoken))
    broken["spoken"]["en"]["unsaid"] = -1
    assert bundle.validate(broken)


def test_the_mcp_reads_a_chapter_aloud(copy_book: Callable[[str], Path]) -> None:
    """Rule: book_spoken returns a chapter's spoken text and its unsaid items; without a
    locator each chapter's count; a chapter the book lacks is an error payload."""
    root = copy_book("spoken").parent
    payload, is_error = mcp_server.call(
        "book_spoken", {"book": "spoken", "locator": "01-growth.md#1.2"}, root
    )
    data = json.loads(payload)["data"]
    assert not is_error and data["text"] == chapter() and len(data["unsaid"]) == 3
    payload, _ = mcp_server.call("book_spoken", {"book": "spoken", "language": "es"}, root)
    assert json.loads(payload)["data"]["chapters"] == [{"file": "01-growth.md", "unsaid": 3}]
    payload, is_error = mcp_server.call(
        "book_spoken", {"book": "spoken", "locator": "09-none.md"}, root
    )
    assert is_error and json.loads(payload)["ok"] is False


def test_every_line_of_a_real_book_is_said_without_markdown() -> None:
    """Rule: the good fixture, with every kind of typed block, reads with no Markdown mark
    left; its typed blocks are read by kind."""
    found = spoken.speak(read(FIXTURES / "good"), "en")
    text = "\n".join(c.text for c in found.chapters)
    assert not re.search(r"[`*#|]|\]\(|<a ", text)
    assert "Definition: place value." in text
    assert "Common mistake." in text and "Theorem" in text and "Example." in text
