"""Configuration: resolved on use, old names still read, old files still read."""

from __future__ import annotations

import ast
import json
import re
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

import pytest
from opscore.errors import ConfigError

import claude_sessions
from claude_sessions import backend, config, legacy, paths, remotecontrol
from claude_sessions import sessions as claude
from claude_sessions.engine import ENGINE
from claude_sessions.runtime import RUNTIME, Outcome

SRC = Path(claude_sessions.__file__).parent


def write(tmp_path: Path, body: str) -> None:
    folder = tmp_path / "xdg-config" / "claude-sessions"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(body)


def test_a_value_set_after_import_counts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Rule: a default bound at import time made SLACK_RESUME_TIMEOUT from a .env look
    configurable while it was fixed. Every place and wait is resolved when it is used."""
    monkeypatch.setenv("SLACK_RESUME_TIMEOUT", "7")
    assert claude.RESUME_TIMEOUT == 7
    monkeypatch.setenv("CLAUDE_SESSIONS_RESUME_TIMEOUT", "8")
    assert claude.RESUME_TIMEOUT == 8
    monkeypatch.setenv("CLAUDE_HOME", str(tmp_path / "c"))
    assert tmp_path / "c" / "projects" == claude.PROJECTS
    assert tmp_path / "c" / "sessions" == remotecontrol.SESSIONS


def test_the_file_configures_and_the_environment_beats_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write(tmp_path, 'answer_wait = 5\nbackend = "ollama"\nworker_model = "m"')
    assert claude.DEFAULT_WAIT == 5 and backend.current().model == "m"
    monkeypatch.setenv("AGENT_MODEL", "from-env")
    assert backend.current().model == "from-env"


@pytest.mark.parametrize(("key", "old"), [(k, n) for k, v in legacy.ALIASES.items() for n in v])
def test_every_old_name_still_works_and_is_reported(
    monkeypatch: pytest.MonkeyPatch, key: str, old: str
) -> None:
    for setting in config.product().settings:
        monkeypatch.delenv(setting.env, raising=False)
    value = "/x" if key in ("claude_home", "archived_sessions", "archive_dir") else "12"
    monkeypatch.setenv(old, value)
    found = config.load().values[key]
    assert str(found.value) == value and found.deprecated == f"use CLAUDE_SESSIONS_{key.upper()}"


def test_the_names_todays_setups_use_are_all_aliases() -> None:
    assert {n for names in legacy.ALIASES.values() for n in names} >= {
        "CLAUDE_BIN",
        "CLAUDE_HOME",
        "SLACK_RESUME_TIMEOUT",
        "SLACKBRIDGE_ARCHIVED_SESSIONS",
        "SLACKBRIDGE_CLAUDE_ARCHIVE_DIR",
        "AGENT_BACKEND",
        "AGENT_MODEL",
        "AGENT_OLLAMA_BASE_URL",
        "AGENT_OLLAMA_AUTH_TOKEN",
    }


def test_a_bad_value_is_refused_naming_it(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in ("0", "-1", "soon", "nan", "inf"):
        monkeypatch.setenv("CLAUDE_SESSIONS_RESUME_TIMEOUT", bad)
        with pytest.raises(ConfigError, match="CLAUDE_SESSIONS_RESUME_TIMEOUT"):
            config.load()


def test_the_example_is_valid_once_uncommented() -> None:
    lines = [
        re.sub(r"^# ", "", line)
        for line in config.example().splitlines()
        if re.match(r"# ([a-z_]+ = |\[\[worker\]\])", line)
    ]
    found = tomllib.loads("\n".join(lines))
    [worker] = found.pop("worker")
    assert set(found) == {s.key for s in config.product().settings}
    assert set(worker) == RUNTIME.keys()


# --- replacing a name -----------------------------------------------------------
def test_replacing_a_name_on_the_facade_replaces_it_where_it_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: callers (and their tests) patch `sessions.agents`; a split that kept a private
    copy would let a "patched" test run the real claude."""
    monkeypatch.setattr(claude, "agents", lambda: [{"sessionId": "s", "pid": 5}])
    assert claude.live_pid("s") == 5
    monkeypatch.undo()
    assert claude.live_pid("s") is None


