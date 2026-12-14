"""What a Codex session started from here inherits."""

from __future__ import annotations

from pathlib import Path

import pytest

from codex_sessions import drive, runtime, structured


def test_codex_is_not_given_the_projects_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: a session gets no credential of the project's `.env`; Codex's own settings stay."""
    file = tmp_path / ".env"
    file.write_text("ADMIN_PASSWORD=x1\nOPENAI_API_KEY=x2\n")
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(file))
    monkeypatch.setenv("ADMIN_PASSWORD", "loaded")
    monkeypatch.setenv("OPENAI_API_KEY", "loaded")
    for given in (structured.environment(), drive._environment()):
        assert "ADMIN_PASSWORD" not in given and "PATH" in given and "OPENAI_API_KEY" in given
    private = runtime.tmux_ops().private
    assert private("ADMIN_PASSWORD") and not private("OPENAI_API_KEY")
