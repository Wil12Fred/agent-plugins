"""What a supervised worker is declared with: its keys, their validation, its launch flags.

Validation refuses anything that would otherwise start a worker silently wrong: an unknown
permission mode, a settings file that does not exist, a name tmux cannot use. Every error
names where the key is. An unknown key is only a warning: a typo in an optional key must not
take the caller down, but it must not go unnoticed either.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore import agentprofile
from opscore.errors import ConfigError

from claude_sessions import backend

DEFAULT_PERMISSION_MODE = "auto"
PERMISSION_MODES = frozenset(
    {"acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan"}
)
"""What ``claude --permission-mode`` accepts (``claude --help``, 2.1.332)."""
PERMISSION_PROMPTS = frozenset({"host", "none"})
"""What ``claude --permission-prompts`` accepts."""
SETTING_SOURCES = ("user", "project", "local")
"""What ``claude --setting-sources`` accepts."""
TERMINALS = ("tmux", "background", "headless")
"""How the worker runs: an interactive session in a detached tmux session (default, visible
with ``tmux attach -t <session>``), a ``claude --bg`` background session, or ``headless``: no
process between turns, each message one ``claude -p`` that answers and exits (a keyed
session's, answered through :meth:`~claude_sessions.runtime.ClaudeRuntime.converse`)."""
HEADLESS = "headless"
DEFAULT_TERMINAL = "tmux"
TMUX_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
"""A tmux worker's session name doubles as its tmux session name: ``.``/``:`` are targets."""

REQUIRED_KEYS = ("session", "cwd")
KEYS = frozenset(
    {
        *REQUIRED_KEYS,
        "terminal",
        "permission_mode",
        "permission_prompts",
        "settings",
        "instructions_file",
        "mcp_config",
        "plugin_dirs",
        "setting_sources",
        "remote_control",
        "bare",
        "agent",
        "mcp_servers",
        "backend",
        "model",
        "tools",
        "restricted",
        "disable_slash_commands",
        "add_dirs",
    }
)
AGENT_SETTINGS = "settings.json"
"""Permission rules an agent profile keeps in its folder: Claude Code takes allow/deny rules only
from a settings file, never from the agent itself."""
CLAUDE_AGENT_KEYS = frozenset({"model", "effort", "tools", "disallowed_tools", "hooks"})
"""What this engine translates from an agent profile's ``[claude]`` table."""


@dataclass(frozen=True)
class ClaudeWorker:
    """One named worker session and how it must be started.

    A running tmux or background worker is compared with its declaration by ``--model``, its
    plugin directories and the options of ``worker.COMPARED_FLAGS``; ``tools``, ``restricted``,
    ``disable_slash_commands`` and ``add_dirs`` are not among them, so a change to one of these
    reaches a running worker only when it is restarted (``workers restart``). A headless worker
    has no running process: each turn is launched with what is declared."""

    session: str
    cwd: Path
    terminal: str = DEFAULT_TERMINAL
    permission_mode: str = DEFAULT_PERMISSION_MODE
    permission_prompts: str | None = None
    settings: Path | None = None
    instructions_file: Path | None = None
    mcp_config: Path | None = None
    plugin_dirs: tuple[Path, ...] = ()
    """Plugins loaded for this session only (``--plugin-dir``, one per directory): what the
    worker needs from its channel and session manager, without installing them user-wide."""
    setting_sources: tuple[str, ...] = ()
    remote_control: bool = False
    """Launch the worker with ``--remote-control <session>``: it must be reachable from
    claude.ai/mobile. A worker started with ``--setting-sources project`` never reads a
    user-level ``remoteControlAtStartup``, so the flag is the only way it gets it."""
    bare: bool = False
    agent: str | None = None
    """The agent profile's name: the session runs as it (``claude --agent``)."""
    agent_json: str | None = None
    """The profile as ``claude --agents`` takes it, built once when the worker is parsed."""
    model: str = ""
    """A headless worker's model (``--model``: an alias or a full name); ``""`` = the
    backend's. A keyed profile that offers models sets it per transcript."""
    backend: str = ""
    """A headless worker's backend: ``claude-code`` or ``gateway:<profile>``; ``""`` = the
    configured one. Set on the child only, never on this process."""
    tools: tuple[str, ...] | None = None
    """The only built-in tools the session has (``--tools``); ``()`` = none at all, ``None``
    (unset) = Claude Code's default set. MCP tools are not built-ins: ``--strict-mcp-config``
    and ``mcp_config`` say which of those it has. An allow-list, so a tool a later Claude Code
    adds (a cross-session one, say) is not given by default."""
    restricted: bool = False
    """``--restricted``: no command-running tools, file tools kept to ``cwd`` and ``add_dirs``,
    no user/project/local settings files (only ``settings`` and managed ones), and no
    cross-session messaging socket, so no other session on the machine can list or message it.
    Measured with Claude Code 2.1.358 (2026-12-25): a headless ``claude -p`` binds
    ``$XDG_RUNTIME_DIR/cc-socks/<pid>.sock`` while it runs; with ``--restricted`` it binds none,
    and ``Read`` outside the working directories is refused ("is outside ...")."""
    disable_slash_commands: bool = False
    """``--disable-slash-commands``: no skills and no commands."""
    add_dirs: tuple[Path, ...] = ()
    """``--add-dir``, one per directory: where the file tools may reach besides ``cwd``. Under
    ``restricted`` they reach nothing else, so a session that only looks at what a person
    attached (``@path`` in its message, which needs ``Read``) is given that folder alone."""

    @property
    def prompts(self) -> str | None:
        """``--permission-prompts``: the declared value, else ``none`` under ``dontAsk``.

        ``dontAsk`` exists so nothing waits on a person; ``none`` makes the same promise
        for whatever would still prompt, instead of leaving it to a host nobody is.
        """
        if self.permission_prompts:
            return self.permission_prompts
        return "none" if self.permission_mode == "dontAsk" else None

    def launch_options(self) -> dict[str, str]:
        """The options a worker must have been started with, by ``claude`` flag name."""
        options = {"--permission-mode": self.permission_mode}
        if self.prompts:
            options["--permission-prompts"] = self.prompts
        if self.setting_sources:
            options["--setting-sources"] = ",".join(self.setting_sources)
        if self.settings:
            options["--settings"] = str(self.settings)
        if self.instructions_file:
            options["--append-system-prompt-file"] = str(self.instructions_file)
        if self.mcp_config:
            options["--mcp-config"] = str(self.mcp_config)
        if self.tools is not None:
            options["--tools"] = ",".join(self.tools)
        if self.agent and self.agent_json:
            options["--agents"] = self.agent_json
            options["--agent"] = self.agent
        model = backend.current().model_option()
        if model:
            options[model[0]] = model[1]
        return options

    def switches(self) -> list[str]:
        """The launch flags that are not options of one value: ``--bare``, ``--restricted``,
        ``--disable-slash-commands`` as declared, then one ``--add-dir`` per directory."""
        return [
            flag
            for flag, on in (
                ("--bare", self.bare),
                ("--restricted", self.restricted),
                ("--disable-slash-commands", self.disable_slash_commands),
            )
            if on
        ] + [arg for directory in self.add_dirs for arg in ("--add-dir", str(directory))]

    def launch_flags(self) -> list[str]:
        """``claude`` arguments: ``--name <session>``, ``--bare``, :meth:`launch_options`, one
        ``--plugin-dir`` per plugin, ``--strict-mcp-config``, ``--remote-control``.

        The relaunch checks compare :meth:`launch_options` and :attr:`plugin_dirs`; a flag
        added here and in neither is one a running worker never catches up with."""
        flags = ["--name", self.session, *self.switches()]
        for flag, value in self.launch_options().items():
            flags += [flag, value]
        for directory in self.plugin_dirs:
            flags += ["--plugin-dir", str(directory)]
        if self.mcp_config or self.agent:
            # "Explicit MCP servers" means only those: without this a logged-in worker also
            # loads every connector of the operator's account. An agent's own servers are kept
            # under it (measured, 2.1.337): only what the profile and mcp_config name remains.
            flags.append("--strict-mcp-config")
        if self.remote_control:
            flags += ["--remote-control", self.session]
        return flags

    def headless_flags(self) -> list[str]:
        """``claude -p`` arguments for a headless turn: :meth:`launch_options`, ``--bare``, the
        plugin directories and ``--strict-mcp-config``; no ``--name`` (each turn is a process
        of its own) and no ``--remote-control`` (nothing stays to reach)."""
        flags = self.switches()
        options = self.launch_options()
        if self.backend or self.model:
            options.pop("--model", None)  # the backend's environment names the model
        if self.model:
            options["--model"] = self.model
        for flag, value in options.items():
            flags += [flag, value]
        for directory in self.plugin_dirs:
            flags += ["--plugin-dir", str(directory)]
        if self.mcp_config or self.agent:
            flags.append("--strict-mcp-config")
        return flags

    def summary(self) -> dict[str, Any]:
        return {
            "session": self.session,
            "cwd": str(self.cwd),
            "terminal": self.terminal,
            "launch": [
                f"<agent {self.agent}>" if flag == self.agent_json else flag
                for flag in self.launch_flags()
            ],
            "instructions_file": str(self.instructions_file) if self.instructions_file else None,
            "mcp_config": str(self.mcp_config) if self.mcp_config else None,
            "plugin_dirs": [str(d) for d in self.plugin_dirs],
            "agent": self.agent,
        }

    def same(self, other: ClaudeWorker) -> bool:
        """One worker has one mode: two declarations of it must launch it the same way."""
        return (
            self.cwd,
            self.terminal,
            self.switches(),
            self.plugin_dirs,
            self.launch_options(),
        ) == (
            other.cwd,
            other.terminal,
            other.switches(),
            other.plugin_dirs,
            other.launch_options(),
        )


# --- parsing ----------------------------------------------------------------
def _text(value: Any, where: str, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: key {key!r} must be a non-empty string")
    return value.strip()


def _absolute(value: Any, where: str, key: str) -> Path:
    path = Path(_text(value, where, key)).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            f"{where}: key {key!r} must be an absolute path, got {str(path)!r}",
            detail="the caller and the worker run in different directories; a relative "
            "path would mean two different files",
        )
    return path


def _file(raw: Mapping[str, Any], key: str, where: str, without: str) -> Path | None:
    if key not in raw:
        return None
    path = _absolute(raw[key], where, key)
    if not path.is_file():
        raise ConfigError(
            f"{where}: key {key!r} — {path} does not exist",
            detail=f"the worker would be started without {without}",
        )
    return path


def _flag(raw: Mapping[str, Any], key: str, where: str) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: key {key!r} must be true or false, got {value!r}")
    return value


TOOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
"""A built-in tool's name as ``--tools`` takes it: no rule, no pattern, no MCP prefix."""


def parse_tools(value: Any, where: str) -> tuple[str, ...]:
    """``tools``: a list of built-in tool names, ``[]`` for none. Order kept, no repeats."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(
            f"{where}: key 'tools' must be a list of built-in tool names, got {value!r}",
            detail='[] gives the session no built-in tool; e.g. ["Read", "Grep"] only those',
        )
    names = [v.strip() for v in value]
    if bad := [n for n in names if not TOOL_NAME.match(n) or n.startswith("mcp__")]:
        raise ConfigError(
            f"{where}: key 'tools' names {bad[0]!r}, which is not a built-in tool's name",
            detail="MCP tools come from mcp_config, and a rule such as Bash(git *) belongs "
            "in the settings' permissions",
        )
    return tuple(dict.fromkeys(names))


def parse_add_dirs(value: Any, where: str) -> tuple[Path, ...]:
    """``add_dirs``: absolute directories, ``~`` expanded, order kept, no repeats. A folder that
    does not exist yet is accepted: one that holds what people attach is made on the first."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(
            f"{where}: key 'add_dirs' must be a list of absolute paths, got {value!r}"
        )
    return tuple(dict.fromkeys(_absolute(v, where, "add_dirs") for v in value))


