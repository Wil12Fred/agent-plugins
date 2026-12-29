"""Codex transcripts, turns and dispatch — all offline."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from codex_sessions import drive, engine, processes, transcripts
from codex_sessions import sessions as codex


def test_live_codex_session_is_typed_into_not_resumed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a Codex thread open in a terminal is locked by that client, and
    `codex exec resume` on it fails with "thread-store conflict"
    (2026-12-02). A live thread gets the instruction typed into its terminal."""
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
    monkeypatch.setattr(drive, "find_session", lambda sid: session)
    monkeypatch.setattr(drive, "live_pid", lambda s: 4242)
    monkeypatch.setattr(
        drive, "send_live", lambda pid, msg: sent.update(pid=pid, msg=msg) or (True, "konsole")
    )
    monkeypatch.setattr(
        drive, "resume", lambda *a, **k: pytest.fail("a live Codex thread must not be resumed")
    )
    monkeypatch.setattr(drive, "last_turn", lambda path: ("done", "T0", "la anterior"))
    monkeypatch.setattr(
        drive, "wait_for_answer", lambda s, before, timeout: f"nueva (después de {before})"
    )
    assert codex.dispatch("0a1b2c3d", "pon un modal")[1] == "nueva (después de T0)"
    assert sent == {"pid": 4242, "msg": "pon un modal"}


def test_live_codex_session_without_an_injection_route_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    monkeypatch.setattr(drive, "find_session", lambda sid: session)
    monkeypatch.setattr(drive, "live_pid", lambda s: 4242)
    monkeypatch.setattr(drive, "last_turn", lambda path: ("", "", ""))
    monkeypatch.setattr(drive, "send_live", lambda pid, msg: (False, "no route"))
    monkeypatch.setattr(drive, "resume", lambda *a, **k: pytest.fail("must not resume"))
    assert "Could not type" in codex.dispatch("0a1b2c3d", "hola")[1]


def test_bare_id_on_codex_returns_the_last_response_without_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    monkeypatch.setattr(drive, "find_session", lambda sid: session)
    monkeypatch.setattr(drive, "resume", lambda *a, **k: pytest.fail("a bare id must run nothing"))
    assert codex.dispatch("019ee964", "")[1] == "la última de codex"


def test_an_unknown_id_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcripts, "load_sessions", list)
    assert codex.dispatch("0a1b2c3d", "hola")[0] == 2
    assert engine.ENGINE.resolve("0a1b2c3d") is None


@pytest.mark.parametrize(
    ("screen", "waiting"),
    [
        ("› hola\n› [Pasted Content 1017 chars][Image #1]\n", True),
        ("› pon un modal en learn\n", True),
        ("› [Pasted Content 9 chars]\n• Working\n› Ask Codex to do anything\n", False),
        ("> another program's prompt\n", False),
        ("", False),
    ],
)
def test_only_a_prompt_still_in_the_composer_counts_as_unsent(screen: str, waiting: bool) -> None:
    """Rule: the LAST `›` line is the live composer; earlier ones are past prompts."""
    assert codex.unsent(screen, "pon un modal en learn") is waiting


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


