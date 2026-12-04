"""Rules for serving several MCP servers over one port."""

from __future__ import annotations

from importlib.metadata import EntryPoint
from typing import Any

import pytest
from opscore.errors import ValidationError
from starlette.testclient import TestClient

from mcphub import host

ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def toy(name: str) -> Any:
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server(name)

    async def tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=f"{name}_tool", description="d", input_schema={"type": "object"})
            ]
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, tools)
    return server


def first() -> Any:
    return toy("first")


def second() -> Any:
    return toy("second")


def broken() -> Any:
    raise RuntimeError("no token")


def point(name: str, target: str) -> EntryPoint:
    return EntryPoint(name, f"{__name__}:{target}", host.GROUP)


def rpc(client: TestClient, path: str, method: str, sid: str = "", **params: Any) -> Any:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    headers = {**ACCEPT, **({"mcp-session-id": sid} if sid else {})}
    response = client.post(path, json=body, headers=headers)
    assert response.status_code == 200, response.text
    data = [line[5:] for line in response.text.splitlines() if line.startswith("data:")]
    import json

    return response.headers.get("mcp-session-id", sid), json.loads(
        data[-1] if data else response.text
    )


def tools_at(client: TestClient, path: str) -> list[str]:
    init = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    sid, _ = rpc(client, path, "initialize", **init)
    client.post(
        path,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={**ACCEPT, "mcp-session-id": sid},
    )
    _, answer = rpc(client, path, "tools/list", sid)
    return [t["name"] for t in answer["result"]["tools"]]


def test_each_server_is_served_at_its_own_path() -> None:
    """Rule: one port, and each path reaches its own server and no other."""
    served = host.build([point("one", "first"), point("two", "second")])
    with TestClient(host.app(served), base_url="http://127.0.0.1:8766") as client:
        assert tools_at(client, "/one/mcp") == ["first_tool"]
        assert tools_at(client, "/two/mcp") == ["second_tool"]
        listed = client.get("/").json()["servers"]
        assert [(s["name"], s["path"], s["state"]) for s in listed] == [
            ("one", "/one/mcp", "serving"),
            ("two", "/two/mcp", "serving"),
        ]


def test_one_that_cannot_be_built_is_left_out_and_said() -> None:
    """Rule: one product's missing token does not take the others down."""
    served = host.build([point("one", "first"), point("bad", "broken")])
    with TestClient(host.app(served), base_url="http://127.0.0.1:8766") as client:
        assert tools_at(client, "/one/mcp") == ["first_tool"]
        assert client.post("/bad/mcp", json={}, headers=ACCEPT).status_code == 404
        bad = next(s for s in client.get("/").json()["servers"] if s["name"] == "bad")
        assert bad["state"] == "left out" and "no token" in bad["problem"]


def test_only_serves_what_is_named_and_refuses_what_is_not_installed() -> None:
    points = [point("one", "first"), point("two", "second")]
    assert [s.name for s in host.build(points, only=("two",))] == ["two"]
    with pytest.raises(ValidationError, match="'three'"):
        host.build(points, only=("three",))


@pytest.mark.parametrize("name", ["", "Up", "a/b", "../x", "x" * 40])
def test_a_name_that_is_not_a_path_is_not_mounted(name: str) -> None:
    [served] = host.build([point(name, "first")])
    assert served.server is None and "path" in served.problem


def test_a_name_offered_twice_is_served_once() -> None:
    served = host.build([point("one", "first"), point("one", "second")])
    assert [s.server is not None for s in served] == [True, False]


def test_a_foreign_host_header_is_refused() -> None:
    """Rule: a page in a browser must not reach a loopback server by DNS rebinding."""
    served = host.build([point("one", "first")])
    with TestClient(host.app(served), base_url="http://127.0.0.1:8766") as client:
        init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        }
        refused = client.post("/one/mcp", json=init, headers={**ACCEPT, "Host": "evil.example"})
        assert refused.status_code == 421
        assert client.post("/one/mcp", json=init, headers=ACCEPT).status_code == 200


def test_the_products_of_this_repository_offer_their_server() -> None:
    names = {p.name: p.value for p in host.installed()}
    assert names.get("jira") == "jiractl.mcp_server:hosted"
    assert names.get("slack") == "slackbridge.mcp_server:hosted"
    assert names.get("agent") == "agentctl.mcp_server:hosted"
