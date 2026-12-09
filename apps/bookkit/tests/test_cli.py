"""The command line: one envelope under ``--json``, exit codes that mean something, guarded
writes, and a refusal naming the variable when the books root is not configured."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import FIXTURES

from bookkit import cli


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    from opscore.cli import run as opscore_run
    from opscore.output import Output, set_output

    set_output(Output())
    with pytest.raises(SystemExit) as exited:
        opscore_run(cli.app, list(argv))
    code = exited.value.code
    return int(code) if isinstance(code, int) else 1, capsys.readouterr().out


def test_check_passes_and_fails_with_an_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: a good book exits 0; a bad one exits non-zero with every problem in the one
    envelope."""
    code, out = run(capsys, "--json", "check", str(FIXTURES / "good"))
    assert code == 0 and json.loads(out)["ok"] is True
    code, out = run(
        capsys, "--json", "check", str(FIXTURES / "good"), str(FIXTURES / "bad-exercise")
    )
    envelope = json.loads(out)
    assert code == 7 and envelope["ok"] is False
    assert [len(b["problems"]) for b in envelope["data"]["books"]] == [0, 4]


def test_check_in_plain_text_lists_each_problem_on_its_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule: the human output keeps one problem per line, so it can be grepped."""
    code, out = run(capsys, "check", str(FIXTURES / "bad-exercise"))
    assert code == 7
    assert (
        "ERROR 01-counting.md:7: exercise ex-bad: concept 'subtraction' is not in concept-map.json"
        in out.splitlines()
    )


def test_export_writes_the_bundle(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: ``export <book> --json OUT`` writes the bundle; ``-`` prints it."""
    target = tmp_path / "bundle.json"
    code, _ = run(capsys, "export", str(FIXTURES / "good"), "--json", str(target))
    assert code == 0 and json.loads(target.read_text())["book"]["id"] == "arithmetic"
    code, out = run(capsys, "export", str(FIXTURES / "good"), "--json", "-")
    assert code == 0 and out == target.read_text()


def test_epub_and_contents(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: epub writes under --out; contents prints the index the fixture already holds."""
    code, out = run(capsys, "--json", "epub", str(FIXTURES / "good"), "--out", str(tmp_path))
    assert code == 0 and json.loads(out)["data"]["books"][0]["ok"] is True
    assert (tmp_path / "arithmetic.epub").is_file()
    code, out = run(capsys, "--json", "contents", str(FIXTURES / "good"))
    assert json.loads(out)["data"]["contents"] == (FIXTURES / "good" / "00-contents.md").read_text()


def test_scaffolding_is_guarded(
    copy_book: Callable[[str], Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: a write without --confirm-prod-write is refused (exit 5), --dry-run rehearses,
    and a confirmed write leaves a book that passes."""
    book = copy_book("good")
    fields = tmp_path / "ex.yaml"
    fields.write_text(
        "type: fill-blank\nlevel: beginner\nconcept: place-value\nprompt: 352 has ___ tens.\n"
        "answer: '5'\nhint: The middle digit.\nsolution: The tens digit of 352 is 5.\n"
    )
    before = (book / "01-numbers.md").read_text()
    args = ["add-exercise", str(book), "--section", "01-numbers.md#1.1", "--from", str(fields)]
    assert run(capsys, *args)[0] == 5
    assert run(capsys, *args, "--dry-run")[0] == 0
    assert (book / "01-numbers.md").read_text() == before
    assert run(capsys, *args, "--confirm-prod-write")[0] == 0
    assert "ex-1-1-1" in (book / "01-numbers.md").read_text()
    assert run(capsys, "check", str(book))[0] == 0


def test_mcp_refuses_without_a_root(capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: no default books root; the refusal names BOOKKIT_ROOT (exit 2)."""
    code, out = run(capsys, "--json", "mcp")
    envelope = json.loads(out)
    assert code == 2 and envelope["error"] == "ConfigError"
    assert "BOOKKIT_ROOT" in envelope["message"]


def test_a_directory_that_is_no_book_is_named(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Rule: checking a directory without chapters is "not found" (4), not an empty pass."""
    code, out = run(capsys, "--json", "check", str(tmp_path))
    assert code == 4 and "no chapter files" in json.loads(out)["message"]


def test_a_book_without_an_id_in_a_folder_that_is_no_id_still_builds(
    copy_book: Callable[[str], Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Failure: since the build checks the id, a book with no id in a folder such as
    ``Intro_Course`` crashed with a raw ValueError traceback (it used to build). Rule: the
    fallback id is the folder name made a book id (``intro-course``); and a build the CLI
    refuses is a clean error envelope, never a traceback."""
    from conftest import edit

    from bookkit import epub as epub_mod

    book = copy_book("good").rename(tmp_path / "books" / "Intro_Course")
    edit(book / "book.toml", 'id = "arithmetic"\n', "")
    out = tmp_path / "dist"
    code, printed = run(capsys, "--json", "epub", str(book), "--out", str(out))
    assert code == 0 and json.loads(printed)["ok"] is True
    assert (out / "intro-course.epub").is_file()

    def refused(*_args: object) -> object:
        raise ValueError("book id '' is not lowercase letters, digits and -")

    original = epub_mod.build
    epub_mod.build = refused  # type: ignore[assignment]
    try:
        code, printed = run(capsys, "--json", "epub", str(book), "--out", str(out))
    finally:
        epub_mod.build = original
    envelope = json.loads(printed)
    assert code != 0 and envelope["ok"] is False and "book id" in json.dumps(envelope)


def test_two_books_with_one_id_are_refused_before_anything_is_built(
    copy_book: Callable[[str], Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Failure: fallback ids can collide (``Intro_Course`` and ``intro.course`` are both
    ``intro-course``), and the second build replaced the first's EPUB and HTML in the same
    --out. Rule: one run refuses books that share an id, naming them, and builds none."""
    from conftest import edit

    books = []
    for folder in ("Intro_Course", "intro.course"):
        book = copy_book("good").rename(tmp_path / "books" / folder)
        edit(book / "book.toml", 'id = "arithmetic"\n', "")
        books.append(str(book))
    out = tmp_path / "dist"
    code, printed = run(capsys, "--json", "epub", *books, "--out", str(out))
    envelope = json.loads(printed)
    assert code != 0 and envelope["ok"] is False
    assert "intro-course" in json.dumps(envelope)
    assert not (out / "intro-course.epub").exists()
