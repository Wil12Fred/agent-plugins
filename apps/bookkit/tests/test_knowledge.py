"""A book as a knowledge base: entity, matrix, procedure and pointer blocks, provenance,
references from outside, freshness, lookups by id, and audiences failing closed.

``tests/fixtures/library`` holds two books: ``payments-kb`` (gateways and countries, a
gateway x country matrix, a procedure and a pointer only staff may see, retired ids) and
``devices-kb`` (a device client and its versions, and a procedure that names the other book's
gateway as ``payments-kb:gw-a``). Every rule is shown to fail on a mutation of a copy, next to
the unmutated control that passes.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import FIXTURES, edit

from bookkit import bundle, epub, knowledge, mcp_server, search, spoken
from bookkit.book import read
from bookkit.rules import check

LIBRARY = FIXTURES.parent / "library"
PAYMENTS = LIBRARY / "payments"
DEVICES = LIBRARY / "devices"
G1 = "01-gateways.md"
G2 = "02-integration.md"


@pytest.fixture
def library(tmp_path: Path) -> Path:
    """A copy of the fixture library a test may change."""
    target = tmp_path / "library"
    shutil.copytree(LIBRARY, target)
    return target


def rules_of(book: Path) -> list[str]:
    return [p.rule for p in check(read(book)).problems]


def messages(book: Path) -> str:
    return "\n".join(p.render() for p in check(read(book)).problems)


# --- the books pass, and the old ones are unchanged ---------------------------------------


def test_the_fixture_books_pass_their_check() -> None:
    """Control for every mutation below: the books as written pass."""
    assert check(read(PAYMENTS)).ok, messages(PAYMENTS)
    assert check(read(DEVICES)).ok, messages(DEVICES)


def test_a_book_without_the_new_kinds_exports_as_before() -> None:
    """Rule: the new kinds are additive. A book that uses none gets no new key in its bundle
    (``entity_types``, ``retired``), so its bytes are those of before (measured on every
    fixture book of the teaching kinds)."""
    for name in ("good", "spoken", "support"):
        found = bundle.export(read(FIXTURES / name))
        assert "entity_types" not in found["book"] and "retired" not in found["book"]
        assert not {b["kind"] for b in found["blocks"]} & set(knowledge.KINDS)


@pytest.mark.parametrize("audience", [None, "client", "staff"])
def test_the_bundle_of_a_knowledge_book_matches_the_schema(audience: str | None) -> None:
    """Rule: the four kinds, ``entity_types`` and ``retired`` are in the shipped schema, and
    a date YAML reads is exported as its ISO text, never as an object JSON cannot hold."""
    found = bundle.export(read(PAYMENTS), audience=audience)
    assert bundle.validate(found) == []
    entity = next(b for b in found["blocks"] if b["id"] == "gw-a")
    assert entity["fields"]["checked"] == "2026-11-30"
    assert entity["fields"]["attrs"]["launched"] == "2024-03-01"
    assert json.loads(bundle.dumps(found)) == found


# --- each rule, refused ------------------------------------------------------------------

MUTATIONS: list[tuple[str, str, str, str, str]] = [
    # (file, old, new, rule, words in the message)
    (G1, "checked: 2026-11-30\ncommit: a1b2c3d", "commit: a1b2c3d", "provenance", "checked"),
    (G1, "source: https://gateway-a.example/docs\nchecked", "checked", "provenance", "source"),
    (G1, "checked: 2025-01-15", "checked: 2025-13-15", "block-yaml", "not valid YAML"),
    (G1, "checked: 2025-01-15", "checked: last year", "provenance", "YYYY-MM-DD"),
    (
        G1,
        "type: gateway\nname: Gateway A",
        "type: processor\nname: Gateway A",
        "knowledge-type",
        "not declared",
    ),
    (G1, "{kind: card,", "{kind: cash,", "knowledge-type", "one of card"),
    (G1, "launched: 2024-03-01}", "launched: soon}", "knowledge-type", "date"),
    (
        G1,
        "attrs: {kind: wallet}",
        "attrs: {kind: wallet, color: red}",
        "knowledge-type",
        "no attribute",
    ),
    (G1, "gw-a: {ct-north", "gw-z: {ct-north", "knowledge-ref", "no entity gw-z"),
    (G1, "gw-a: {ct-north", "ct-south: {ct-north", "knowledge-ref", "not a gateway"),
    (G1, 'ct-south: "partial"}', 'ct-south: "maybe"}', "block-field", "not one of"),
    (G1, "gw-a.ct-south: Cards", "gw-b.ct-south: Cards", "knowledge-ref", "not a cell"),
    (
        G2,
        "applies_to: [gw-a]\npreconditions",
        "applies_to: [gw-x]\npreconditions",
        "knowledge-ref",
        "gw-x",
    ),
    (G2, "{id: s-enable,", "{id: s-keys,", "block-id", "used twice"),
    (
        G2,
        '{id: s-enable, text: "Turn',
        '{id: s-enable, note: "Turn',
        "block-field",
        "text is required",
    ),
    (G2, "look: {kind: table,", "look: {kind: spreadsheet,", "block-field", "look.kind"),
    (G2, "resolver: payments-by-gateway\n", "", "", ""),  # optional: removing it is fine
    (G1, "id: gw-b\n", "id: gw-old\n", "retired", "never reuse"),
    (G2, "{id: s-enable,", "{id: s-legacy,", "retired", "integrate-a/s-legacy"),
]


@pytest.mark.parametrize(("file", "old", "new", "rule", "words"), MUTATIONS)
def test_each_knowledge_rule_is_refused(
    library: Path, file: str, old: str, new: str, rule: str, words: str
) -> None:
    """Rule: each way a knowledge block can be wrong is a problem naming its rule; the one
    optional field removed (``resolver``) is the control that stays valid."""
    book = library / "payments"
    edit(book / file, old, new)
    found = check(read(book)).problems
    if not rule:
        assert found == []
        return
    assert rule in [p.rule for p in found], messages(book)
    assert words in "\n".join(p.message for p in found)


def test_a_missing_matrix_cell_is_unknown_not_an_error() -> None:
    """Rule: a matrix need not fill every cell (gw-b says nothing of ct-south), and the
    facts of an entity list only the cells written: unknown is never reported as no."""
    found = knowledge.facts_about([read(PAYMENTS)], "payments-kb", "gw-b")
    assert [(c["column"], c["value"]) for c in found["cells"]] == [("ct-north", "no")]


def test_entity_types_in_book_toml_are_checked(library: Path) -> None:
    """Rule: an attribute's type is one of the known ones, and a ``ref:`` names a declared
    type."""
    toml = library / "devices" / "book.toml"
    edit(toml, 'status = "enum:current,supported,retired"', 'status = "colour"')
    assert "is not one of" in messages(library / "devices")
    shutil.copy(DEVICES / "book.toml", toml)
    edit(toml, 'of = "ref:client-app"', 'of = "ref:printer"')
    assert "no declared type 'printer'" in messages(library / "devices")


# --- audiences ---------------------------------------------------------------------------


def test_a_block_may_not_name_an_entity_its_readers_cannot_see(library: Path) -> None:
    """Rule ``audience-ref``: an entity only staff may see, named by a matrix everyone sees,
    is refused (a client's view would hold a row it cut). Control: the same matrix with the
    entity open to all passes."""
    book = library / "payments"
    edit(book / G1, "id: gw-b\ntype: gateway", "id: gw-b\naudience: staff\ntype: gateway")
    assert "audience-ref" in rules_of(book)
    assert "gw-countries is shown to client" in messages(book)


def test_a_client_view_holds_no_staff_part_and_no_retired_list() -> None:
    """Rule: a view drops the procedure and the pointer staff only may see, and the
    ``retired`` list (it may name staff parts); it keeps the entity types."""
    found = bundle.export(read(PAYMENTS), audience="client")
    ids = [b["id"] for b in found["blocks"]]
    assert "integrate-a" not in ids and "where-payment" not in ids and "gw-a" in ids
    assert "retired" not in found["book"]
    assert [t["id"] for t in found["book"]["entity_types"]] == ["gateway", "country"]
    text = bundle.dumps(found)
    assert "s-legacy" not in text and "payments-by-gateway" not in text


# --- references from outside, and across books -------------------------------------------


@pytest.mark.parametrize(
    ("ref", "state"),
    [
        ("payments-kb:gw-a", "ok"),
        ("payments-kb:01-gateways.md#1.2", "ok"),
        ("payments-kb:integrate-a/s-keys", "ok"),
        ("payments-kb:integrate-a/p-account", "ok"),
        ("payments-kb:gw-countries/gw-a/ct-south", "ok"),
        ("payments-kb:gw-countries/gw-b/ct-south", "missing"),
        ("payments-kb:gw-a.kind", "ok"),
        ("payments-kb:gw-a.colour", "missing"),
        ("payments-kb:gw-old", "retired"),
        ("payments-kb:integrate-a/s-legacy", "retired"),
        ("payments-kb:integrate-a/s-other", "missing"),
        ("devices-kb:reader-2", "ok"),
        ("nobook:gw-a", "missing"),
    ],
)
def test_an_outside_reference_resolves_ok_retired_or_missing(ref: str, state: str) -> None:
    """Rule: each addressable thing resolves, a removed id listed in ``retired`` says so,
    and anything else is missing."""
    books = {b.meta.id: b for b in (read(PAYMENTS), read(DEVICES))}
    assert knowledge.resolve_in(books, ref) == state


def test_a_cross_book_reference_the_library_lacks_is_reported(library: Path) -> None:
    """Rule: ``book:id`` inside a book is not checked by the book's own check (it cannot see
    the library), but ``cross_problems`` reports it. Control: as written, none."""

    def books() -> dict[str, Any]:
        return {b.meta.id: b for b in (read(library / "payments"), read(library / "devices"))}

    assert knowledge.cross_problems(books()) == []
    edit(library / "devices" / "01-clients.md", '"payments-kb:gw-a"', '"payments-kb:gw-z"')
    assert check(read(library / "devices")).ok
    found = knowledge.cross_problems(books())
    assert [p.rule for p in found] == ["knowledge-ref"] and "gw-z is missing" in found[0].message


def test_refs_command_exits_non_zero_on_a_broken_reference(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: ``bookkit refs`` is a gate: every reference ok exits 0, one missing exits 7."""
    from test_cli import run

    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text('["payments-kb:gw-a", "devices-kb:install-reader/s-run"]', encoding="utf-8")
    bad.write_text('["payments-kb:gw-a", "payments-kb:gw-gone"]', encoding="utf-8")
    assert run(capsys, "refs", str(LIBRARY), "--from", str(good))[0] == 0
    code, out = run(capsys, "refs", str(LIBRARY), "--from", str(bad))
    assert code == 7 and "MISSING  payments-kb:gw-gone" in out


