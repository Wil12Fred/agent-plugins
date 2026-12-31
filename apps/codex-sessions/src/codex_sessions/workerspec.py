"""What a supervised Codex worker is declared with: its keys, their validation, its command.

A worker is an interactive ``codex`` in a detached tmux session named after it, so a person
can watch it with ``tmux attach -t <session>``. Validation refuses anything that would start
it silently wrong — a sandbox or approval policy Codex does not know, an override that is not
``key=value``, a name tmux cannot use — and every error names where the key is. An unknown key
is only a warning: a typo in an optional key must not take the caller down, but it must not go
unnoticed either.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore import agentprofile
from opscore.errors import ConfigError

SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
"""What ``codex --sandbox`` accepts (``codex --help``, 0.174.0)."""
APPROVALS = ("on-request", "never")
"""What ``codex --ask-for-approval`` accepts (``codex --help``, 0.174.0)."""
DEFAULT_APPROVAL = "never"
"""Nobody sits at a worker's terminal: a command that would ask fails and says so instead of
waiting for an answer that never comes, with the alert stuck behind it."""
TMUX_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
"""The worker's name doubles as its tmux session name: ``.`` and ``:`` are tmux targets."""

TERMINALS = ("tmux", "headless")
"""How the worker runs: an interactive ``codex`` in a detached tmux session (default), or
``headless``: no process between turns, each message of a keyed session one ``codex exec`` (or
``codex exec resume``) that answers and exits (:mod:`codex_sessions.structured`)."""
HEADLESS = "headless"
TRANSPORTS = ("exec", "app-server")
"""How a headless worker's turn runs: one ``codex exec`` each (default), or on a kept ``codex
app-server`` per key, whose thread and MCP servers stay up between turns and whose answer
streams (:mod:`codex_sessions.appserver`)."""
APP_SERVER = "app-server"
HEADLESS_SANDBOX = "read-only"
"""The only sandbox a headless (keyed) worker runs in: its end users are not its owner."""
HEADLESS_REFUSED = ("profile", "config", "agent", "mcp_servers")
"""Keys a headless worker refuses: each could give it MCP servers, a wider sandbox or
approvals, and it runs with ``--ignore-user-config`` so that none of the user's apply."""

REQUIRED_KEYS = ("session", "cwd")
KEYS = frozenset(
    {
        *REQUIRED_KEYS,
        "model",
        "sandbox",
        "approval",
        "profile",
        "config",
        "agent",
        "mcp_servers",
        "terminal",
        "instructions_file",
        "tools",
        "mcp_config",
        "transport",
    }
)
CODEX_AGENT_KEYS = frozenset({"model", "sandbox", "reasoning_effort"})
"""What this engine translates from an agent profile's ``[codex]`` table."""


HIDDEN_HEADERS = ("x-agent-session",)
"""Headers that prove who a session is: a summary must not print them."""


def _shown(flag: str) -> str:
    """A launch flag as a summary may print it: no agent prompt, no identity header."""
    if flag.startswith("developer_instructions="):
        return "developer_instructions=<agent prompt>"
    key, sep, _ = flag.partition("=")
    if (
        sep
        and ".http_headers." in key
        and key.rsplit(".", 1)[-1].strip('"').lower() in (HIDDEN_HEADERS)
    ):
        return f"{key}=<hidden>"
    return flag


