"""An agent profile, written once in a neutral format and translated by each engine at launch.

A profile is a folder::

    <agent>/
      agent.toml     name, description, prompt file, skills, MCP servers, one table per engine
      prompt.md      the prompt, as Markdown

``agent.toml``::

    name = "reviewer"
    description = "Reviews merge requests; never writes the code it reviews."
    prompt = "prompt.md"                  # relative to the folder; this is the default
    skills = ["reviewing-a-merge-request"]
    mcp_servers = ["code", "tracker"]     # capabilities: the deployment says what each one is

    [mcp_servers_inline.scratch]          # or a server defined here, with its transport
    url = "http://127.0.0.1:9000/mcp"

    [claude]                              # only what Claude Code reads; see each engine
    model = "opus"

    [codex]
    model = "gpt-5"

Only what both engines can take means the same thing in both is shared. Tool names, hooks and
model names are each engine's own, so they live in that engine's table, and a key an engine does
not translate is reported by the engine rather than dropped. The spec this implements is
``specs/agents-and-workers/README.md``.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

FILE = "agent.toml"
DEFAULT_PROMPT = "prompt.md"
NAME = re.compile(r"^[a-z][a-z0-9-]*$")
"""Both engines take an agent name as a flag value and a key: lowercase, digits and ``-``."""
SERVER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
"""A server name becomes a tool prefix (``mcp__<name>__``) and a dotted config key in Codex
(``mcp_servers.<name>.url``): a dot or a space would split it."""
ENGINES = frozenset({"claude", "codex"})
KEYS = frozenset(
    {"name", "description", "prompt", "skills", "mcp_servers", "mcp_servers_inline", "talks_to"}
)


@dataclass(frozen=True)
class McpServer:
    """One MCP server: an HTTP URL, or a command with its arguments."""

    url: str | None = None
    command: str | None = None
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    """Environment of a command server: a token it needs must reach it, or it answers empty."""
    headers: Mapping[str, str] = field(default_factory=dict)
    """Headers of an HTTP server."""

    def as_dict(self) -> dict[str, Any]:
        """The server as Claude Code's ``.mcp.json`` writes it."""
        if self.url:
            out: dict[str, Any] = {"type": "http", "url": self.url}
            if self.headers:
                out["headers"] = dict(self.headers)
            return out
        out = {"type": "stdio", "command": self.command, "args": list(self.args)}
        if self.env:
            out["env"] = dict(self.env)
        return out


@dataclass(frozen=True)
class AgentProfile:
    """A loaded profile. ``engines`` keeps each engine's table as written, for it to read."""

    name: str
    description: str
    prompt: str
    folder: Path
    skills: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    """MCP servers named by capability, resolved by the deployment (:meth:`mcp_servers`)."""
    inline_servers: Mapping[str, McpServer] = field(default_factory=dict)
    engines: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    talks_to: tuple[str, ...] = ()
    """The agents whose sessions this one may write to (``"*"``: any). Empty: none."""

    def may_talk_to(self, agent: str) -> bool:
        return agent != "" and ("*" in self.talks_to or agent in self.talks_to)

    def engine(self, name: str) -> Mapping[str, Any]:
        """The table of one engine, empty when the profile has none."""
        return self.engines.get(name, {})

    def mcp_servers(self, deployment: Mapping[str, McpServer]) -> dict[str, McpServer]:
        """Every server this agent asks for. A capability the deployment does not map is a
        refusal naming it: an agent started without the tracker it was written for answers
        as if the tracker had nothing, which reads like evidence."""
        missing = [c for c in self.capabilities if c not in deployment]
        if missing:
            raise ConfigError(
                f"agent {self.name!r}: no MCP server for {', '.join(missing)}",
                detail="map each capability to a server in the worker's 'mcp_servers' "
                "(name = url, or name = {command, args})",
            )
        servers = {c: deployment[c] for c in self.capabilities}
        servers.update(self.inline_servers)
        return servers


SERVER_KEYS = frozenset({"url", "headers", "command", "args", "env"})


