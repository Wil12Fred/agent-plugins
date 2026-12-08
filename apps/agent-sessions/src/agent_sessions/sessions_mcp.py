"""MCP tools for one session to find and talk to another, within what its agent allows.

``sessions_list`` shows the live sessions of agents the caller may write to, ``session_last``
reads one's last answer, and ``session_send`` gives it a message and waits (up to a limit) for
the reply. Served by ``mcp-hub`` at ``/sessions/mcp`` (entry point ``agent_plugins.mcp``:
``sessions``).

Who may do what:

* **The caller** is the session whose signed name arrives in :data:`caller.HEADER`. The
  session manager adds it at launch to every server the routes file lists under
  ``identify``; a missing or forged header means no caller.
* **A session's agent** is, for a session the session manager started, its profile's
  ``agent`` as the session manager recorded it; for any other, the ``agents_dir`` agent it is
  named after (``<agent>`` or ``<agent>-<more>``). A session with no agent is not listed:
  nobody declared what it is for.
* **Writing** needs a caller whose agent lists the target's in ``talks_to`` (``"*"``: any).
  Reading follows the same rule. A session with no caller (opened by hand) may list and read
  every agent's sessions, and write to none.
"""

from __future__ import annotations

import asyncio
import json
import tomllib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore import agentprofile
from opscore.errors import BridgeError, ConfigError, GuardError, NotFoundError, ValidationError

from agent_sessions import caller as caller_mod
from agent_sessions.sessions import Sessions

WAIT_DEFAULT = 120
WAIT_LIMIT = 300
LISTED = 200

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "sessions_list",
        "description": (
            "The live sessions you may talk to: their name, agent, what the agent is for, engine "
            "and whether they are busy. Only agents yours lists in talks_to appear."
        ),
        "schema": {"type": "object", "properties": {}},
    },
    {
        "name": "session_last",
        "description": "Read a session's last answer, without writing to it.",
        "schema": {
            "type": "object",
            "properties": {"session": {"type": "string", "description": "Its name."}},
            "required": ["session"],
        },
    },
    {
        "name": "session_send",
        "description": (
            "Give a session a message, signed with your name, and wait for its answer up to "
            f"wait_seconds (default {WAIT_DEFAULT}, at most {WAIT_LIMIT}). If it is still "
            "working when the wait ends, read the answer later with session_last."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "session": {"type": "string", "description": "Its name."},
                "message": {"type": "string"},
                "wait_seconds": {"type": "integer", "minimum": 0, "maximum": WAIT_LIMIT},
            },
            "required": ["session", "message"],
        },
    },
)


# --- who is who -------------------------------------------------------------
@dataclass(frozen=True)
class Agent:
    name: str
    description: str
    talks_to: tuple[str, ...]

    def may_talk_to(self, other: str) -> bool:
        return other != "" and ("*" in self.talks_to or other in self.talks_to)


@dataclass
class Directory:
    """Which agent a session runs.

    A session the session manager started is looked up in its own record (``managed``:
    session → the agent folder of the profile that launched it, ``None`` for a worker that runs
    no agent). Only a session it did not start is judged by its name: the ``agents_dir`` agent
    named exactly so, else the longest ``<agent>-<more>`` prefix.
    """

    managed: Mapping[str, Path | None] = field(default_factory=dict)
    agents_dir: Path | None = None
    loaded: dict[Path, Agent | None] = field(default_factory=dict)

    def _load(self, folder: Path) -> Agent | None:
        if folder not in self.loaded:
            try:
                found, _ = agentprofile.load(folder)
                self.loaded[folder] = Agent(found.name, found.description, found.talks_to)
            except ConfigError:
                self.loaded[folder] = None
        return self.loaded[folder]

    def _folder(self, name: str) -> Path | None:
        if self.agents_dir is None or not agentprofile.NAME.match(name):
            return None
        folder = self.agents_dir / name
        return folder if (folder / "agent.toml").is_file() else None

    def agent_of(self, session: str) -> Agent | None:
        if not session:
            return None
        if session in self.managed:
            folder = self.managed[session]
            return self._load(folder) if folder is not None else None
        parts = session.split("-")
        for size in range(len(parts), 0, -1):  # the exact name, then the longest prefix
            if (found := self._folder("-".join(parts[:size]))) is not None:
                return self._load(found)
        return None


@dataclass(frozen=True)
class Caller:
    session: str | None
    agent: Agent | None

    @property
    def identified(self) -> bool:
        return self.session is not None

    def may_see(self, target: str, agent: Agent) -> bool:
        if target == self.session:
            return False
        if not self.identified:
            return True
        return self.agent is not None and self.agent.may_talk_to(agent.name)

    def may_write(self, target: str, agent: Agent) -> bool:
        return self.identified and self.may_see(target, agent)


def caller(header: str | None, secret: bytes | None, directory: Directory) -> Caller:
    """A signed caller was launched by the session manager, so only its record names its
    agent: one the record no longer holds has none, and may write to nobody."""
    session = caller_mod.verify(secret, header)
    folder = directory.managed.get(session) if session else None
    return Caller(session, directory._load(folder) if folder is not None else None)


# --- the tools --------------------------------------------------------------
def _rows(sessions: Sessions) -> Iterable[dict[str, Any]]:
    return sessions.list_all(active_only=True, limit=LISTED)


