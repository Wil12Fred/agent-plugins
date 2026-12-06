"""MCP tools for the session that was handed an item: read it, and record what became of it.

The same rule as ``agent-sessions items get`` / ``items set`` (:func:`agent_sessions.items.record`),
offered as tools so a session does not need the command's absolute path in its prompt. Served
over stdio by ``agent-sessions mcp``, or by ``mcp-hub`` at ``/items/mcp`` (entry point
``agent_plugins.mcp``: ``items``).

A key is ``CHANNEL:MESSAGE`` exactly as the handed-over message gives it. Links are not parsed
here: that needs the channel plugins, and the message already carries the key.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable
from typing import Any

from agent_sessions import core, items
from agent_sessions import settings as settings_mod
from agent_sessions.items import ItemLedger

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "item_get",
        "description": (
            "Show one item handed to this session (CHANNEL:MESSAGE as the message gives it): "
            "its kind, status, handler, note and history."
        ),
        "schema": {
            "type": "object",
            "properties": {"key": {"type": "string", "description": "CHANNEL:MESSAGE."}},
            "required": ["key"],
        },
    },
    {
        "name": "item_set",
        "description": (
            "Record what became of an item: status (a question takes in-progress, done or "
            "skipped; an alert takes the tracker's own status), a note, and/or the handler "
            "sub-agent. Record in-progress before starting, or a catch-up sends the item again. "
            "done, skipped and taken-by-other close it: replies in its thread stop arriving."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "CHANNEL:MESSAGE."},
                "status": {"type": "string"},
                "note": {"type": "string", "description": "Short reason kept with the status."},
                "handler": {"type": "string", "description": "Id of the sub-agent handling it."},
            },
            "required": ["key"],
        },
    },
)


def _text(arguments: dict[str, Any], name: str) -> str | None:
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _key(arguments: dict[str, Any]) -> str:
    key = (_text(arguments, "key") or "").strip()
    if not items.KEY_RE.match(key):
        raise ValueError(
            f"key must be CHANNEL:MESSAGE as the handed-over message gives it, not {key!r}"
        )
    return key


def call(name: str, arguments: dict[str, Any], ledger: ItemLedger, by: str) -> dict[str, Any]:
    """One tool call, transport-free: what the tests drive."""
    key = _key(arguments)
    if name == "item_get":
        entry = ledger.get(key)
        if entry is None:
            raise ValueError(f"no item {key} in the ledger")
        return {"key": key, **entry}
    if name == "item_set":
        return items.record(
            ledger,
            key,
            status=_text(arguments, "status"),
            note=_text(arguments, "note"),
            handler=_text(arguments, "handler"),
            by=by,
        )
    raise ValueError(f"unknown MCP tool: {name}")


def build_server(ledger: Callable[[], ItemLedger], by: str) -> Any:
    """The MCP server for any transport. ``ledger`` is opened per call: settings may change."""
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server("agent-sessions")

    async def handle_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t["name"], description=t["description"], input_schema=t["schema"])
                for t in TOOLS
            ]
        )

    async def handle_call_tool(_ctx: Any, params: Any) -> Any:
        try:
            payload = await asyncio.to_thread(
                call, params.name, params.arguments or {}, ledger(), by
            )
            content = types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))
            return types.CallToolResult(content=[content])
        except Exception as exc:  # MCP must return an actionable tool error.
            return types.CallToolResult(
                is_error=True,
                content=[types.TextContent(type="text", text=json.dumps({"error": str(exc)}))],
            )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def _ledger() -> ItemLedger:
    return core.ledger(settings_mod.load())


def hosted() -> Any:
    """What ``mcp-hub`` serves at ``/items/mcp``."""
    return build_server(_ledger, "mcp")


def serve() -> None:
    """Serve the item tools over MCP stdio until the client disconnects."""
    from mcp.server.stdio import stdio_server

    server = build_server(_ledger, os.environ.get("USER", "") or "mcp")

    async def run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(run())
