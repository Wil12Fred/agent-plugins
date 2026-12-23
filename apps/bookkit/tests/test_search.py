"""A library and its search: one server over many books, ranked hits, and an audience's
search holding nothing it may not know, not even in a score or a count."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import FIXTURES, edit
from typer.testing import CliRunner

from bookkit import audience, mcp_server, search
from bookkit.book import read
from bookkit.cli import app
from bookkit.library import BOOKS_SCHEMA, Library

B1 = "01-basics.md"

HIDDEN_FROM_CLIENT = (
    "412",
    "club_sites",
    "SELECT",
    "Roles",
    "role admin",
    "settled weekly",
    "settlement",
    "resets",
    "restricted country",
    "restricciones",
    "liquidaciones",
    "Staff only",
)
"""Queries that match only what a client may not know (the hidden sections and blocks, and
the spoken block speaking for a hidden exercise)."""


@pytest.fixture(autouse=True)
def _fresh() -> None:
    search.clear()


def library(tmp_path: Path) -> Path:
    """A library: the fixture books at different depths, one with a book.toml and no
    chapters of its own folder name."""
    root = tmp_path / "library"
    shutil.copytree(FIXTURES / "good", root / "maths" / "good")
    shutil.copytree(FIXTURES / "support", root / "support")
    shutil.copytree(FIXTURES / "spoken", root / "deep" / "er" / "spoken-book")
    shutil.copytree(FIXTURES / "bad-exercise", root / "broken")
    return root


def call(
    root: Path, name: str, fixed: str | None = None, *, nested: bool = True, **arguments: Any
) -> tuple[str, bool]:
    return mcp_server.call(name, arguments, root, fixed, library=nested)


def data(root: Path, name: str, fixed: str | None = None, **arguments: Any) -> Any:
    payload, is_error = call(root, name, fixed, **arguments)
    found = json.loads(payload)
    assert not is_error, found
    return found["data"]


def hits(root: Path, query: str, fixed: str | None = None, **arguments: Any) -> list[Any]:
    found: list[Any] = data(root, "book_search", fixed, query=query, **arguments)["hits"]
    return found


# --- the library -------------------------------------------------------------------------


def test_a_library_finds_every_book_under_it_by_id(tmp_path: Path) -> None:
    """Rule: --library serves every folder anywhere under it with a book.toml or chapters,
    named by its id, never looking inside a book for more."""
    root = library(tmp_path)
    found = Library(root, nested=True).books()
    assert list(found) == ["arithmetic", "bad-exercise", "growth", "support"]
    assert found["arithmetic"] == root / "maths" / "good"
    assert found["growth"] == root / "deep" / "er" / "spoken-book"
    (root / "maths" / "only-toml").mkdir()
    (root / "maths" / "only-toml" / "book.toml").write_text(
        'id = "empty"\ntitle = "Empty"\nlanguage = "en"\n'
    )
    assert "empty" in Library(root, nested=True).books()
    (root / ".hidden").mkdir()
    shutil.copytree(FIXTURES / "good", root / ".hidden" / "x")
    assert len(Library(root, nested=True).books()) == 5


def test_two_books_with_one_id_are_refused(tmp_path: Path) -> None:
    """Rule: a fact lives in one book: two books sharing an id are refused, naming both."""
    root = library(tmp_path)
    shutil.copytree(FIXTURES / "good", root / "again")
    payload, is_error = call(root, "book_library")
    assert is_error and "arithmetic" in payload and "again" in payload
    payload, is_error = call(root, "book_search", "client", query="x")
    assert is_error and "again" not in payload and "maths" not in payload


def test_every_tool_takes_the_books_id_in_a_library(tmp_path: Path) -> None:
    """Rule: in a library a tool names a book by its id; a root names it by its folder,
    as before; a name that is not an id is refused."""
    root = library(tmp_path)
    found = data(root, "book_section_get", book="arithmetic", locator="01-numbers.md#1.1")
    assert found["title"] == "Place value"
    assert data(root, "book_outline")["books"] == [
        "arithmetic",
        "bad-exercise",
        "growth",
        "support",
    ]
    payload, is_error = call(root, "book_section_get", book="good", locator="01-numbers.md#1.1")
    assert is_error and "NotFoundError" in payload
    payload, is_error = call(root, "book_outline", book="../x")
    assert is_error and "ValidationError" in payload
    checked = data(root, "book_check", book="arithmetic")
    assert checked["ok"] is True
    rehearsed = data(
        root,
        "book_concept_add",
        book="arithmetic",
        id="place",
        title="Place",
        sections=["01-numbers.md#1.1"],
    )
    assert rehearsed["written"] is False
    single = data(
        FIXTURES, "book_section_get", nested=False, book="good", locator="01-numbers.md#1"
    )
    assert single["title"] == "Numbers"


def test_book_library_lists_titles_languages_and_audiences(tmp_path: Path) -> None:
    """Rule: book_library lists each book with its title, languages and audiences; for an
    audience only the books it may read (declared for it or public, and passing their
    check) and only the audiences it knows."""
    root = library(tmp_path)
    books = {b["id"]: b for b in data(root, "book_library")["books"]}
    assert list(books) == ["arithmetic", "bad-exercise", "growth", "support"]
    assert books["arithmetic"]["title"] == "Arithmetic"
    assert books["arithmetic"]["languages"] == ["en", "es"]
    assert [a["id"] for a in books["support"]["audiences"]] == [
        "client",
        "staff",
        "cs",
        "dev",
        "partner",
    ]
    for fixed, asked in (("client", None), (None, "client"), ("staff", "client")):
        args = {"audience": asked} if asked else {}
        shown = data(root, "book_library", fixed, **args)["books"]
        assert [b["id"] for b in shown] == ["arithmetic", "growth", "support"]
        assert shown[2]["audiences"] == [{"id": "client", "title": "Client of a studio"}]
        assert "partner" not in json.dumps(shown) and "Billing" not in json.dumps(shown)
    shown = data(root, "book_library", books=["support"])["books"]
    assert [b["id"] for b in shown] == ["support"]
    assert data(root, "book_outline", "client")["books"] == ["arithmetic", "growth", "support"]


def test_the_books_argument_has_one_shape() -> None:
    """Rule: every tool over several books takes the same `books` fragment."""
    for name in ("book_library", "book_search"):
        tool = next(t for t in mcp_server.TOOLS if t["name"] == name)
        assert tool["schema"]["properties"]["books"] is BOOKS_SCHEMA


# --- ranking -----------------------------------------------------------------------------


def test_a_hit_carries_book_locator_heading_kind_id_snippet_and_score(tmp_path: Path) -> None:
    root = library(tmp_path)
    found = data(root, "book_search", query="place value")
    first = found["hits"][0]
    assert set(first) == {
        "book",
        "language",
        "locator",
        "heading",
        "kind",
        "id",
        "snippet",
        "score",
    }
    assert first["book"] == "arithmetic" and first["locator"].startswith("01-numbers.md#1.1")
    kinds = {(h["kind"], h["id"]) for h in found["hits"]}
    assert ("definition", "def-place-value") in kinds
    assert all(h["id"] is None for h in found["hits"] if h["kind"] == "section")
    assert found["total"] >= len(found["hits"])
    assert [h["score"] for h in found["hits"]] == sorted(
        (h["score"] for h in found["hits"]), reverse=True
    )


def test_a_heading_and_a_term_outrank_the_body(tmp_path: Path) -> None:
    """Rule: a word in a section's heading or a definition's term counts more than the same
    word, as often, in prose."""
    book = tmp_path / "fruit"
    book.mkdir()
    (book / "01-fruit.md").write_text(
        '# <a id="1"></a>1 Fruit\n\n'
        '## <a id="1.1"></a>1.1 Pears\n\nApples are red.\n\n'
        '## <a id="1.2"></a>1.2 Apples\n\nPears are sweet.\n\n'
        "```definition\nid: def-fig\nterm: fig\ntext: Not a plum.\n```\n\n"
        "```definition\nid: def-plum\nterm: plum\ntext: Not a fig.\n```\n",
        encoding="utf-8",
    )
    found = read(book)
    served = [search.Served("fruit", found, None, search.index(found))]
    first = search.search(served, "apples")["hits"]
    assert [h["locator"] for h in first] == ["01-fruit.md#1.2", "01-fruit.md#1.1"]
    assert first[0]["score"] > first[1]["score"]
    assert [h["id"] for h in search.search(served, "plum")["hits"]] == ["def-plum", "def-fig"]


def test_english_and_spanish_words_are_stemmed() -> None:
    assert search.terms("Signing signs signed", "en") == ["sign", "sign", "sign"]
    assert search.terms("restrictions restricted", "en") == ["restrict", "restrict"]
    assert search.terms("Sesiones sesión", "es") == ["sesion", "sesion"]
    assert search.terms("clientes cliente", "es") == ["client", "client"]
    assert search.terms("the of what", "en") == []
    assert search.terms("Größe", "de") == ["grosse"]
    found = hits(FIXTURES, "sesiones", nested=False, books=["support"], language="es")
    assert found and found[0]["locator"] == f"{B1}#1.1" and found[0]["language"] == "es"


def test_language_books_and_limit_filter(tmp_path: Path) -> None:
    root = library(tmp_path)
    assert {h["language"] for h in hits(root, "fraction")} == {"en"}
    assert {h["language"] for h in hits(root, "fracción", language="es")} == {"es"}
    assert {h["book"] for h in hits(root, "the", books=["support"])} <= {"support"}
    assert {h["book"] for h in hits(root, "studio email", books=["support"])} == {"support"}
    found = data(root, "book_search", query="fraction", limit=2)
    assert len(found["hits"]) == 2 and found["total"] > 2
    payload, is_error = call(root, "book_search", query="x", limit=0)
    assert is_error
    payload, is_error = call(root, "book_search", query="x", books=["nope"])
    assert is_error and "NotFoundError" in payload


def test_the_same_query_gives_the_same_bytes(tmp_path: Path) -> None:
    root = library(tmp_path)
    first = call(root, "book_search", query="fraction sign in")
    search.clear()
    assert call(root, "book_search", query="fraction sign in") == first


def test_spoken_blocks_front_matter_and_marks_are_not_searched(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a spoken block (in prose or in a typed block's field), the front matter, an
    audience mark and an anchor are never searched."""
    book = copy_book("spoken")
    edit(book / "01-growth.md", "# <a id", "---\ntype: quokka\n---\n# <a id")
    edit(
        book / "01-growth.md",
        "A function total that returns",
        "A zebrafish function total that returns",
    )
    root = book.parent
    for query in ("quokka", "zebrafish", "function", "función", "type"):
        found = hits(root, query, nested=False)
        assert found == [], query
    assert hits(FIXTURES, "audience", nested=False) == []
    assert hits(FIXTURES, "id", nested=False) == []
    assert hits(root, "loops", nested=False)