# --- the misdispatch incident, both halves ----------------------------------
def test_an_ordinary_word_is_not_a_session_id() -> None:
    # Any unique prefix used to resolve, so hex-shaped words dispatched
    # the rest of a thread into whatever session they happened to hit.
    for word in ("de", "cafe", "bed", "dada", "Continuamos", "add", "face"):
        assert not codex.SID_TOKEN_RE.match(word.lower()), word

    for real in ("019fd23b", "41b21910-dbdc-42ec", "b9a814e1"):
        assert codex.SID_TOKEN_RE.match(real), real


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
    """Rule: Codex's first progress note ("Voy a empezar por…") was passed
    on as the answer while it kept working (2026-12-02). Only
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
        monkeypatch.setattr(drive.time, "sleep", lambda s: None)
        clock = iter(range(0, 10_000, 100))
        monkeypatch.setattr(drive.time, "time", lambda: next(clock))
        out = codex.wait_for_turn(session, "T1", timeout=300)
        assert "still working" in out and "vieja" not in out

    def test_wait_returns_the_new_final_answer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _transcript(
            tmp_path, ("T1", "task_complete", "vieja"), ("T5", "task_complete", "nueva")
        )
        session = codex.CodexSession("0a1b2c3d-x", path, "/tmp", None, None, None, "", "", 0.0)
        monkeypatch.setattr(drive.time, "sleep", lambda s: None)
        assert codex.wait_for_turn(session, "T1", timeout=60) == "nueva"


def _at(sid: str, when: float, cwd: str = "/tmp") -> codex.CodexSession:
    stamp = datetime.fromtimestamp(when, UTC).isoformat()
    return codex.CodexSession(sid, Path("/x"), cwd, stamp, None, None, "", "", 0.0)


class TestMatchClients:
    """Rule: only a read-write rollout held by a process makes its thread open."""

    T = 1_000_000.0

    @pytest.fixture(autouse=True)
    def _home(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("CODEX_HOME", str(tmp_path))
        monkeypatch.setattr(processes, "_rollouts", lambda pid: {})

    def test_one_session_one_client(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(processes, "_rollouts", lambda pid: {"a": 1.0})
        found = codex.match_clients([_at("a", self.T + 3)], [(1, "/tmp", self.T)])
        assert found == {"a": 1}

    def test_distant_clients_are_told_apart(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            processes, "_rollouts", lambda pid: {"a": 1.0} if pid == 1 else {"b": 1.0}
        )
        sessions = [_at("a", self.T + 3), _at("b", self.T + 603)]
        clients = [(1, "/tmp", self.T), (2, "/tmp", self.T + 600)]
        assert codex.match_clients(sessions, clients) == {"a": 1, "b": 2}

    def test_two_clients_that_could_be_either_session_are_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(processes, "_rollouts", lambda pid: {"a": 1.0, "b": 1.0})
        sessions = [_at("a", self.T + 3), _at("b", self.T + 63)]
        clients = [(1, "/tmp", self.T), (2, "/tmp", self.T + 60)]
        found = codex.match_clients(sessions, clients)
        assert found.get("b") is None and found.get("a") != 2

    def test_a_closed_session_is_not_the_next_client_opened(self) -> None:
        assert codex.match_clients([_at("old", self.T - 30)], [(2, "/tmp", self.T)]) == {}

    def test_another_directory_never_matches(self) -> None:
        assert codex.match_clients([_at("a", self.T, "/usr")], [(1, "/tmp", self.T)]) == {}


def test_a_transcript_is_parsed_again_only_when_it_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "a.jsonl"
    path.write_text("1")
    calls: list[Path] = []
    monkeypatch.setattr(transcripts, "scan_session", lambda p: calls.append(p))
    transcripts._parsed(path)
    transcripts._parsed(path)
    assert len(calls) == 1
    path.write_text("22")
    transcripts._parsed(path)
    assert len(calls) == 2


def test_a_live_thread_is_not_archived(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sid = "019ee964-0000-7000-8000-000000000001"
    ran: list[list[str]] = []
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(drive, "_execute", lambda c, *_: ran.append(c) or (0, "", ""))
    monkeypatch.setattr(engine.ENGINE, "live_pid", lambda sid: 7)
    assert "still open" in engine.ENGINE.archive(sid) and ran == []
    monkeypatch.setattr(engine.ENGINE, "live_pid", lambda sid: None)
    assert "archived (" in engine.ENGINE.archive(sid) and ran == [["codex", "archive", sid]]


def _switch_session() -> codex.CodexSession:
    return codex.CodexSession(
        sid="019ee964-0000-0000-0000-000000000001",
        path=Path("/tmp/session.jsonl"),
        cwd="/tmp/project",
        started_at=None,
        model=None,
        originator=None,
        first_user="hola",
        last_response="listo",
        mtime=0.0,
    )


def test_switch_open_types_model_and_effort_as_one_codex_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: changing an open Codex session is `/model`, so model and effort reach that client
    together. Control: the terminal receives no command while a turn is running."""
    session = _switch_session()
    sent: dict[str, object] = {}
    monkeypatch.setattr(engine.sessions, "resolve_session", lambda sid: (session, None))
    monkeypatch.setattr(engine.processes, "live_pid", lambda found: 4242)
    monkeypatch.setattr(engine.processes, "held_pid", lambda found: 4242)
    monkeypatch.setattr(engine.activity, "activity", lambda sid: {"running": False})
    monkeypatch.setattr(
        engine.choices,
        "available",
        lambda cwd: {"models": [{"id": "local/model", "efforts": ["high"]}]},
    )
    monkeypatch.setattr(
        engine.drive,
        "send_live",
        lambda pid, command: sent.update(pid=pid, command=command) or (True, "terminal"),
    )

    assert engine.ENGINE.switch_open(session.sid, "local/model", "high") == (
        True,
        "Set model to local/model with high effort.",
    )
    assert sent == {"pid": 4242, "command": "/model local/model --reasoning=high"}


