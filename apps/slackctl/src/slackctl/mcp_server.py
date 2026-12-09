"""The Slack Web API's reading methods as MCP tools. Nothing here writes.

``slack_api_list`` searches the methods, ``slack_api_describe`` shows one, and
``slack_api_call`` runs one, its pages followed when asked. A method that does not read is
refused whatever the arguments: posting, editing and reacting belong to the channel's own tools
(the slack-bridge server's ``slack_reply`` and ``slack_edit``), which check what is said and
where, or to ``slackctl … --confirm-prod-write`` in a terminal, where a person confirms it.

Served by ``mcp-hub`` at ``/slack-api/mcp`` (entry point ``agent_plugins.mcp``: ``slack-api``),
or on stdio by ``slackctl mcp``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opscore.errors import BridgeError, GuardError, ValidationError

from slackctl import client, config, methods

SERVER_NAME = "slackctl"
LIST_LIMIT = 50
WRITES_ELSEWHERE = (
    "to post, edit or react, use the slack-bridge channel tools (slack_reply, slack_edit), "
    "or `slackctl <method> … --confirm-prod-write` in a terminal"
)

_METHOD = {"type": "string", "description": "A method: conversations.history, or users-info."}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: Mapping[str, Mapping[str, Any]]
    required: tuple[str, ...] = ()

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": dict(self.properties),
            "required": list(self.required),
            "additionalProperties": False,
        }


TOOLS: tuple[Tool, ...] = (
    Tool(
        "slack_api_list",
        "Search the Slack Web API's methods by words; each row says whether it reads. "
        "Describe one with slack_api_describe, run a reading one with slack_api_call.",
        {
            "text": {"type": "string", "description": "Words, e.g. 'conversations history'."},
            "writes": {"type": "boolean", "description": "Only methods that write."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        },
    ),
    Tool(
        "slack_api_describe",
        "One Slack method: its arguments, which are required, whether it reads, its docs page.",
        {"method": _METHOD},
        required=("method",),
    ),
    Tool(
        "slack_api_call",
        "Run one Slack method that reads (history, replies, info, list, search…) with `args` "
        "by Slack's names. `paginate` follows the cursor or a search's pages and joins the "
        "results. `as` is user (default) or bot. A method that writes is refused.",
        {
            "method": _METHOD,
            "args": {
                "type": "object",
                "description": 'e.g. {"channel": "C123", "limit": 200}. Non-text values are '
                "sent JSON-encoded, as Slack expects.",
            },
            "paginate": {"type": "boolean"},
            "as": {"type": "string", "enum": list(config.IDENTITIES)},
        },
        required=("method",),
    ),
)
BY_NAME = {tool.name: tool for tool in TOOLS}


def _slack(identity: str) -> client.Slack:
    """The client a call uses. Tests replace it to give the client a fake transport."""
    return client.Slack(config.token(identity))


def _limit(values: Mapping[str, Any]) -> int:
    limit = values.get("limit", LIST_LIMIT)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValidationError("limit is a whole number above 0")
    return limit


def answer(name: str, values: Mapping[str, Any]) -> Any:
    """What one tool returns. Raises the error the envelope reports."""
    tool = BY_NAME.get(name)
    if tool is None:
        raise ValidationError(f"unknown tool {name!r}", detail=", ".join(BY_NAME))
    if unknown := sorted(set(values) - set(tool.properties)):
        raise ValidationError(f"unknown argument(s): {', '.join(unknown)}")
    if missing := [n for n in tool.required if values.get(n) in (None, "")]:
        raise ValidationError(f"missing argument(s): {', '.join(missing)}")

    if name == "slack_api_list":
        text = values.get("text") or ""
        found = [
            m
            for m in methods.table().search(str(text))
            if values.get("writes") is not True or not m.reads
        ]
        rows = [
            {"name": m.name, "reads": m.reads, "summary": m.summary[:100]}
            for m in found[: _limit(values)]
        ]
        return {"count": len(found), "shown": len(rows), "methods": rows}

    method = methods.table().get(str(values["method"]))
    if name == "slack_api_describe":
        return method.view()

    if not method.reads:
        raise GuardError(
            f"{method.name} writes; slack_api_call only reads", detail=WRITES_ELSEWHERE
        )
    args = values.get("args") or {}
    if not isinstance(args, Mapping):
        raise ValidationError("args is an object of the method's arguments")
    if "token" in args:
        raise ValidationError("token is never an argument", detail="choose the token with `as`")
    identity = str(values.get("as") or "user")
    if identity not in config.IDENTITIES:
        raise ValidationError(f"as is user or bot, not {identity!r}")
    slack = _slack(identity)
    if values.get("paginate") is True:
        found_pages = client.every_page(slack, method.name, dict(args))
    else:
        found_pages = slack.call(method.name, dict(args), reads=True)
    if not method.known:
        return {"warning": f"{method.name} is not in Slack's published description", **found_pages}
    return found_pages


def call(name: str, values: Mapping[str, Any]) -> tuple[str, bool]:
    """Run one tool. Returns ``(payload, is_error)``: the CLI's ``--json`` envelope."""
    try:
        data = answer(name, values)
    except BridgeError as exc:
        return json.dumps({"ok": False, "command": name, **exc.as_dict()}, default=str), True
    return json.dumps({"ok": True, "command": name, "data": data}, default=str), False


def build_server() -> Any:
    """The MCP server, for any transport: stdio (:func:`serve`) or a host's HTTP."""
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server(SERVER_NAME)

    async def handle_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.schema(),
                    annotations=types.ToolAnnotations(read_only_hint=True),
                )
                for tool in TOOLS
            ]
        )

    async def handle_call_tool(_ctx: Any, params: Any) -> Any:
        payload, is_error = await asyncio.to_thread(call, params.name, params.arguments or {})
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=payload)], is_error=is_error
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def hosted() -> Any:
    """What an MCP host serves: the same read-only tools."""
    return build_server()


def serve() -> None:
    """Run the server on stdio until the client disconnects."""
    from mcp.server.stdio import stdio_server

    server = build_server()

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())
