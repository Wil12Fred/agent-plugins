"""Dispatch policy, listing, archive and health, against fake engines."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_sessions import settings as settings_mod
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine


def make(*engines: FakeEngine, **kw: Any) -> Sessions:
    options = kw.pop("options", {})
    return Sessions(lambda: engines, settings_mod.load(options, {}), audience=lambda: "Chat", **kw)


class TestDispatch:
    def test_stop_and_close_words_act_on_the_process(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        sessions = make(engine)
        assert sessions.dispatch("abc12345 detener") == "⏹️ Interrupción enviada a abc12345 (ok)"
        assert sessions.dispatch("abc12345 Cerrar") == "🗙 Sesión abc12345 cerrada (ok)"
        assert engine.sent == [] and engine.acted == ["interrupt 7", "close 7"]

    def test_a_closed_session_cannot_be_stopped(self) -> None:
        engine = FakeEngine(sid="abc12345")
        assert "no está viva" in make(engine).dispatch("abc12345 stop")
        assert engine.acted == []

    @pytest.mark.parametrize(("word", "command"), [("compact", "/compact"), ("limpiar", "/clear")])
    def test_control_words_become_the_real_command(self, word: str, command: str) -> None:
        engine = FakeEngine(sid="abc12345")
        make(engine).dispatch(f"abc12345 {word}")
        assert engine.sent[0][1] == command

    def test_a_control_word_inside_a_sentence_is_an_instruction(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        make(engine).dispatch("abc12345 stop the server")
        assert engine.sent[0][1] == "stop the server" and engine.acted == []

    def test_control_words_are_configurable(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        make(engine, options={"stop_words": ["ALTO"]}).dispatch("abc12345 alto")
        assert engine.acted == ["interrupt 7"]

    def test_the_engine_that_knows_the_id_gets_the_instruction(self) -> None:
        first, second = FakeEngine("a"), FakeEngine("b", sid="019ee964-x")
        assert make(first, second).dispatch("019ee964 sigue") == "b: sigue"
        assert first.sent == []
        assert second.sent == [
            (
                "019ee964-x",
                "sigue",
                "\n\n(Responde de forma concisa en español para enviar por Chat.)",
            ),
        ]

    def test_the_reply_directive_names_who_reads_it_or_is_replaced(self) -> None:
        engine = FakeEngine(sid="abc12345")
        make(engine).dispatch("abc12345 x", audience="Elsewhere")
        assert "por Elsewhere." in engine.sent[0][2]
        make(engine, options={"reply_directive": "\n(brief)"}).dispatch("abc12345 x")
        assert engine.sent[1][2] == "\n(brief)"

    def test_an_id_nobody_knows_or_that_names_two_runs_nothing(self) -> None:
        engine = FakeEngine(sids=["abc12345-1", "abc12345-2"])
        assert make(engine).dispatch("ffff0000 sigue") == "No se encontró la sesión: 'ffff0000'"
        assert "No se encontró" in make(engine).dispatch("abc12345 sigue")
        assert engine.sent == []
        make(engine).dispatch("abc12345-1 sigue")  # control
        assert len(engine.sent) == 1

    def test_empty_text_is_rejected(self) -> None:
        assert "Uso" in make().dispatch("   ")


@pytest.mark.parametrize(
    ("prompt", "key", "body"),
    [
        ("Codi revisa esto", "codi", "revisa esto"),
        ("codi: arregla", "codi", "arregla"),
        ("  Codi   con espacios  ", "codi", "con espacios"),
        ("codi", "main", "codi"),  # the bare word is a question about it
        ("codify algo", "main", "codify algo"),
        ("revisa esto", "main", "revisa esto"),
    ],
)
def test_the_first_word_chooses_the_engine(prompt: str, key: str, body: str) -> None:
    chosen = make(FakeEngine("main"), FakeEngine("codi", wake_word="codi")).for_prompt(prompt)
    assert chosen is not None and (chosen[0].key, chosen[1]) == (key, body)


def test_without_any_engine_nothing_is_started() -> None:
    assert make().for_prompt("hola") is None and make().owner("abc12345") is None
    assert make().health() == {"live": 0}


ROWS = [
    {"sid": "a", "status": "idle", "pid": 1, "title": "migrar payments", "project": "/repo"},
    {"sid": "b", "status": "busy", "pid": None, "title": "revisar lessons", "project": "/repo"},
    {"sid": "c", "status": "idle", "pid": None, "title": "vieja", "name": "named"},
    {"sid": "d", "status": "idle", "pid": None, "title": "vieja"},
]


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({}, "abcd"),
        ({"live_only": True}, "a"),
        ({"active_only": True}, "abc"),
        ({"query": "PAYMENTS repo"}, "a"),
        ({"query": "payments lessons"}, ""),
        ({"engine": "other"}, ""),
    ],
)
def test_listing_filters(kw: dict[str, Any], expected: str) -> None:
    found = make(FakeEngine("agent", rows=ROWS)).list_all(**kw)
    assert "".join(r["sid"] for r in found) == expected


def test_health_is_of_whatever_is_installed() -> None:
    one, two = FakeEngine("one", rows=ROWS), FakeEngine("two")
    two.ok = False
    assert make(one, two).health() == {"one_ok": True, "two_ok": False, "live": 1}


def test_a_workers_own_session_is_never_archived() -> None:
    """Rule: its next launch resumes it. Control: another session archives."""
    sessions = make(
        FakeEngine(sids=["abc12345-x", "def67890-x"]),
        worker_of=lambda sid: "support" if sid == "abc12345-x" else None,
    )
    assert "es la sesión del worker `support`" in sessions.archive("abc12345")
    assert sessions.archive("def67890") == "archivada"
    assert "No se encontró" in sessions.archive("ffff0000")


def test_a_new_session_uses_the_configuration_unless_told(tmp_path: Path) -> None:
    engine = FakeEngine()
    sessions = make(engine, options={"new_session_cwd": str(tmp_path), "new_session_terminal": "t"})
    sessions.start(engine, "hola")
    sessions.start(engine, "hola", model="big", terminal="none", cwd=Path("/w"))
    assert engine.started == [
        {"cwd": tmp_path, "model": "", "terminal": "t"},
        {"cwd": Path("/w"), "model": "big", "terminal": "none"},
    ]
