"""The ``codex-sessions`` command: one envelope, guarded writes, honest exit codes."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import terminals
from opscore.cli import run
from opscore.errors import ValidationError
from test_product import ONE, TWO, transcript

from codex_sessions import cli, config, drive, engine, listing, processes, runtime, saved


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    found = tmp_path / "codex"
    monkeypatch.setenv("CODEX_HOME", str(found))
    monkeypatch.setattr(processes, "codex_processes", list)
    monkeypatch.setattr(listing, "codex_processes", list)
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


@pytest.mark.parametrize(
    ("verb", "ran"),
    [("archive", f"codex archive {ONE}"), ("delete", f"codex delete --force {ONE}")],
)
def test_a_closed_session_is_put_away_by_codex_and_an_open_one_is_not(
    capsys: pytest.CaptureFixture[str],
    home: Path,
    did: list[str],
    monkeypatch: pytest.MonkeyPatch,
    verb: str,
    ran: str,
) -> None:
    """Rule: Codex's databases are Codex's. Archiving used to write in one of them by hand."""
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads (id, name, archived, archived_at, updated_at_ms)")
        db.execute("INSERT INTO threads VALUES (?, 'n', 0, 0, 0)", (ONE,))
    with monkeypatch.context() as patch:
        patch.setattr(processes, "live_pid", lambda s: 42)
        assert call(capsys, verb, ONE, "--confirm-prod-write")[0] == 5
    guarded(capsys, did, verb, ONE[:8])
    assert did == [ran]
    with sqlite3.connect(home / "state_5.sqlite") as db:
        assert db.execute("SELECT archived FROM threads").fetchone() == (0,)


def test_an_archived_session_is_found_to_bring_back_or_delete(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str]
) -> None:
    """Rule: Codex moves an archived transcript away, so the listings no longer find it."""
    assert call(capsys, "unarchive", ONE, "--confirm-prod-write")[0] == 4  # it is not archived
    moved = home / "archived_sessions" / f"rollout-{ONE}.jsonl"
    moved.parent.mkdir()
    next((home / "sessions").glob(f"*{ONE}.jsonl")).rename(moved)
    guarded(capsys, did, "unarchive", ONE[:8])
    assert did == [f"codex unarchive {ONE}"]
    did.clear()
    guarded(capsys, did, "delete", ONE)
    assert did == [f"codex delete --force {ONE}"]


def test_one_only_marked_as_archived_is_brought_back_too(
    capsys: pytest.CaptureFixture[str], home: Path, did: list[str]
) -> None:
    """Failure: those this package archived by hand kept their transcript in place, and
    `codex unarchive` refuses them."""
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads (id, name, archived, archived_at, updated_at_ms)")
        db.execute("INSERT INTO threads VALUES (?, 'n', 1, 5, 0)", (ONE,))
    guarded(capsys, did, "unarchive", ONE)
    assert did == [f"codex archive {ONE}", f"codex unarchive {ONE}"]


def test_what_codex_refuses_is_said(
    capsys: pytest.CaptureFixture[str], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = (1, "", "WARNING: something\nError: failed to delete session\n")
    monkeypatch.setattr(drive, "_execute", lambda *_: refused)
    code, out = call(capsys, "delete", ONE, "--confirm-prod-write")
    assert code != 0 and out["message"].endswith("failed to delete session")
    assert "Codex did not archive" in engine.ENGINE.archive(ONE)


def test_codex_is_never_given_less_than_a_whole_id(home: Path, did: list[str]) -> None:
    """Rule: it also takes names, so a piece of an id could delete somebody else's session."""
    with pytest.raises(ValidationError):
        saved._codex("delete", ONE[:8], "--force")
    assert did == []


def test_forgetting_a_key_deletes_every_conversation_it_had(home: Path, did: list[str]) -> None:
    """Rule: what is already gone is not an error; what is there goes, archived or not."""
    record = {"sid": ONE, "transcripts": [ONE, TWO]}  # TWO has no transcript any more
    runtime.CodexRuntime().forget(None, record, None)  # type: ignore[arg-type]
    assert did == [f"codex delete --force {ONE}"]


EXECUTE = drive._execute
"""The real one, before the suite's guard replaces it."""


@pytest.mark.integration
def test_the_installed_codex_archives_brings_back_and_deletes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The real program, on a session made up in a home of its own."""
    if not shutil.which("codex"):
        pytest.skip("codex is not installed")
    monkeypatch.setattr(drive, "_execute", EXECUTE)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "home").mkdir()
    sid = "01a25c06-064e-7bd3-863e-69e3787c707e"
    stamp = "2026-01-02T03:04:05.000Z"
    meta = {"id": sid, "timestamp": stamp, "cwd": "/tmp", "originator": "codex_exec"}
    meta |= {"cli_version": "0.170.0", "source": "exec", "model_provider": "openai"}
    said = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    rows = [("session_meta", meta), ("response_item", said)]
    rows += [("event_msg", {"type": "user_message", "message": "hi"})]
    path = tmp_path / f"sessions/2026/01/02/rollout-2026-01-02T03-04-05-{sid}.jsonl"
    path.parent.mkdir(parents=True)
    lines = [json.dumps({"timestamp": stamp, "type": k, "payload": v}) for k, v in rows]
    path.write_text("\n".join(lines) + "\n")

    saved.archive(sid)
    assert not path.exists() and saved.find_archived(sid[:8]) == sid
    saved.unarchive(sid)
    assert path.exists()
    assert saved.delete(sid) is True
    assert not list(tmp_path.rglob(f"*{sid}*")) and saved.delete(sid) is False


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
