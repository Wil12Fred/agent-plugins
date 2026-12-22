"""YAML front matter: a repository may require a ``---`` block at the top of every Markdown
page. bookkit keeps it on chapters, translated chapters and ``00-contents.md``, checks only
that it is well formed, and never shows it: not in the EPUB, its HTML copy, the spoken text,
the bundle's or the MCP's section text."""

from __future__ import annotations

import json
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path

from conftest import edit

from bookkit import audience, bundle, contents, epub, mcp_server, scaffold, spoken
from bookkit.book import front_matter, read
from bookkit.rules import check

N1 = "01-numbers.md"
N2 = "02-fractions.md"
ES1 = "translations/es/01-numbers.md"
ES2 = "translations/es/02-fractions.md"
FILES = ("00-contents.md", N1, N2, ES1, ES2)
SENTINEL = "fmsentinel"
"""A word the front matter holds and nothing else in the fixture does."""


def block(name: str) -> str:
    lang = "es" if name.startswith("translations/") else "en"
    return f"---\ntype: tutorial\nmarker: {SENTINEL}-{lang}\ntags: [{SENTINEL}]\n---\n"


def with_front_matter(copy_book: Callable[[str], Path], files: tuple[str, ...] = FILES) -> Path:
    """The good book with front matter on each of ``files``; a translation's differs from
    the book's."""
    book = copy_book("good")
    for name in files:
        path = book / name
        path.write_text(block(name) + path.read_text(encoding="utf-8"), encoding="utf-8")
    return book


def rules_of(book: Path) -> set[str]:
    return {p.rule for p in check(read(book)).problems}


def test_front_matter_is_read_only_for_its_form() -> None:
    """Rule: ``---`` on the first line, a mapping, a closing ``---``; nothing else is checked.
    A block never closed is not front matter: it is reported and the file is read whole."""
    found = front_matter("---\ntype: tutorial\n---\n# x\n")
    assert (found.text, found.lines, found.data, found.error) == (
        "---\ntype: tutorial\n---\n",
        3,
        {"type": "tutorial"},
        "",
    )
    assert front_matter("# x\n---\na: b\n---\n").text == ""  # only at the top
    assert front_matter("---\n---\n").data == {}
    unclosed = front_matter("---\ntype: tutorial\n# x\n")
    assert unclosed.text == "" and "never closed" in unclosed.error
    assert "key: value" in front_matter("---\n- a list\n---\n").error
    assert "not valid YAML" in front_matter("---\na: [b\n---\n").error


def test_a_book_with_front_matter_everywhere_passes(copy_book: Callable[[str], Path]) -> None:
    """Rule: front matter on every chapter, every translated chapter and the contents breaks
    no rule; a translation's front matter is its own and is not compared with the book's."""
    book = with_front_matter(copy_book)
    assert check(read(book)).problems == []
    found = read(book)
    assert found.chapters[0].front_data == {
        "type": "tutorial",
        "marker": f"{SENTINEL}-en",
        "tags": [SENTINEL],
    }
    assert found.translations["es"].chapters[0].front_data["marker"] == f"{SENTINEL}-es"
    assert found.chapters[0].preamble == ""
    assert all(SENTINEL not in n.text for n in found.nodes)


