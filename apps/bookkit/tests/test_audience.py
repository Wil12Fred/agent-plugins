"""Audiences: a book split by who may know what, every rule against a leak shown to fail, and
each export (bundle, EPUB, spoken text, MCP) holding only what one audience may see.

``tests/fixtures/books/support`` declares client < staff < cs < dev (each includes the one
before) and ``partner``, which includes nothing: a chapter for dev only, a section for staff,
a subsection for cs, one for partner, an exercise for staff in a section everyone reads (with
a spoken block speaking for it), a Spanish translation, hints and a spoken map.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import FIXTURES, edit

from bookkit import audience, bundle, epub, spoken
from bookkit.book import read
from bookkit.errors import Restricted, UnknownAudience
from bookkit.rules import check

B1 = "01-basics.md"
B2 = "02-internals.md"
ES1 = "translations/es/01-basics.md"
ES2 = "translations/es/02-internals.md"

SECRETS = {
    "client": [
        "412",
        "club_sites",
        "sedes",
        "SELECT",
        "resets",
        "restablece",
        "Staff only",
        "Solo personal",
        "Roles",
        "Restrictions",
        "Restricciones",
        "restricted",
        "settled",
        "Settlements",
        "Liquidaciones",
        "clubs",
        "02-internals",
        "the admin",
    ],
    "staff": ["412", "SELECT", "Restrictions", "Restricciones", "settled", "clubs"],
    "partner": ["Roles", "resets", "Restrictions", "412", "Staff only"],
}
"""What each audience must never be shown, in any language, anywhere in an export."""


def rules_of(book: Path) -> list[tuple[str, str]]:
    return sorted((p.rule, p.where) for p in check(read(book)).problems)


def support() -> Any:
    return read(FIXTURES / "support")


# --- the format --------------------------------------------------------------------------


def test_the_support_fixture_passes_and_declares_its_audiences() -> None:
    """Control: the book passes; its audiences are read in order, with what each includes."""
    book = support()
    assert check(book).problems == []
    assert [(a.id, a.includes) for a in book.meta.audiences] == [
        ("client", ()),
        ("staff", ("client",)),
        ("cs", ("staff",)),
        ("dev", ("cs",)),
        ("partner", ()),
    ]
    assert book.meta.audiences[1].title == "Owner or staff of a studio"


def test_an_audience_knows_what_it_includes_transitively_and_partner_only_itself() -> None:
    """Rule: includes are cumulative through the chain; an audience that includes nothing
    knows only itself."""
    seen = audience.Visibility(support())
    assert seen.listed(seen.knows["dev"]) == ["client", "staff", "cs", "dev"]
    assert seen.listed(seen.knows["staff"]) == ["client", "staff"]
    assert seen.listed(seen.knows["partner"]) == ["partner"]


def test_who_sees_each_section_and_block_by_inheritance() -> None:
    """Rule: an unmarked part inherits its parent's audiences; a mark narrows them to the
    audiences that know one of its ids; a chapter's parent is every audience."""
    book = support()
    seen = audience.Visibility(book)
    who = {loc: seen.listed(s) for loc, s in seen.nodes.items()}
    assert who == {
        f"{B1}#1": ["client", "staff", "cs", "dev", "partner"],
        f"{B1}#1.1": ["client", "staff", "cs", "dev", "partner"],
        f"{B1}#1.2": ["staff", "cs", "dev"],
        f"{B1}#1.2.1": ["cs", "dev"],
        f"{B1}#1.3": ["partner"],
        f"{B2}#2": ["dev"],
        f"{B2}#2.1": ["dev"],
    }
    blocks = {b.id: seen.listed(seen.block(b)) for b in book.blocks}
    assert blocks["ex-reset-for-client"] == ["staff", "cs", "dev"]
    assert blocks["def-role"] == ["staff", "cs", "dev"]
    assert blocks["def-club"] == ["dev"]
    assert seen.listed(seen.concept("restrictions")) == ["cs", "dev"]


def test_a_book_without_audiences_is_unchanged() -> None:
    """Rule: a book that declares none passes as before, its bundle carries no audience
    field anywhere, and a view for any audience is the whole book."""
    book = read(FIXTURES / "good")
    data = bundle.export(book)
    assert "audiences" not in json.dumps(data) and "audience" not in data
    assert bundle.export(book, audience="client") == data
    with audience.view(book, "client") as shown:
        assert shown is book
    assert audience.who_may_know(book, "place value")[0]["audiences"] is None
    assert audience.may_know(book, "anyone", "01-numbers.md#1.2")


