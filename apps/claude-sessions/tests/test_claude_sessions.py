"""Claude transcripts and session ids — all offline."""

from __future__ import annotations

from pathlib import Path

import pytest

from claude_sessions import sessions as claude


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
