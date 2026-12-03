"""Codex transcripts, turns and dispatch — all offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from codex_sessions import engine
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
    monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
    monkeypatch.setattr(codex, "live_pid", lambda s: 4242)
    monkeypatch.setattr(
        codex, "send_live", lambda pid, msg: sent.update(pid=pid, msg=msg) or (True, "konsole")
    )
    monkeypatch.setattr(
        codex, "resume", lambda *a, **k: pytest.fail("a live Codex thread must not be resumed")
    )
    monkeypatch.setattr(codex, "last_turn", lambda path: ("done", "T0", "la anterior"))
    monkeypatch.setattr(
        codex, "wait_for_turn", lambda s, before, timeout: f"nueva (después de {before})"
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
    monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
    monkeypatch.setattr(codex, "live_pid", lambda s: 4242)
    monkeypatch.setattr(codex, "last_turn", lambda path: ("", "", ""))
    monkeypatch.setattr(codex, "send_live", lambda pid, msg: (False, "no route"))
    monkeypatch.setattr(codex, "resume", lambda *a, **k: pytest.fail("must not resume"))
    assert "No pude inyectar" in codex.dispatch("0a1b2c3d", "hola")[1]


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
    monkeypatch.setattr(codex, "resolve_session", lambda sid, pool=None: (session, None))
    monkeypatch.setattr(codex, "resume", lambda *a, **k: pytest.fail("a bare id must run nothing"))
    assert codex.dispatch("019ee964", "")[1] == "la última de codex"


def test_an_unknown_id_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codex, "load_sessions", list)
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
    # Any unique prefix used to resolve, so hex-shaped Spanish words dispatched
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