# --- freshness ---------------------------------------------------------------------------


def test_stale_lists_facts_older_than_the_limit_and_check_never_fails_on_age() -> None:
    """Rule: freshness is a report. With a year's limit two facts are stale (an entity, and
    a matrix cell with its own date); with three years none; and the book passes its check
    whatever their age."""
    book = read(PAYMENTS)
    today = dt.date(2026, 12, 23)
    old = knowledge.stale(book, 365, today)
    assert [f.ref for f in old] == ["gw-b", "gw-countries/gw-b/ct-north"]
    assert knowledge.stale(book, 3 * 365, today) == []
    assert check(book).ok


# --- lookups -----------------------------------------------------------------------------


def test_facts_of_an_entity_gather_cells_procedures_and_pointers_across_books() -> None:
    """Rule: ``book_facts`` answers "in which countries does gateway A work" from the matrix,
    with each cell's provenance, and lists what applies to it, in its own book and in another
    that names it ``payments-kb:gw-a``."""
    books = [read(PAYMENTS), read(DEVICES)]
    found = knowledge.facts_about(books, "payments-kb", "gw-a", "country")
    assert [(c["column"], c["value"]) for c in found["cells"]] == [
        ("ct-north", "yes"),
        ("ct-south", "partial"),
    ]
    assert found["cells"][1]["note"] == "Cards issued abroad only."
    assert found["applies"] == []  # about=country: matrix facts only
    every = knowledge.facts_about(books, "payments-kb", "gw-a")
    assert [(a["book"], a["id"]) for a in every["applies"]] == [
        ("payments-kb", "integrate-a"),
        ("payments-kb", "where-payment"),
        ("devices-kb", "install-reader"),
    ]
    cell = knowledge.facts_about(books, "payments-kb", "gw-b")["cells"][0]
    assert cell["checked"] == "2025-02-01" and cell["source"] == "a test payment that was refused"


