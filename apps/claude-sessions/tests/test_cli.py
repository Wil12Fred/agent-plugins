"""The command line: guarded writes, one envelope, and no worker of its own."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from conftest import NAME, SID
from opscore import output
from opscore.cli import run

from claude_sessions import cli
from claude_sessions import sessions as claude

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
]


@pytest.mark.parametrize("argv", WRITES, ids=" ".join)
def test_a_write_refuses_unconfirmed_and_rehearses_on_request(
    call: Any, session: Path, argv: tuple[str, ...]
) -> None:
    """Rule: nothing is typed, stopped or started without the flag, dry run included."""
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


def test_archive_moves_a_closed_session(call: Any, session: Path) -> None:
    """Rule: a closed session is compressed and leaves the listing. Whether it is a worker's is
    the session manager's question (its own ``sessions archive``): workers are not known here."""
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

    monkeypatch.setattr(delivery.cleanenv, "worker_tmux", lambda **_: FakeWorkerTmux())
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

    monkeypatch.setattr(delivery.cleanenv, "worker_tmux", lambda **_: FakeWorkerTmux())
    assert (
        call("new", "--name", "empty-worker", "--terminal", "tmux", "--confirm-prod-write")[0] == OK
    )
    assert " ''" not in opened[0]
    assert call("new", "--headless", "--confirm-prod-write")[0] == INVALID


def test_health_answers_without_claude(call: Any, session: Path) -> None:
    code, answer = call("health")
    assert code == OK and answer["data"]["claude_ok"] is False
    assert answer["data"]["requirements"][0]["program"] == "claude"


def configure(tmp_path: Path, body: str) -> None:
    folder = tmp_path / "xdg-config" / "claude-sessions"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(body)


# --- remote control, configuration ----------------------------------------------
def test_remote_control_checks_the_named_sessions(call: Any) -> None:
    """Rule: the sessions are named, or ``--all``: there are no workers here to default to."""
    assert call("remote-control", "check")[0] == INVALID
    assert call("remote-control", "check", "--session", NAME)[0] == FAILED
    claude.SESSION_FILES.mkdir(parents=True)
    state = {"pid": os.getpid(), "name": NAME, "kind": "interactive", "bridgeSessionId": "s"}
    (claude.SESSION_FILES / "1.json").write_text(json.dumps(state))
    assert call("remote-control", "check", "--session", NAME)[0] == OK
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
    assert rows["launch_timeout"]["source"] == "default"
    assert "typo" in answer["data"]["warnings"][0]
    assert "a-very-private-value" not in json.dumps(answer)


def test_config_example_has_no_worker_table(call: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: workers are declared to the session manager, not here; the template says so by
    not offering a table nothing reads. Control: it still lists this tool's settings."""
    example = call("config", "example")[1]["data"]["example"]
    assert "[[worker]]" not in example and "launch_timeout" in example
    with pytest.raises(SystemExit):
        output.set_output(output.Output())
        run(cli.app, ["config", "example"])
    assert "launch_timeout" in capsys.readouterr().out


def test_a_leftover_worker_table_says_where_workers_went(call: Any, tmp_path: Path) -> None:
    """Rule: a ``[[worker]]`` table was valid before; it is ignored now, and the warning says
    so and where workers are declared, not just "unknown key". Control: a plain typo still
    gets the generic warning."""
    configure(tmp_path, '[[worker]]\nsession = "w"\ncwd = "/tmp"\n')
    [warning] = call("config", "show")[1]["data"]["warnings"]
    assert "session manager" in warning and "ignored" in warning
    configure(tmp_path, "typo = 1\n")
    [warning] = call("config", "show")[1]["data"]["warnings"]
    assert warning.endswith("unknown key 'typo'")


def test_a_bad_config_is_one_envelope(call: Any, tmp_path: Path) -> None:
    configure(tmp_path, 'answer_wait = "soon"\n')
    code, answer = call("config", "show")
    assert code == CONFIG and "answer_wait" in answer["message"]


def test_rule_a_live_session_with_no_transcript_yet_is_typed_into(monkeypatch: Any) -> None:
    """Failure (sessions tools, measured): a session just started has no transcript until its
    first message, and dispatch answered "session not found" while it sat open in tmux.
    Control: no transcript and not live is still not found."""
    from claude_sessions import delivery, live, transcripts

    typed: list[tuple[int, str]] = []
    monkeypatch.setattr(transcripts, "find_session", lambda sid: None)
    monkeypatch.setattr(live, "live_pid", lambda sid: 4242)
    monkeypatch.setattr(
        live, "send_live", lambda pid, m, **_: (typed.append((pid, m)), (True, ""))[1]
    )
    monkeypatch.setattr(delivery, "wait_for_new_response", lambda sid, prev, **_: "PONG")
    assert delivery.dispatch("fresh-sid", "say PONG", wait_timeout=5) == (0, "PONG")
    assert typed == [(4242, "say PONG")]
    monkeypatch.setattr(live, "live_pid", lambda sid: None)
    code, _ = delivery.dispatch("gone-sid", "x", wait_timeout=5)
    assert code == 2


def test_rule_the_engine_knows_a_live_session_with_no_transcript(monkeypatch: Any) -> None:
    """The session manager asks the engine whether it knows an id before dispatching; a session
    just started was unknown until its first message. Only a full id is looked up live."""
    from claude_sessions import engine, live, sessions

    full = "d91e0fa9-8aac-45f8-b7bf-36fde8294d3c"
    monkeypatch.setattr(sessions, "resolve_sid", lambda sid: None)
    monkeypatch.setattr(live, "live_pid", lambda sid: 7 if sid == full else None)
    plugin = engine.ClaudeEngine()
    assert plugin.resolve(full) == full
    assert plugin.resolve("d91e0fa9") is None  # a prefix is not looked up live
