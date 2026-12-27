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
    assert "Section 1 point 1: Orders of growth." in text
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


def test_an_exercise_is_read_as_a_worked_explanation_in_place() -> None:
    """Rule: an exercise is read with its number, prompt, options, figure and hint, and
    right after it, as its own paragraph, its answer and solution: never a list of answers at
    the chapter's end."""
    text = chapter()
    assert (
        "Exercise 1 point 1. Which cost grows fastest? Option A: big O of n. Option B: n cubed. "
        "Hint: Compare the powers of n.\n\n"
        "The answer is option B. A cube outgrows a line, since n cubed over n equals n squared "
        "grows.\n\nSection 1 point 2: Words." in text
    )
    assert text.endswith(
        "Exercise 1 point 2. Two nested loops over n items cost blank. Figure: loop grid. "
        "Hint: Multiply the two loops.\n\n"
        "The answer is: big O of n squared or n squared. n times n is n squared.\n"
    )
    assert "Answers and solutions" not in text and "Answer:" not in text


def test_a_translation_answers_its_exercises_in_its_language() -> None:
    """Rule: the answer's labels are the translation's: *La respuesta es la opción B.*, *La
    respuesta es:* and each accepted text."""
    text = chapter("es")
    assert (
        "Pista: Compara las potencias de n.\n\nLa respuesta es la opción B. Un cubo supera a "
        "una recta" in text
    )
    assert (
        "Pista: Multiplica los dos bucles.\n\nLa respuesta es: O grande de n al cuadrado o n "
        "al cuadrado. n por n es n al cuadrado.\n" in text
    )
    assert "Respuestas y soluciones" not in text


EXTRA = {
    "en": (
        "```exercise\nid: ex-multi\ntype: multi-choice\nlevel: beginner\nconcept: growth\n"
        "prompt: Which grow faster than n?\noptions:\n  - {id: a, text: n squared}\n"
        "  - {id: b, text: log n}\n  - {id: c, text: n cubed}\nanswer: [a, c]\n"
        "solution: Both are powers above one.\n```\n\n"
        "```exercise\nid: ex-bare\ntype: short-answer\nlevel: beginner\nconcept: growth\n"
        "prompt: Name the cost of one step.\nanswer: constant\n```\n\n"
        "```exercise\nid: ex-match\ntype: match\nlevel: beginner\nconcept: growth\n"
        'prompt: Match each loop with its cost.\nanswer: {a: "n", b: "n squared"}\n'
        "solution: One loop costs n and two nested cost n squared.\n```\n"
    ),
    "es": (
        "```exercise\nid: ex-multi\ntype: multi-choice\nlevel: beginner\nconcept: growth\n"
        "prompt: ¿Cuáles crecen más que n?\noptions:\n  - {id: a, text: n al cuadrado}\n"
        "  - {id: b, text: log n}\n  - {id: c, text: n al cubo}\nanswer: [a, c]\n"
        "solution: Las dos son potencias mayores que uno.\n```\n\n"
        "```exercise\nid: ex-bare\ntype: short-answer\nlevel: beginner\nconcept: growth\n"
        "prompt: Nombra el coste de un paso.\nanswer: constante\n```\n\n"
        "```exercise\nid: ex-match\ntype: match\nlevel: beginner\nconcept: growth\n"
        'prompt: Une cada bucle con su coste.\nanswer: {a: "n", b: "n al cuadrado"}\n'
        "solution: Un bucle cuesta n y dos anidados n al cuadrado.\n```\n"
    ),
}
HEARD = {
    "en": [
        "Option C: n cubed.\n\nThe answer is options A and C. Both are powers above one.\n\n",
        "Exercise 1 point 4. Name the cost of one step.\n\nThe answer is: constant.\n\n",
        "Exercise 1 point 5. Match each loop with its cost.\n\n"
        "One loop costs n and two nested cost n squared.\n",
    ],
    "es": [
        "Opción C: n al cubo.\n\nLa respuesta son las opciones A y C. Las dos son potencias "
        "mayores que uno.\n\n",
        "Ejercicio 1 punto 4. Nombra el coste de un paso.\n\nLa respuesta es: constante.\n\n",
        "Ejercicio 1 punto 5. Une cada bucle con su coste.\n\n"
        "Un bucle cuesta n y dos anidados n al cuadrado.\n",
    ],
}


