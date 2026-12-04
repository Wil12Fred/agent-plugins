"""The command line: guarded writes, one envelope, workers with no gateway at all."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from conftest import NAME, SID, FakeTmux
from opscore import output
from opscore.cli import run
from opscore.errors import ValidationError

from claude_sessions import cli, runtime, workerspec
from claude_sessions import sessions as claude
from claude_sessions.runtime import RUNTIME, Outcome
from claude_sessions.workerstate import WorkerState, locked

OK, FAILED, CONFIG, MISSING, GUARD, INVALID = 0, 1, 2, 4, 5, 7


@pytest.fixture
def call(capsys: pytest.CaptureFixture[str]) -> Any:
    def invoke(*argv: str) -> tuple[int, dict[str, Any]]:
        output.set_output(output.Output())
        with pytest.raises(SystemExit) as done:
            run(cli.app, ["--json", *argv])
        out = capsys.readouterr().out
        assert out.count("\n") == 1, f"not exactly one envelope: {out!r}"
        return int(done.value.code or 0), json.loads(out)

    return invoke


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Path:
    """One closed session on disk, nothing live, and every act on a session forbidden."""
    project = claude.PROJECTS / "-home-u-demo"
    project.mkdir(parents=True)
    path = project / f"{SID}.jsonl"
    answer = {"type": "assistant", "message": {"content": [{"type": "text", "text": "[listo]"}]}}
    path.write_text(json.dumps(answer) + "\n")
    monkeypatch.setattr(claude, "agents", list)

    def forbidden(*a: Any, **k: Any) -> Any:
        raise AssertionError(f"acted without confirmation: {a}")

    for name in ("dispatch", "send_live", "interrupt_live", "close_live", "create_headless"):
        monkeypatch.setattr(claude, name, forbidden)
    monkeypatch.setattr(claude, "open_terminal_session", forbidden)
    return path


WRITES = [
    ("send", SID, "hola"),
    ("stop", SID),
    ("close", SID),
    ("archive", SID),
    ("new", "hola"),
    ("new", "--headless", "hola"),
    ("worker", "ensure"),
    ("worker", "send", "hola"),
    ("worker", "restart"),
]


@pytest.mark.parametrize("argv", WRITES, ids=" ".join)
def test_a_write_refuses_unconfirmed_and_rehearses_on_request(
    call: Any, session: Path, workers: Any, argv: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: nothing is typed, stopped or started without the flag, dry run included."""

    def forbidden(*a: Any, **k: Any) -> Any:
        raise AssertionError("acted without confirmation")

    for name in ("deliver", "ensure", "restart"):
        monkeypatch.setattr(type(RUNTIME), name, forbidden)
    code, answer = call(*argv)
    assert code == GUARD and answer["ok"] is False
    code, answer = call(*argv, "--dry-run")
    assert code == OK and answer["data"]["dry_run"] is True
    assert session.exists()