def _pairs(value: Any, where: str, key: str) -> dict[str, str]:
    if not isinstance(value, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise ConfigError(f"{where}: {key!r} must be a table of strings")
    return dict(value)


def server(value: Any, where: str) -> McpServer:
    """A server from ``"http://…"``, ``{url, headers}`` or ``{command, args, env}``. A key it
    does not know is refused: dropping one (a token in ``env``) starts a server that answers
    empty, which reads like evidence."""
    if isinstance(value, str) and value.strip():
        return McpServer(url=value.strip())
    if isinstance(value, Mapping):
        if extra := sorted(set(value) - SERVER_KEYS):
            raise ConfigError(
                f"{where}: unknown MCP server key {extra[0]!r}",
                detail="a server takes url and headers, or command, args and env",
            )
        url, command, args = value.get("url"), value.get("command"), value.get("args", [])
        if isinstance(url, str) and url.strip() and command is None and "env" not in value:
            return McpServer(
                url=url.strip(), headers=_pairs(value.get("headers", {}), where, "headers")
            )
        if (
            isinstance(command, str)
            and command.strip()
            and url is None
            and "headers" not in value
            and isinstance(args, list)
            and all(isinstance(a, str) for a in args)
        ):
            return McpServer(
                command=command.strip(),
                args=tuple(args),
                env=_pairs(value.get("env", {}), where, "env"),
            )
    raise ConfigError(
        f"{where}: an MCP server is a URL, {{url = …}} or {{command = …, args = […]}}",
        detail=f"got {value!r}",
    )


def server_name(name: Any, where: str) -> str:
    if not isinstance(name, str) or not SERVER_NAME.match(name):
        raise ConfigError(
            f"{where}: MCP server name {name!r} must be letters, digits, '_' and '-'",
            detail="it becomes the tool prefix mcp__<name>__ and a Codex config key",
        )
    return name


def servers(value: Any, where: str) -> dict[str, McpServer]:
    """A table of servers by name, as a worker maps capabilities."""
    if not isinstance(value, Mapping):
        raise ConfigError(f"{where}: must be a table of name = server")
    return {server_name(k, where): server(v, f"{where}.{k}") for k, v in value.items()}


def _strings(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"{where}: must be a list of non-empty strings")
    return tuple(dict.fromkeys(v.strip() for v in value))


def load(path: Path) -> tuple[AgentProfile, list[str]]:
    """The profile in ``path`` (its folder or its ``agent.toml``), and warnings for keys that
    are not part of the format. A missing or malformed piece is a refusal naming it."""
    file = path / FILE if path.is_dir() else path
    if not file.is_file():
        raise ConfigError(
            f"no agent profile at {path}", detail=f"expected a folder with {FILE} in it"
        )
    where = str(file)
    try:
        raw = tomllib.loads(file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{where} is not valid TOML", detail=str(exc)) from exc
    warnings = [f"{where}: unknown key {k!r} ignored" for k in sorted(set(raw) - KEYS - ENGINES)]
    name = raw.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise ConfigError(
            f"{where}: 'name' must be lowercase letters, digits and '-', got {name!r}"
        )
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ConfigError(
            f"{where}: 'description' is required",
            detail="it says when to use this agent; both engines require it",
        )
    folder = file.parent
    prompt_file = folder / str(raw.get("prompt", DEFAULT_PROMPT))
    if not prompt_file.is_file():
        raise ConfigError(f"{where}: prompt file {prompt_file} does not exist")
    prompt = prompt_file.read_text(encoding="utf-8").strip()
    if not prompt:
        raise ConfigError(f"{where}: prompt file {prompt_file} is empty")
    engines: dict[str, Mapping[str, Any]] = {}
    for engine in ENGINES & set(raw):
        table = raw[engine]
        if not isinstance(table, Mapping):
            raise ConfigError(f"{where}: [{engine}] must be a table")
        engines[engine] = dict(table)
    inline = raw.get("mcp_servers_inline", {})
    profile = AgentProfile(
        name=name,
        description=description.strip(),
        prompt=prompt,
        folder=folder,
        skills=_strings(raw["skills"], f"{where}: 'skills'") if "skills" in raw else (),
        capabilities=tuple(
            server_name(c, f"{where}: 'mcp_servers'")
            for c in (
                _strings(raw["mcp_servers"], f"{where}: 'mcp_servers'")
                if "mcp_servers" in raw
                else ()
            )
        ),
        inline_servers=servers(inline, f"{where}: mcp_servers_inline") if inline else {},
        engines=engines,
        talks_to=_talks_to(raw.get("talks_to", []), f"{where}: 'talks_to'"),
    )
    clash = set(profile.capabilities) & set(profile.inline_servers)
    if clash:
        raise ConfigError(
            f"{where}: {', '.join(sorted(clash))} is both a capability and an inline server"
        )
    return profile, warnings


def _talks_to(value: Any, where: str) -> tuple[str, ...]:
    found = _strings(value, where)
    for name in found:
        if name != "*" and not NAME.match(name):
            raise ConfigError(f'{where}: {name!r} is not an agent name (or "*" for any)')
    return found


def unknown_keys(profile: AgentProfile, engine: str, known: frozenset[str]) -> list[str]:
    """Warnings for keys in an engine's table that the engine does not translate."""
    return [
        f"agent {profile.name!r}: [{engine}] key {k!r} is not applied by this engine"
        for k in sorted(set(profile.engine(engine)) - known)
    ]