@pytest.mark.parametrize("lang", ["en", "es"])
def test_each_kind_of_answer_is_read_right_after_its_exercise(
    copy_book: Callable[[str], Path], lang: str
) -> None:
    """Rule: a multi-choice is answered by its options (*options A and C*), an exercise
    without a solution by its answer alone, and one of a declared type, whose answer is
    data, by its solution alone, never by a mapping; in each language, and in its section's
    unit as in its chapter."""
    book = copy_book("spoken")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[[exercise_types]]\nid = "match"\nanswer = "any"\n')
    for path in (book / "01-growth.md", book / "translations" / "es" / "01-growth.md"):
        mine = "es" if "translations" in path.parts else "en"
        path.write_text(path.read_text("utf-8") + "\n" + EXTRA[mine], "utf-8")
    loaded = read(book)
    found = spoken.speak(loaded, lang)
    text = found.chapters[0].text
    for heard in HEARD[lang]:
        assert heard in text, heard
    assert "{" not in text
    words = spoken.sections(found, loaded)[-1]
    assert words.locator == "01-growth.md#1.2"
    assert all(h in spoken.plain_text(words.marked) for h in HEARD[lang])


def test_a_translation_is_read_in_its_language() -> None:
    """Rule: --lang reads a translation's chapters, with its labels and the Spanish rules."""
    text = chapter("es")
    assert "Capítulo 1: Crecimiento." in text
    assert "cuesta O grande de n; tres bucles anidados cuestan n al cubo" in text
    assert "Una función total que devuelve la suma de su lista." in text
    assert "La respuesta es: O grande de n al cuadrado o n al cuadrado." in text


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


def _appended(copy_book: Callable[[str], Path], markdown: str) -> spoken.Spoken:
    """The spoken text of the fixture with ``markdown`` added at its chapter's end."""
    book = copy_book("spoken")
    path = book / "01-growth.md"
    path.write_text(path.read_text("utf-8") + "\n" + markdown, "utf-8")
    return spoken.speak(read(book), "en")


def test_markdown_marks_are_read_not_left(copy_book: Callable[[str], Path]) -> None:
    """Rule: nested emphasis is stripped innermost first, an entity is its character, a
    struck form is read as the wrong one and an arrow after it as its correction; math
    written with stars keeps them for the rules."""
    found = _appended(
        copy_book,
        "Compare *cheap**er** (than)*, ***Have** you?* and x**2 and a*b*c.\n\n"
        "Double marking: ~~*more cheaper*~~ → *cheaper*.\n\n"
        "Write A &amp; B.\n",
    )
    text = found.chapters[0].text
    assert "Compare cheaper (than), Have you? and x squared and a times b times c." in text
    assert "Double marking: not: more cheaper, instead: cheaper." in text
    assert "Write A & B." in text
    assert not re.search(r"[*~]|&amp;", text)


def test_comments_and_tilde_fences_are_not_read(copy_book: Callable[[str], Path]) -> None:
    """Rule: an HTML comment over several lines says nothing, and a ``~~~`` fence is a
    fenced block like a backtick one."""
    found = _appended(
        copy_book,
        "<!-- a note\nthat spans lines with ⊆ and → -->\n\n~~~python\nx = 1\n~~~\n",
    )
    text = found.chapters[0].text
    assert "spans lines" not in text and "~" not in text
    assert text.count("The book shows a line of Python code here.") == 2  # with the fixture's


