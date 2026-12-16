"""Which skills a session in a folder can be asked for by name."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from claude_sessions import choices, delivery, paths, skills


def _skill(folder: Path, name: str, extra: str = "") -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\ndescription: about {name}\n{extra}---\n")


def test_the_persons_the_projects_and_those_of_the_plugins_that_are_on(tmp_path: Path) -> None:
    """Rule: a plugin that is off in the project is not offered, though it is installed: calling
    it would be answered as an unknown command."""
    home = paths.CLAUDE_HOME
    repo, inner = tmp_path / "repo", tmp_path / "repo" / "src"
    inner.mkdir(parents=True)
    (repo / ".git").mkdir()
    _skill(home / "skills", "mine")
    _skill(home / "skills", "hidden", "user-invocable: false\n")
    _skill(repo / ".claude" / "skills", "ours")
    on, off = tmp_path / "on", tmp_path / "off"
    _skill(on / "skills", "deploy")
    _skill(off / "skills", "other")
    (home / "plugins").mkdir(parents=True, exist_ok=True)
    (home / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "ops@market": [{"installPath": str(on)}],
                    "more@market": [{"installPath": str(off)}],
                    "there@market": [{"installPath": str(off), "projectPath": "/elsewhere"}],
                }
            }
        )
    )
    everywhere = {"enabledPlugins": {"ops@market": False, "there@market": True}}
    (home / "settings.json").write_text(json.dumps(everywhere))
    (repo / ".claude" / "settings.local.json").write_text(
        '{"enabledPlugins": {"ops@market": true}}'
    )
    assert [s["call"] for s in skills.available(inner)] == ["/mine", "/ops:deploy", "/ours"]
    assert skills.available(inner)[0]["description"] == "about mine"
    outside = tmp_path / "outside"
    outside.mkdir()
    assert [s["call"] for s in skills.available(outside)] == ["/mine"]


def test_a_resumed_session_takes_the_model_it_is_given(tmp_path: Path) -> None:
    """Control: without one, the session goes on with its own."""
    program = tmp_path / "claude"
    program.write_text('#!/bin/sh\necho "$@"\n')
    program.chmod(0o755)
    before, paths.CLAUDE_BIN = paths.CLAUDE_BIN, str(program)
    try:
        assert "--model small" in delivery.resume("sid", "hi", model="small")[1]
        assert "--model" not in delivery.resume("sid", "hi")[1]
    finally:
        paths.CLAUDE_BIN = before


def test_the_default_is_the_nearest_setting_and_the_local_models_are_offered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: "default" alone told nobody which model would answer, nor be charged."""
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".claude").mkdir()
    assert choices.default(repo) == ""  # nothing says it: not guessed
    paths.CLAUDE_HOME.mkdir(parents=True, exist_ok=True)
    (paths.CLAUDE_HOME / "settings.json").write_text('{"model": "opus"}')
    assert choices.default(repo) == "opus"
    (repo / ".claude" / "settings.json").write_text('{"model": "haiku"}')
    assert choices.default(repo) == "haiku"
    monkeypatch.setattr(choices, "local", lambda: ["qwen:30b"])
    assert choices.available(repo)["models"][-1]["id"] == "qwen:30b"


def test_a_session_on_a_local_model_goes_on_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: resumed without its address, the conversation went to the vendor's default model."""
    program = tmp_path / "claude"
    program.write_text('#!/bin/sh\necho "$ANTHROPIC_BASE_URL $@"\n')
    program.chmod(0o755)
    monkeypatch.setattr(paths, "CLAUDE_BIN", str(program))
    monkeypatch.setattr(delivery.backend, "context_environment", lambda *_: {})
    monkeypatch.setattr(delivery, "_local_model", lambda _: "qwen:30b")
    local = delivery.resume("sid", "hi")[1]
    assert "11434" in local and "--model qwen:30b" in local
    assert "11434" not in delivery.resume("sid", "hi", model="opus")[1]  # taken off it on purpose
