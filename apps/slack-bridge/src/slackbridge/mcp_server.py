"""MCP tools backed by the same Slack identity as the bridge and the session manager's routes."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import os
import re
import shlex
import signal
import subprocess
from dataclasses import dataclass, replace
from typing import Any

from opscore.errors import ConfigError

from slackbridge.api import SlackAPI
from slackbridge.config import SlackConfig

_HTTP_HEADERS: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "slackbridge_http_headers", default=None
)

_TS = re.compile(r"\d{10}(\.\d{1,6})?")
KINDS = ("answer", "ask", "escalate")
MAX_REPLY_CHARS = 3500
CHECK_SECONDS = 120

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "slack_read_thread",
        "description": "Read one watched Slack thread, including its parent and replies.",
        "schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Slack channel id."},
                "thread_ts": {"type": "string", "description": "Parent Slack timestamp."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "required": ["channel", "thread_ts"],
        },
    },
    {
        "name": "slack_read_channel",
        "description": (
            "List the latest top-level messages of a watched Slack channel, newest first, "
            "each with its reply_count; open one with slack_read_thread. has_more is true "
            "when older messages in the range were not returned (raise limit or move oldest)."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Slack channel id."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "oldest": {
                    "type": "string",
                    "description": "Only messages after this Slack timestamp.",
                },
            },
            "required": ["channel"],
        },
    },
    {
        "name": "slack_reply",
        "description": (
            "Post a reply in a thread of a watched Slack channel as the configured user. "
            "kind=answer (the default) states facts and must pass the configured grounding "
            "check (SLACK_REPLY_CHECK) with its sources; ask (requesting missing data) and "
            "escalate (a ticket or hand-off) are not checked. sources are checked, never posted."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string"},
                "thread_ts": {"type": "string"},
                "text": {"type": "string", "maxLength": MAX_REPLY_CHARS},
                "kind": {"type": "string", "enum": list(KINDS), "default": "answer"},
                "sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Internal references the check verifies; not posted.",
                },
            },
            "required": ["channel", "thread_ts", "text"],
        },
    },
    {
        "name": "slack_edit",
        "description": (
            "Edit a thread reply authored by the configured user in a watched Slack channel. "
            "The new text is checked like slack_reply: kind=answer (the default) must pass "
            "SLACK_REPLY_CHECK with its sources."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string"},
                "message_ts": {"type": "string"},
                "text": {"type": "string", "maxLength": MAX_REPLY_CHARS},
                "kind": {"type": "string", "enum": list(KINDS), "default": "answer"},
                "sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Internal references the check verifies; not posted.",
                },
            },
            "required": ["channel", "message_ts", "text"],
        },
    },
)


@dataclass(frozen=True)
class Access:
    """Whose token the tools act with, and where they may."""

    config: SlackConfig
    channels: frozenset[str]
    """The channels of ours some route watches (:func:`agent_sessions.routes.watched`)."""

    others: tuple[Access, ...] = ()
    """The same for each other app: a channel is read and written as the app whose it is."""

    def of(self, channel: str) -> Access | None:
        """The app some route watches ``channel`` with; ``None`` when none does."""
        mine = [a for a in (self, *self.others) if channel in a.channels]
        if len(mine) > 1:
            raise ValueError(f"channel {channel!r} is watched by several apps: its routes need via")
        return mine[0] if mine else None


def _message(message: dict[str, Any]) -> dict[str, Any]:
    """Return the safe, non-token subset of a Slack message."""
    return {
        "ts": message.get("ts", ""),
        "user": message.get("user") or message.get("bot_id") or "",
        "text": message.get("text", ""),
        "files": [f.get("name") or f.get("title") or "" for f in message.get("files") or []],
    }


def _top_level(message: dict[str, Any]) -> bool:
    """A message a thread can be opened from: not a reply also sent to the channel
    (``thread_broadcast``), not a join/topic/purpose notice."""
    if message.get("thread_ts") not in (None, message.get("ts")):
        return False
    return message.get("subtype") in (None, "file_share", "bot_message")


def _grounded(command: str | None, text: str, sources: list[str]) -> None:
    """Refuse an answer the configured check does not call grounded (or cannot judge)."""
    command = (command or "").strip() or None  # a blank value is unset, not a command
    if command is None:
        from opscore.errors import ConfigError

        raise ConfigError(
            "an answer needs a grounding check: set SLACK_REPLY_CHECK (or exactly `off`); "
            "post it as kind=ask or kind=escalate if it states no fact"
        )
    if command == "off":
        return
    # One source per line, so a source with spaces stays whole.
    body = text if not sources else text + "\n\nsources:\n" + "\n".join(sources)
    returncode, stdout, stderr = _run_check([*shlex.split(command), "--kind", "answer"], body)
    try:
        verdict = json.loads(stdout.strip().splitlines()[-1])
        if not isinstance(verdict, dict):
            raise ValueError(f"its last line is {type(verdict).__name__}, not a JSON object")
    except (ValueError, IndexError) as exc:
        said = stderr.strip().splitlines()[-1:] or [str(exc)]
        raise ValueError(
            f"the grounding check gave no verdict (exit {returncode}), not posted: {said[0]}"
        ) from exc
    data = verdict["data"] if isinstance(verdict.get("data"), dict) else verdict
    grounded = verdict.get("grounded") is True or data.get("grounded") is True
    if returncode != 0 or not grounded:
        reason = data.get("reason") or verdict.get("message") or "not grounded"
        raise ValueError(
            f"ungrounded answer, not posted: {reason}. Cite a verified source, or post it "
            "as kind=ask / kind=escalate if it states no fact"
        )


def _run_check(argv: list[str], body: str) -> tuple[int, str, str]:
    """Run the checker in its own process group, killed whole when it overruns."""
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise ValueError(f"the grounding check did not run, not posted: {exc}") from exc
    try:
        out, err = proc.communicate(body, timeout=CHECK_SECONDS)
    except subprocess.TimeoutExpired as exc:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        # A descendant that left the group may still hold the pipes: do not wait on them.
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe:
                with contextlib.suppress(OSError):
                    pipe.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        raise ValueError(
            f"the grounding check did not finish in {CHECK_SECONDS}s, not posted"
        ) from exc
    return proc.returncode, out, err


def _content(arguments: dict[str, Any]) -> tuple[str, str, list[str]]:
    """The kind, text and sources of a reply or an edit, validated before any Slack call."""
    kind = arguments.get("kind") or "answer"
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    text = arguments.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty reply")
    if len(text) > MAX_REPLY_CHARS:
        raise ValueError(f"reply is {len(text)} chars; at most {MAX_REPLY_CHARS}")
    sources = arguments.get("sources") or []
    if not isinstance(sources, list) or not all(isinstance(x, str) for x in sources):
        raise ValueError("sources must be a list of strings")
    if any("\n" in x or "\r" in x for x in sources):
        raise ValueError("a source is one line; pass several as separate items")
    return str(kind), text, [x for x in sources if x.strip()]


def _thread_parent(api: SlackAPI, channel: str, ts: str) -> dict[str, Any]:
    """Resolve and validate a top-level thread parent."""
    messages = api.replies(channel, ts, limit=1)
    parent = messages[0] if messages else {}
    if not parent or parent.get("ts") != ts or parent.get("thread_ts") not in (None, ts):
        raise ValueError(f"{ts} is not a top-level thread parent")
    return parent


def _editable_reply(api: SlackAPI, channel: str, ts: str, user_id: str) -> dict[str, Any]:
    """Resolve a message and enforce the same edit safety rules as slack-edit."""
    messages = api.replies(channel, ts, limit=200)
    message = next((item for item in messages if item.get("ts") == ts), None)
    if not message:
        raise ValueError(f"{ts} is not a message in {channel}")
    if message.get("thread_ts") in (None, ts):
        raise ValueError(f"{ts} is not a thread reply; only thread replies can be edited")
    if message.get("user") != user_id:
        raise ValueError(f"{ts} was not posted by this account; refusing to edit")
    return message


def _call(
    name: str,
    arguments: dict[str, Any],
    allowed: Access,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    channel = str(arguments.get("channel", ""))
    mine = allowed.of(channel)
    if mine is None and name in {"slack_read_thread", "slack_read_channel"}:
        from agent_sessions.authorization import authorize

        # The HTTP adapter supplies this through the request context in the next layer.
        session = authorize((headers or {}).get("x-agent-session"), "slack_read_all_channels")
        if session:
            mine = allowed
    if mine is None:
        # These tools act with the operator's own token and are driven by a session that
        # reads untrusted text: outside the routes' channels they must do nothing.
        raise ValueError(f"channel {channel!r} is not watched by any route")
    if name == "slack_read_thread":
        ts = str(arguments["thread_ts"])
        limit = min(max(int(arguments.get("limit") or 50), 1), 200)
        messages = SlackAPI.user(mine.config).replies(channel, ts, limit=limit)
        return {
            "channel": channel,
            "thread_ts": ts,
            "parent": _message(messages[0]) if messages else None,
            "replies": [_message(message) for message in messages[1:]],
        }
    if name == "slack_read_channel":
        limit = min(max(int(arguments.get("limit") or 20), 1), 100)
        oldest = str(arguments.get("oldest") or "")
        if oldest and not _TS.fullmatch(oldest):
            raise ValueError(f"oldest {oldest!r} is not a Slack timestamp")
        found, more = SlackAPI.user(mine.config).history_page(channel, limit=limit, oldest=oldest)
        return {
            "channel": channel,
            "messages": [
                _message(m) | {"reply_count": int(m.get("reply_count") or 0)}
                for m in found
                if _top_level(m)
            ],
            "has_more": more,
        }
    if name == "slack_reply":
        kind, text, sources = _content(arguments)
        api = SlackAPI.user(mine.config)
        thread_ts = str(arguments["thread_ts"])
        _thread_parent(api, channel, thread_ts)
        if kind == "answer":
            _grounded(allowed.config["reply_check"], text, sources)
        ts = api.post(channel, text, thread_ts=thread_ts)
        return {"channel": channel, "thread_ts": thread_ts, "kind": kind, "ts": ts}
    if name == "slack_edit":
        # An edit is a new text: the same gate, or an `ask` could be edited into a claim.
        kind, text, sources = _content(arguments)
        api = SlackAPI.user(mine.config)
        message_ts = str(arguments["message_ts"])
        _editable_reply(api, channel, message_ts, api.auth_user_id())
        if kind == "answer":
            _grounded(allowed.config["reply_check"], text, sources)
        ts = api.edit(channel, message_ts, text)
        return {"channel": channel, "kind": kind, "ts": ts}
    raise ValueError(f"unknown MCP tool: {name}")


def build_server(allowed: Access) -> Any:
    """The MCP server, for any transport: stdio (:func:`serve`) or a host's HTTP."""
    import mcp.types as types
    from mcp.server import Server

    server: Any = Server("slackbridge")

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
                _call, params.name, params.arguments or {}, allowed, _HTTP_HEADERS.get()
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