@dataclass(frozen=True)
class CodexWorker:
    """One named worker session and how it must be started."""

    session: str
    cwd: Path
    approval: str = DEFAULT_APPROVAL
    sandbox: str | None = None
    """``None``: whatever the user's Codex configuration says."""
    model: str | None = None
    profile: str | None = None
    config: tuple[str, ...] = ()
    """``-c key=value`` overrides, in order: an MCP server, instructions, anything else."""
    terminal: str = "tmux"
    instructions_file: Path | None = None
    """A headless worker's instructions: its developer instructions on every turn."""
    tools: tuple[str, ...] | None = None
    """A headless worker's built-in tools: ``()`` = none (no shell, no code mode, no web search,
    no image or file viewer: :data:`codex_sessions.structured.NO_TOOLS`); ``None`` = Codex's
    defaults under the read-only sandbox. Codex has no allow-list of tools, so ``[]`` is the
    only list it takes."""
    mcp_config: Path | None = None
    """A headless worker's MCP servers: the profile's ``mcp_config`` (the shared ``mcpServers``
    JSON, read again on every turn), local commands only; ``{key}`` in it is the turn's key
    (:func:`codex_sessions.structured.mcp_overrides`). ``None``: no MCP server at all."""
    transport: str = "exec"
    """A headless worker's :data:`TRANSPORTS`."""

    @property
    def headless(self) -> bool:
        return self.terminal == HEADLESS

    def launch_flags(self) -> list[str]:
        """The options the worker must have been started with, as ``codex`` arguments."""
        flags = ["--ask-for-approval", self.approval]
        if self.sandbox:
            flags += ["--sandbox", self.sandbox]
        if self.model:
            flags += ["--model", self.model]
        if self.profile:
            flags += ["--profile", self.profile]
        for override in self.config:
            flags += ["--config", override]
        return flags

    def command(self, binary: str, *, resume: str | None, prompt: str | None) -> list[str]:
        """``codex [resume <sid>] <flags> [-- <prompt>]``.

        The prompt follows ``--``: one that starts with a dash would otherwise be read as an
        option (measured with 0.174.0: ``-- "-what…"`` reaches the model as text).
        """
        head = [binary, *(["resume", resume] if resume else [])]
        return [*head, *self.launch_flags(), *(["--", prompt] if prompt else [])]

    def started_with(self, argv: Sequence[str]) -> bool:
        """True when ``argv`` (a running worker's command line) has exactly these options."""
        rest = list(argv[1:])
        if rest[:1] == ["resume"]:
            rest = rest[2:]
        if "--" in rest:
            rest = rest[: rest.index("--")]
        return rest == self.launch_flags()

    def summary(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "session": self.session,
            "cwd": str(self.cwd),
            "terminal": self.terminal,
            "launch": [_shown(flag) for flag in self.launch_flags()],
        }
        if self.instructions_file:
            found["instructions_file"] = str(self.instructions_file)
        if self.mcp_config:
            found["mcp_config"] = str(self.mcp_config)
        if self.headless:
            found["transport"] = self.transport
        return found

    def same(self, other: CodexWorker) -> bool:
        """One worker has one mode: two declarations of it must launch it the same way."""
        return (
            self.cwd,
            self.terminal,
            self.instructions_file,
            self.mcp_config,
            self.transport,
            self.launch_flags(),
        ) == (
            other.cwd,
            other.terminal,
            other.instructions_file,
            other.mcp_config,
            other.transport,
            other.launch_flags(),
        )


# --- parsing ----------------------------------------------------------------
def _text(value: Any, where: str, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: key {key!r} must be a non-empty string")
    return value.strip()


def _one_of(raw: Mapping[str, Any], key: str, where: str, allowed: tuple[str, ...]) -> str | None:
    if key not in raw:
        return None
    if raw[key] not in allowed:
        raise ConfigError(
            f"{where}: key {key!r} is {raw[key]!r}", detail="expected one of: " + ", ".join(allowed)
        )
    return str(raw[key])


def _overrides(value: Any, where: str) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where}: key 'config' must be a list of 'key=value' strings")
    bad = [v for v in value if "=" not in v or not v.split("=", 1)[0].strip()]
    if bad:
        raise ConfigError(
            f"{where}: key 'config' has {bad!r}",
            detail="each override is 'key=value', as `codex --config` takes it",
        )
    return tuple(v.strip() for v in value)


def parse(raw: Mapping[str, Any], where: str) -> tuple[CodexWorker, list[str]]:
    """A worker from its own keys. ``where`` names the declaration in every message."""
    for key in REQUIRED_KEYS:
        if key not in raw:
            raise ConfigError(
                f"{where}: missing required key {key!r}",
                detail="required: " + ", ".join(REQUIRED_KEYS),
            )
    warnings = [f"{where}: unknown key {key!r} ignored" for key in sorted(set(raw) - KEYS)]
    cwd = Path(_text(raw["cwd"], where, "cwd")).expanduser()
    if not cwd.is_absolute():
        raise ConfigError(
            f"{where}: key 'cwd' must be an absolute path, got {str(cwd)!r}",
            detail="the caller and the worker run in different directories",
        )
    if not cwd.is_dir():
        raise ConfigError(f"{where}: key 'cwd' — {cwd} is not a directory")
    session = _text(raw["session"], where, "session")
    if not TMUX_NAME.match(session):
        raise ConfigError(
            f"{where}: key 'session' is {session!r}, which tmux cannot name",
            detail="use letters, digits, '-' and '_' (it is also the tmux session name)",
        )
    terminal = _one_of(raw, "terminal", where, TERMINALS) or "tmux"
    if terminal == HEADLESS:
        return _headless(raw, where, session, cwd), warnings
    if "mcp_config" in raw:
        warnings.append(f"{where}: 'mcp_config' applies to a headless Codex worker; ignored")
    for only_headless in ("instructions_file", "tools", "transport"):
        if only_headless in raw:
            raise ConfigError(
                f"{where}: key {only_headless!r} applies to a headless worker",
                detail="a tmux worker takes its instructions and tools from `agent`; or set "
                'terminal = "headless"',
            )
    if shutil.which("tmux") is None:
        raise ConfigError(
            f"{where}: a Codex worker runs in tmux, and tmux is not installed",
            detail="install tmux",
        )
    model = _text(raw["model"], where, "model") if "model" in raw else None
    sandbox = _one_of(raw, "sandbox", where, SANDBOXES)
    overrides = _overrides(raw["config"], where) if "config" in raw else ()
    if "agent" in raw:
        folder = Path(_text(raw["agent"], where, "agent")).expanduser()
        if not folder.is_absolute():
            raise ConfigError(f"{where}: key 'agent' must be an absolute path to a profile folder")
        agent, more = agent_overrides(folder, raw.get("mcp_servers", {}), where)
        warnings += more
        model = model or agent.model
        sandbox = sandbox or agent.sandbox
        # The worker's own overrides come last, so a deployment can still correct the profile.
        overrides = (*agent.config, *overrides)
    elif "mcp_servers" in raw:
        warnings.append(f"{where}: 'mcp_servers' maps an agent's capabilities; no 'agent' is set")
    spec = CodexWorker(
        session=session,
        cwd=cwd,
        approval=_one_of(raw, "approval", where, APPROVALS) or DEFAULT_APPROVAL,
        sandbox=sandbox,
        model=model,
        profile=_text(raw["profile"], where, "profile") if "profile" in raw else None,
        config=overrides,
    )
    return spec, warnings