def test_a_kind_is_searched_by_the_fields_it_registers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the registry says which fields of a kind are searched, title fields boosted; a
    kind it does not name is not searched."""
    monkeypatch.setattr(search, "KINDS", dict(search.KINDS))
    book = read(FIXTURES / "support")
    plain = search.index(book)
    assert any(d.kind == "definition" for d in plain.docs)
    del search.KINDS["definition"]
    assert not any(d.kind == "definition" for d in search.index(book).docs)
    search.register("definition", search.Fields(title=("text",)))
    doc = next(d for d in search.index(book).docs if d.id == "def-account")
    assert doc.weights["email"] == search.TITLE_WEIGHT and "account" not in doc.weights


def test_the_index_is_rebuilt_when_a_file_changes(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("support")
    whole = search.cached_book(book)
    first = search.cached_index(book, whole, "client")
    assert search.cached_index(book, search.cached_book(book), "client") is first
    assert hits(book.parent, "wombat", "client", nested=False) == []
    target = book / B1
    edit(target, "When that fails", "When that fails, like a wombat")
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert [h["locator"] for h in hits(book.parent, "wombat", "client", nested=False)] == [
        f"{B1}#1.1"
    ]


# --- audiences ---------------------------------------------------------------------------


@pytest.mark.parametrize("query", HIDDEN_FROM_CLIENT)
def test_a_query_matching_only_hidden_text_is_a_query_matching_nothing(
    tmp_path: Path, query: str
) -> None:
    """Rule: on a server for client, a query that matches only what client may not know
    returns, byte for byte, what a query matching nothing returns: no hit, no count, no
    hint, in every language and with referrals too."""
    root = library(tmp_path)
    nothing = call(root, "book_search", "client", query="zzzqx")
    assert nothing == (json.dumps({"ok": True, "data": {"hits": [], "total": 0}}, indent=2), False)
    assert call(root, "book_search", "client", query=query) == nothing
    assert call(root, "book_search", "client", query=query, language="es") == call(
        root, "book_search", "client", query="zzzqx", language="es"
    )
    referred = mcp_server.call("book_search", {"query": query}, root, "client", referrals=True)
    assert referred == mcp_server.call(
        "book_search", {"query": "zzzqx"}, root, "client", referrals=True
    )
    operator = data(root, "book_search", query=query)
    assert operator["hits"], f"{query} must match something the whole book holds"


def test_hidden_text_changes_no_score_and_no_count(tmp_path: Path) -> None:
    """Rule: a client's scores and counts are those of the book with every hidden part
    removed: hidden documents are not in the collection statistics."""
    book = read(FIXTURES / "support")
    view = audience.restrict(book, "client", tmp_path / "support")
    cut = [search.Served("support", view, None, search.index(view))]
    for query in ("sign in", "studio email", "account password", "iniciar sesión cuenta"):
        served = data(
            FIXTURES, "book_search", "client", nested=False, query=query, books=["support"]
        )
        alone = search.search(cut, query)
        assert served["total"] == alone["total"]
        assert [(h["locator"], h["kind"], h["score"]) for h in served["hits"]] == [
            (h["locator"], h["kind"], h["score"]) for h in alone["hits"]
        ]
        whole = data(FIXTURES, "book_search", nested=False, books=["support"], query=query)
        assert whole["total"] >= served["total"]


def test_each_audience_finds_only_what_it_may_see() -> None:
    """Rule: hits respect the audience exactly as book_section_get does: every hit's section
    is one the audience may read, and a hit's block is one it sees."""
    book = read(FIXTURES / "support")
    seen = audience.Visibility(book)
    for who in ("client", "staff", "cs", "dev", "partner"):
        for query in ("studio", "settled", "restricted", "club", "role", "sign", "estudio"):
            found = hits(FIXTURES, query, who, nested=False, books=["support"])
            for hit in found:
                assert who in seen.node(hit["locator"]), (who, query, hit)
                if hit["id"]:
                    block = next(b for b in book.blocks if b.id == hit["id"])
                    assert who in seen.block(block), (who, query, hit)
                section, is_error = call(
                    FIXTURES,
                    "book_section_get",
                    who,
                    nested=False,
                    book="support",
                    locator=hit["locator"],
                )
                assert not is_error
    assert [h["locator"] for h in hits(FIXTURES, "settled", "partner", nested=False)] == [
        f"{B1}#1.3"
    ]