def test_a_confirmed_send_dispatches_and_reports_failure(
    call: Any, session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []

    def dispatch(sid: str, text: str, **k: Any) -> tuple[int, str]:
        seen.append((sid, text, k["fork"]))
        return (3 if text == "falla" else 0), "respuesta"

    monkeypatch.setattr(claude, "dispatch", dispatch)
    code, answer = call("send", SID[:8], "haz", "esto", "--confirm-prod-write")
    assert code == OK and answer["data"]["response"] == "respuesta"
    assert seen == [(SID, "haz esto", False)]
    assert call("send", SID, "falla", "--confirm-prod-write")[0] == FAILED
    assert call("send", "ffffffff", "haz", "--confirm-prod-write")[0] == MISSING


@pytest.mark.parametrize(("verb", "name"), [("stop", "interrupt_live"), ("close", "close_live")])
def test_stop_and_close_need_a_running_session(
    call: Any, session: Path, monkeypatch: pytest.MonkeyPatch, verb: str, name: str
) -> None:
    assert call(verb, SID, "--confirm-prod-write")[0] == MISSING
    acted: list[int] = []
    monkeypatch.setattr(claude, "agents", lambda: [{"sessionId": SID, "pid": 5}])
    monkeypatch.setattr(claude, name, lambda pid: (acted.append(pid), (True, "hecho"))[1])
    assert call(verb, SID, "--confirm-prod-write")[0] == OK and acted == [5]


def test_list_and_last_read_the_transcripts(call: Any, session: Path) -> None:
    code, answer = call("list")
    assert code == OK and [r["sid"] for r in answer["data"]] == [SID]
    assert call("list", "--query", "nothing-like-it")[1]["data"] == []
    assert call("last", SID[:8])[1]["data"]["response"] == "[listo]"
    assert call("last", "ffffffff")[0] == MISSING


def test_an_answer_with_brackets_is_printed_whole(
    session: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: Rich reads `[listo]` as a style tag and swallows it."""
    monkeypatch.setattr(claude, "dispatch", lambda *a, **k: (0, "[listo]"))
    for argv in (["last", SID], ["send", SID, "x", "--confirm-prod-write"]):
        with pytest.raises(SystemExit):
            run(cli.app, argv)
        assert "[listo]" in capsys.readouterr().out


def test_archive_moves_a_closed_session_and_never_a_worker_s(call: Any, session: Path) -> None:
    """Rule: the worker's next launch resumes it. Control: forgotten, it archives."""
    path = cli.config.get("workers_state")
    with locked(path) as state:
        state.store(NAME, Outcome("launch", record={"sid": SID, "tmux": NAME}))
    assert call("archive", SID, "--confirm-prod-write")[0] == GUARD and session.exists()
    path.unlink()
    code, answer = call("archive", SID, "--confirm-prod-write")
    assert code == OK and answer["data"]["archived"] is True and not session.exists()


def test_archiving_a_running_session_fails(
    call: Any, session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude, "agents", lambda: [{"sessionId": SID, "pid": 5}])
    assert call("archive", SID, "--confirm-prod-write")[0] == FAILED and session.exists()


def test_new_uses_the_configured_model_mode_and_binary(
    call: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import terminals

    opened: list[str] = []
    monkeypatch.setattr(
        terminals, "open_terminal", lambda c, *a, **k: (opened.append(c), (True, "aquí"))[1]
    )
    monkeypatch.setenv("CLAUDE_SESSIONS_CLAUDE_BINARY", "/opt/a b/claude")
    assert call("new", "hola", "--confirm-prod-write")[0] == OK
    assert opened[0].startswith("'/opt/a b/claude' --permission-mode auto --session-id ")
    assert "--model" not in opened[0]
    monkeypatch.setenv("CLAUDE_SESSIONS_PERMISSION_MODE", "plan")
    monkeypatch.setenv("CLAUDE_SESSIONS_MODEL", "opus")
    call("new", "hola", "--confirm-prod-write")
    assert "--permission-mode plan" in opened[1] and "--model opus" in opened[1]
    call("new", "hola", "--model", "haiku", "--permission-mode", "auto", "--confirm-prod-write")
    assert "--permission-mode auto" in opened[2] and "--model haiku" in opened[2]


def test_new_passes_an_explicit_session_name(call: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: ``new --name`` gives Claude the requested name instead of generating one."""
    import terminals

    opened: list[str] = []
    monkeypatch.setattr(
        terminals,
        "open_terminal",
        lambda command, *a, **k: (opened.append(command), (True, "ok"))[1],
    )
    code, _ = call("new", "hola", "--name", "qwen-support-worker", "--confirm-prod-write")
    assert code == OK
    assert "--name qwen-support-worker" in opened[0]


def test_new_accepts_tmux_as_the_terminal(call: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: ``new --terminal tmux`` uses the clean worker tmux launcher."""
    from claude_sessions import delivery

    opened: list[tuple[str, str]] = []

    class FakeWorkerTmux:
        def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
            opened.append((" ".join(argv), name))
            return True, "ok"

    monkeypatch.setattr(
        delivery.cleanenv, "worker_tmux", lambda **_: FakeWorkerTmux()
    )
    code, _ = call(
        "new",
        "hola",
        "--name",
        "qwen-support-worker",
        "--terminal",
        "tmux",
        "--confirm-prod-write",
    )
    assert code == OK and opened[0][1] == "qwen-support-worker"


def test_new_without_a_prompt_starts_an_interactive_session(
    call: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: interactive ``new`` may start empty; headless ``new`` still needs a prompt."""
    from claude_sessions import delivery

    opened: list[str] = []

    class FakeWorkerTmux:
        def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
            opened.append(" ".join(argv))
            return True, "ok"

    monkeypatch.setattr(
        delivery.cleanenv, "worker_tmux", lambda **_: FakeWorkerTmux()
    )
    assert (
        call("new", "--name", "empty-worker", "--terminal", "tmux", "--confirm-prod-write")[0] == OK
    )
    assert " ''" not in opened[0]
    assert call("new", "--headless", "--confirm-prod-write")[0] == INVALID


def test_health_answers_without_claude(call: Any, session: Path) -> None:
    code, answer = call("health")
    assert code == OK and answer["data"]["claude_ok"] is False
    assert answer["data"]["requirements"][0]["program"] == "claude"


# --- workers -----------------------------------------------------------------
@pytest.fixture
def workers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeTmux:
    """One tmux worker in this tool's own config, on a fake tmux."""
    fake = FakeTmux()
    monkeypatch.setattr(runtime, "tmux_ops", lambda: fake)
    monkeypatch.setattr(workerspec.shutil, "which", lambda _b: "/usr/bin/tmux")
    monkeypatch.setattr(claude, "agents", list)
    configure(tmp_path, f'[[worker]]\nsession = "{NAME}"\ncwd = "{tmp_path}"\n')
    return fake


def configure(tmp_path: Path, body: str) -> None:
    folder = tmp_path / "xdg-config" / "claude-sessions"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(body)


def test_a_worker_is_supervised_from_the_config_alone(call: Any, workers: FakeTmux) -> None:
    """Rule: no gateway. Ensure launches and records; a second one within the grace waits
    instead of launching twice; afterwards the recorded conversation is resumed."""
    assert call("worker", "status")[1]["data"]["workers"][0]["action"] == "launch"
    code, answer = call("worker", "ensure", "--confirm-prod-write")
    assert code == OK and answer["data"]["workers"][0]["action"] == "launch"
    sid = workers.launched[0][2][-1]
    assert WorkerState(cli.config.get("workers_state")).record(NAME) == {"sid": sid, "tmux": NAME}
    code, answer = call("worker", "send", "hola", "--confirm-prod-write")
    assert code == FAILED and answer["data"]["action"] == "busy"
    assert len(workers.launched) == 1
    os.environ["CLAUDE_SESSIONS_LAUNCH_GRACE"] = "0"
    try:
        code, answer = call("worker", "send", "hola", "--confirm-prod-write")
    finally:
        del os.environ["CLAUDE_SESSIONS_LAUNCH_GRACE"]
    assert code == OK and answer["data"]["delivered"] is True
    assert workers.launched[1][2][-1] == "hola"


def test_send_keeps_offering_a_busy_worker_until_wait_runs_out(
    call: Any, workers: FakeTmux, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = [Outcome("busy"), Outcome("busy"), Outcome("inject")]
    monkeypatch.setattr(type(RUNTIME), "deliver", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(cli, "BUSY_POLL", 0)
    code, answer = call("worker", "send", "x", "--wait", "5", "--confirm-prod-write")
    assert code == OK and answer["data"]["delivered"] is True and answers == []


def test_a_conflict_fails_status_and_is_not_retried(call: Any, workers: FakeTmux) -> None:
    workers.sessions[NAME] = {"pid": 1, "footer": ""}
    code, answer = call("worker", "status")
    assert code == FAILED and answer["data"]["workers"][0]["action"] == "conflict"
    argv = ("worker", "send", "x", "--wait", "60", "--confirm-prod-write")
    assert call(*argv)[0] == FAILED


def test_restart_without_a_record_fails(call: Any, workers: FakeTmux) -> None:
    code, answer = call("worker", "restart", "--confirm-prod-write")
    assert code == FAILED and "no recorded session" in answer["data"]["reason"]


def test_doctor_gates(call: Any, workers: FakeTmux, monkeypatch: pytest.MonkeyPatch) -> None:
    assert call("worker", "doctor")[0] == OK
    monkeypatch.setattr(workers, "global_env", lambda: {"CLAUDE_CODE_SESSION_ID": "p"})
    code, answer = call("worker", "doctor")
    assert code == FAILED and answer["data"]["ok"] is False


def test_no_worker_a_duplicate_and_a_bad_one_are_refused(
    call: Any, workers: FakeTmux, tmp_path: Path
) -> None:
    one = f'[[worker]]\nsession = "{NAME}"\ncwd = "{tmp_path}"\n'
    configure(tmp_path, "answer_wait = 5\n")
    assert call("worker", "status")[0] == CONFIG
    configure(tmp_path, one + one)
    assert "duplicated" in call("worker", "status")[1]["message"]
    configure(tmp_path, one + 'permission_mode = "yolo"\n')
    message = call("worker", "status")[1]["message"]
    assert "config.toml" in message and NAME in message and "permission_mode" in message


def test_with_several_workers_one_is_named(call: Any, workers: FakeTmux, tmp_path: Path) -> None:
    one = f'cwd = "{tmp_path}"\n'
    configure(tmp_path, f'[[worker]]\nsession = "a"\n{one}[[worker]]\nsession = "b"\n{one}')
    assert call("worker", "send", "x", "--confirm-prod-write")[0] == INVALID
    assert call("worker", "send", "x", "--name", "zz", "--confirm-prod-write")[0] == MISSING
    assert call("worker", "send", "x", "--name", "b", "--confirm-prod-write")[0] == OK
    assert [n for n, _, _ in workers.launched] == ["b"]


def test_an_unreadable_record_is_an_error_not_an_empty_one(tmp_path: Path) -> None:
    """Rule: read as "nothing recorded", every worker would look like somebody else's."""
    (tmp_path / "w.json").write_text("{broken")
    with pytest.raises(ValidationError):
        WorkerState(tmp_path / "w.json")
    assert WorkerState(tmp_path / "missing.json").record("x") == {}  # control


# --- remote control, configuration ----------------------------------------------
def test_remote_control_checks_the_configured_workers(call: Any, workers: FakeTmux) -> None:
    assert call("remote-control", "check")[0] == FAILED
    claude.SESSION_FILES.mkdir(parents=True)
    state = {"pid": os.getpid(), "name": NAME, "kind": "interactive", "bridgeSessionId": "s"}
    (claude.SESSION_FILES / "1.json").write_text(json.dumps(state))
    assert call("remote-control", "check")[0] == OK
    assert call("remote-control", "check", "--session", "other")[0] == FAILED
    assert call("remote-control", "check", "--all")[0] == OK


def test_config_show_gives_the_source_of_each_value_and_hides_secrets(
    call: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(tmp_path, "answer_wait = 5\ntypo = 1\n")
    monkeypatch.setenv("AGENT_MODEL", "m")
    monkeypatch.setenv("CLAUDE_SESSIONS_OLLAMA_TOKEN", "a-very-private-value")
    code, answer = call("config", "show")
    rows = {r["key"]: r for r in answer["data"]["settings"]}
    assert code == OK and rows["answer_wait"]["source"].startswith("file ")
    assert rows["worker_model"]["deprecated"] == "use CLAUDE_SESSIONS_WORKER_MODEL"
    assert rows["launch_grace"]["source"] == "default"
    assert "typo" in answer["data"]["warnings"][0]
    assert "a-very-private-value" not in json.dumps(answer)


def test_config_example_prints_the_worker_table_verbatim(
    call: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "[[worker]]" in call("config", "example")[1]["data"]["example"]
    with pytest.raises(SystemExit):
        output.set_output(output.Output())
        run(cli.app, ["config", "example"])
    assert "# [[worker]]" in capsys.readouterr().out


def test_a_bad_config_is_one_envelope(call: Any, tmp_path: Path) -> None:
    configure(tmp_path, 'answer_wait = "soon"\n')
    code, answer = call("config", "show")
    assert code == CONFIG and "answer_wait" in answer["message"]
