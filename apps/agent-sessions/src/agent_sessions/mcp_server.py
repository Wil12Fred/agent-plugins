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

from opscore.errors import BridgeError, ConfigError, NotFoundError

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
                "by": {
                    "type": "string",
                    "description": "Who records it, for the history: this session's name.",
                },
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


def call(name: str, arguments: dict[str, Any], ledger: ItemLedger, by: str) -> dict[str, Any]:
    """One tool call, transport-free: what the tests drive.

    The key is read as ``items get``/``items set`` read it — ``CHANNEL:MESSAGE``, or any key the
    ledger already holds (a channel whose ids look different) — without parsing links.
    """
    key = items.parse_key(_text(arguments, "key") or "", ledger)
    if name == "item_get":
        entry = ledger.get(key)
        if entry is None:
            raise NotFoundError(
                f"no item {key} in the ledger",
                detail=f"the key is the Item line of the handed-over message ({ledger.path})",
            )
        return {"key": key, **entry}
    if name == "item_set":
        return items.record(
            ledger,
            key,
            status=_text(arguments, "status"),
            note=_text(arguments, "note"),
            handler=_text(arguments, "handler"),
            by=(_text(arguments, "by") or "").strip() or by,
        )
    raise ValueError(f"unknown MCP tool: {name}")


def _require_mcp() -> None:
    try:
        import mcp  # noqa: F401
    except ImportError as exc:
        raise ConfigError(
            "the MCP server needs the `mcp` package",
            detail="install agent-sessions with its extra: agent-sessions[mcp]",
        ) from exc


def build_server(ledger: Callable[[], ItemLedger], by: str) -> Any:
    """The MCP server for any transport. ``ledger`` is opened per call: settings may change."""
    _require_mcp()
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server("session-item-ledger")

    async def handle_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t["name"], description=t["description"], input_schema=t["schema"])
                for t in TOOLS
            ]
        )

    async def handle_call_tool(_ctx: Any, params: Any) -> Any:
        try:
            arguments = params.arguments or {}
            payload = await asyncio.to_thread(lambda: call(params.name, arguments, ledger(), by))
            content = types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))
            return types.CallToolResult(content=[content])
        except Exception as exc:  # MCP must return an actionable tool error.
            body = exc.as_dict() if isinstance(exc, BridgeError) else {"error": str(exc)}
            return types.CallToolResult(
                is_error=True,
                content=[types.TextContent(type="text", text=json.dumps(body, ensure_ascii=False))],
            )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def _ledger() -> ItemLedger:
    return core.ledger(settings_mod.load())


def hosted() -> Any:
    """What ``mcp-hub`` serves at ``/items/mcp``."""
    return build_server(_ledger, f"mcp:{os.environ.get('USER', '')}".rstrip(":"))


def serve() -> None:
    """Serve the item tools over MCP stdio until the client disconnects."""
    _require_mcp()
    from mcp.server.stdio import stdio_server

    server = build_server(_ledger, os.environ.get("USER", "") or "mcp")

    async def run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(run())