def test_an_operator_sees_who_may_know_each_hit_and_an_asked_audience_filters() -> None:
    whole = hits(FIXTURES, "settled", nested=False, books=["support"])
    assert whole[0]["audiences"] == ["partner"]
    asked = data(FIXTURES, "book_search", nested=False, query="studio", audience="client")
    fixed = data(FIXTURES, "book_search", "client", nested=False, query="studio")
    assert asked == fixed
    assert all("audiences" not in h for h in fixed["hits"])


def test_a_wider_audience_or_a_book_not_for_the_reader_is_refused() -> None:
    """Rule: a call naming an audience wider than the server's is refused; a book named in
    `books` that is not for the reader is refused without naming its audiences; one not
    named is left out silently."""
    payload, is_error = call(
        FIXTURES, "book_search", "client", nested=False, query="x", audience="dev"
    )
    assert is_error and "Restricted" in payload
    root = FIXTURES
    payload, is_error = call(
        root, "book_search", "guest", nested=False, query="studio", books=["support"]
    )
    assert is_error and "client" not in payload and "staff" not in payload
    missing, _ = call(root, "book_search", "guest", nested=False, query="studio", books=["nope"])
    assert payload == missing.replace("nope", "support")  # as a book the library lacks
    payload, _ = call(root, "book_library", "guest", nested=False, books=["support"])
    assert "NotFoundError" in payload
    found = data(root, "book_search", "guest", nested=False, query="fraction")
    assert {h["book"] for h in found["hits"]} == {"good"}
    payload, is_error = call(
        root, "book_search", "client", nested=False, query="x", books=["bad-exercise"]
    )
    assert is_error and "does not pass its check" in payload and "problems" not in payload


# --- the command -------------------------------------------------------------------------


def test_the_search_command(tmp_path: Path) -> None:
    runner = CliRunner()
    root = library(tmp_path)
    result = runner.invoke(app, ["search", str(root), "place value"])
    assert result.exit_code == 0 and "arithmetic 01-numbers.md#1.1" in result.output
    result = runner.invoke(
        app, ["--json", "search", str(root / "support"), "412", "--audience", "client"]
    )
    assert result.exit_code == 0
    assert json.loads(result.output)["data"] == {"hits": [], "total": 0}
    result = runner.invoke(
        app, ["--json", "search", str(root / "support"), "sesión", "--lang", "es"]
    )
    found = json.loads(result.output)["data"]["hits"]
    assert found and {h["language"] for h in found} == {"es"}
    result = runner.invoke(app, ["search", str(root), "zzzqx"])
    assert result.exit_code == 0 and "nothing matches" in result.output
    result = runner.invoke(app, ["mcp", "--root", str(root), "--library", str(root)])
    assert result.exit_code != 0