def _headless(raw: Mapping[str, Any], where: str, session: str, cwd: Path) -> CodexWorker:
    """A headless worker: read-only, approvals never, no MCP server, an empty folder of its
    own. Anything that would widen it is refused, not ignored."""
    if refused := sorted(set(raw) & set(HEADLESS_REFUSED)):
        raise ConfigError(
            f"{where}: key {refused[0]!r} does not apply to a headless Codex worker",
            detail="it runs with no MCP server, no user configuration and a read-only sandbox; "
            "give it instructions_file and model only",
        )
    sandbox = _one_of(raw, "sandbox", where, SANDBOXES) or HEADLESS_SANDBOX
    if sandbox != HEADLESS_SANDBOX:
        raise ConfigError(
            f"{where}: key 'sandbox' is {sandbox!r}; a headless worker runs read-only",
            detail="its end users are not its owner: drop the key or set "
            f'sandbox = "{HEADLESS_SANDBOX}"',
        )
    approval = _one_of(raw, "approval", where, APPROVALS) or DEFAULT_APPROVAL
    if approval != DEFAULT_APPROVAL:
        raise ConfigError(
            f"{where}: key 'approval' is {approval!r}; a headless worker never asks",
            detail="nobody is there to answer: drop the key or set "
            f'approval = "{DEFAULT_APPROVAL}"',
        )
    instructions = None
    if "instructions_file" in raw:
        instructions = Path(_text(raw["instructions_file"], where, "instructions_file"))
        instructions = instructions.expanduser()
        if not instructions.is_absolute() or not instructions.is_file():
            raise ConfigError(
                f"{where}: key 'instructions_file' — {instructions} is not an absolute path to "
                "a file",
                detail="its text is every turn's developer instructions",
            )
    tools: tuple[str, ...] | None = None
    if "tools" in raw:
        if raw["tools"] != []:
            raise ConfigError(
                f"{where}: key 'tools' is {raw['tools']!r}; a Codex worker takes tools = [] only",
                detail="[] turns off every built-in tool; Codex cannot keep some and not others "
                "(a list for another engine goes in that engine's own table)",
            )
        tools = ()
    mcp_config = None
    if "mcp_config" in raw:
        mcp_config = Path(_text(raw["mcp_config"], where, "mcp_config")).expanduser()
        mcp_servers(mcp_config, where)  # refused now, not on a learner's first turn
    transport = _one_of(raw, "transport", where, TRANSPORTS) or "exec"
    empty_folder(cwd, where)
    return CodexWorker(
        session=session,
        cwd=cwd,
        approval=approval,
        sandbox=sandbox,
        model=_text(raw["model"], where, "model") if "model" in raw else None,
        terminal=HEADLESS,
        instructions_file=instructions,
        tools=tools,
        mcp_config=mcp_config,
        transport=transport,
    )


