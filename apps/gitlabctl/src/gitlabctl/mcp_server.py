"""The GitLab REST API's reading operations as MCP tools. Nothing here writes.

``gitlab_api_list`` searches the operations, ``gitlab_api_describe`` shows one,
``gitlab_api_call`` runs one that reads (GET or HEAD), ``gitlab_api_request`` sends a GET by
path for what the document lacks, and ``gitlab_repos`` / ``gitlab_reviews`` answer the two
questions the command line has commands for. A write is refused before the token is read:
writing belongs to ``gitlabctl … --confirm-prod-write`` in a terminal, where a person
confirms it. There is no ``--allow-writes``.

Served by ``mcp-hub`` at ``/gitlab/mcp`` (entry point ``agent_plugins.mcp``: ``gitlab``), or
on stdio by ``gitlabctl mcp``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore import apigateway as gw
from opscore.errors import BridgeError, GuardError, ValidationError
from opscore.rest import Call

from gitlabctl import endpoints, work
from gitlabctl import project as project_module

SERVER_NAME = "gitlabctl"
LIST_LIMIT = 50
WRITES_ELSEWHERE = "writes go through `gitlabctl <operation> … --confirm-prod-write` in a terminal"

_NAME = {"type": "string", "description": "An operation: get-api-v4-user, or getApiV4User."}
_PAGINATE = {"type": "boolean", "description": "Follow every page and join the results."}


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
        "gitlab_api_list",
        "Search the GitLab REST API v4 operations by words (name, path, summary, tag); each row "
        "says whether it reads. Describe one with gitlab_api_describe, run a reading one with "
        "gitlab_api_call.",
        {
            "text": {"type": "string", "description": "Words, e.g. 'merge requests notes'."},
            "writes": {"type": "boolean", "description": "Only operations that write."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        },
    ),
    Tool(
        "gitlab_api_describe",
        "One GitLab operation: method, path, whether it reads, parameters and body fields.",
        {"name": _NAME},
        required=("name",),
    ),
    Tool(
        "gitlab_api_call",
        "Run one GitLab operation that reads (GET or HEAD), parameters by the API's names "
        "(a project's `id` may be its full path). A write is refused.",
        {
            "name": _NAME,
            "params": {
                "type": "object",
                "description": 'e.g. {"id": "group/project", "state": "opened"}; a list repeats.',
            },
            "paginate": _PAGINATE,
        },
        required=("name",),
    ),
    Tool(
        "gitlab_api_request",
        "A GET by path under /api/v4, for what the published document lacks: `path` like "
        "/projects/1/merge_requests, `params` as the query.",
        {
            "path": {"type": "string", "description": "Under /api/v4, starting with /."},
            "params": {"type": "object"},
            "paginate": _PAGINATE,
        },
        required=("path",),
    ),
    Tool(
        "gitlab_repos",
        "Every project of some groups (subgroups included), its SSH clone URL, and with "
        "`workspace` whether a clone exists there. Defaults from .gitlabctl.toml [repos].",
        {
            "groups": {"type": "array", "items": {"type": "string"}},
            "workspace": {"type": "string"},
            "include_archived": {"type": "boolean"},
        },
    ),
    Tool(
        "gitlab_reviews",
        "The merge requests the token's user reviewed (commented on or approved, not authored) "
        "between `since` and `until` (YYYY-MM-DD, both included), with ticket keys found by "
        "`ticket_pattern` (a regex; default from .gitlabctl.toml, otherwise none).",
        {
            "since": {"type": "string"},
            "until": {"type": "string"},
            "ticket_pattern": {"type": "string"},
        },
        required=("since",),
    ),
)
BY_NAME = {tool.name: tool for tool in TOOLS}


def _send(made: Call, paginate: bool) -> Any:
    """Every request this server makes, all GETs. Tests replace it with a fake GitLab."""
    if not endpoints.reads(made.method):  # the last line: nothing above should get here
        raise GuardError(f"{made.method} writes", detail=WRITES_ELSEWHERE)
    return endpoints.send(made, paginate=paginate)


def _limit(values: Mapping[str, Any]) -> int:
    limit = values.get("limit", LIST_LIMIT)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValidationError("limit is a whole number above 0")
    return limit


def _params(values: Mapping[str, Any]) -> dict[str, list[str]]:
    raw = values.get("params") or {}
    if not isinstance(raw, Mapping):
        raise ValidationError("params is an object of parameters by the API's names")
    found: dict[str, list[str]] = {}
    for key, value in raw.items():
        items = value if isinstance(value, list) else [value]
        found[str(key)] = [
            json.dumps(v) if isinstance(v, bool) else str(v) for v in items if v is not None
        ]
    return found


def answer(name: str, values: Mapping[str, Any]) -> Any:
    """What one tool returns. Raises the error the envelope reports."""
    tool = BY_NAME.get(name)
    if tool is None:
        raise ValidationError(f"unknown tool {name!r}", detail=", ".join(BY_NAME))
    if unknown := sorted(set(values) - set(tool.properties)):
        raise ValidationError(f"unknown argument(s): {', '.join(unknown)}")
    if missing := [n for n in tool.required if values.get(n) in (None, "")]:
        raise ValidationError(f"missing argument(s): {', '.join(missing)}")
    paginate = values.get("paginate") is True

    if name == "gitlab_api_list":
        found = [
            op
            for op in endpoints.catalog().search(str(values.get("text") or ""))
            if values.get("writes") is not True or not endpoints.reads(op.method)
        ]
        rows = [
            {**row, "reads": endpoints.reads(row["method"])}
            for row in gw.describe(found[: _limit(values)])
        ]
        return {"count": len(found), "shown": len(rows), "operations": rows}
    if name == "gitlab_api_describe":
        op = endpoints.catalog().get(str(values["name"]))
        return {**op.view(), "reads": endpoints.reads(op.method)}
    if name == "gitlab_api_call":
        op = endpoints.catalog().get(str(values["name"]))
        if not endpoints.reads(op.method):
            raise GuardError(
                f"{op.name} writes; gitlab_api_call only reads", detail=WRITES_ELSEWHERE
            )
        made = gw.call(op, gw.Arguments(params=_params(values)))
        return _send(made, paginate)
    if name == "gitlab_api_request":
        made = gw.raw_call(
            "GET", endpoints.api_path(str(values["path"])), gw.Arguments(params=_params(values))
        )
        return _send(made, paginate)
    settings = project_module.load()
    if name == "gitlab_repos":
        groups = values.get("groups") or list(settings.groups)
        if not isinstance(groups, list):
            raise ValidationError("groups is a list of group paths")
        where = values.get("workspace") or settings.workspace
        return work.repos(
            _send,
            [str(g) for g in groups],
            workspace=Path(str(where)).expanduser() if where else None,
            include_archived=values.get("include_archived") is True,
        )
    until = values.get("until")
    return work.reviews(
        _send,
        since=work.day(str(values["since"]), "since"),
        until=work.day(str(until), "until") if until else None,
        pattern=work.ticket_regex(values.get("ticket_pattern") or settings.ticket_pattern),
    )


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
