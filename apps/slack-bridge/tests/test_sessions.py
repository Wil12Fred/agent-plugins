"""Dispatch policy and session listing, against fake engines."""

from __future__ import annotations

import pytest
from conftest import FakeEngine, install

from slackbridge import sessions


class TestDispatchPolicy:
    def test_stop_and_close_words_act_on_the_process(self, monkeypatch: pytest.MonkeyPatch) -> None:
        engine = FakeEngine("claude", sid="abc12345", pid=7)
        install(monkeypatch, engine)
        assert "Interrupción" in sessions.dispatch("abc12345 detener")
        assert "cerrada" in sessions.dispatch("abc12345 cerrar")
        assert engine.sent == [] and engine.acted == ["interrupt 7", "close 7"]

    @pytest.mark.parametrize(("word", "command"), [("compact", "/compact"), ("limpiar", "/clear")])
    def test_control_words_become_the_tui_command(
        self, monkeypatch: pytest.MonkeyPatch, word: str, command: str
    ) -> None:
        engine = FakeEngine("claude", sid="abc12345")
        install(monkeypatch, engine)
        sessions.dispatch(f"abc12345 {word}")
        assert engine.sent[0][1] == command

    def test_the_engine_that_knows_the_id_gets_the_instruction(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = FakeEngine("claude"), FakeEngine("codex", sid="019ee964-x")
        install(monkeypatch, first, second)
        assert sessions.dispatch("019ee964 sigue") == "codex: sigue"
        assert first.sent == [] and second.sent[0][0] == "019ee964-x"
        assert second.sent[0][2] == sessions.REPLY_DIRECTIVE

    def test_an_id_nobody_knows_runs_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        engine = FakeEngine("claude", sid="abc12345")
        install(monkeypatch, engine)
        assert "No se encontró" in sessions.dispatch("ffff0000 sigue")
        assert engine.sent == []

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
        install(monkeypatch, FakeEngine("claude", rows=rows), FakeEngine("codex", rows=[]))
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
        install(monkeypatch, FakeEngine("claude", rows=rows), FakeEngine("codex", rows=[]))
        assert [r["sid"] for r in sessions.list_all(query="payments")] == ["aaa"]

    def test_codex_without_a_client_is_excluded_from_the_live_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A Codex transcript without a matching client process is not live."""
        install(
            monkeypatch,
            FakeEngine("claude", rows=[]),
            FakeEngine("codex", rows=[{"sid": "codex", "pid": None}]),
        )
        assert sessions.list_all(live_only=True) == []

    def test_codex_is_included_in_the_recorded_session_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = {"engine": "codex", "sid": "codex-1", "pid": None}
        install(monkeypatch, FakeEngine("claude", rows=[]), FakeEngine("codex", rows=[row]))
        assert sessions.list_all() == [row]

    def test_active_view_keeps_recent_codex_and_drops_idle_codex(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rows = [
            {"engine": "codex", "sid": "busy", "status": "busy", "pid": None},
            {"engine": "codex", "sid": "idle", "status": "idle", "pid": None},
        ]
        install(monkeypatch, FakeEngine("claude", rows=[]), FakeEngine("codex", rows=rows))
        assert [r["sid"] for r in sessions.list_all(active_only=True)] == ["busy"]
