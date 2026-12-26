"""warden as MCP tools: status, leases, a guarded restart and spare ports.

``warden_restart`` restarts only with ``confirm: true`` (``dry_run: true`` rehearses), the
guard the command line has. ``run`` and ``lease`` are not tools: each wraps the lifetime of a
command on this machine, and a tool call has no command to wrap. ``warden_port`` needs the
``pid`` that holds the ports: the host's own process lives as long as the host, so ports held
by it would never come back.

Served by ``mcp-hub`` at ``/warden/mcp`` (entry point ``agent_plugins.mcp``: ``warden``).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from opscore.errors import BridgeError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write

from warden import config, machine, ports, runtime, services, status

SERVER_NAME = "warden"


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: Mapping[str, Mapping[str, Any]]
    required: tuple[str, ...] = ()
    read_only: bool = True

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": dict(self.properties),
            "required": list(self.required),
            "additionalProperties": False,
        }


_WHO = {"type": "string", "description": "Who asks: a session, a person, a job."}

TOOLS: tuple[Tool, ...] = (
    Tool(
        "warden_status",
        "This machine now: leases (holder, pid, age), the heavy-job queue and who runs, load, "
        "memory and /tmp, each declared service's unit state and health, and what is stale.",
        {},
    ),
    Tool("warden_leases", "Every lease held or waited for: resource, mode, who, pid, age.", {}),
    Tool(
        "warden_restart",
        "Restart a declared service, or a group in its order, holding the leases, waiting for "
        "idle and polling health. Refused without confirm: true; dry_run: true rehearses.",
        {
            "target": {"type": "string", "description": "A service or a group."},
            "who": _WHO,
            "only": {"type": "boolean", "description": "One member of a group alone."},
            "force": {"type": "boolean", "description": "Restart even if not idle in time."},
            "wait": {"type": "number", "minimum": 0, "description": "Seconds to wait for leases."},
            "dry_run": {"type": "boolean"},
            "confirm": {"type": "boolean", "description": "Actually restart."},
        },
        required=("target", "who"),
        read_only=False,
    ),
    Tool(
        "warden_port",
        "Free TCP ports from the configured range, held until process `pid` exits or "
        "`warden release`.",
        {
            "who": _WHO,
            "pid": {"type": "integer", "description": "The process the ports belong to."},
            "count": {"type": "integer", "minimum": 1, "maximum": 64},
        },
        required=("who", "pid"),
        read_only=False,
    ),
)


def _text(values: Mapping[str, Any], key: str) -> str:
    found = values.get(key)
    if not isinstance(found, str) or not found.strip():
        raise ValidationError(f"`{key}` is required text")
    return " ".join(found.split())


def _restart(values: Mapping[str, Any], host: machine.Host) -> Any:
    machine_ = config.current()
    found = services.plan(machine_, _text(values, "target"), only=bool(values.get("only")))
    intent = WriteIntent(
        action=f"restart {', '.join(s.unit for s in found.services)}",
        target=found.target,
        consequence=Consequence.LOCAL_PROCESS,
    )
    if not check_write(
        intent, dry_run=bool(values.get("dry_run")), confirmed=values.get("confirm") is True
    ):
        return {"would_restart": services.rehearse(machine_, found)}
    wait = values.get("wait")
    said: list[str] = []
    outcome = services.restart(
        machine_,
        found,
        host,
        runtime.root(),
        who=_text(values, "who"),
        wait=float(wait) if isinstance(wait, int | float) else None,
        force=bool(values.get("force")),
        say=said.append,
    )
    if outcome.failed:
        raise services.RestartError(
            f"{outcome.failed} failed; the members after it were not restarted",
            detail=json.dumps(outcome.rows, default=str),
        )
    return {"services": outcome.rows, "said": said}


def answer(name: str, values: Mapping[str, Any], host: machine.Host | None = None) -> Any:
    h = host or machine.Host()
    if name == "warden_status":
        return status.gather(config.current(), h, runtime.root())
    if name == "warden_leases":
        return status.lease_rows(runtime.root(), h.clock.now())
    if name == "warden_restart":
        return _restart(values, h)
    if name == "warden_port":
        pid = values.get("pid")
        count = values.get("count", 1)
        if not isinstance(pid, int) or isinstance(pid, bool):
            raise ValidationError("`pid` is the process the ports belong to")
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValidationError("`count` is a whole number")
        found = ports.lease(
            runtime.root(),
            config.current().need_ports(),
            who=_text(values, "who"),
            pid=pid,
            count=count,
            now=h.clock.now(),
        )
        return {"ports": found, "pid": pid}
    raise ValidationError(f"no tool {name!r}")


def call(
    name: str, values: Mapping[str, Any], answering: Callable[..., Any] = answer
) -> tuple[str, bool]:
    """Run one tool. Returns ``(payload, is_error)``: the CLI's ``--json`` envelope."""
    try:
        data = answering(name, values)
    except BridgeError as exc:
        return json.dumps({"ok": False, "command": name, **exc.as_dict()}, default=str), True
    return json.dumps({"ok": True, "command": name, "data": data}, default=str), False


def build_server() -> Any:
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
                    annotations=types.ToolAnnotations(read_only_hint=tool.read_only),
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
    """What ``mcp-hub`` serves at ``/warden/mcp``."""
    return build_server()
