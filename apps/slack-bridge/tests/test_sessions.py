"""Dispatch policy, session listing and Codex transcript parsing — all offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from slackbridge import claude, codex, sessions


class TestDispatchPolicy:
    def test_stop_word_interrupts_instead_of_instructing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sessions, "stop", lambda sid: f"stopped {sid}")
        monkeypatch.setattr(
            claude, "dispatch", lambda *a, **k: pytest.fail("must not dispatch a control word")
        )
        assert sessions.dispatch("abc123 detener") == "stopped abc123"

    def test_close_word_terminates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sessions, "close", lambda sid: f"closed {sid}")
        assert sessions.dispatch("abc123 cerrar") == "closed abc123"

    def test_compact_word_injects_the_tui_command(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, str] = {}

        def fake_dispatch(sid: str, instruction: str, **_: object) -> tuple[int, str]:
            seen["sid"], seen["instruction"] = sid, instruction
            return 0, "ok"

        monkeypatch.setattr(claude, "dispatch", fake_dispatch)
        assert sessions.dispatch("abc123 compact") == "ok"
        assert seen["instruction"] == sessions.COMPACT_CMD

    def test_clear_word_injects_the_tui_command(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, str] = {}

        def fake_dispatch(sid: str, instruction: str, **_: object) -> tuple[int, str]:
            seen["sid"], seen["instruction"] = sid, instruction
            return 0, "ok"

        monkeypatch.setattr(claude, "dispatch", fake_dispatch)
        assert sessions.dispatch("abc123 clear") == "ok"
        assert seen["instruction"] == sessions.CLEAR_CMD

    def test_unknown_claude_id_falls_back_to_codex(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(claude, "dispatch", lambda *a, **k: (2, "no encontrada"))
        session = codex.CodexSession(
            sid="019ee964-0000-0000-0000-000000000000",
            path=Path("/tmp/x.jsonl"),
            cwd=None,
            started_at=None,
            model="gpt",
            originator=None,
            first_user="hola",
            last_response="la última de codex",
            mtime=0.0,
        )
        monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
        monkeypatch.setattr(codex, "resume", lambda *a, **k: (0, "respuesta codex"))
        assert sessions.dispatch("019ee964 sigue") == "respuesta codex"

    def test_live_codex_session_is_typed_into_not_resumed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rule: a Codex thread open in a terminal is locked by that client, and
        `codex exec resume` on it fails with "thread-store conflict"
        (2026-12-02). A live thread gets the instruction typed into its terminal."""
        monkeypatch.setattr(claude, "dispatch", lambda *a, **k: (2, "no encontrada"))
        session = codex.CodexSession(
            sid="0a1b2c3d-0000-0000-0000-000000000000",
            path=Path("/tmp/x.jsonl"),
            cwd="/tmp",
            started_at=None,
            model=None,
            originator=None,
            first_user="hola",
            last_response="la anterior",
            mtime=0.0,
        )
        sent: dict[str, object] = {}
        monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
        monkeypatch.setattr(codex, "live_pid", lambda s: 4242)
        monkeypatch.setattr(
            claude, "send_live", lambda pid, msg: sent.update(pid=pid, msg=msg) or (True, "konsole")
        )
        monkeypatch.setattr(
            codex, "resume", lambda *a, **k: pytest.fail("a live Codex thread must not be resumed")
        )
        monkeypatch.setattr(codex, "last_turn", lambda path: ("done", "T0", "la anterior"))
        monkeypatch.setattr(
            codex, "wait_for_turn", lambda s, before, timeout: f"nueva (después de {before})"
        )
        assert sessions.dispatch("0a1b2c3d pon un modal") == "nueva (después de T0)"
        assert sent == {"pid": 4242, "msg": "pon un modal"}

    def test_live_codex_session_without_an_injection_route_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(claude, "dispatch", lambda *a, **k: (2, "no encontrada"))
        session = codex.CodexSession(
            sid="0a1b2c3d-0000-0000-0000-000000000000",
            path=Path("/tmp/x.jsonl"),
            cwd="/tmp",
            started_at=None,
            model=None,
            originator=None,
            first_user="hola",
            last_response="",
            mtime=0.0,
        )
        monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
        monkeypatch.setattr(codex, "live_pid", lambda s: 4242)
        monkeypatch.setattr(codex, "last_turn", lambda path: ("", "", ""))
        monkeypatch.setattr(claude, "send_live", lambda pid, msg: (False, "no route"))
        monkeypatch.setattr(codex, "resume", lambda *a, **k: pytest.fail("must not resume"))
        assert "No pude inyectar" in sessions.dispatch("0a1b2c3d hola")

    def test_bare_id_on_codex_returns_the_last_response_without_running(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(claude, "dispatch", lambda *a, **k: (2, "no encontrada"))
        session = codex.CodexSession(
            sid="019ee964-0000-0000-0000-000000000000",
            path=Path("/tmp/x.jsonl"),
            cwd=None,
            started_at=None,
            model=None,
            originator=None,
            first_user="hola",
            last_response="la última de codex",
            mtime=0.0,
        )
        monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
        monkeypatch.setattr(
            codex, "resume", lambda *a, **k: pytest.fail("a bare id must run nothing")
        )
        assert sessions.dispatch("019ee964") == "la última de codex"

    def test_empty_text_is_rejected(self) -> None:
        assert "Uso" in sessions.dispatch("   ")


class TestListing:
    def test_live_only_drops_rows_without_a_pid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rows = [
            {
                "engine": "claude",
                "sid": "a",
                "short": "a",
                "status": "busy",
                "pid": 111,
                "title": "vivo",
                "project": "/p",
                "started": "01-01 10:00",
            },
            {
                "engine": "claude",
                "sid": "b",
                "short": "b",
                "status": "idle",
                "pid": None,
                "title": "cerrado",
                "project": "",
                "started": "01-01 09:00",
            },
        ]
        monkeypatch.setattr(claude, "list_sessions", lambda **_: rows)
        monkeypatch.setattr(codex, "list_sessions", lambda **_: [])
        assert [r["sid"] for r in sessions.list_all(live_only=True)] == ["a"]

    def test_query_filters_on_title_and_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rows = [
            {
                "engine": "claude",
                "sid": "aaa",
                "short": "aaa",
                "status": "idle",
                "pid": None,
                "title": "migrar payments",
                "project": "/repo",
                "started": "",
            },
            {
                "engine": "codex",
                "sid": "bbb",
                "short": "bbb",
                "status": "idle",
                "pid": None,
                "title": "revisar lessons",
                "project": "/repo",
                "started": "",
            },
        ]
        monkeypatch.setattr(claude, "list_sessions", lambda **_: rows)
        monkeypatch.setattr(codex, "list_sessions", lambda **_: [])
        assert [r["sid"] for r in sessions.list_all(query="payments")] == ["aaa"]

    def test_codex_without_a_client_is_excluded_from_the_live_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A Codex transcript without a matching client process is not live."""
        monkeypatch.setattr(claude, "list_sessions", lambda **_: [])
        monkeypatch.setattr(codex, "list_sessions", lambda **_: [{"sid": "codex", "pid": None}])
        assert sessions.list_all(live_only=True) == []

    def test_codex_is_included_in_the_recorded_session_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = {"engine": "codex", "sid": "codex-1", "pid": None}
        monkeypatch.setattr(claude, "list_sessions", lambda **_: [])
        monkeypatch.setattr(codex, "list_sessions", lambda **_: [row])
        assert sessions.list_all() == [row]

    def test_active_view_keeps_recent_codex_and_drops_idle_codex(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rows = [
            {"engine": "codex", "sid": "busy", "status": "busy", "pid": None},
            {"engine": "codex", "sid": "idle", "status": "idle", "pid": None},
        ]
        monkeypatch.setattr(claude, "list_sessions", lambda **_: [])
        monkeypatch.setattr(codex, "list_sessions", lambda **_: rows)
        assert [r["sid"] for r in sessions.list_all(active_only=True)] == ["busy"]


class TestCodexTranscript:
    def _write(self, path: Path, records: list[dict[str, object]]) -> Path:
        target = path / "rollout-2026-01-01T00-00-00-019ee964-1111-2222-3333-444455556666.jsonl"
        target.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
        return target

    def test_skips_injected_context_when_picking_the_title(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            [
                {
                    "type": "session_meta",
                    "payload": {
                        "id": "019ee964-1111-2222-3333-444455556666",
                        "cwd": "/repo",
                        "model": "gpt-5",
                    },
                },
                {
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "<environment_context>ruido"},
                },
                {
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "arregla el bug de pagos"},
                },
                {"type": "event_msg", "payload": {"type": "agent_message", "message": "listo"}},
            ],
        )
        session = codex.parse_session(path)
        assert session is not None
        assert session.first_user == "arregla el bug de pagos"
        assert session.last_response == "listo"
        assert session.cwd == "/repo"

    def test_reads_response_item_records_too(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            [
                {
                    "type": "response_item",
                    "payload": {"type": "message", "role": "user", "content": [{"text": "hola"}]},
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"text": "respuesta final"}],
                    },
                },
            ],
        )
        session = codex.parse_session(path)
        assert session is not None
        assert session.sid == "019ee964-1111-2222-3333-444455556666"  # recovered from the filename
        assert session.last_response == "respuesta final"

    def test_task_complete_wins_over_an_earlier_agent_message(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            [
                {"type": "event_msg", "payload": {"type": "agent_message", "message": "parcial"}},
                {
                    "type": "event_msg",
                    "payload": {"type": "task_complete", "last_agent_message": "final"},
                },
            ],
        )
        session = codex.parse_session(path)
        assert session is not None
        assert session.last_response == "final"

    def test_ambiguous_prefix_is_refused(self) -> None:
        pool = [
            codex.CodexSession("019ee9641", Path("/a"), None, None, None, None, "", "", 0.0),
            codex.CodexSession("019ee9642", Path("/b"), None, None, None, None, "", "", 0.0),
        ]
        session, error = codex.resolve_session("019ee964", pool)
        assert session is None
        assert error is not None and "ambiguous" in error


class TestClaudeTranscript:
    def test_encode_project_matches_claudes_folder_naming(self) -> None:
        assert claude.encode_project(Path("/home/w/Projects/Demo")) == "-home-w-Projects-Demo"

    def test_classify_issue_recognises_a_dead_login(self) -> None:
        message = claude.classify_issue("Please run /login to continue")
        assert message is not None and "re-login" in message

    def test_classify_issue_explains_no_conversation_found(self) -> None:
        message = claude.classify_issue("Error: No conversation found with session ID abc")
        assert message is not None and "abierta/viva" in message

    def test_classify_issue_returns_none_for_ordinary_output(self) -> None:
        assert claude.classify_issue("todo bien, tests en verde") is None


class TestSessionTokenScanning:
    """Only id-shaped tokens may resolve to a session.

    Legacy defect (``list.py::_first_session_token``): any token that prefix-matched a
    transcript filename counted, and the lookup globs ``<token>*.jsonl``. A one-letter word
    like "a" therefore matched an arbitrary session, so an ordinary Slack sentence could be
    dispatched somewhere random. Reproduced live on 2026-08-06.
    """

    @pytest.fixture
    def projects(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        project = tmp_path / "-home-w-repo"
        project.mkdir()
        (project / "abc12345-1111-2222-3333-444455556666.jsonl").write_text("{}", encoding="utf-8")
        monkeypatch.setattr(claude, "PROJECTS", tmp_path)
        return tmp_path

    def test_prose_never_resolves_to_a_session(self, projects: Path) -> None:
        assert claude.first_session_token("Continuamos con la revisión de esto") is None

    def test_short_prefix_is_refused(self, projects: Path) -> None:
        assert claude.first_session_token("a arregla el bug") is None

    def test_eight_hex_chars_resolve(self, projects: Path) -> None:
        assert claude.first_session_token("abc12345 sigue") == "abc12345"

    def test_markdown_wrapped_id_resolves(self, projects: Path) -> None:
        assert claude.first_session_token("mira `abc12345`, sigue") == "abc12345"

    def test_full_uuid_resolves(self, projects: Path) -> None:
        full = "abc12345-1111-2222-3333-444455556666"
        assert claude.first_session_token(f"{full} sigue") == full


# --- the misdispatch incident, both halves ----------------------------------
def test_an_ordinary_word_is_not_a_session_id() -> None:
    from slackbridge.codex import SID_TOKEN_RE

    # Any unique prefix used to resolve, so hex-shaped Spanish words dispatched
    # the rest of a thread into whatever session they happened to hit.
    for word in ("de", "cafe", "bed", "dada", "Continuamos", "add", "face"):
        assert not SID_TOKEN_RE.match(word.lower()), word

    for real in ("019fd23b", "41b21910-dbdc-42ec", "b9a814e1"):
        assert SID_TOKEN_RE.match(real), real


def test_konsole_refusing_sendtext_is_reported_not_claimed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: Konsole 26.08 refuses sendText unless its security-sensitive D-Bus API is on.
    send_live used to ignore the exit code, report success, and the dispatcher waited out
    its whole timeout for an answer to a message that never arrived (2026-12-02)."""
    import subprocess

    monkeypatch.setattr(claude, "_ancestors", lambda pid: [pid])
    monkeypatch.setattr(claude, "_tmux_target", lambda family: None)
    monkeypatch.setattr(
        claude, "_konsole_session", lambda family: ("qdbus6", "org.kde.konsole-1", "/Sessions/2")
    )
    calls: list[list[str]] = []

    def refused(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(
            cmd,
            1,
            "",
            "Error: org.freedesktop.DBus.Error.AccessDenied\n"
            "Security sensitive DBus API is disabled in the settings.\n",
        )

    monkeypatch.setattr(claude.subprocess, "run", refused)
    ok, info = claude.send_live(4242, "hola")
    assert not ok
    assert "Security sensitive DBus API is disabled" in info
    assert len(calls) == 1  # no Enter is sent after a refused text


def test_enter_waits_for_the_typed_text_to_settle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: Codex turns a fast burst of typed text into `[Pasted Content N chars]` and
    swallows an Enter that arrives while it is processing it; the prompt was left unsent
    (2026-12-02). Enter is pressed only after a pause that grows with length."""
    import subprocess

    monkeypatch.setattr(claude, "_ancestors", lambda pid: [pid])
    monkeypatch.setattr(claude, "_tmux_target", lambda family: None)
    monkeypatch.setattr(
        claude, "_konsole_session", lambda family: ("qdbus6", "org.kde.konsole-1", "/Sessions/2")
    )
    events: list[str] = []
    monkeypatch.setattr(
        claude.subprocess,
        "run",
        lambda cmd, **_: (
            events.append(f"send:{cmd[-1][:5]}") or subprocess.CompletedProcess(cmd, 0, "", "")
        ),
    )
    monkeypatch.setattr(claude.time, "sleep", lambda s: events.append(f"sleep:{s:.1f}"))
    ok, _ = claude.send_live(4242, "x" * 1000)
    assert ok
    # text, settle, Enter, then one look at the screen (nothing pending: done)
    assert events == ["send:xxxxx", "sleep:1.8", "send:\r", "sleep:1.5", "send:false"]
    assert claude.submit_settle("x" * 100_000) == claude.SUBMIT_SETTLE_MAX


def _konsole_with_screen(monkeypatch: pytest.MonkeyPatch, screens: list[str]) -> list[str]:
    """send_live against a fake Konsole whose composer reads ``screens`` in turn."""
    import subprocess

    monkeypatch.setattr(claude, "_ancestors", lambda pid: [pid])
    monkeypatch.setattr(claude, "_tmux_target", lambda family: None)
    monkeypatch.setattr(
        claude, "_konsole_session", lambda family: ("qdbus6", "org.kde.konsole-1", "/Sessions/2")
    )
    monkeypatch.setattr(claude.time, "sleep", lambda s: None)
    enters: list[str] = []

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if cmd[-2:] == ["org.kde.konsole.Session.getAllDisplayedText", "false"]:
            return subprocess.CompletedProcess(cmd, 0, screens.pop(0) if screens else "", "")
        if cmd[-1] == "\r":
            enters.append("enter")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(claude.subprocess, "run", run)
    return enters


def test_a_swallowed_enter_is_pressed_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: with an image path in the paste Codex dropped the Enter and the prompt sat in
    the composer as "[Pasted Content 1017 chars][Image #1]" (2026-12-02)."""
    stuck = "› hola\n› [Pasted Content 1017 chars][Image #1]\n"
    sent = "› [Pasted Content 1017 chars][Image #1]\n• Working\n› Ask Codex to do anything\n"
    enters = _konsole_with_screen(monkeypatch, [stuck, sent])
    ok, _ = claude.send_live(4242, "x" * 1000)
    assert ok and enters == ["enter", "enter"]


def test_a_prompt_that_never_leaves_the_composer_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stuck = "› [Pasted Content 1017 chars]\n"
    _konsole_with_screen(monkeypatch, [stuck] * 10)
    ok, info = claude.send_live(4242, "x" * 1000)
    assert not ok and "sin enviarse" in info


def test_a_non_codex_screen_is_never_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    enters = _konsole_with_screen(monkeypatch, ["> claude prompt\n"] * 10)
    ok, _ = claude.send_live(4242, "hola")
    assert ok and enters == ["enter"]


def _transcript(tmp_path: Path, *events: tuple[str, str, str]) -> Path:
    path = tmp_path / "rollout.jsonl"
    lines = [json.dumps({"type": "session_meta", "payload": {"id": "x"}})]
    for stamp, kind, text in events:
        payload: dict[str, str] = {"type": kind}
        if kind == "task_complete":
            payload["last_agent_message"] = text
        lines.append(json.dumps({"timestamp": stamp, "type": "event_msg", "payload": payload}))
        if kind == "agent_message":
            lines[-1] = json.dumps(
                {"timestamp": stamp, "type": "event_msg", "payload": {**payload, "message": text}}
            )
    path.write_text("\n".join(lines) + "\n")
    return path


class TestCodexTurn:
    """Rule: Codex's first progress note ("Voy a empezar por…") was posted to
    Slack as the answer while it kept working (2026-12-02). Only
    `task_complete` ends a turn."""

    def test_a_started_turn_with_progress_notes_is_still_running(self, tmp_path: Path) -> None:
        path = _transcript(
            tmp_path,
            ("T1", "task_complete", "vieja"),
            ("T2", "task_started", ""),
            ("T3", "agent_message", "Usaré el flujo…"),
        )
        assert codex.last_turn(path)[:2] == ("running", "T2")

    def test_the_final_answer_comes_from_task_complete(self, tmp_path: Path) -> None:
        path = _transcript(tmp_path, ("T2", "task_started", ""), ("T4", "task_complete", "Listo"))
        assert codex.last_turn(path) == ("done", "T4", "Listo")

    def test_wait_ignores_the_turn_that_was_already_done(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _transcript(tmp_path, ("T1", "task_complete", "vieja"))
        session = codex.CodexSession("0a1b2c3d-x", path, "/tmp", None, None, None, "", "", 0.0)
        monkeypatch.setattr(codex.time, "sleep", lambda s: None)
        clock = iter(range(0, 10_000, 100))
        monkeypatch.setattr(codex.time, "time", lambda: next(clock))
        out = codex.wait_for_turn(session, "T1", timeout=300)
        assert "sigue trabajando" in out and "vieja" not in out

    def test_wait_returns_the_new_final_answer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _transcript(
            tmp_path, ("T1", "task_complete", "vieja"), ("T5", "task_complete", "nueva")
        )
        session = codex.CodexSession("0a1b2c3d-x", path, "/tmp", None, None, None, "", "", 0.0)
        monkeypatch.setattr(codex.time, "sleep", lambda s: None)
        assert codex.wait_for_turn(session, "T1", timeout=60) == "nueva"
