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