def access() -> Access:
    """The bridge's own token, and the channels its routes watch: what ``slack-bridge mcp`` uses."""
    from agent_sessions import routes as routes_mod

    from slackbridge import cli_common
    from slackbridge.channel import SlackChannel

    settings = cli_common.settings()
    each = [
        Access(c.config, routes_mod.watched(settings, c.key))
        for c in SlackChannel().several()
        if c.takes_messages
    ]
    if not each:
        raise ConfigError("no Slack app hands its messages to the session manager")
    return replace(each[0], others=tuple(each[1:]))


class _HeaderMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.router = app.router

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        token = _HTTP_HEADERS.set({
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        })
        try:
            await self.app(scope, receive, send)
        finally:
            _HTTP_HEADERS.reset(token)


class _HostedServer:
    def __init__(self, server: Any) -> None:
        self.server = server

    def streamable_http_app(self, **kwargs: Any) -> Any:
        return _HeaderMiddleware(self.server.streamable_http_app(**kwargs))


def hosted() -> Any:
    """What an MCP host serves: the same tools, configuration and limits as ``slack-bridge mcp``."""
    server = build_server(access())
    return _HostedServer(server) if hasattr(server, "streamable_http_app") else server


def serve(allowed: Access) -> None:
    """Serve Slack tools over MCP stdio until the client disconnects."""
    from mcp.server.stdio import stdio_server

    server = build_server(allowed)

    async def run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(run())
