"""The ``terminals`` command: one envelope, guarded writes, honest exit codes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore.cli import run

import terminals
from terminals import cli, config


class Host:
    name = "fake"

    def __init__(self) -> None:
        self.did: list[str] = []

    def find(self, pid: int, family: set[int]) -> str | None:
        return "t" if pid == 42 else None

    def describe(self, target: str) -> str:
        return "fake:t"

    def send(self, target: str, message: str, unsent: Any) -> tuple[bool, str]:
        self.did.append(message)
        return (message != "refuse"), "fake"

    def interrupt(self, target: str) -> str:
        self.did.append("ESC")
        return "fake ESC"


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch) -> Host:
    found = Host()
    monkeypatch.setattr(terminals, "enabled", lambda: (found,))
    monkeypatch.setattr(
        terminals, "open_terminal", lambda c, d, **k: found.did.append(c) or (True, "w")
    )
    return found


def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    with pytest.raises(SystemExit) as stop:
        run(cli.app, ["--json", "--quiet", *argv])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines  # exactly one envelope
    return int(stop.value.code or 0), json.loads(lines[0])


WRITES = [
    (["send", "42", "hi"], "hi"),
    (["interrupt", "42"], "ESC"),
    (["open", "ls", "--cwd", "/"], "ls"),
]


@pytest.mark.parametrize(("argv", "done"), WRITES)
def test_a_write_needs_confirmation_and_a_rehearsal_changes_nothing(
    capsys: pytest.CaptureFixture[str], host: Host, argv: list[str], done: str
) -> None:
    """Rule: nothing is typed, pressed or opened unconfirmed. Control: confirmed, it is."""
    assert call(capsys, *argv)[0] == 5 and host.did == []
    code, out = call(capsys, *argv, "--dry-run")
    assert code == 0 and out["data"]["dry_run"] and host.did == []
    assert call(capsys, *argv, "--confirm-prod-write")[0] == 0 and host.did == [done]


def test_locate_reads_and_an_unhosted_process_is_not_found(
    capsys: pytest.CaptureFixture[str], host: Host
) -> None:
    assert call(capsys, "locate", "42")[1]["data"]["route"] == "fake:t"
    for argv in (["locate", "41"], ["send", "41", "x", "--confirm-prod-write"]):
        code, out = call(capsys, *argv)
        assert (code, out["error"]) == (4, "NotFoundError") and "fake" in out["detail"]


def test_a_refused_text_fails_the_command(capsys: pytest.CaptureFixture[str], host: Host) -> None:
    assert call(capsys, "send", "42", "refuse", "--confirm-prod-write")[0] == 1
    assert call(capsys, "send", "42", "  ", "--confirm-prod-write")[0] == 7


def test_an_option_beats_the_environment_and_show_says_so(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TERMINALS_HOSTS", "konsole")
    _, out = call(capsys, "--hosts", "tmux", "config", "show")
    rows = {r["key"]: r for r in out["data"]}
    assert (rows["hosts"]["value"], rows["hosts"]["source"]) == (["tmux"], "option")
    assert rows["retries"]["source"] == "default"
    assert call(capsys, "--hosts", "nope", "hosts")[0] == 2


def test_the_hosts_command_lists_all_of_them_and_which_are_in_use(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, out = call(capsys, "--hosts", "vscode,tmux", "hosts")
    found = [(r["name"], r["enabled"]) for r in out["data"]]
    assert found == [("vscode", True), ("tmux", True), ("konsole", False)]


def test_open_uses_the_option_and_refuses_a_missing_directory(
    capsys: pytest.CaptureFixture[str], host: Host, tmp_path: Path
) -> None:
    _, out = call(capsys, "open", "ls", "--cwd", "/", "--in", "konsole", "--dry-run")
    assert out["data"]["open_in"] == "konsole"
    assert call(capsys, "open", "ls", "--cwd", str(tmp_path / "no"), "--dry-run")[0] == 7


def test_the_example_prints_in_both_modes(capsys: pytest.CaptureFixture[str]) -> None:
    assert "# hosts = " in call(capsys, "config", "example")[1]["data"]["example"]
    with pytest.raises(SystemExit):
        run(cli.app, ["config", "example"])
    assert capsys.readouterr().out.strip() == config.PRODUCT.example().strip()