def mcp_servers(path: Path, where: str, text: str | None = None) -> dict[str, dict[str, Any]]:
    """The servers of an ``mcp_config`` file (``{"mcpServers": {name: {command,
    args, env}}}``): each a local command, never a URL, so a server that answers for one key is
    started for that key alone and nothing reaches the worker over the network. ``text``: the
    file's text with the key already in it."""
    if not path.is_absolute() or not path.is_file():
        raise ConfigError(
            f"{where}: key 'mcp_config' — {path} is not an absolute path to a file",
            detail="it names the MCP servers of every turn, in the shared mcpServers shape",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8") if text is None else text)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{where}: key 'mcp_config' — {path} is not JSON: {exc}") from exc
    servers = data.get("mcpServers", {}) if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        raise ConfigError(f"{where}: key 'mcp_config' — {path} has no 'mcpServers' object")
    found: dict[str, dict[str, Any]] = {}
    for name, server in servers.items():
        if not TMUX_NAME.match(str(name)) or not isinstance(server, dict):
            raise ConfigError(f"{where}: key 'mcp_config' — server {name!r} is not usable")
        local = server.get("type", "stdio") == "stdio"
        if set(server) - {"command", "args", "env", "type"} or not local:
            raise ConfigError(
                f"{where}: key 'mcp_config' — server {name!r} is not a local command",
                detail="a headless Codex worker takes command, args and env only: no URL, no "
                "headers",
            )
        command, args, env = server.get("command"), server.get("args", []), server.get("env", {})
        if (
            not isinstance(command, str)
            or not command
            or not isinstance(args, list)
            or not all(isinstance(a, str) for a in args)
            or not isinstance(env, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())
        ):
            raise ConfigError(
                f"{where}: key 'mcp_config' — server {name!r} needs a command, a list of "
                "string args and a string env"
            )
        found[str(name)] = {"command": command, "args": list(args), "env": dict(env)}
    return found


def empty_folder(cwd: Path, where: str) -> None:
    """A headless worker's ``cwd``: an empty folder outside any git repository, so the model
    reads nothing of anybody's (a project's own Codex configuration included)."""
    if any(cwd.iterdir()):
        raise ConfigError(
            f"{where}: key 'cwd' — {cwd} is not empty",
            detail="a headless Codex worker runs in an empty folder of its own: create one "
            "(e.g. <profile folder>/codex-cwd) and leave it empty",
        )
    for folder in (cwd, *cwd.parents):
        if (folder / ".git").exists():
            raise ConfigError(
                f"{where}: key 'cwd' — {cwd} is inside the git repository at {folder}",
                detail="a headless Codex worker runs outside any repository: choose an empty "
                "folder elsewhere",
            )


@dataclass(frozen=True)
class AgentLaunch:
    """What an agent profile becomes in a Codex launch."""

    name: str
    config: tuple[str, ...]
    model: str | None = None
    sandbox: str | None = None


def _toml(value: str) -> str:
    """A TOML basic string: JSON's escapes are all valid TOML ones."""
    return json.dumps(value, ensure_ascii=False)


def agent_overrides(folder: Path, deployment: Any, where: str) -> tuple[AgentLaunch, list[str]]:
    """An agent profile as ``codex --config`` overrides, and what could not be applied.

    Measured (0.174.0, ``codex exec``): ``developer_instructions`` reaches the model;
    ``experimental_instructions_file`` is no longer read. The prompt goes in as developer
    instructions, added to Codex's own rather than replacing them. Codex has no per-session
    skill list (it reads ``.agents/skills``), so a profile's skills are reported, not dropped
    silently.
    """
    profile, warnings = agentprofile.load(folder)
    warnings = [f"{where}: {w}" for w in warnings]
    warnings += [
        f"{where}: {w}" for w in agentprofile.unknown_keys(profile, "codex", CODEX_AGENT_KEYS)
    ]
    if profile.skills:
        warnings.append(
            f"{where}: agent {profile.name!r} skills {', '.join(profile.skills)} are not passed "
            "to Codex per session; it loads skills from the project's .agents/skills"
        )
    servers = profile.mcp_servers(
        agentprofile.servers(deployment, f"{where}: mcp_servers") if deployment else {}
    )
    config = [f"developer_instructions={_toml(profile.prompt)}"]
    for name, server in sorted(servers.items()):
        if server.url:
            config.append(f"mcp_servers.{name}.url={_toml(server.url)}")
            for key, value in sorted(server.headers.items()):
                config.append(f"mcp_servers.{name}.http_headers.{json.dumps(key)}={_toml(value)}")
        else:
            config.append(f"mcp_servers.{name}.command={_toml(server.command or '')}")
            config.append(f"mcp_servers.{name}.args={json.dumps(list(server.args))}")
            for key, value in sorted(server.env.items()):
                config.append(f"mcp_servers.{name}.env.{json.dumps(key)}={_toml(value)}")
    table = profile.engine("codex")
    if "reasoning_effort" in table:
        effort = _text(table["reasoning_effort"], f"{where}: agent [codex]", "reasoning_effort")
        config.append(f"model_reasoning_effort={_toml(effort)}")
    sandbox = table.get("sandbox")
    if sandbox is not None and sandbox not in SANDBOXES:
        raise ConfigError(
            f"{where}: agent [codex] sandbox is {sandbox!r}",
            detail="expected one of: " + ", ".join(SANDBOXES),
        )
    model = _text(table["model"], f"{where}: agent [codex]", "model") if "model" in table else None
    return AgentLaunch(profile.name, tuple(config), model, sandbox), warnings
