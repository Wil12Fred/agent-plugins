"""The ``codex-sessions`` command: one envelope, guarded writes, honest exit codes."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import terminals
from opscore.cli import run
from test_product import ONE, TWO, transcript

from codex_sessions import cli, config, drive, listing, processes


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    found = tmp_path / "codex"
    monkeypatch.setenv("CODEX_HOME", str(found))
    monkeypatch.setattr(processes, "_codex_processes", list)
    monkeypatch.setattr(listing, "_codex_processes", list)
    transcript(found, ONE, answer="see [bold] and [1]")
    return found


@pytest.fixture
def did(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Everything that would have touched the machine."""
    done: list[str] = []

    def execute(command: list[str], cwd: Path, timeout: float) -> tuple[int, str, str]:
        done.append(" ".join(command))
        return 0, "answer", ""

    def send(pid: int, message: str, *, dry_run: bool = False, **_: Any) -> tuple[bool, str]:
        if not dry_run:
            done.append(f"type {message}")
        return True, "fake:t"

    monkeypatch.setattr(drive, "_execute", execute)
    monkeypatch.setattr(terminals, "send", send)
    monkeypatch.setattr(terminals, "interrupt", lambda p: done.append(f"esc {p}") or (True, "t"))
    monkeypatch.setattr(terminals, "terminate", lambda p: done.append(f"kill {p}") or (True, "t"))
    return done


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processes, "live_pid", lambda s: 42)
    monkeypatch.setattr(drive, "live_pid", lambda s: 42)
    monkeypatch.setattr(drive, "wait_for_answer", lambda s, b, timeout: "typed answer")


def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    with pytest.raises(SystemExit) as stop:
        run(cli.app, ["--json", "--quiet", *argv])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines  # exactly one envelope
    return int(stop.value.code or 0), json.loads(lines[0])


def guarded(capsys: pytest.CaptureFixture[str], did: list[str], *argv: str) -> dict[str, Any]:
    """Refused, rehearsed, then done; the last envelope."""
    assert call(capsys, *argv)[0] == 5 and did == []
    code, out = call(capsys, *argv, "--dry-run")
    assert code == 0 and out["data"]["dry_run"] and did == []
    code, out = call(capsys, *argv, "--confirm-prod-write")
    assert code == 0
    data: dict[str, Any] = out["data"]
    return data


def test_a_closed_session_is_resumed_once_confirmed(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str]
) -> None:
    """Rule: nothing runs unconfirmed. Control: confirmed, it does."""
    assert guarded(capsys, did, "send", ONE[:8], "hi")["answer"] == "answer"
    assert did == [f"codex exec resume --all -- {ONE} hi"]


@pytest.mark.parametrize(
    ("argv", "done"), [(["stop"], "esc 42"), (["close"], "kill 42"), (["send"], "type hi")]
)
def test_an_open_session_is_driven_through_its_terminal(
    capsys: pytest.CaptureFixture[str],
    home: Path,
    did: list[str],
    live: None,
    argv: list[str],
    done: str,
) -> None:
    guarded(capsys, did, *argv, ONE, *(["hi"] if argv == ["send"] else []))
    assert did == [done]


def test_stop_and_close_refuse_a_session_that_is_not_open(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str]
) -> None:
    for command in ("stop", "close"):
        assert call(capsys, command, ONE, "--confirm-prod-write")[0] == 4
    assert did == []


def test_new_starts_where_it_is_told(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str], tmp_path: Path
) -> None:
    guarded(capsys, did, "new", "hi", "--cwd", str(tmp_path))
    assert did == ["codex exec --json -- hi"]
    missing = str(tmp_path / "no")
    assert call(capsys, "new", "hi", "--cwd", missing, "--confirm-prod-write")[0] == 7


def test_archive_hides_a_closed_session_and_refuses_an_open_one(
    capsys: pytest.CaptureFixture[str],
    home: Path,
    did: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads (id, name, archived, archived_at, updated_at_ms)")
        db.execute("INSERT INTO threads VALUES (?, 'n', 0, 0, 0)", (ONE,))
    assert len(call(capsys, "list", "--all")[1]["data"]) == 1
    with monkeypatch.context() as patch:
        patch.setattr(processes, "live_pid", lambda s: 42)
        assert call(capsys, "archive", ONE, "--confirm-prod-write")[0] == 5
    guarded(capsys, did, "archive", ONE)
    assert call(capsys, "list", "--all")[1]["data"] == []


def test_ambiguous_and_missing_ids_have_their_own_codes(
    capsys: pytest.CaptureFixture[str], home: Path
) -> None:
    """Rule: "not found" for a prefix that fits two sends the reader looking for the wrong
    fault."""
    transcript(home, TWO)
    code, out = call(capsys, "last", "019ee964")
    assert (code, out["error"]) == (7, "AmbiguousSessionError")
    code, out = call(capsys, "last", "ffffffff")
    assert (code, out["error"]) == (4, "NotFoundError")


def test_an_answer_is_printed_as_it_is(capsys: pytest.CaptureFixture[str], home: Path) -> None:
    """Rule: a renderer that reads markup deletes the bracketed words of an answer."""
    with pytest.raises(SystemExit):
        run(cli.app, ["last", ONE])
    assert capsys.readouterr().out == "see [bold] and [1]\n"


def test_language_and_suffix_reach_the_prompt_and_an_option_beats_the_file(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str], tmp_path: Path
) -> None:
    """Rule: configuration shapes `send`. Control: unset adds nothing (tested above)."""
    target = tmp_path / "xdg" / "codex-sessions" / "config.toml"
    target.parent.mkdir(parents=True)
    target.write_text('reply_language = "French"\nreply_suffix = "Be brief."\ntypo = 1\n')
    yes = "--confirm-prod-write"
    call(capsys, "send", ONE, "hi", yes)
    call(capsys, "send", ONE, "hi", yes, "--reply-language", "German")
    assert did[0].endswith("hi\n\nReply in French.\n\nBe brief.")
    assert did[1].endswith("hi\n\nReply in German.\n\nBe brief.")
    rows = {r["key"]: r for r in call(capsys, "config", "show")[1]["data"]}
    assert rows["reply_language"]["source"].startswith("file ")
    assert rows["home"]["source"] == "env CODEX_HOME"
    with pytest.raises(SystemExit):
        run(cli.app, ["config", "show"])
    assert "unknown key 'typo'" in " ".join(capsys.readouterr().err.split())


def test_an_unfinished_turn_fails_as_unfinished(
    capsys: pytest.CaptureFixture[str],
    home: Path,
    did: list[str],
    live: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(drive, "wait_for_answer", lambda s, b, timeout: None)
    code, out = call(capsys, "send", ONE, "hi", "--wait", "2", "--confirm-prod-write")
    assert code == 8 and "after 2s" in out["message"]


def test_health_follows_the_binary(capsys: pytest.CaptureFixture[str], home: Path) -> None:
    code, out = call(capsys, "--binary", "codex-that-is-not-there", "health")
    assert code == 2 and not out["ok"] and out["data"]["sessions"] == 1
    code, out = call(capsys, "--binary", "sh", "health")
    assert code == 0 and out["data"]["ok"]


def test_the_example_prints(capsys: pytest.CaptureFixture[str]) -> None:
    assert call(capsys, "config", "example")[1]["data"]["example"] == config.PRODUCT.example()
