"""The MCP surface: the CLI's commands as tools, read-only unless asked.

A call runs `jiractl --json …` and returns its envelope, so an agent and a terminal get
the same behaviour, guards and errors. The writes are not listed without
``--allow-writes``, and then each one rehearses unless ``confirm`` is true.

Values reach the CLI as ``--option=value`` or after ``--``: a value starting with a dash
is data here, never another flag.

Three more tools reach every operation of Atlassian's published documents, through
:mod:`jiractl.gateway`: ``jira_api_list``, ``jira_api_describe`` and ``jira_api_call``. They
run in this process, since their arguments are already structured. ``jira_api_call`` refuses
an operation that does not read unless the server allows writes, and then rehearses it unless
``confirm`` is true: the same gate as the write tools above.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import GuardError, ValidationError

SERVER_NAME = "jiractl"
CALL_TIMEOUT_SECONDS = 120
CONFIRM = "--confirm-prod-write"

_KEY = {"type": "string", "description": "Issue key, e.g. PROJ-123."}
_PEOPLE = "alias, display name, email or accountId"


@dataclass(frozen=True)
class Tool:
    name: str
    command: str
    description: str
    properties: Mapping[str, Mapping[str, Any]]
    positional: tuple[str, ...] = ()
    required: tuple[str, ...] = ()
    write: bool = False

    def schema(self) -> dict[str, Any]:
        properties = dict(self.properties)
        if self.write:
            properties["confirm"] = {
                "type": "boolean",
                "description": "Really write. Without it the call only rehearses.",
            }
        return {
            "type": "object",
            "properties": properties,
            "required": list(self.required),
            "additionalProperties": False,
        }


TOOLS: tuple[Tool, ...] = (
    Tool(
        "jira_get",
        "get",
        "Fetch one JIRA issue: summary, status, assignee. `full` returns every field.",
        {"key": _KEY, "full": {"type": "boolean"}},
        positional=("key",),
        required=("key",),
    ),
    Tool(
        "jira_search",
        "search",
        "Search JIRA with JQL, or with a saved profile of the project (one of the two).",
        {
            "jql": {"type": "string"},
            "profile": {"type": "string", "description": "A profile from .jiractl.toml."},
            "pending": {"type": "boolean", "description": "Only with a profile."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        },
        positional=("jql",),
    ),
    Tool(
        "jira_comments",
        "comments",
        "List an issue's comments. `body` also returns what they say, links and attachment "
        "ids included; `id` returns only that comment.",
        {
            "key": _KEY,
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "body": {"type": "boolean"},
            "id": {"type": "string"},
        },
        positional=("key",),
        required=("key",),
    ),
    Tool(
        "jira_transitions",
        "transitions",
        "List the workflow transitions available on an issue, with their ids.",
        {"key": _KEY},
        positional=("key",),
        required=("key",),
    ),
    Tool(
        "jira_attachments",
        "attachments",
        "List an issue's attachments.",
        {"key": _KEY},
        positional=("key",),
        required=("key",),
    ),
    Tool("jira_projects", "projects", "List the JIRA projects the account can see.", {}),
    Tool(
        "jira_whois",
        "whois",
        "Resolve a person to the accountId a mention needs.",
        {"query": {"type": "string", "description": _PEOPLE}},
        positional=("query",),
        required=("query",),
    ),
    Tool(
        "jira_whoami",
        "whoami",
        "The JIRA account this server acts as (the token's owner): "
        "account_id, display_name, email, active.",
        {},
    ),
    Tool(
        "jira_comment",
        "comment",
        "Post a comment written as markdown.",
        {
            "key": _KEY,
            "body": {"type": "string", "description": "Markdown."},
            "mention": {"type": "array", "items": {"type": "string"}, "description": _PEOPLE},
        },
        positional=("key",),
        required=("key", "body"),
        write=True,
    ),
    Tool(
        "jira_transition",
        "transition",
        "Move an issue through the workflow.",
        {"key": _KEY, "to": {"type": "string", "description": "Transition id."}},
        positional=("key",),
        required=("key", "to"),
        write=True,
    ),
    Tool(
        "jira_assign",
        "assign",
        "Give an existing issue an owner.",
        {"key": _KEY, "assignee": {"type": "string", "description": _PEOPLE}},
        positional=("key",),
        required=("key", "assignee"),
        write=True,
    ),
    Tool(
        "jira_create",
        "create",
        "Create an issue, its description written as markdown.",
        {
            "project": {"type": "string"},
            "summary": {"type": "string"},
            "assignee": {"type": "string", "description": _PEOPLE},
            "body": {"type": "string", "description": "Markdown."},
            "type": {"type": "string", "description": "Issue type name."},
            "field": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Extra fields as name=value.",
            },
        },
        required=("project", "summary", "assignee", "body"),
        write=True,
    ),
)


def listed(*, allow_writes: bool) -> tuple[Tool, ...]:
    return tuple(tool for tool in TOOLS if allow_writes or not tool.write)


# --- every operation of the published documents ------------------------------
_API = {
    "type": "string",
    "enum": ["platform", "software", "service-desk"],
    "description": "Which document: platform (default, /rest/api/3), software (boards, "
    "sprints) or service-desk.",
}
_VERSION = {"type": "string", "description": "Only for platform: 3 (default) or 2."}
_OPERATION = {
    "type": "string",
    "description": "The operation: get-issue, or its operationId getIssue.",
}
_SCALAR = {"type": ["string", "integer", "number", "boolean"]}
LIST_LIMIT = 50


@dataclass(frozen=True)
class ApiTool:
    """A tool answered here, in process, rather than by running the CLI."""

    name: str
    description: str
    properties: Mapping[str, Mapping[str, Any]]
    required: tuple[str, ...] = ()

    def schema(self, *, allow_writes: bool) -> dict[str, Any]:
        properties = dict(self.properties)
        if allow_writes and self.name == "jira_api_call":
            properties["confirm"] = {
                "type": "boolean",
                "description": "Really write. Without it a write only rehearses.",
            }
        return {
            "type": "object",
            "properties": properties,
            "required": list(self.required),
            "additionalProperties": False,
        }


API_TOOLS: tuple[ApiTool, ...] = (
    ApiTool(
        "jira_api_list",
        "Search every JIRA REST operation by words (name, path, summary, tag); each row says "
        "whether it reads. Describe one with jira_api_describe, run it with jira_api_call.",
        {
            "text": {"type": "string", "description": "Words, e.g. 'issue worklog'."},
            "api": _API,
            "version": _VERSION,
            "writes": {"type": "boolean", "description": "Only operations that write."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        },
    ),
    ApiTool(
        "jira_api_describe",
        "One JIRA REST operation: method, path, whether it reads, its parameters and body fields.",
        {"name": _OPERATION, "api": _API, "version": _VERSION},
        required=("name",),
    ),
    ApiTool(
        "jira_api_call",
        "Run one JIRA REST operation by name. `params` holds its path, query and header "
        "parameters by the API's names; `body` is the JSON body. Operations that only read "
        "run; one that writes is refused on a read-only server. `paginate` follows the pages "
        "and joins the results.",
        {
            "name": _OPERATION,
            "params": {
                "type": "object",
                "additionalProperties": {"anyOf": [_SCALAR, {"type": "array", "items": _SCALAR}]},
                "description": 'e.g. {"issueIdOrKey": "PROJ-1", "fields": ["summary"]}.',
            },
            "body": {"type": ["object", "array"], "description": "The JSON body, if any."},
            "api": _API,
            "version": _VERSION,
            "paginate": {"type": "boolean"},
            "output_mode": {
                "type": "string",
                "enum": ["json", "binary"],
                "description": (
                    "Response format. Defaults to json; binary responses require output_path."
                ),
            },
            "output_path": {
                "type": "string",
                "description": "Local path where the response is saved instead of returned inline.",
            },
        },
        required=("name",),
    ),
)
API_BY_NAME = {tool.name: tool for tool in API_TOOLS}


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int | float):
        return str(value)
    raise ValidationError(f"a parameter is text, a number or a boolean, not {value!r}")


def _optional(values: Mapping[str, Any], name: str) -> str | None:
    value = values.get(name)
    if value is None or value == "":
        return None
    return _text(value)


def api_call(name: str, values: Mapping[str, Any], *, allow_writes: bool) -> tuple[str, bool]:
    """Answer one of :data:`API_TOOLS`. Returns ``(payload, is_error)``, an envelope."""
    from opscore.errors import BridgeError

    tool = API_BY_NAME[name]
    try:
        allowed = set(tool.properties) | (
            {"confirm"} if allow_writes and tool.name == "jira_api_call" else set()
        )
        if unknown := sorted(set(values) - allowed):
            raise ValidationError(f"unknown argument(s): {', '.join(unknown)}")
        if missing := [n for n in tool.required if values.get(n) in (None, "")]:
            raise ValidationError(f"missing argument(s): {', '.join(missing)}")
        data = _api_answer(tool.name, values, allow_writes=allow_writes)
    except BridgeError as exc:
        return json.dumps({"ok": False, "command": name, **exc.as_dict()}, default=str), True
    return json.dumps({"ok": True, "command": name, "data": data}, default=str), False


def _api_answer(name: str, values: Mapping[str, Any], *, allow_writes: bool) -> Any:
    from opscore import apigateway as gw

    from jiractl import gateway

    catalog = gateway.catalog(_optional(values, "api"), _optional(values, "version"))
    if name == "jira_api_list":
        found = [
            op
            for op in catalog.search(_optional(values, "text") or "")
            if values.get("writes") is not True or not op.reads
        ]
        limit = values.get("limit") or LIST_LIMIT
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValidationError("limit is a whole number above 0")
        rows = [
            {**row, "reads": op.reads}
            for op, row in zip(found[:limit], gw.describe(found[:limit]), strict=True)
        ]
        return {"api": catalog.label, "count": len(found), "shown": len(rows), "operations": rows}

    op = catalog.get(str(values["name"]))
    if name == "jira_api_describe":
        return op.view()

    if not op.reads and not allow_writes:
        raise GuardError(
            f"{op.name} writes ({op.method} {op.path}); this server is read-only",
            detail="jira_api_call runs operations that read. A write needs a server started "
            "with --allow-writes, or `jiractl {op.name} … --confirm-prod-write` in a terminal",
        )
    params = values.get("params") or {}
    if not isinstance(params, Mapping):
        raise ValidationError("params is an object of the operation's parameters")
    arguments = gw.Arguments(
        params={
            str(key): [_text(v) for v in value] if isinstance(value, list) else [_text(value)]
            for key, value in params.items()
        }
    )
    body = values.get("body")
    if body is not None:
        from opscore.rest import loads

        body = loads(json.dumps(body))  # a float in JSON becomes an exact Decimal
    made = gw.call(op, arguments, body)
    output_mode = values.get("output_mode") or "json"
    output_path = values.get("output_path")
    if output_mode not in {"json", "binary"}:
        raise ValidationError("output_mode must be json or binary")
    if output_mode == "binary" and not output_path:
        raise ValidationError("output_path is required when output_mode is binary")
    return gateway.execute(
        made,
        reads=op.reads,
        in_body=gw.pages_in_body(op, *gateway.PAGING),
        paginate=values.get("paginate") is True,
        dry_run=not op.reads and values.get("confirm") is not True,
        confirmed=values.get("confirm") is True,
        output_mode=output_mode,
        output_path=str(output_path) if output_path else None,
    )


def arguments(tool: Tool, values: Mapping[str, Any]) -> list[str]:
    """The `jiractl` arguments for one call. Raises ``ValueError`` for a wrong call."""
    allowed = set(tool.properties) | ({"confirm"} if tool.write else set())
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise ValueError(f"unknown argument(s): {', '.join(unknown)}")
    missing = [name for name in tool.required if values.get(name) in (None, "")]
    if missing:
        raise ValueError(f"missing argument(s): {', '.join(missing)}")

    argv = ["--json", tool.command]
    for name in tool.properties:
        value = values.get(name)
        if name in tool.positional or value is None or value is False:
            continue
        if value is True:
            argv.append(f"--{name}")
        else:
            argv += [f"--{name}={item}" for item in (value if isinstance(value, list) else [value])]
    if tool.write:
        argv.append(CONFIRM if values.get("confirm") is True else "--dry-run")
    given = [str(values[name]) for name in tool.positional if values.get(name) not in (None, "")]
    return [*argv, "--", *given] if given else argv


def call(name: str, values: Mapping[str, Any], *, allow_writes: bool) -> tuple[str, bool]:
    """Run one tool. Returns `(payload, is_error)`."""
    if name in API_BY_NAME:
        return api_call(name, values, allow_writes=allow_writes)
    tool = next((t for t in listed(allow_writes=allow_writes) if t.name == name), None)
    if tool is None:
        return _error("UnknownTool", name), True
    try:
        argv = arguments(tool, values)
    except ValueError as exc:
        return _error("ValidationError", str(exc)), True
    try:
        done = subprocess.run(
            [str(Path(sys.executable).with_name("jiractl")), *argv],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=CALL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return _error("Timeout", f"no answer in {CALL_TIMEOUT_SECONDS} s"), True
    # An empty stdout is a crash: stderr stays here, since a traceback can carry a header.
    payload = done.stdout.strip() or _error("Unexpected", f"exit code {done.returncode}")
    return payload, done.returncode != 0


def _error(kind: str, message: str) -> str:
    return json.dumps({"ok": False, "error": kind, "message": message})


def build_server(*, allow_writes: bool = False) -> Any:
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
                    annotations=types.ToolAnnotations(read_only_hint=not tool.write),
                )
                for tool in listed(allow_writes=allow_writes)
            ]
            + [
                types.Tool(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.schema(allow_writes=allow_writes),
                    annotations=types.ToolAnnotations(
                        read_only_hint=not (allow_writes and tool.name == "jira_api_call")
                    ),
                )
                for tool in API_TOOLS
            ]
        )

    async def handle_call_tool(_ctx: Any, params: Any) -> Any:
        payload, is_error = await asyncio.to_thread(
            call, params.name, params.arguments or {}, allow_writes=allow_writes
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=payload)], is_error=is_error
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def hosted() -> Any:
    """What an MCP host serves: the read-only tools. Writes stay with the command line."""
    return build_server(allow_writes=False)


def serve(*, allow_writes: bool = False) -> None:
    """Run the server on stdio until the client disconnects."""
    from mcp.server.stdio import stdio_server

    server = build_server(allow_writes=allow_writes)

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())