def test_how_many_versions_is_a_count_over_typed_data() -> None:
    """Rule: versions are entities with ``of``, so the answer is data, not prose."""
    found = knowledge.find_entities([read(DEVICES)], "client-version")
    assert [(e["id"], e["attrs"]["status"]) for e in found] == [
        ("reader-1", "retired"),
        ("reader-2", "current"),
    ]


def call(root: Path, name: str, audience: str | None = None, **arguments: Any) -> Any:
    payload, is_error = mcp_server.call(name, arguments, root, audience, library=True)
    return json.loads(payload), is_error


def test_book_facts_over_mcp_and_a_hidden_entity_looks_missing(tmp_path: Path) -> None:
    """Rule: on a one-audience server an entity the reader may not see is answered, byte for
    byte but for the id, as one no book has; a staff server sees it. The control: a visible
    one is answered."""
    library = tmp_path / "library"
    shutil.copytree(LIBRARY, library)
    edit(
        library / "payments" / G2,
        "<!-- audience: staff -->\n\n```procedure",
        "<!-- audience: staff -->\n\n```entity\nid: gw-secret\ntype: gateway\nname: Secret\n"
        "source: a contract\nchecked: 2026-11-30\n```\n\n```procedure",
    )
    shown, error = call(library, "book_facts", "client", entity="gw-a")
    assert not error and shown["data"]["entity"]["name"] == "Gateway A"
    assert [a["id"] for a in shown["data"]["applies"]] == ["install-reader"]
    hidden, error = call(library, "book_facts", "client", entity="gw-secret")
    missing, error2 = call(library, "book_facts", "client", entity="gw-nothing")
    assert error and error2
    assert json.dumps(hidden).replace("gw-secret", "X") == json.dumps(missing).replace(
        "gw-nothing", "X"
    )
    staff, error = call(library, "book_facts", "staff", entity="gw-secret")
    assert not error and staff["data"]["entity"]["id"] == "gw-secret"


