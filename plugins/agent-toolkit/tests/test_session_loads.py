"""The script of `choosing-connectors-and-apps`: what it reads, and what it leaves behind."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[1] / "skills/choosing-connectors-and-apps/scripts/session_loads.py"
spec = importlib.util.spec_from_file_location("session_loads", SCRIPT)
assert spec is not None and spec.loader is not None
loads: Any = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loads)

MAIL = "claude.ai Mail: https://mail.example.com/mcp/v1 - ✔ Connected"
DOCS = "claude.ai Team Docs: https://docs.example.com/mcp - ! Needs authentication"
OWN = "tracker: http://127.0.0.1:8766/tracker/mcp (HTTP) - ✔ Connected"


def local(project: Path) -> Path:
    return project / ".claude/settings.local.json"


def lister(project: Path) -> Any:
    """`claude mcp list` as measured: only what the project's allowlist lets through."""

    def go(argv: list[str], cwd: Path) -> str:
        path = local(project)
        allowed = json.loads(path.read_text())["allowedMcpServers"] if path.exists() else []
        rows = [OWN, *([MAIL, DOCS] if loads.EVERYTHING in allowed else allowed and [MAIL])]
        return "Checking MCP server health…\n\n" + "\n".join(rows)

    return go


def test_every_connector_is_listed_with_what_the_project_loads(tmp_path: Path) -> None:
    """Rule: the project's own servers are not connectors, and off is said, not left out."""
    assert loads.claude(tmp_path, lister(tmp_path)) == [
        {
            "name": "Mail",
            "url": "https://mail.example.com/mcp/v1",
            "status": "✔ Connected",
            "on": False,
        },
        {
            "name": "Team Docs",
            "url": "https://docs.example.com/mcp",
            "status": "! Needs authentication",
            "on": False,
        },
    ]
    local(tmp_path).parent.mkdir()
    local(tmp_path).write_text(
        '{"allowedMcpServers": [{"serverUrl": "https://mail.example.com/*"}]}'
    )
    assert [row["on"] for row in loads.claude(tmp_path, lister(tmp_path))] == [True, False]


def test_the_settings_file_is_put_back_byte_for_byte(tmp_path: Path) -> None:
    """Rule: a listing changes nothing, also when the program fails halfway."""
    with pytest.raises(RuntimeError), loads.everything_allowed(tmp_path):
        assert loads.EVERYTHING in json.loads(local(tmp_path).read_text())["allowedMcpServers"]
        raise RuntimeError
    assert list(tmp_path.iterdir()) == []

    local(tmp_path).parent.mkdir()
    text = '{ "model":"x",\n\n "allowedMcpServers":[ ] }'
    local(tmp_path).write_text(text)
    with pytest.raises(RuntimeError), loads.everything_allowed(tmp_path):
        inside = json.loads(local(tmp_path).read_text())
        assert inside == {"model": "x", "allowedMcpServers": [loads.EVERYTHING]}
        raise RuntimeError
    assert local(tmp_path).read_text() == text


@pytest.mark.parametrize("text", ["{not json", "[]", '{"allowedMcpServers": "all"}'])
def test_a_file_it_does_not_understand_is_left_alone(tmp_path: Path, text: str) -> None:
    """Rule: refuse rather than rewrite somebody's settings."""
    local(tmp_path).parent.mkdir()
    local(tmp_path).write_text(text)
    with pytest.raises(loads.Refused), loads.everything_allowed(tmp_path):
        pass
    assert local(tmp_path).read_text() == text


def test_codex_apps_come_from_its_cache_with_their_ids(tmp_path: Path) -> None:
    """Rule: the id is what the setting needs; the newest cache is the account's present one."""
    cache = tmp_path / "cache/codex_apps_tools"
    cache.mkdir(parents=True)
    tools = [
        {"tool": {"connector_id": "connector_1", "connector_name": "Page Space"}},
        {"tool": {"connector_id": "connector_1", "connector_name": "Page Space"}},
        {"connector_id": "connector_2", "connector_name": "Pets"},
    ]
    (cache / "a.json").write_text(json.dumps({"tools": tools}))

    def go(argv: list[str], cwd: Path) -> str:
        return "mcp__codex_apps__page_space"

    assert loads.codex(tmp_path, tmp_path, go) == [
        {"name": "Page Space", "id": "connector_1", "on": True},
        {"name": "Pets", "id": "connector_2", "on": False},
    ]
    assert loads.codex(tmp_path, tmp_path / "nobody", go) == []