MUTATIONS: list[tuple[str, str, str, str, str]] = [
    # (rule, file, old, new, why)
    ("audience-unknown", B1, "<!-- audience: cs -->", "<!-- audience: support -->", "heading"),
    ("audience-unknown", B1, "audience: staff\ntype", "audience: owner\ntype", "block"),
    ("audience-unknown", B1, "audience: staff\ntype", "audience: 3\ntype", "not text"),
    ("audience-unknown", B1, "audience: staff\ntype", "audience: []\ntype", "empty list"),
    (
        "audience-mark",
        B1,
        "<!-- audience: cs -->\n\nA client whose",
        "A client whose country changed.\n\n<!-- audience: cs -->\n\nA client whose",
        "a mark below the first line marks nothing",
    ),
    ("audience-mark", B1, "<!-- audience: cs -->", "<!-- audience cs -->", "malformed"),
    ("audience-mark", B1, "<!-- audience: cs -->", "<!-- audience: -->", "empty"),
    (
        "audience-mark",
        B1,
        '# <a id="1"></a>1 Basics',
        '<!-- audience: dev -->\n# <a id="1"></a>1 Basics',
        "before the chapter heading",
    ),
    (
        "audience-mark",
        B1,
        "<!-- audience: cs -->",
        "<!--\naudience: cs\n-->",
        "a mark over three lines",
    ),
    (
        "audience-mark",
        B1,
        "<!-- audience: cs -->",
        "Restricted. <!-- audience: cs -->",
        "a mark inside a paragraph",
    ),
    (
        "audience-mark",
        B1,
        "text: What a member of",
        "text: |\n  <!-- audience: cs -->\n  What a member of",
        "a mark in a block's text",
    ),
    (
        "audience-link",
        "hints/es.json",
        '"Con el correo que registró el estudio."',
        '"Ver [roles](01-basics.md#1.2)."',
        "a hint of a public section into a staff one",
    ),
    (
        "audience-link",
        B1,
        '{id: b, text: "A phone number"}',
        '{id: b, text: "See [1.2.1](#1.2.1)"}',
        "an option's text",
    ),
    ("audience-wider", B1, "<!-- audience: cs -->", "<!-- audience: client -->", "subsection"),
    ("audience-wider", B1, "<!-- audience: cs -->", "<!-- audience: partner -->", "sideways"),
    (
        "audience-wider",
        B1,
        "id: def-role\n",
        "id: def-role\naudience: [client]\n",
        "a block more open than its section",
    ),
    (
        "audience-concept",
        B1,
        "concept: sign-in\nprompt: What does",
        "concept: restrictions\nprompt: What does",
        "an exercise for everyone on a concept taught to cs",
    ),
    (
        "audience-link",
        B1,
        "When that fails, ask the\nstudio for help.",
        "When that fails, see [roles](#1.2).",
        "public prose into a staff section",
    ),
    (
        "audience-link",
        B1,
        "solution: The email the studio registered.",
        "solution: See [the internals](02-internals.md).",
        "a block's text into a dev chapter",
    ),
    (
        "audience-link",
        B1,
        "Payments are settled every week.",
        "Payments are settled every week; see [1.2](#1.2).",
        "partner into staff: neither includes the other",
    ),
    (
        "audience-translation",
        ES1,
        '### <a id="1.2.1"></a>1.2.1 Restricciones\n\n<!-- audience: cs -->',
        '### <a id="1.2.1"></a>1.2.1 Restricciones',
        "a translation drops a mark",
    ),
    (
        "audience-link",
        ES1,
        "Si falla, pide\nayuda al estudio.",
        "Si falla, ver [roles](#1.2).",
        "a translation's prose leaks",
    ),
    (
        "translation",
        ES1,
        "id: ex-reset-for-client\naudience: staff",
        "id: ex-reset-for-client\naudience: cs",
        "a translated block's audience differs",
    ),
    ("book-toml", "book.toml", 'includes = ["cs"]', 'includes = ["partner2"]', "unknown include"),
    (
        "book-toml",
        "book.toml",
        'id = "client"\ntitle = "Client of a studio"',
        'id = "client"\ntitle = "Client of a studio"\nincludes = ["staff"]',
        "includes a later audience: no cycles",
    ),
    ("book-toml", "book.toml", 'id = "partner"', 'id = "client"', "declared twice"),
    ("book-toml", "book.toml", 'id = "partner"', 'id = "Partner"', "not an id"),
]


@pytest.mark.parametrize(("rule", "file", "old", "new", "why"), MUTATIONS)
def test_every_audience_rule_fails_on_its_mutation(
    copy_book: Callable[[str], Path], rule: str, file: str, old: str, new: str, why: str
) -> None:
    book = copy_book("support")
    edit(book / file, old, new)
    assert rule in {r for r, _ in rules_of(book)}, why