def parse_setting_sources(value: Any, where: str) -> tuple[str, ...]:
    """A list or a comma string of ``user``/``project``/``local``, order kept, no repeats."""
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(",")]
    elif isinstance(value, list) and all(isinstance(p, str) for p in value):
        parts = [p.strip() for p in value]
    else:
        raise ConfigError(f"{where}: key 'setting_sources' must be a list or a comma string")
    parts = [p for p in parts if p]
    bad = [p for p in parts if p not in SETTING_SOURCES]
    if bad or not parts:
        raise ConfigError(
            f"{where}: key 'setting_sources' is {value!r}",
            detail="expected a non-empty selection of: " + ", ".join(SETTING_SOURCES),
        )
    return tuple(dict.fromkeys(parts))


PLUGIN_PARTS = (".claude-plugin/plugin.json", "skills", "agents", "commands", "hooks", ".mcp.json")
"""What makes a directory a plugin: the manifest is optional, a component is not."""


def parse_plugin_dirs(value: Any, where: str) -> tuple[Path, ...]:
    """Absolute plugin directories, resolved, without repeats; the order does not matter."""
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        raise ConfigError(f"{where}: key 'plugin_dirs' must be a list of absolute paths")
    dirs: list[Path] = []
    for raw in value:
        path = _absolute(raw, where, "plugin_dirs").resolve()
        if not path.is_dir() or not any((path / part).exists() for part in PLUGIN_PARTS):
            raise ConfigError(
                f"{where}: key 'plugin_dirs' — {path} is not a plugin",
                detail="expected a directory with .claude-plugin/plugin.json or a plugin "
                "component (skills, agents, commands, hooks, .mcp.json); the worker would "
                "start without it",
            )
        dirs.append(path)
    return tuple(sorted(set(dirs)))