def visible(
    who: Caller, sessions: Sessions, directory: Directory
) -> list[tuple[dict[str, Any], Agent]]:
    found: list[tuple[dict[str, Any], Agent]] = []
    for row in _rows(sessions):
        name = str(row.get("name") or "")
        agent = directory.agent_of(name)
        if agent is not None and row.get("pid") and who.may_see(name, agent):
            found.append((row, agent))
    return found


def _target(
    name: str, who: Caller, sessions: Sessions, directory: Directory
) -> tuple[dict[str, Any], Agent]:
    if not name.strip():
        raise ValidationError("session: name one; sessions_list shows them")
    for row, agent in visible(who, sessions, directory):
        if row.get("name") == name:
            return row, agent
    raise NotFoundError(
        f"no live session {name!r} you may talk to",
        detail="sessions_list shows the ones you may; your agent's talks_to decides",
    )


def call(
    name: str,
    arguments: Mapping[str, Any],
    who: Caller,
    sessions: Sessions,
    directory: Directory,
) -> dict[str, Any]:
    """One tool call, transport-free: what the tests drive."""
    if name == "sessions_list":
        return {
            "you": who.session or "(no caller: read-only)",
            "sessions": [
                {
                    "session": row.get("name"),
                    "agent": agent.name,
                    "about": agent.description,
                    "engine": row.get("engine"),
                    "status": row.get("status"),
                    "project": row.get("project"),
                    "can_send": who.may_write(str(row.get("name")), agent),
                }
                for row, agent in visible(who, sessions, directory)
            ],
        }
    target = str(arguments.get("session") or "")
    if name == "session_last":
        row, _ = _target(target, who, sessions, directory)
        return {"session": target, "answer": sessions.last_response(str(row["sid"]))}
    if name == "session_send":
        message = str(arguments.get("message") or "").strip()
        if not message:
            raise ValidationError("message: say something")
        wait = arguments.get("wait_seconds", WAIT_DEFAULT)
        if not isinstance(wait, int) or isinstance(wait, bool) or not 0 <= wait <= WAIT_LIMIT:
            raise ValidationError(f"wait_seconds: a whole number from 0 to {WAIT_LIMIT}")
        row, agent = _target(target, who, sessions, directory)
        if not who.may_write(target, agent):
            raise GuardError(
                f"you may not write to {target!r}",
                detail="only a session the session manager launched, whose agent lists "
                f"{agent.name!r} in talks_to, may write to it",
            )
        sender = who.agent.name if who.agent else "?"
        signed = f"[from session {who.session} (agent {sender})]\n{message}"
        answer = sessions.dispatch(f"{row['sid']} {signed}", wait=wait)
        return {"session": target, "answer": answer}
    raise ValueError(f"unknown MCP tool: {name}")


# --- serving ----------------------------------------------------------------
def _require_mcp() -> None:
    try:
        import mcp  # noqa: F401
    except ImportError as exc:
        raise ConfigError(
            "the MCP server needs the `mcp` package",
            detail="install agent-sessions with its extra: agent-sessions[mcp]",
        ) from exc


@dataclass
class World:
    sessions: Sessions
    directory: Directory
    secret: bytes | None


def world() -> World:
    """Read fresh on every call: routes, agents and the key may change while the hub runs."""
    from agent_sessions import core, routes
    from agent_sessions import settings as settings_mod

    settings = settings_mod.load()
    plugins = core.registry(settings)
    loaded = routes.load(settings, plugins.workers())
    records = core.store(settings, loaded, core.Seams())
    # Every session it recorded counts as its own, a profile since removed included (no agent).
    managed: dict[str, Path | None] = dict.fromkeys(records.instances())
    for session, worker in loaded.workers(records.instances(), records.engines()).items():
        profile = loaded.profiles.get(worker.profile)
        agent = profile.keys.get("agent") if profile is not None else None
        managed[session] = Path(str(agent)) if agent else None
    for session, name in records.instances().items():
        if session not in managed or managed[session] is None:
            profile = loaded.profiles.get(name)
            agent = profile.keys.get("agent") if profile is not None else None
            managed[session] = Path(str(agent)) if agent else None
    folder: Path | None = None
    if settings.routes_file.is_file():
        raw = tomllib.loads(settings.routes_file.read_text(encoding="utf-8"))
        if isinstance(raw.get("agents_dir"), str):
            folder = Path(raw["agents_dir"]).expanduser()
    secret = caller_mod.key(caller_mod.key_path(settings.state_file), create=False)
    return World(core.sessions_only(settings), Directory(managed, folder), secret)


def build_server(make: Callable[[], World]) -> Any:
    _require_mcp()
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server("agent-sessions-sessions")

    async def handle_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t["name"], description=t["description"], input_schema=t["schema"])
                for t in TOOLS
            ]
        )

    async def handle_call_tool(ctx: Any, params: Any) -> Any:
        request = getattr(ctx, "request", None)
        header = request.headers.get(caller_mod.HEADER) if request is not None else None
        try:
            arguments = params.arguments or {}

            def run() -> dict[str, Any]:
                now = make()
                who = caller(header, now.secret, now.directory)
                return call(params.name, arguments, who, now.sessions, now.directory)

            payload = await asyncio.to_thread(run)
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


def hosted() -> Any:
    """What ``mcp-hub`` serves at ``/sessions/mcp``."""
    return build_server(world)