def test_a_translation_may_have_front_matter_the_book_lacks(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: front matter on only one side (the translation, or the book) is no difference."""
    assert check(read(with_front_matter(copy_book, (ES1,)))).problems == []


def test_the_book_alone_may_have_front_matter(copy_book: Callable[[str], Path]) -> None:
    assert check(read(with_front_matter(copy_book, (N1, N2)))).problems == []


def test_the_chapter_heading_must_follow_the_front_matter(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: after the front matter (blank lines aside) the next line is the chapter heading,
    in the book and in a translation."""
    book = with_front_matter(copy_book)
    edit(book / N1, "---\n# <a", "---\n\n# <a")
    assert check(read(book)).problems == []
    edit(book / N1, "---\n\n# <a", "---\nAn introduction.\n\n# <a")
    problems = check(read(book)).problems
    assert [(p.where, p.rule) for p in problems] == [(f"{N1}:6", "first-heading")]
    assert "first line after the front matter" in problems[0].message
    edit(book / N1, "---\nAn introduction.\n\n# <a", "---\n# <a")
    edit(book / ES2, "---\n# <a", "---\nUna introducción.\n# <a")
    assert {(p.where, p.rule) for p in check(read(book)).problems} == {
        (f"{ES2}:6", "first-heading")
    }


def test_a_malformed_front_matter_is_reported(copy_book: Callable[[str], Path]) -> None:
    """Rule: a block never closed, or one that is not ``key: value`` lines, is a problem
    named at line 1 of its file: a chapter, a translated chapter or the contents."""
    book = with_front_matter(copy_book)
    edit(book / N2, f"tags: [{SENTINEL}]\n---\n", f"tags: [{SENTINEL}]\n")
    problems = [p for p in check(read(book)).problems if p.rule == "front-matter"]
    assert [p.where for p in problems] == [f"{N2}:1"]
    assert "never closed" in problems[0].message

    shutil.rmtree(book)
    book = with_front_matter(copy_book)
    edit(book / ES1, "type: tutorial\n", "type: tutorial\n- a list item\n")
    assert [p.where for p in check(read(book)).problems if p.rule == "front-matter"] == [f"{ES1}:1"]

    shutil.rmtree(book)
    book = with_front_matter(copy_book)
    edit(book / "00-contents.md", f"tags: [{SENTINEL}]\n---\n", f"tags: [{SENTINEL}\n---\n")
    assert [p.where for p in check(read(book)).problems if p.rule == "front-matter"] == [
        "00-contents.md:1"
    ]


def test_problems_keep_the_files_own_line_numbers(copy_book: Callable[[str], Path]) -> None:
    """Rule: a problem below the front matter is named at its line in the file."""
    plain = copy_book("good")
    edit(plain / N1, '# <a id="1"></a>1 Numbers', '# <a id="1"></a>1 Numbers\n\n## Unanchored')
    before = [p.where for p in check(read(plain)).problems if p.rule == "heading-anchor"]
    shutil.rmtree(plain)
    book = with_front_matter(copy_book)
    edit(book / N1, '# <a id="1"></a>1 Numbers', '# <a id="1"></a>1 Numbers\n\n## Unanchored')
    after = [p.where for p in check(read(book)).problems if p.rule == "heading-anchor"]
    assert before == [f"{N1}:3"] and after == [f"{N1}:8"]


def test_contents_write_keeps_the_front_matter(copy_book: Callable[[str], Path]) -> None:
    """Rule: regenerating ``00-contents.md`` keeps its front matter as written, and adds none
    to a contents without one."""
    book = with_front_matter(copy_book)
    index = book / "00-contents.md"
    text = index.read_text(encoding="utf-8")
    index.write_text(block("00-contents.md") + "# Contents\n", encoding="utf-8")
    assert "contents" in rules_of(book)
    assert contents.write(read(book)) is True
    assert index.read_text(encoding="utf-8") == text
    assert contents.write(read(book)) is False
    plain = copy_book("bad-exercise")
    assert not contents.render(read(plain)).startswith("---")


def test_the_epub_and_its_html_never_show_it(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Rule: no entry of the EPUB and no file of its HTML copy holds the front matter, and
    the built EPUB passes every check against its source."""
    book = with_front_matter(copy_book)
    built = epub.build(read(book), tmp_path / "dist")
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        for name in z.namelist():
            text = z.read(name).decode("utf-8", "replace")
            assert SENTINEL not in text and "tutorial" not in text, name
            assert "<hr" not in text, name  # the --- lines are not rules
    for path in built.html.iterdir():
        assert SENTINEL not in path.read_text(encoding="utf-8"), path.name


def test_the_spoken_text_never_reads_it(copy_book: Callable[[str], Path]) -> None:
    """Rule: neither the book's spoken text nor a translation's reads its front matter, and
    nothing of it is left unsaid."""
    book = with_front_matter(copy_book)
    found = read(book)
    plain_book = _plain(book)
    for lang in ("en", "es"):
        said = spoken.speak(found, lang)
        for chapter in said.chapters:
            assert SENTINEL not in chapter.text and "tutorial" not in chapter.text
            assert chapter.text.startswith(("Chapter", "Capítulo")), chapter.text[:40]
        plain = spoken.speak(read(plain_book), lang)
        assert [c.text for c in said.chapters] == [c.text for c in plain.chapters]
        assert len(said.unsaid) == len(plain.unsaid)


def _plain(book: Path) -> Path:
    """A copy of ``book`` without any front matter."""
    copy = book.parent.parent / "plain" / book.name
    shutil.copytree(book, copy)
    for name in FILES:
        path = copy / name
        text = path.read_text(encoding="utf-8")
        path.write_text(text[len(front_matter(text).text) :], encoding="utf-8")
    return copy


def test_the_bundle_carries_it_as_metadata_only(copy_book: Callable[[str], Path]) -> None:
    """Rule: no text of the bundle holds the front matter; each chapter (the book's and a
    translation's) carries its own as a ``front_matter`` mapping, and the bundle validates.
    A chapter's file is its front matter, its preamble and its nodes' text."""
    book = with_front_matter(copy_book, (N1, ES1, "00-contents.md"))
    found = bundle.export(read(book))
    assert bundle.validate(found) == []
    first, second = found["chapters"]
    assert first["front_matter"] == {
        "type": "tutorial",
        "marker": f"{SENTINEL}-en",
        "tags": [SENTINEL],
    }
    assert "front_matter" not in second
    assert found["translations"]["es"]["chapters"][0]["front_matter"]["marker"] == (
        f"{SENTINEL}-es"
    )
    texts = [n["text"] for n in found["outline"]]
    texts += [n["text"] for n in found["translations"]["es"]["outline"]]
    texts += [c["preamble"] for c in found["chapters"]]
    assert all(SENTINEL not in t for t in texts)
    rebuilt = first["preamble"] + "".join(n["text"] for n in found["outline"] if n["file"] == N1)
    assert (book / N1).read_text(encoding="utf-8") == block(N1) + rebuilt


def test_the_mcp_section_text_never_holds_it(copy_book: Callable[[str], Path]) -> None:
    """Rule: ``book_section_get`` on a chapter, in the book and in a translation, gives its
    text without the front matter."""
    book = with_front_matter(copy_book)
    for language in ("", "es"):
        arguments = {"book": "good", "locator": f"{N1}#1"}
        if language:
            arguments["language"] = language
        payload, is_error = mcp_server.call("book_section_get", arguments, book.parent)
        assert not is_error, payload
        assert SENTINEL not in payload and "tutorial" not in payload
        assert json.loads(payload)["data"]["text"].startswith('# <a id="1"></a>')


def test_a_new_section_keeps_the_chapters_front_matter(copy_book: Callable[[str], Path]) -> None:
    """Rule: the scaffolding rewrites a chapter with its front matter, and the contents with
    theirs."""
    book = with_front_matter(copy_book, (N1, "00-contents.md"))
    shutil.rmtree(book / "translations")
    scaffold.add_section(
        book,
        title="Rounding",
        parent=f"{N1}#1.1",
        body="Round to the nearest ten.",
        hints={"es": "Redondear a la decena más cercana."},
    )
    assert (book / N1).read_text(encoding="utf-8").startswith(block(N1))
    assert (book / "00-contents.md").read_text(encoding="utf-8").startswith(block("00-contents.md"))
    assert check(read(book)).problems == []


def test_an_audiences_view_keeps_the_front_matter(copy_book: Callable[[str], Path]) -> None:
    """Rule: the book an audience may read keeps each file's front matter, passes its check,
    and its bundle still shows none of it as text."""
    book = copy_book("support")
    for name in ("00-contents.md", "01-basics.md", "translations/es/01-basics.md"):
        path = book / name
        path.write_text(block(name) + path.read_text(encoding="utf-8"), encoding="utf-8")
    found = read(book)
    assert check(found).problems == []
    with audience.view(found, "client") as shown:
        assert (
            (shown.path / "01-basics.md")
            .read_text(encoding="utf-8")
            .startswith(block("01-basics.md"))
        )
        assert (
            (shown.path / "00-contents.md")
            .read_text(encoding="utf-8")
            .startswith(block("00-contents.md"))
        )
        exported = bundle.export(shown)
    assert exported["chapters"][0]["front_matter"]["marker"] == f"{SENTINEL}-en"
    assert all(SENTINEL not in n["text"] for n in exported["outline"])
