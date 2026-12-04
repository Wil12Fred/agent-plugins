"""The shipped ``routes.example.toml`` is a real routes file for the stack it describes."""

from __future__ import annotations

import re
from importlib.metadata import entry_points
from pathlib import Path

from agent_sessions import routes

KEY = re.compile(r"^(?:# )?([a-z_]+) = ", re.MULTILINE)
"""A key, also in an optional line."""
EXAMPLE = Path(__file__).resolve().parents[1] / "routes.example.toml"


def test_the_shipped_example_is_valid_for_the_claude_runtime(tmp_path: Path) -> None:
    """Rule: somebody copies it. Every key, optional ones too, is known."""
    [point] = [p for p in entry_points(group="agent_sessions.workers") if p.name == "claude"]
    text = EXAMPLE.read_text().replace("/path/to/project", str(tmp_path))
    settings = tmp_path / ".claude/worker.settings.json"
    settings.parent.mkdir()
    settings.write_text("{}")
    found = routes.parse(text, "example", {"claude": point.load()})
    assert [r.name for r in found.routes] == ["critical", "questions", "owner"]
    assert found.warnings == () and found.workspace_url == "https://example.slack.com"
    keys = {m.group(1) for m in KEY.finditer(EXAMPLE.read_text())}
    known = routes.ROUTE_KEYS | point.load().keys() | routes.TOP_KEYS
    assert len(keys) > 15 and keys <= known