def test_a_table_reads_its_number_column_and_its_lines(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a ``#`` header is "Number"; an unsaid cell is reported on its own row's line."""
    found = _appended(copy_book, "| # | Code |\n|---|---|\n| 1 | `a` |\n| 2 | `x.md` |\n")
    text = found.chapters[0].text
    assert "A table with 2 columns: Number and Code." in text
    assert "Number: 1; Code: a." in text
    header = (BOOK / "01-growth.md").read_text("utf-8").count("\n") + 2
    assert [u.where for u in found.unsaid if u.text == "x.md"] == [f"01-growth.md:{header + 3}"]


def test_a_text_block_is_prose_and_a_diagram_is_unsaid(copy_book: Callable[[str], Path]) -> None:
    """Rule: a ``text`` fence is plain text with its formulas in words, sure only when no
    symbol is left: a box drawing is unsaid, never read as a formula."""
    found = _appended(
        copy_book,
        "```text\ncost = n + 1   per item\n```\n\n```text\n+---+    +---+\n| A | -> | B |\n"
        "+---+    +---+\n```\n",
    )
    text = found.chapters[0].text
    assert "cost equals n plus 1 per item." in text
    assert "The book shows a block of 3 lines here." in text
    assert [u.reason for u in found.unsaid if u.kind == "block" and "+---+" in u.text] == [
        "a block the rules cannot read"
    ]


def test_a_spoken_block_after_an_exercise_leaves_its_answer_unsaid(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a spoken block speaks for an exercise's asking, not for its answer and solution,
    read right after the spoken block: what they cannot say is still unsaid."""
    found = _appended(
        copy_book,
        "```exercise\nid: ex-sets\ntype: short\nlevel: beginner\nconcept: growth\n"
        'prompt: "Which set is smaller? `A ⊂⊂ B`"\nanswer: ["A ⊂⊂ B"]\n'
        "solution: It is `⌊n/2⌋⌋` exactly.\n```\n\n```spoken\nWhich set is smaller?\n```\n",
    )
    unsaid = [(u.kind, u.text) for u in found.unsaid if "⊂⊂" in u.text or "⌋⌋" in u.text]
    assert unsaid == [("answer", "A ⊂⊂ B"), ("span", "⌊n/2⌋⌋")]
    text = found.chapters[0].text
    assert "\n\nWhich set is smaller?\n\nThe answer is: A " in text
    assert text.rstrip().endswith("exactly.")


def test_typed_block_code_is_a_listing(copy_book: Callable[[str], Path]) -> None:
    """Rule: code a typed block indents by four spaces is code, read as a listing, never as
    a formula."""
    found = _appended(
        copy_book,
        "```example\nproblem: |\n  Run this.\n\n      x = 1\n      y = x << 2\n"
        "solution: It sets y.\n```\n",
    )
    assert "Run this. The book shows 2 lines of code here." in found.chapters[0].text


def test_another_language_says_its_labels_are_english(copy_book: Callable[[str], Path]) -> None:
    """Rule: the labels speak English and Spanish; a translation in another language is told
    its labels are read in English."""
    book = copy_book("spoken")
    (book / "translations" / "es").rename(book / "translations" / "pt")
    edit(book / "book.toml", 'es = "translations/es"', 'pt = "translations/pt"')
    found = spoken.speak(read(book), "pt")
    assert any("labels" in u.reason and u.kind == "map" for u in found.unsaid)


def test_write_removes_a_chapter_the_book_no_longer_has(tmp_path: Path) -> None:
    """Rule: `spoken --out` leaves only the book's chapters: a renamed chapter's old file
    goes."""
    (tmp_path / "02-old.txt").write_text("old", "utf-8")
    (tmp_path / "notes.txt").write_text("mine", "utf-8")
    spoken.write(spoken.speak(read(BOOK), "en"), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["01-growth.txt", "notes.txt"]


MARKS = re.compile(r"`|\*\*|~~|&lt;|&amp;|[²³₁₂]|(?<=\w)_(?=\w)|\]\(")


def test_no_markdown_is_left_in_any_fixture() -> None:
    """Rule: every fixture book, in every language, reads with no backtick, double star,
    strikethrough, entity, superscript or snake_case underscore left."""
    for name in ("good", "spoken"):
        book = read(FIXTURES / name)
        for lang in spoken.languages(book):
            for chapter in spoken.speak(book, lang).chapters:
                assert not MARKS.search(chapter.text), (name, lang, chapter.file)


REAL = Path(__file__).resolve().parents[4] / "knowledge-base" / "books"


@pytest.mark.skipif(not REAL.is_dir(), reason="the knowledge base is not checked out here")
@pytest.mark.parametrize("name", ["calculus", "data-structures", "english-grammar-guide"])
def test_a_real_book_is_said_without_markdown(name: str) -> None:
    """Rule: a real book's spoken text has no backtick, double star, strikethrough, entity,
    superscript or snake_case underscore left, in any language."""
    book = read(REAL / name)
    for lang in spoken.languages(book):
        for chapter in spoken.speak(book, lang).chapters:
            assert not MARKS.search(chapter.text), (
                name,
                lang,
                chapter.file,
                MARKS.search(chapter.text),
            )


def test_a_formula_line_is_read_column_by_column(copy_book: Callable[[str], Path]) -> None:
    """Rule: a bare fence's line is split where wide gaps part its columns, never where an
    operator goes on across the gap; a label's colon joins its formula."""
    found = _appended(
        copy_book,
        "```\nsigmoid(z)  = 1 / (1 + z)      range (0, 1)\nform:  y = m x + c\n```\n",
    )
    text = found.chapters[0].text
    assert (
        "sigmoid of z equals 1 over the quantity 1 plus z; range (0, 1).\n"
        "form: y equals m x plus c." in text
    )


# --- emphasis and the formulas it stands beside ------------------------------------------


@pytest.mark.parametrize(
    ("prose", "said"),
    [
        ("∑_(i,j) w_(i,j) = 1", "the sum over the pair i, j of w sub the pair i, j equals 1"),
        ("so a*b + c*d here", "so a times b plus c times d here"),
        # Control: marks of emphasis go, beside punctuation and inside a word.
        ("an _important_ (_very_) word", "an important (very) word"),
        ("**Precision (*exactness*) = TP / n**: so", "Precision exactness equals TP over n: so"),
        ("*It was late**;** we left.*", "It was late; we left."),
        ("*two words*, **bold** and cheap*er*", "two words, bold and cheaper"),
    ],
)
def test_emphasis_leaves_a_formula_its_signs(prose: str, said: str) -> None:
    """Rule: a pair of underscores or stars two formulas share is not emphasis: stripped, a
    product was read "ab plus cd" and nothing reported it."""
    reader = spoken._Reader("en", {}, "x.md", "x.md", 1)
    assert reader.inline(prose, 1) == said
    assert reader.unsaid == []


@pytest.mark.parametrize("prose", ["Then S*(x) = V*(x) holds", "Then x^*(t) and y^*(t) hold"])
def test_a_formula_s_star_is_never_dropped_in_silence(prose: str) -> None:
    """Rule: a star the rules cannot read is listed, never taken as emphasis."""
    reader = spoken._Reader("en", {}, "x.md", "x.md", 1)
    said = reader.inline(prose, 1)
    assert "star" in said or reader.unsaid


def test_a_sentence_that_needs_a_transcription_is_a_warning(
    copy_book: Callable[[str], Path],
) -> None:
    """``spoken-check`` lists as MAYBE, without failing, a sentence left without its noun."""
    book = copy_book("good")
    line = "A digit's value depends on its place: in `352` the `5` stands for fifty."
    edit(book / "01-numbers.md", line, f"{line}\nShort /ɪ/ and /ʊ/ have no mark.")
    found = spoken.speak(read(book))
    assert [(u.kind, u.locator) for u in found.maybe] == [("ipa", "01-numbers.md#1.1")]
    assert not [u for u in found.unsaid if "ɪ" in u.text]


def test_a_spoken_block_that_cuts_its_paragraph_is_a_warning(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a spoken block replaces its whole paragraph, so one written for a formula in it
    drops the rest in silence: MAYBE. A section of a book lost 77 words this way. Control:
    one that says it all, and an empty one, which silences on purpose, are not listed."""
    book = copy_book("good")
    line = "A digit's value depends on its place: in `352` the `5` stands for fifty."
    long = " ".join(["The width holds the content and the rest is added outside it."] * 3)
    whole = long.replace("content", "text")
    for block, kinds in (("Only this is said.", ["spoken"]), (whole, []), ("", [])):
        text = f"{line}\n\n{long}\n\n```spoken\n{block}\n```\n"
        edit(book / "01-numbers.md", line, text)
        found = spoken.speak(read(book))
        assert [u.kind for u in found.maybe] == kinds
        assert [u.locator for u in found.maybe] == ["01-numbers.md#1.1"] * len(kinds)
        edit(book / "01-numbers.md", text, line)


def test_a_reading_does_not_repeat_the_words_before_it() -> None:
    """Rule: "the power set `P(S)`" was said "the power set the power set of S", and "the
    `len(A)`" "the the length of A". Control: other words before it are not touched."""
    words = {"P(S)": "the power set of S"}
    reader = spoken._Reader("en", words, "x.md", "x.md", 1)
    assert reader.inline("The power set `P(S)` is", 1) == "The power set of S is"
    assert reader.inline("each of the `len(A)` items", 1) == "each of the length of A items"
    assert reader.inline("the set `P(S)` is", 1) == "the set the power set of S is"