def test_book_entity_over_mcp_by_type_and_by_qualified_id() -> None:
    """Rule: ``book_entity`` filters by type or by ``book:id`` across the library."""
    found, error = call(LIBRARY, "book_entity", type="country")
    assert not error and [e["id"] for e in found["data"]["entities"]] == ["ct-north", "ct-south"]
    found, error = call(LIBRARY, "book_entity", id="devices-kb:reader-2")
    assert [e["book"] for e in found["data"]["entities"]] == ["devices-kb"]
    found, error = call(LIBRARY, "book_entity", id="payments-kb:reader-2")
    assert found["data"]["entities"] == []


def test_search_finds_an_entity_by_alias_and_returns_its_id() -> None:
    """Rule: the new kinds are searched through the registry; an alias is a title field, and
    a hit carries the block id that book_facts takes."""
    items = search.served(list({"payments-kb": PAYMENTS}.items()), None, None, named=True)
    hits = search.search(items, "GA", language=None, limit=3)["hits"]
    assert (hits[0]["kind"], hits[0]["id"]) == ("entity", "gw-a")


# --- rendering ---------------------------------------------------------------------------


def test_the_epub_draws_each_kind_and_passes_its_checks(tmp_path: Path) -> None:
    """Rule: each kind is a box with its provenance, a procedure's steps keep their ids as
    anchors, and the built EPUB passes every check, whole and for a client."""
    from bookkit.audience import view

    for reader in (None, "client"):
        with view(read(PAYMENTS), reader) as shown:
            built = epub.build(shown, tmp_path / str(reader))
        assert built.problems == []
    html = (tmp_path / "None" / "html" / "payments-kb" / G2.replace(".md", ".xhtml")).read_text()
    assert 'id="b-integrate-a-s-keys"' in html and "checked 2026-11-30" in html
    assert "<code>payments</code>" in html


def test_the_spoken_text_reads_a_matrix_by_names_and_dates_as_words() -> None:
    """Rule: a matrix row is read with the entities' names, and a date is said as words, never
    as a subtraction; nothing of the fixture books is left unsaid."""
    said = spoken.speak(read(PAYMENTS))
    text = "\n".join(c.text for c in said.chapters)
    assert "Gateway A: North yes, South partial." in text
    assert "checked on November 30, 2026" in text and "2026-11-30" not in text
    assert said.unsaid == [] and spoken.speak(read(DEVICES)).unsaid == []


def test_the_teaching_books_are_untouched(copy_book: Callable[[str], Path]) -> None:
    """Rule: compatibility. The teaching fixture books still pass, with the same blocks."""
    for name in ("good", "spoken", "support"):
        assert check(read(FIXTURES / name)).ok
