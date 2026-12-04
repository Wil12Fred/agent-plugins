"""The MCP server as an MCP host serves it to many sessions."""

from __future__ import annotations

from pathlib import Path


def test_a_shared_server_asks_every_call_for_its_repository(tmp_path: Path) -> None:
    """Rule: served to many sessions there is no working directory to fall back on.
    Control: with `root`, the call runs."""
    import json

    from agentctl import mcp_server

    payload, is_error = mcp_server._call("repo_detect", {}, None)
    assert is_error and json.loads(payload)["error"] == "RootRequired"
    payload, is_error = mcp_server._call("repo_detect", {"root": str(tmp_path)}, None)
    assert not is_error and json.loads(payload)["ok"]
    assert mcp_server.hosted() is not None