def test_a_replaced_place_is_unpinned_when_put_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(claude, "PROJECTS", tmp_path / "p")
        assert tmp_path / "p" == paths.PROJECTS
    assert "PROJECTS" not in vars(paths)


# --- the archived list -----------------------------------------------------------
def test_both_archived_lists_are_read_and_only_the_new_one_is_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: what was archived before the list moved stays archived, and the old file is left
    for whatever still reads it."""
    old = legacy.archived_sessions()
    old.parent.mkdir(parents=True)
    old.write_text('["old"]')
    project = claude.PROJECTS / "-p"
    project.mkdir(parents=True)
    (project / "new.jsonl").write_text("{}")
    monkeypatch.setattr(claude, "agents", list)
    assert "📦" in claude.archive_session("new")
    assert claude.archived_sessions() == {"old", "new"}
    assert old.read_text() == '["old"]'
    assert json.loads(claude.ARCHIVED_SESSIONS.read_text()) == ["new", "old"]
    assert str(claude.ARCHIVED_SESSIONS).startswith(str(tmp_path / "xdg-state"))
    assert not (project / "new.jsonl").exists()


def test_an_old_variable_still_places_the_archived_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "a.json").write_text('["kept"]')
    monkeypatch.setenv("SLACKBRIDGE_ARCHIVED_SESSIONS", str(tmp_path / "a.json"))
    assert claude.archived_sessions() == {"kept"}


# --- what it plugs into -------------------------------------------------------------
def test_the_plugins_are_found_by_entry_point() -> None:
    def loaded(group: str) -> dict[str, object]:
        return {p.name: p.load() for p in entry_points(group=group)}

    assert loaded("agent_sessions.engines")["claude"] is ENGINE
    assert loaded("agent_sessions.workers")["claude"] is RUNTIME
    assert ENGINE.label == "🔵 Claude"
    assert loaded("slackbridge.engines") == {}  # the previous group went with its reader


def test_the_engine_states_its_requirements() -> None:
    rows = {r["program"]: r for r in ENGINE.requirements()}
    assert set(rows) == {"claude", "tmux", "qdbus"}
    assert all(
        set(r) == {"program", "level", "satisfied", "purpose", "install"} for r in rows.values()
    )
    assert rows["claude"]["level"] == "required" and rows["claude"]["satisfied"] is False
    assert rows["qdbus"]["level"] == "degraded"


def test_the_engine_is_satisfied_by_the_configured_binary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    binary = tmp_path / "claude-elsewhere"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    monkeypatch.setenv("CLAUDE_SESSIONS_CLAUDE_BINARY", str(binary))
    assert ENGINE.requirements()[0]["satisfied"] is True


@pytest.mark.parametrize(
    ("action", "ok", "delivered"),
    [
        ("inject", True, True),
        ("launch", True, True),
        ("busy", True, False),
        ("idle", True, False),
        ("conflict", False, False),
        ("error", False, False),
    ],
)
def test_an_outcome_means_what_the_port_says(action: str, ok: bool, delivered: bool) -> None:
    assert (Outcome(action).ok, Outcome(action).delivered) == (ok, delivered)


# --- layering ---------------------------------------------------------------------
FORBIDDEN = re.compile(r"slack|codex|\b(?:gateway|agent[-_]sessions)\.(?!engines|workers)", re.I)


def _offences(text: str) -> list[str]:
    tree = ast.parse(text)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
            found += [n for n in names if n.split(".")[0] in ("slackbridge", "codex_sessions")]
    return found + FORBIDDEN.findall(text)


def test_nothing_here_names_a_channel_or_another_engine() -> None:
    """Rule (ARCHITECTURE): imports, variables, paths, messages. `legacy` alone keeps the old
    names it has to read. Control: the pattern does see them there."""
    for file in sorted(SRC.glob("*.py")):
        offences = _offences(file.read_text())
        assert bool(offences) is (file.name == "legacy.py"), (file.name, offences)