def test_a_mark_in_a_book_without_audiences_is_refused(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a mark in a book that declares no audiences names an unknown one, never
    silently nothing."""
    book = copy_book("good")
    edit(
        book / "01-numbers.md",
        '## <a id="1.2"></a>1.2 Order of operations\n',
        '## <a id="1.2"></a>1.2 Order of operations\n<!-- audience: staff -->\n',
    )
    edit(
        book / "translations/es/01-numbers.md",
        '<a id="1.2"></a>1.2 Orden de las operaciones\n',
        '<a id="1.2"></a>1.2 Orden de las operaciones\n<!-- audience: staff -->\n',
    )
    assert [r for r, _ in rules_of(book)] == ["audience-unknown"]


def test_a_problem_names_the_audiences_and_the_place(copy_book: Callable[[str], Path]) -> None:
    """Rule: a leak names who would be led where, by file and line."""
    book = copy_book("support")
    edit(book / B1, "When that fails, ask the\nstudio for help.", "See [roles](#1.2).")
    (problem,) = [p for p in check(read(book)).problems if p.rule.startswith("audience")]
    assert problem.where == f"{B1}:7"
    assert problem.message == (
        f"link #1.2 leads client, partner into {B1}#1.2, which they may not read"
    )


def test_a_mark_shown_as_code_is_prose(copy_book: Callable[[str], Path]) -> None:
    """Control: a book may show the syntax in a code span without marking anything."""
    book = copy_book("support")
    edit(book / B1, "When that fails, ask the", "Marks read `<!-- audience: staff -->`. Ask the")
    edit(book / ES1, "Si falla, pide", "Marcas: `<!-- audience: staff -->`. Pide")
    assert rules_of(book) == []


def test_a_broken_audience_table_never_makes_a_book_public(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Rule: a book whose ``[[audiences]]`` do not parse is not public: no view of it is
    made, and a server for one audience refuses it without quoting its problems."""
    book = copy_book("support")
    text = (book / "book.toml").read_text()
    head = text.split("[[audiences]]")[0]
    (book / "book.toml").write_text('audiences = "everyone"\n' + head)
    found = read(book)
    assert not found.meta.public and found.meta.audiences == ()
    from bookkit.errors import BookProblems

    with pytest.raises(BookProblems):
        bundle.export(found, audience="client")
    payload, is_error = mcp(book.parent, "book_outline", "client", book="support")
    assert is_error and "412" not in json.dumps(payload) and "problems" not in payload
    assert payload["error"] in ("UnknownAudience", "ValidationError", "NotFoundError")


def test_a_public_book_that_fails_its_check_is_not_served_to_an_audience(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: a book.toml that does not parse makes the book look public; asked for an
    audience, it is refused until its check passes."""
    book = copy_book("support")
    (book / "book.toml").write_text((book / "book.toml").read_text() + "\n[[audiences\n")
    assert read(book).meta.public
    payload, is_error = mcp(
        book.parent, "book_section_get", "client", book="support", locator=f"{B2}#2.1"
    )
    assert is_error and "412" not in json.dumps(payload)


def test_a_link_from_narrower_to_wider_text_is_allowed() -> None:
    """Control: the staff section links back to 1.1, the dev chapter to cs's 1.2.1 (dev
    includes cs): both pass."""
    assert check(support()).ok


# --- the view of one audience ------------------------------------------------------------


def test_each_audience_sees_only_its_part(tmp_path: Path) -> None:
    """Rule: a view holds only the sections, blocks, concepts and hints its audience sees."""
    book = support()
    expected = {
        "client": ([f"{B1}#1", f"{B1}#1.1"], ["def-account", "ex-sign-in"], ["sign-in"]),
        "staff": (
            [f"{B1}#1", f"{B1}#1.1", f"{B1}#1.2"],
            ["def-account", "ex-sign-in", "ex-reset-for-client", "def-role"],
            ["sign-in", "roles"],
        ),
        "partner": (
            [f"{B1}#1", f"{B1}#1.1", f"{B1}#1.3"],
            ["def-account", "ex-sign-in", "def-settlement"],
            ["sign-in", "settlements"],
        ),
    }
    for who, (nodes, blocks, concepts) in expected.items():
        shown = audience.restrict(book, who, tmp_path / who)
        assert shown.audience == who
        assert [n.locator for n in shown.nodes] == nodes
        assert [b.id for b in shown.blocks] == blocks
        assert [c.id for c in shown.concepts] == concepts
        assert list(shown.hints["es"]) == [n for n in nodes if n.count(".") > 1]
        assert [n.locator for n in shown.translations["es"].nodes] == nodes
        assert [b.id for b in shown.translations["es"].blocks] == blocks
        assert check(shown).ok
    dev = audience.restrict(book, "dev", tmp_path / "dev")
    assert len(dev.nodes) == 6 and "def-settlement" not in [b.id for b in dev.blocks]


def _files(folder: Path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()
    )


@pytest.mark.parametrize("who", sorted(SECRETS))
def test_no_file_of_a_view_holds_what_its_audience_may_not_know(tmp_path: Path, who: str) -> None:
    """Rule: nothing outside the audience is left in any file of its view: chapters, the
    translation, the contents, the concept map, hints, and the spoken map (a key is the text
    it says), nor the spoken block that spoke for a hidden exercise."""
    audience.restrict(support(), who, tmp_path / "view")
    text = _files(tmp_path / "view")
    for secret in SECRETS[who]:
        assert secret not in text, secret


def test_the_spoken_map_keeps_the_entries_the_view_holds(tmp_path: Path) -> None:
    """Rule: dev hears the query in words; client's map has no key from dev's chapter."""
    dev = audience.restrict(support(), "dev", tmp_path / "dev")
    assert "SELECT count(*) FROM club_sites" in json.loads(
        (dev.path / "spoken" / "en.json").read_text()
    )
    client = audience.restrict(support(), "client", tmp_path / "client")
    assert json.loads((client.path / "spoken" / "en.json").read_text()) == {}


def test_an_unknown_audience_is_refused_and_a_view_must_pass_its_check(
    copy_book: Callable[[str], Path], tmp_path: Path
) -> None:
    """Rule: a view of an audience the book lacks is refused; a book with a leak is not
    restricted at all (its check is refused first)."""
    with pytest.raises(UnknownAudience):
        audience.restrict(support(), "guest", tmp_path / "x")
    book = copy_book("support")
    edit(book / B1, "When that fails, ask the\nstudio for help.", "See [roles](#1.2).")
    from bookkit.errors import BookProblems

    with pytest.raises(BookProblems) as refused:
        audience.restrict(read(book), "client", tmp_path / "y")
    assert "audience-link" in {p.rule for p in refused.value.problems}


# --- exports -----------------------------------------------------------------------------


def test_the_bundle_records_who_may_see_each_part() -> None:
    """Rule: in a book that declares audiences, every outline node, block, concept and
    translated part says who may see it, in the book's order, and the schema accepts it."""
    data = bundle.export(support())
    assert bundle.validate(data) == []
    assert [a["id"] for a in data["book"]["audiences"]] == [
        "client",
        "staff",
        "cs",
        "dev",
        "partner",
    ]
    nodes = {n["locator"]: n["audiences"] for n in data["outline"]}
    assert nodes[f"{B1}#1.2.1"] == ["cs", "dev"]
    blocks = {b["id"]: b["audiences"] for b in data["blocks"]}
    assert blocks["ex-reset-for-client"] == ["staff", "cs", "dev"]
    assert (
        blocks["ex-reset-for-client"]
        == {b["id"]: b["audiences"] for b in data["translations"]["es"]["blocks"]}[
            "ex-reset-for-client"
        ]
    )
    assert {c["id"]: c["audiences"] for c in data["concepts"]}["tables"] == ["dev"]
    assert data["translations"]["es"]["outline"][3]["audiences"] == ["cs", "dev"]


def test_each_part_names_its_lowest_audience_and_never_guesses() -> None:
    """Rule: ``lowest_audience`` is the one audience of a part that includes no other of
    them, on every kind of part and in a translation; null where an unrelated audience sees
    it too, since neither comes first. Taking the first declared would label those client."""
    data = bundle.export(support())
    assert bundle.validate(data) == []
    nodes = {n["locator"]: n for n in data["outline"]}
    assert nodes[f"{B1}#1.2.1"]["lowest_audience"] == "cs"
    blocks = {b["id"]: b["lowest_audience"] for b in data["blocks"]}
    assert blocks["ex-reset-for-client"] == "staff"
    concepts = {c["id"]: c["lowest_audience"] for c in data["concepts"]}
    assert concepts["tables"] == "dev"
    assert data["translations"]["es"]["outline"][3]["lowest_audience"] == "cs"
    everyone = nodes[f"{B1}#1"]
    assert {"client", "partner"} <= set(everyone["audiences"])
    assert everyone["lowest_audience"] is None
    parts = [*data["outline"], *data["concepts"], *data["blocks"]]
    for text in data["translations"].values():
        parts += [*text["outline"], *text["blocks"]]
    for part in parts:
        assert part["lowest_audience"] is None or part["lowest_audience"] in part["audiences"]


def test_a_view_names_the_lowest_audience_among_those_it_knows() -> None:
    """Rule: a view's ``lowest_audience`` is one its reader knows, so it tells nothing of the
    others: staff, who does not know partner, sees client first where the whole bundle has
    null; and a book without audiences carries no such field."""
    staff = bundle.export(support(), audience="staff")
    first = {n["locator"]: n["lowest_audience"] for n in staff["outline"]}
    assert first[f"{B1}#1"] == "client"
    assert set(first.values()) <= {"client", "staff"}
    public = bundle.export(read(FIXTURES / "good"))
    assert not any("lowest_audience" in n or "audiences" in n for n in public["outline"])


@pytest.mark.parametrize("who", sorted(SECRETS))
def test_a_bundle_for_one_audience_holds_only_what_it_may_see(who: str) -> None:
    """Rule: ``export --audience`` (with the spoken text) holds nothing outside it, names it,
    validates, and lists only the audiences it knows."""
    data = bundle.export(support(), audience=who, spoken=True)
    assert bundle.validate(data) == []
    assert data["audience"] == who
    text = bundle.dumps(data)
    for secret in SECRETS[who]:
        assert secret not in text, secret
    seen = audience.Visibility(support())
    known = seen.listed(seen.knows[who])
    assert [a["id"] for a in data["book"]["audiences"]] == known
    for node in data["outline"]:
        assert who in node["audiences"] and set(node["audiences"]) <= set(known)


def test_a_view_is_read_aloud_as_the_book_is(copy_book: Callable[[str], Path]) -> None:
    """Rule: a view keeps ``[spoken]``, so each section it holds whole is said as in the book,
    run by run, in every language. A view that lost the table said an English definition
    with the Spanish voice. Control: without the table the same sections are said otherwise."""
    book = copy_book("support")

    def said(of: Any) -> dict[tuple[str, str], str]:
        return {
            (lang, s.locator): s.text_sha256
            for lang in spoken.languages(of)
            for s in spoken.sections(spoken.speak(of, lang), of)
        }

    plain = said(read(book))
    edit(
        book / "book.toml",
        "[translations]",
        '[spoken]\nlang = { definition = "es" }\nmention = "emphasis"\nuntranslated = true\n\n'
        "[translations]",
    )
    whole = said(read(book))
    with audience.view(read(book), "dev") as shown:
        assert shown.meta.spoken_lang == (("definition", "es"),)
        assert shown.meta.spoken_mention == "emphasis" and shown.meta.spoken_untranslated
        seen = said(shown)
    whole_sections = {(lang, f"{B1}#{n}") for lang in ("en", "es") for n in ("1.1", "1.2")}
    assert whole_sections <= set(seen)
    for key in whole_sections:
        assert seen[key] == whole[key], key
    assert any(plain[key] != whole[key] for key in whole_sections)
    assert bundle.validate(bundle.export(read(book), audience="staff")) == []


def test_a_view_keeps_only_the_spoken_terms_its_text_holds(
    copy_book: Callable[[str], Path],
) -> None:
    """Rule: ``[spoken] terms`` reach a view only where its text has the word: one from a
    hidden section would name what the reader may not know. Control: a word it reads stays."""
    book = copy_book("support")
    edit(
        book / "book.toml",
        "[translations]",
        '[spoken]\nterms = { es = ["settlement", "password"] }\n\n[translations]',
    )
    assert check(read(book)).problems == []
    with audience.view(read(book), "client") as shown:
        assert shown.meta.spoken_terms == (("es", "password"),)
        assert "settlement" not in (shown.path / "book.toml").read_text(encoding="utf-8")
    with audience.view(read(book), "partner") as shown:
        assert ("es", "settlement") in shown.meta.spoken_terms


def test_a_bundle_for_staff_lets_an_app_filter_down_to_client() -> None:
    """Rule: a staff view keeps, for each part, whether client may see it too."""
    data = bundle.export(support(), audience="staff")
    client = [n["locator"] for n in data["outline"] if "client" in n["audiences"]]
    assert client == [f"{B1}#1", f"{B1}#1.1"]
    assert [b["id"] for b in data["blocks"] if "client" not in b["audiences"]] == [
        "ex-reset-for-client",
        "def-role",
    ]


@pytest.mark.parametrize("who", sorted(SECRETS))
def test_an_epub_for_one_audience_holds_only_what_it_may_see(tmp_path: Path, who: str) -> None:
    """Rule: every file of the EPUB (pages, nav, NCX, package) and of its HTML copy is free
    of what the audience may not know, and the EPUB passes its checks."""
    with audience.view(support(), who) as shown:
        built = epub.build(shown, tmp_path)
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        text = "\n".join(z.read(name).decode("utf-8") for name in z.namelist())
    text += _files(built.html)
    for secret in SECRETS[who]:
        assert secret not in text, secret
    assert "audience:" not in text  # the mark is never shown


def test_the_whole_epub_hides_the_marks_but_keeps_every_section(tmp_path: Path) -> None:
    """Rule: the EPUB of the whole book shows no audience mark and builds cleanly."""
    built = epub.build(support(), tmp_path)
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        pages = "\n".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
    assert "audience:" not in pages and "Restrictions" in pages


@pytest.mark.parametrize("who", sorted(SECRETS))
def test_the_spoken_text_for_one_audience_says_only_what_it_may_hear(who: str) -> None:
    """Rule: in each language, the text a voice reads holds nothing outside the audience,
    neither a hidden exercise's spoken block nor its answer."""
    with audience.view(support(), who) as shown:
        for lang in spoken.languages(shown):
            said = spoken.speak(shown, lang)
            text = "\n".join(c.text for c in said.chapters)
            text += "\n".join(u.render() for u in said.unsaid)
            for secret in SECRETS[who]:
                assert secret not in text, (lang, secret)


def test_the_spoken_text_of_staff_keeps_the_staff_exercise_and_its_words() -> None:
    """Control: staff hears the exercise client may not, through its spoken block."""
    with audience.view(support(), "staff") as shown:
        text = spoken.speak(shown).chapters[0].text
    assert "Staff only: which tool resets a client's password." in text


# --- questions ---------------------------------------------------------------------------


def test_who_may_know_a_topic() -> None:
    """Rule: a topic is a locator, a block id, a concept id, or words of a title or term in
    any of the book's languages; each match names who may know it."""
    book = support()
    assert audience.who_may_know(book, f"{B1}#1.2") == [
        {
            "kind": "section",
            "ref": f"{B1}#1.2",
            "title": "Roles",
            "audiences": ["staff", "cs", "dev"],
        }
    ]
    assert audience.who_may_know(book, "ex-restriction")[0]["audiences"] == ["cs", "dev"]
    assert audience.who_may_know(book, "tables")[0] == {
        "kind": "concept",
        "ref": "tables",
        "title": "Tables",
        "audiences": ["dev"],
    }
    found = audience.who_may_know(book, "restricciones")
    assert [(m["ref"], m["audiences"]) for m in found] == [(f"{B1}#1.2.1", ["cs", "dev"])]
    found = audience.who_may_know(book, "Club")
    assert [(m["kind"], m["audiences"]) for m in found] == [("definition", ["dev"])]
    assert audience.who_may_know(book, "nothing like this") == []


def test_a_question_needing_a_narrower_audience_is_refused() -> None:
    """Rule: ``refuse`` lets an audience read what it may and refuses the rest, naming who
    may, never the text."""
    book = support()
    audience.refuse(book, "staff", f"{B1}#1.2")
    with pytest.raises(Restricted) as refused:
        audience.refuse(book, "client", f"{B2}#2.1")
    assert refused.value.exit_code == 5
    assert "dev" in str(refused.value.as_dict()) and "412" not in str(refused.value.as_dict())
    with pytest.raises(UnknownAudience):
        audience.may_know(book, "guest", f"{B1}#1.1")


# --- the command line and the MCP ---------------------------------------------------------


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    from test_cli import run as cli_run

    return cli_run(capsys, *argv)


def test_the_commands_take_an_audience(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: export, epub and spoken take --audience; the EPUB of a view is named after it;
    an audience the book lacks exits 4."""
    book = str(FIXTURES / "support")
    code, out = run(capsys, "export", book, "--audience", "client", "--json", "-")
    assert code == 0 and json.loads(out)["audience"] == "client" and "412" not in out
    code, out = run(capsys, "--json", "epub", book, "--audience", "staff", "--out", str(tmp_path))
    assert code == 0, out
    assert (tmp_path / "support-staff.epub").is_file()
    with zipfile.ZipFile(tmp_path / "support-staff.epub") as z:
        assert "Support (Owner or staff of a studio)" in z.read("OEBPS/content.opf").decode()
    code, _ = run(capsys, "spoken", book, "--audience", "client", "--out", str(tmp_path / "s"))
    assert code == 0
    assert (
        "412" not in _files(tmp_path / "s") and not (tmp_path / "s" / "02-internals.txt").exists()
    )
    code, out = run(capsys, "--json", "export", book, "--audience", "guest", "--json", "-")
    assert code == 4 and "guest" in out
    code, _ = run(capsys, "epub", book, "--audience", "guest", "--out", str(tmp_path / "g"))
    assert code == 4 and not (tmp_path / "g").exists()


def test_the_audiences_command(capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: `audiences` lists who knows what; with --topic, who may know it."""
    book = str(FIXTURES / "support")
    code, out = run(capsys, "--json", "audiences", book)
    rows = json.loads(out)["data"]["audiences"]
    assert code == 0 and rows[2]["knows"] == ["client", "staff", "cs"]
    code, out = run(capsys, "audiences", book, "--topic", "Roles")
    assert code == 0
    assert "section 01-basics.md#1.2 (Roles): staff, cs, dev" in out.splitlines()
    code, out = run(capsys, "audiences", str(FIXTURES / "good"))
    assert "declares no audiences" in out


def raw(
    root: Path, name: str, fixed: str | None = None, referrals: bool = False, **arguments: Any
) -> tuple[str, bool]:
    from bookkit import mcp_server

    return mcp_server.call(name, arguments, root, fixed, referrals=referrals)


def mcp(root: Path, name: str, fixed: str | None = None, **arguments: Any) -> tuple[Any, bool]:
    payload, is_error = raw(root, name, fixed, **arguments)
    return json.loads(payload), is_error


def test_the_mcp_answers_as_the_audience_a_call_names() -> None:
    """Rule: each read tool takes `audience` and answers with only what it may see; a section
    it may not read is refused naming who may."""
    root = FIXTURES
    found, is_error = mcp(root, "book_outline", book="support", audience="client")
    assert not is_error
    assert [n["locator"] for n in found["data"]["outline"]] == [f"{B1}#1", f"{B1}#1.1"]
    assert [a["id"] for a in found["data"]["book"]["audiences"]] == ["client"]
    found, is_error = mcp(
        root, "book_section_get", book="support", locator=f"{B1}#1.1", audience="client"
    )
    assert not is_error and [b["id"] for b in found["data"]["blocks"]] == [
        "def-account",
        "ex-sign-in",
    ]
    found, is_error = mcp(
        root, "book_section_get", book="support", locator=f"{B2}#2.1", audience="staff"
    )
    assert is_error and found["error"] == "Restricted" and "412" not in json.dumps(found)
    assert "dev" in found["detail"]
    found, is_error = mcp(
        root,
        "book_section_get",
        book="support",
        locator=f"{B1}#1.2",
        audience="staff",
        language="es",
    )
    assert not is_error and found["data"]["title"] == "Roles"
    found, _ = mcp(root, "book_export", book="support", audience="partner")
    assert found["data"]["audience"] == "partner" and "Roles" not in json.dumps(found)
    found, _ = mcp(root, "book_spoken", book="support", audience="client", locator=B1)
    assert "resets" not in found["data"]["text"]
    found, is_error = mcp(root, "book_spoken", book="support", audience="client", locator=B2)
    assert is_error
    found, _ = mcp(root, "book_outline", book="support")
    assert len(found["data"]["outline"]) == 7


def test_book_audiences_says_who_may_know_and_hides_what_is_not_allowed() -> None:
    """Rule: the tool lists the audiences, or a topic's matches; for an audience, a match it
    may not know shows only who may."""
    found, _ = mcp(FIXTURES, "book_audiences", book="support")
    assert [a["id"] for a in found["data"]["audiences"]][-1] == "partner"
    found, _ = mcp(FIXTURES, "book_audiences", book="support", topic="tables", audience="client")
    assert found["data"]["matches"] == [{"allowed": False, "audiences": ["dev"]}]
    found, _ = mcp(FIXTURES, "book_audiences", book="support", topic="account", audience="client")
    assert found["data"]["matches"][0]["allowed"] is True
    assert found["data"]["matches"][0]["title"] == "account"


def test_a_server_for_one_audience_never_answers_wider(copy_book: Callable[[str], Path]) -> None:
    """Rule: under `bookkit mcp --audience client` a call is client's whatever it asks: a
    wider audience is refused, a narrower one allowed, and the writes and the check (whose
    problems quote the whole book) are refused; a public book is served whole."""
    root = copy_book("support").parent
    copy_book("good")
    found, _ = mcp(root, "book_outline", "client", book="support")
    assert [n["locator"] for n in found["data"]["outline"]] == [f"{B1}#1", f"{B1}#1.1"]
    found, is_error = mcp(root, "book_outline", "client", book="support", audience="dev")
    assert is_error and found["error"] == "Restricted"
    found, is_error = mcp(root, "book_export", "staff", book="support", audience="client")
    assert not is_error and found["data"]["audience"] == "client"
    found, is_error = mcp(root, "book_export", "partner", book="support", audience="client")
    assert is_error  # partner does not include client
    for name, arguments in (
        ("book_check", {"book": "support"}),
        (
            "book_concept_add",
            {"book": "support", "id": "x", "title": "X", "sections": [f"{B1}#1.1"]},
        ),
    ):
        found, is_error = mcp(root, name, "staff", **arguments)
        assert is_error and found["error"] == "Restricted", name
    found, is_error = mcp(root, "book_outline", "client", book="good")
    assert not is_error and len(found["data"]["outline"]) == 8
    found, is_error = mcp(root, "book_section_get", "client", book="support", locator=f"{B1}#1.3")
    assert is_error and found["error"] == "NotFoundError" and "partner" not in json.dumps(found)


def test_an_exercise_added_by_mcp_keeps_its_audience(copy_book: Callable[[str], Path]) -> None:
    """Rule: book_exercise_add takes an `audience` field and checks it by the book's rules:
    narrower than its section is written, wider is refused."""
    root = copy_book("support").parent
    exercise = {
        "type": "short-answer",
        "level": "advanced",
        "concept": "roles",
        "prompt": "Where are roles given?",
        "answer": "the admin",
        "hint": "A tool.",
        "solution": "In the admin.",
    }
    added, is_error = mcp(
        root,
        "book_exercise_add",
        book="support",
        section=f"{B1}#1.2",
        exercise={**exercise, "audience": "cs"},
        confirm=True,
    )
    assert not is_error, added
    found, _ = mcp(root, "book_section_get", book="support", locator=f"{B1}#1.2", audience="staff")
    assert len(found["data"]["blocks"]) == 1
    refused, is_error = mcp(
        root,
        "book_exercise_add",
        book="support",
        section=f"{B1}#1.2",
        exercise={**exercise, "audience": "client"},
    )
    assert is_error and "audience-wider" in json.dumps(refused)


def test_on_an_audiences_server_a_hidden_section_is_a_missing_one() -> None:
    """Rule: answering as client, a section client may not read gives the very bytes a
    section that does not exist gives (but for the locator asked); an operator, naming the
    audience in the call, is told who may know it."""
    hidden, is_error = raw(
        FIXTURES, "book_section_get", "client", book="support", locator=f"{B1}#1.2"
    )
    missing, _ = raw(FIXTURES, "book_section_get", "client", book="support", locator=f"{B1}#1.9")
    assert is_error and hidden == missing.replace("#1.9", "#1.2")
    hidden, _ = raw(FIXTURES, "book_section_get", "client", book="support", locator=f"{B2}#2.1")
    missing, _ = raw(FIXTURES, "book_section_get", "client", book="support", locator=f"{B2}#2.9")
    assert hidden == missing.replace("#2.9", "#2.1")
    operator, _ = mcp(
        FIXTURES, "book_section_get", book="support", locator=f"{B1}#1.2", audience="client"
    )
    assert operator["error"] == "Restricted" and "staff" in operator["detail"]


def test_on_an_audiences_server_a_hidden_topic_is_no_match() -> None:
    """Rule: answering as client, a topic only staff, cs, dev or partner may know matches
    nothing, byte for byte as a topic the book lacks; a match it may know names only the
    audiences client knows."""
    for topic in ("Tables", "Roles", "Settlements", "restricciones", "ex-reset-for-client"):
        hidden, _ = raw(FIXTURES, "book_audiences", "client", book="support", topic=topic)
        missing, _ = raw(FIXTURES, "book_audiences", "client", book="support", topic="Zzz")
        assert hidden == missing.replace('"Zzz"', json.dumps(topic)), topic
    found, _ = mcp(FIXTURES, "book_audiences", "client", book="support", topic="account")
    assert found["data"]["matches"][0]["audiences"] == ["client"]
    found, _ = mcp(FIXTURES, "book_audiences", "client", book="support")
    assert [a["id"] for a in found["data"]["audiences"]] == ["client"]
    found, is_error = mcp(FIXTURES, "book_outline", "guest", book="support")
    assert is_error and "staff" not in json.dumps(found) and "client" not in json.dumps(found)


def test_referrals_name_only_audiences_the_reader_may_know_of() -> None:
    """Rule: with referrals, a hidden part names whom to ask: the audiences that may know it
    and name the reader in their own includes (staff, for a client), never one further up
    (customer success, developers) or outside the chain (partner); a part none of them may
    know still looks missing, byte for byte."""
    found, is_error = mcp_ref("book_section_get", locator=f"{B1}#1.2")
    assert is_error and found["error"] == "Restricted"
    assert found["detail"] == "ask: Owner or staff of a studio (staff)"
    for hidden_locator in (f"{B1}#1.2.1", f"{B2}#2.1"):
        found, _ = mcp_ref("book_section_get", locator=hidden_locator)
        assert found["error"] == "NotFoundError", hidden_locator
    tables, _ = raw(FIXTURES, "book_audiences", "client", True, book="support", topic="Tables")
    none, _ = raw(FIXTURES, "book_audiences", "client", True, book="support", topic="Zzz")
    assert tables == none.replace('"Zzz"', '"Tables"')
    hidden, _ = raw(
        FIXTURES, "book_section_get", "client", True, book="support", locator=f"{B1}#1.3"
    )
    missing, _ = raw(
        FIXTURES, "book_section_get", "client", True, book="support", locator=f"{B1}#1.9"
    )
    assert hidden == missing.replace("#1.9", "#1.3")
    found, _ = mcp_ref("book_audiences", topic="Roles")
    asks = [m["ask"] for m in found["data"]["matches"]]
    assert asks and all(
        ask == [{"id": "staff", "title": "Owner or staff of a studio"}] for ask in asks
    )
    assert "partner" not in json.dumps(found)
    found, _ = mcp_ref("book_audiences", topic="Settlements")
    assert [m for m in found["data"]["matches"] if not m["allowed"]] == []


def mcp_ref(name: str, **arguments: Any) -> tuple[Any, bool]:
    payload, is_error = raw(FIXTURES, name, "client", True, book="support", **arguments)
    return json.loads(payload), is_error


READ_TOOLS = {
    "book_outline": {},
    "book_section_get": {"locator": f"{B1}#1.1"},
    "book_audiences": {"topic": "account"},
    "book_export": {},
    "book_spoken": {"locator": B1},
    "book_check": {},
}


def test_on_an_audiences_server_a_book_not_for_it_is_a_missing_book() -> None:
    """Rule: on a server for one audience, every read tool answers a named book that is not
    written for that audience exactly as it answers a book the library lacks, byte for byte
    but for the id asked: the reader is never told the book exists."""
    fixed, book = "guest", "support"
    for name, arguments in READ_TOOLS.items():
        hidden, is_error = raw(FIXTURES, name, fixed, book=book, **arguments)
        missing, _ = raw(FIXTURES, name, fixed, book="nope", **arguments)
        assert is_error, name
        assert hidden == missing.replace("nope", book, 1), name
        assert "audience" not in hidden or name == "book_check", (name, hidden)
    for name, arguments in (
        ("book_search", {"query": "studio"}),
        ("book_library", {}),
        ("book_entity", {}),
        ("book_facts", {"entity": "anything"}),
    ):
        hidden, is_error = raw(FIXTURES, name, fixed, books=[book], **arguments)
        missing, _ = raw(FIXTURES, name, fixed, books=["nope"], **arguments)
        assert is_error and hidden == missing.replace("nope", book, 1), name
