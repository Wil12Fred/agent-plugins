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

REQUIRED_KEYS = ("session", "cwd")
KEYS = frozenset(
    {*REQUIRED_KEYS, "model", "sandbox", "approval", "profile", "config", "agent", "mcp_servers"}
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
        return {
            "session": self.session,
            "cwd": str(self.cwd),
            "terminal": "tmux",
            "launch": [_shown(flag) for flag in self.launch_flags()],
        }

    def same(self, other: CodexWorker) -> bool:
        """One worker has one mode: two declarations of it must launch it the same way."""
        return (self.cwd, self.launch_flags()) == (other.cwd, other.launch_flags())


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
