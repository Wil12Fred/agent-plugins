"""The real service, on a free port, over the servers installed here."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration
ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def rpc(url: str, method: str, sid: str = "", params: Any = None) -> tuple[str, Any]:
    body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None or method != "notifications/initialized":
        body |= {"id": 1, "params": params or {}}
    headers = {**ACCEPT, **({"mcp-session-id": sid} if sid else {})}
    response = httpx.post(url, json=body, headers=headers, timeout=30)
    data = [line[5:] for line in response.text.splitlines() if line.startswith("data:")]
    return response.headers.get("mcp-session-id", sid), json.loads(data[-1]) if data else None


@pytest.fixture(scope="module")
def service(tmp_path_factory: pytest.TempPathFactory) -> Any:
    port = free_port()
    home = tmp_path_factory.mktemp("home")
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / "xdg")}
    command = [sys.executable, "-m", "mcphub", "serve", "--port", str(port), "--only", "agent"]
    process = subprocess.Popen(command, env=env, stderr=subprocess.PIPE, text=True)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(base + "/", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield base
    process.terminate()
    process.wait(10)


def test_a_session_reaches_a_real_server_through_it(service: str, tmp_path: Path) -> None:
    """Rule: initialise, list and call over HTTP, as a client does."""
    url = service + "/agent/mcp"
    init = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    sid, _ = rpc(url, "initialize", params=init)
    rpc(url, "notifications/initialized", sid)
    _, listed = rpc(url, "tools/list", sid)
    assert "repo_detect" in {t["name"] for t in listed["result"]["tools"]}
    arguments = {"root": str(tmp_path)}
    _, called = rpc(url, "tools/call", sid, {"name": "repo_detect", "arguments": arguments})
    assert json.loads(called["result"]["content"][0]["text"])["ok"]
    servers = httpx.get(service + "/", timeout=5).json()["servers"]
    assert [s["name"] for s in servers] == ["agent"]