def _one_of(value: Any, key: str, where: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ConfigError(
            f"{where}: key {key!r} is {value!r}", detail="expected one of: " + ", ".join(allowed)
        )
    return str(value)


def parse(raw: Mapping[str, Any], where: str) -> tuple[ClaudeWorker, list[str]]:
    """A worker from its own keys. ``where`` names the declaration in every message."""
    for key in REQUIRED_KEYS:
        if key not in raw:
            raise ConfigError(
                f"{where}: missing required key {key!r}",
                detail="required: " + ", ".join(REQUIRED_KEYS),
            )
    warnings = [f"{where}: unknown key {key!r} ignored" for key in sorted(set(raw) - KEYS)]
    modes = tuple(sorted(PERMISSION_MODES))
    mode = _one_of(
        raw.get("permission_mode", DEFAULT_PERMISSION_MODE), "permission_mode", where, modes
    )
    prompts = raw.get("permission_prompts")
    if prompts is not None:
        _one_of(prompts, "permission_prompts", where, tuple(sorted(PERMISSION_PROMPTS)))
    settings = _file(raw, "settings", where, "the settings that restrict it")
    instructions = _file(raw, "instructions_file", where, "its explicit instructions")
    mcp = _file(raw, "mcp_config", where, "its explicit MCP configuration")
    sources = (
        parse_setting_sources(raw["setting_sources"], where) if "setting_sources" in raw else ()
    )
    cwd = _absolute(raw["cwd"], where, "cwd")
    if not cwd.is_dir():
        raise ConfigError(f"{where}: key 'cwd' — {cwd} is not a directory")
    terminal = _one_of(raw.get("terminal", DEFAULT_TERMINAL), "terminal", where, TERMINALS)
    session = _text(raw["session"], where, "session")
    if terminal == "tmux":
        if not TMUX_NAME.match(session):
            raise ConfigError(
                f"{where}: key 'session' is {session!r}, which tmux cannot name",
                detail="use letters, digits, '-' and '_' (it is also the tmux session name)",
            )
        if shutil.which("tmux") is None:
            raise ConfigError(
                f"{where}: key 'terminal' is 'tmux' but tmux is not installed",
                detail='install tmux, or set terminal = "background" (a claude --bg worker)',
            )
    chosen_backend = _backend(raw, where, terminal)
    model = _text(raw["model"], where, "model") if "model" in raw else ""
    if model and terminal != HEADLESS:
        raise ConfigError(
            f"{where}: key 'model' applies to a headless worker",
            detail="a tmux or background worker uses the configured backend's model "
            '(CLAUDE_SESSIONS_BACKEND); drop the key, or set terminal = "headless"',
        )
    plugins = parse_plugin_dirs(raw["plugin_dirs"], where) if "plugin_dirs" in raw else ()
    if plugins and _flag(raw, "bare", where):
        warnings.append(
            f"{where}: 'bare' skips the hooks of the plugins in 'plugin_dirs' "
            "(claude --bare): their skills load, their hooks do not run"
        )
    agent_name, agent_json = None, None
    if "agent" in raw:
        folder = _absolute(raw["agent"], where, "agent")
        agent_name, agent_json, more = agent_launch(folder, raw.get("mcp_servers", {}), where)
        warnings += more
        # The agent's own permission rules sit beside it (an agent file cannot carry them);
        # a worker's explicit `settings` still wins.
        own = (folder.parent if folder.name == "agent.toml" else folder) / AGENT_SETTINGS
        if settings is None and own.is_file():
            settings = own
    elif "mcp_servers" in raw:
        warnings.append(f"{where}: 'mcp_servers' maps an agent's capabilities; no 'agent' is set")
    spec = ClaudeWorker(
        session=session,
        cwd=cwd,
        terminal=terminal,
        permission_mode=mode,
        permission_prompts=prompts,
        settings=settings,
        instructions_file=instructions,
        mcp_config=mcp,
        plugin_dirs=plugins,
        setting_sources=sources,
        remote_control=_flag(raw, "remote_control", where),
        bare=_flag(raw, "bare", where),
        agent=agent_name,
        agent_json=agent_json,
        backend=chosen_backend,
        model=model,
        tools=parse_tools(raw["tools"], where) if "tools" in raw else None,
        add_dirs=parse_add_dirs(raw["add_dirs"], where) if "add_dirs" in raw else (),
        restricted=_flag(raw, "restricted", where),
        disable_slash_commands=_flag(raw, "disable_slash_commands", where),
    )
    return spec, warnings


def _backend(raw: Mapping[str, Any], where: str, terminal: str) -> str:
    """``backend``: for a headless worker only, whose child alone gets its environment."""
    if "backend" not in raw:
        return ""
    value = _text(raw["backend"], where, "backend")
    if terminal != HEADLESS:
        raise ConfigError(
            f"{where}: key 'backend' applies to a headless worker",
            detail="a tmux or background worker uses the configured backend "
            '(CLAUDE_SESSIONS_BACKEND); drop the key, or set terminal = "headless"',
        )
    profile = value.removeprefix(backend.GATEWAY_PREFIX)
    if value != backend.CLAUDE_CODE and (
        not value.startswith(backend.GATEWAY_PREFIX) or not profile.strip()
    ):
        raise ConfigError(
            f"{where}: key 'backend' is {value!r}",
            detail=f"expected {backend.CLAUDE_CODE} or {backend.GATEWAY_PREFIX}<profile>",
        )
    return value


def agent_launch(folder: Path, deployment: Any, where: str) -> tuple[str, str, list[str]]:
    """``(name, --agents JSON, warnings)`` for an agent profile folder.

    The profile is passed at launch, so nothing is written into ``.claude/agents``: the
    project keeps one neutral definition, and Claude Code receives it as it would a subagent.
    Measured (2.1.337): the main session applies the prompt, inline ``mcpServers`` (kept under
    ``--strict-mcp-config``), ``hooks`` and ``tools``; it ignores ``permissionMode``, which is
    why the worker's ``permission_mode`` is never taken from the profile.
    """
    profile, warnings = agentprofile.load(folder)
    warnings = [f"{where}: {w}" for w in warnings]
    warnings += [
        f"{where}: {w}" for w in agentprofile.unknown_keys(profile, "claude", CLAUDE_AGENT_KEYS)
    ]
    servers = profile.mcp_servers(
        agentprofile.servers(deployment, f"{where}: mcp_servers") if deployment else {}
    )
    table = profile.engine("claude")
    body: dict[str, Any] = {"description": profile.description, "prompt": profile.prompt}
    for key, flag in (("model", "model"), ("effort", "effort")):
        if key in table:
            body[flag] = _text(table[key], f"{where}: agent [claude]", key)
    for key, flag in (("tools", "tools"), ("disallowed_tools", "disallowedTools")):
        if key in table:
            value = table[key]
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ConfigError(f"{where}: agent [claude] {key!r} must be a list of strings")
            body[flag] = value
    if "hooks" in table:
        body["hooks"] = _hooks(table["hooks"], profile.folder, where)
    if profile.skills:
        body["skills"] = list(profile.skills)
    if servers:
        body["mcpServers"] = [{name: s.as_dict()} for name, s in sorted(servers.items())]
    text = json.dumps({profile.name: body}, sort_keys=True, ensure_ascii=False)
    return profile.name, text, warnings


def _hooks(value: Any, folder: Path, where: str) -> Any:
    """Hooks as Claude Code's settings write them: a table, or a JSON file in the profile."""
    if isinstance(value, str):
        path = folder / value
        if not path.is_file():
            raise ConfigError(f"{where}: agent [claude] hooks file {path} does not exist")
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ConfigError(
                f"{where}: agent hooks file {path} is not JSON", detail=str(exc)
            ) from exc
        value = loaded.get("hooks", loaded) if isinstance(loaded, dict) else loaded
    if not isinstance(value, Mapping):
        raise ConfigError(f"{where}: agent [claude] 'hooks' must be a table or a JSON file")
    return dict(value)
