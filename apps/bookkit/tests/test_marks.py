"""A section's audience mark is structure, not text: the bundle and the MCP tools give it in
``audiences`` and never in a section's ``text``.

The failure it guards: a reader app showed ``<!-- audience: cs -->`` under a heading, because
the bundle's ``outline[].text`` kept the mark the EPUB and the spoken text skip."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from conftest import edit

from bookkit import bundle, mcp_server
from bookkit.book import read, without_marks

BASICS = "01-basics.md"
MARKED = '## <a id="1.2"></a>1.2 Roles\n<!-- audience: staff -->\n'


def test_the_bundle_gives_no_mark_in_a_section_s_text(copy_book: Callable[[str], Path]) -> None:
    """In the whole export, in a view for one audience and in a translation, every marked
    section's text loses its mark and keeps the rest; ``audiences`` still says who sees it."""
    book = copy_book("support")
    for found in (bundle.export(read(book)), bundle.export(read(book), audience="cs")):
        texts = [n["text"] for n in found["outline"]]
        texts += [n["text"] for t in found["translations"].values() for n in t["outline"]]
        assert not [t for t in texts if "<!-- audience" in t]
        roles = next(n for n in found["outline"] if n["locator"] == f"{BASICS}#1.2")
        assert roles["text"].startswith('## <a id="1.2"></a>1.2 Roles\n\nA studio gives')
        assert "staff" in roles["audiences"]


def test_the_section_tool_gives_no_mark(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("support")
    payload, is_error = mcp_server.call(
        "book_section_get", {"book": "support", "locator": f"{BASICS}#1.2"}, book.parent
    )
    assert not is_error
    assert "<!-- audience" not in json.loads(payload)["data"]["text"]


def test_a_mark_in_a_code_block_is_code_and_kept(copy_book: Callable[[str], Path]) -> None:
    """Control: a section that shows how to write a mark, in a fenced block, keeps it; and
    text without marks is returned byte for byte."""
    shown = "## Marks\n\n```markdown\n<!-- audience: staff -->\n```\n"
    assert without_marks(shown) == shown
    assert without_marks("## A\r\n<!-- audience: cs -->\r\ntext\r\n") == "## A\r\ntext\r\n"
    book = copy_book("support")
    for file in (BASICS, f"translations/es/{BASICS}"):
        edit(book / file, MARKED, MARKED + "\n```markdown\n<!-- audience: staff -->\n```\n")
    roles = next(n for n in bundle.export(read(book))["outline"] if n["locator"] == f"{BASICS}#1.2")
    assert roles["text"].count("<!-- audience: staff -->") == 1