def test_switch_open_refuses_busy_and_nonterminal_codex_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: a model switch never types over a turn or into `codex exec`, which has no terminal.
    Failure: sending to either would make the API report a successful switch that did not happen."""
    session = _switch_session()
    monkeypatch.setattr(engine.sessions, "resolve_session", lambda sid: (session, None))
    monkeypatch.setattr(engine.processes, "live_pid", lambda found: 4242)
    monkeypatch.setattr(engine.activity, "activity", lambda sid: {"running": True})
    monkeypatch.setattr(engine.drive, "send_live", lambda *args: pytest.fail("must not type"))
    assert engine.ENGINE.switch_open(session.sid, "local/model", "high")[0] is False

    monkeypatch.setattr(engine.processes, "live_pid", lambda found: None)
    monkeypatch.setattr(engine.processes, "held_pid", lambda found: 4242)
    assert engine.ENGINE.switch_open(session.sid, "local/model", "high")[0] is False


def test_switch_open_validates_catalog_models_and_efforts_including_local_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: only models and efforts Codex reports for this installation may be typed; a listed
    local model is allowed, while an unknown model or effort is refused before the terminal."""
    session = _switch_session()
    monkeypatch.setattr(engine.sessions, "resolve_session", lambda sid: (session, None))
    monkeypatch.setattr(engine.processes, "live_pid", lambda found: 4242)
    monkeypatch.setattr(engine.activity, "activity", lambda sid: {"running": False})
    monkeypatch.setattr(
        engine.choices,
        "available",
        lambda cwd: {"models": [{"id": "local/model", "efforts": ["high"]}]},
    )
    monkeypatch.setattr(engine.drive, "send_live", lambda *args: pytest.fail("must not type"))
    assert not engine.ENGINE.switch_open(session.sid, "missing", "high")[0]
    assert not engine.ENGINE.switch_open(session.sid, "local/model", "low")[0]


def test_a_subagents_transcript_is_its_own_and_says_its_tokens(tmp_path: Path) -> None:
    """Failure: it begins with its own description and then its parent's, and the last one won: one
    session was listed sixteen times, and its subagents never."""
    own, parent = "019ee964-0000-7000-8000-00000000000a", "019ee964-0000-7000-8000-00000000000b"
    usage = {"last_token_usage": {"total_tokens": 900}, "model_context_window": 258400}

    def said(role: str, text: str) -> dict[str, object]:
        return {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}

    rows = [
        ("session_meta", {"id": own, "parent_thread_id": parent}),
        ("session_meta", {"id": parent}),
        ("response_item", said("user", "<environment_context>x</environment_context>")),
        ("response_item", said("user", "revisa esto")),
        ("response_item", said("assistant", "revisado")),
        ("event_msg", {"type": "token_count", "info": usage}),
        ("event_msg", {"type": "token_count", "info": None}),
    ]
    path = tmp_path / f"rollout-{own}.jsonl"
    path.write_text("\n".join(json.dumps({"type": k, "payload": v}) for k, v in rows))
    found = transcripts.parse_session(path)
    assert found is not None and (found.sid, found.parent) == (own, parent)
    assert (found.context_tokens, found.context_window) == (900, 258400)
    history = [(m["role"], m["content"]) for m in transcripts.history(path)]
    assert history == [("user", "revisa esto"), ("assistant", "revisado")]
