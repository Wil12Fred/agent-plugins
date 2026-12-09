"""A declarative registry of the long-lived agent sessions on one machine.

Several sessions hand work to each other by name. None of them knows the
others: who exists, what each owns, what each must never do, who to hand off to,
which are alive right now. A message sent to a name nobody holds is not an
error anywhere — it is simply lost, and a name two sessions hold is worse,
because it is delivered to one of them.

So the project writes the map down once, in TOML, and this module does four
things with it:

- **validate** it strictly — an unknown key is a typo that would otherwise be
  silently ignored, and a dangling hand-off is the lost message in advance;
- **render** it for a human;
- **status** — cross-check it against the sessions `claude agents --json`
  reports as live. When that command is missing or answers in a shape we do not
  recognise, the answer is *unknown*, never *missing*: reporting every session
  as down because a binary moved is the guess this repository refuses to make;
- **context** — a compact block a session receives at start, via the plugin's
  SessionStart hook, so it knows the map without being told.

**This module is stdlib-only on purpose.** The SessionStart hook imports it with
whatever `python3` is on the machine, without the plugin's virtualenv, so that a
session start never waits for a dependency install. `tomllib` is the reason the
floor is Python 3.11.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agentctl.errors import NotFoundError, ValidationError

SUPPORTED_VERSION = 1
CONVENTIONAL_PATHS = (Path("agents") / "registry.toml", Path(".claude") / "agents.toml")
"""Where a project keeps its registry unless `AGENT_REGISTRY_FILE` says otherwise.

`agents/registry.toml` first: a folder no vendor owns, beside the agents it describes.
`.claude/agents.toml` second, for projects that already keep it there — but `.claude/` is
usually each machine's Claude Code state, not something a project versions."""
_PROJECT_FOLDERS = frozenset(path.parts[0] for path in CONVENTIONAL_PATHS)

ENV_FILE = "AGENT_REGISTRY_FILE"
POLICIES = ("ensure", "verify", "manual")
"""`ensure`: a supervisor keeps it up. `verify`: checked and reported. `manual`: neither."""

HANDOFF_CONVENTION = (
    "Hand-off convention: to ask a session, SendMessage to its exact name above.",
    "A session marked missing or unknown cannot receive it: say so and tell the human "
    "instead of sending to another name.",
    "A duplicate-name session is ambiguous: tell the human which name is held twice.",
)
"""Kept as separate short lines so the per-line clip can never cut a rule in half."""

LIVE_TIMEOUT_SECONDS = 3.0
CONTEXT_MAX_LINES = 60
CONTEXT_MAX_LINE_CHARS = 240

_TOP_KEYS = {"version": True, "project": True, "session": True}
_SESSION_STRINGS = {"name": True, "role": True, "cwd": True, "policy": True, "start": True}
_SESSION_LISTS = ("owns", "never", "handoff_to", "subagents", "mcp_tools")
_SESSION_OPTIONAL_STRINGS = ("notes",)
_SESSION_KEYS = set(_SESSION_STRINGS) | set(_SESSION_LISTS) | set(_SESSION_OPTIONAL_STRINGS)
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MCP_PATTERN = re.compile(r"[A-Za-z0-9_*?.!\[\]-]+")
"""The pattern half of ``server:pattern``: an fnmatch pattern of tool names. The server half
is everything before the LAST colon, so a plugin server (``plugin:<p>:<server>``) can be named."""

STATE_ALIVE = "alive"
STATE_MISSING = "missing"
STATE_DUPLICATE = "duplicate-name"
STATE_UNDECLARED = "alive-but-undeclared"
STATE_UNKNOWN = "unknown"


# --------------------------------------------------------------------------- #
# The declaration
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Session:
    name: str
    role: str
    cwd: Path
    policy: str
    start: str
    owns: tuple[str, ...] = ()
    never: tuple[str, ...] = ()
    handoff_to: tuple[str, ...] = ()
    subagents: tuple[str, ...] = ()
    mcp_tools: tuple[str, ...] = ()
    """``server:pattern`` entries: the tools of each MCP server this session is served
    (a server that profiles by session reads them; an empty list declares nothing)."""
    notes: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "role": self.role,
            "cwd": str(self.cwd),
            "policy": self.policy,
            "start": self.start,
            "owns": list(self.owns),
            "never": list(self.never),
            "handoff_to": list(self.handoff_to),
            "subagents": list(self.subagents),
            "mcp_tools": list(self.mcp_tools),
            "notes": self.notes,
        }


@dataclass(frozen=True)
class Registry:
    path: Path
    version: int
    project: str
    sessions: tuple[Session, ...]

    @property
    def root(self) -> Path:
        return project_root(self.path)

    def get(self, name: str) -> Session | None:
        return next((s for s in self.sessions if s.name == name), None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "root": str(self.root),
            "version": self.version,
            "project": self.project,
            "sessions": [s.as_dict() for s in self.sessions],
        }


def project_root(registry_path: Path) -> Path:
    """The directory relative `cwd` values resolve against.

    The registry conventionally lives at `<project>/agents/registry.toml` or
    `<project>/.claude/agents.toml`, and a `cwd = "."` there plainly means the project,
    not the folder the file sits in. A registry stored anywhere else resolves against
    its own directory. Two rules, both visible from the file's path — nothing is
    inferred from the machine.
    """
    parent = registry_path.resolve().parent
    return parent.parent if parent.name in _PROJECT_FOLDERS else parent


def validate_data(data: Mapping[str, Any]) -> list[str]:
    """Every problem in a parsed registry, each naming the field that has it.

    All of them at once rather than the first: fixing a file one error per run
    is how a person stops running the validator.
    """
    errors: list[str] = []
    for key in data:
        if key not in _TOP_KEYS:
            errors.append(f"{key}: unknown top-level key (allowed: version, project, session)")
    for key in _TOP_KEYS:
        if key not in data:
            errors.append(f"{key}: required top-level key is missing")

    version = data.get("version")
    if "version" in data and (type(version) is not int or version != SUPPORTED_VERSION):
        errors.append(f"version: must be the integer {SUPPORTED_VERSION}, got {version!r}")
    project = data.get("project")
    if "project" in data and (not isinstance(project, str) or not project.strip()):
        errors.append("project: must be a non-empty string")

    raw_sessions = data.get("session")
    if "session" not in data:
        return errors
    if not isinstance(raw_sessions, list) or not raw_sessions:
        errors.append("session: must be at least one [[session]] table")
        return errors

    names: dict[str, int] = {}
    for index, raw in enumerate(raw_sessions):
        where = f"session[{index}]"
        if not isinstance(raw, dict):
            errors.append(f"{where}: must be a table")
            continue
        label = raw.get("name") if isinstance(raw.get("name"), str) else None
        where = f"session[{index}]" + (f" ({label})" if label else "")
        for key in raw:
            if key not in _SESSION_KEYS:
                errors.append(f"{where}.{key}: unknown key")
        for key in _SESSION_STRINGS:
            value = raw.get(key)
            if key not in raw:
                errors.append(f"{where}.{key}: required key is missing")
            elif not isinstance(value, str) or not value.strip():
                errors.append(f"{where}.{key}: must be a non-empty string")
        for key in _SESSION_OPTIONAL_STRINGS:
            if key in raw and not isinstance(raw[key], str):
                errors.append(f"{where}.{key}: must be a string")
        for key in _SESSION_LISTS:
            value = raw.get(key, [])
            if not isinstance(value, list) or not all(
                isinstance(v, str) and v.strip() for v in value
            ):
                errors.append(f"{where}.{key}: must be a list of non-empty strings")
        tools = raw.get("mcp_tools", [])
        if isinstance(tools, list):
            seen: set[str] = set()
            for entry in tools:
                if not isinstance(entry, str) or not entry.strip():
                    continue  # reported above, as a list of non-empty strings
                server, _, pattern = entry.rpartition(":")
                if not server.strip() or "\n" in server or not _MCP_PATTERN.fullmatch(pattern):
                    errors.append(
                        f"{where}.mcp_tools: {entry!r} must be `server:pattern`, e.g. `ops:db_*`"
                    )
                elif entry in seen:
                    errors.append(f"{where}.mcp_tools: {entry!r} is listed twice")
                seen.add(entry)
        policy = raw.get("policy")
        if isinstance(policy, str) and policy.strip() and policy not in POLICIES:
            errors.append(f"{where}.policy: must be one of {', '.join(POLICIES)}, got {policy!r}")
        if label is not None:
            if not _NAME.match(label):
                errors.append(
                    f"{where}.name: {label!r} must be letters, digits, '.', '_' or '-' "
                    "(it is the address SendMessage uses)"
                )
            if label in names:
                errors.append(
                    f"{where}.name: duplicate of session[{names[label]}] — "
                    "a name two sessions hold delivers to one of them"
                )
            else:
                names[label] = index

    for index, raw in enumerate(raw_sessions):
        if not isinstance(raw, dict):
            continue
        own = raw.get("name")
        targets = raw.get("handoff_to", [])
        if not isinstance(targets, list):
            continue
        where = f"session[{index}]" + (f" ({own})" if isinstance(own, str) else "")
        for target in targets:
            if not isinstance(target, str):
                continue
            if target == own:
                errors.append(f"{where}.handoff_to: {target!r} is this session itself")
            elif target not in names:
                errors.append(f"{where}.handoff_to: {target!r} is not a declared session")
    return errors


def load(path: Path) -> Registry:
    """Read and strictly validate a registry file."""
    if not path.is_file():
        raise NotFoundError(f"no registry at {path}", detail=f"create it, or set {ENV_FILE}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValidationError(f"{path} is not valid TOML", detail=str(exc)) from exc
    errors = validate_data(data)
    if errors:
        raise ValidationError(f"{path} is not a valid registry", detail="; ".join(errors))

    root = project_root(path)
    sessions = []
    for raw in data["session"]:
        cwd = Path(raw["cwd"]).expanduser()
        sessions.append(
            Session(
                name=raw["name"],
                role=raw["role"].strip(),
                cwd=(cwd if cwd.is_absolute() else root / cwd).resolve(),
                policy=raw["policy"],
                start=raw["start"].strip(),
                owns=tuple(raw.get("owns", [])),
                never=tuple(raw.get("never", [])),
                handoff_to=tuple(raw.get("handoff_to", [])),
                subagents=tuple(raw.get("subagents", [])),
                mcp_tools=tuple(raw.get("mcp_tools", [])),
                notes=raw.get("notes"),
            )
        )
    return Registry(
        path=path.resolve(),
        version=data["version"],
        project=data["project"].strip(),
        sessions=tuple(sessions),
    )


def find_registry(start: Path, environ: Mapping[str, str]) -> Path | None:
    """`AGENT_REGISTRY_FILE` when set, else a conventional path walking up from `start`.

    In each directory `agents/registry.toml` is tried before `.claude/agents.toml`; the
    nearest directory with either wins.

    The walk is a naming convention the project opts into by creating the file;
    it guesses nothing about the machine. An explicit variable is returned even
    when the file is absent, so the caller can say the variable is wrong rather
    than quietly falling back to a different registry.
    """
    explicit = environ.get(ENV_FILE)
    if explicit:
        return Path(explicit).expanduser()
    here = start.resolve()
    for directory in (here, *here.parents):
        for relative in CONVENTIONAL_PATHS:
            candidate = directory / relative
            if candidate.is_file():
                return candidate
    return None


# --------------------------------------------------------------------------- #
# Subagent definitions
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    description: str
    path: Path
    source: str  # "project", "user" or "plugin:<name>"


def frontmatter(text: str) -> dict[str, str]:
    """The scalar keys of a Markdown file's YAML frontmatter.

    A deliberately small reader — `key: value`, quoted values, and `>`/`|` block
    scalars — because the only fields wanted are `name` and `description`, and
    a YAML dependency in a hook that runs at every session start is a cost paid
    on every session for two strings.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return {}
    out: dict[str, str] = {}
    i = 1
    while i < end:
        line = lines[i]
        match = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        i += 1
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value[:1] in (">", "|"):
            block: list[str] = []
            while i < end and (not lines[i].strip() or lines[i][:1] in (" ", "\t")):
                block.append(lines[i].strip())
                i += 1
            joiner = " " if value[0] == ">" else "\n"
            out[key] = joiner.join(part for part in block if part).strip()
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        out[key] = value
    return out


def _definitions_in(directory: Path, source: str, prefix: str = "") -> list[AgentDefinition]:
    if not directory.is_dir():
        return []
    found = []
    for path in sorted(directory.glob("*.md")):
        try:
            meta = frontmatter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        name = meta.get("name") or path.stem
        found.append(AgentDefinition(prefix + name, meta.get("description", ""), path, source))
    return found


def claude_config_dir(environ: Mapping[str, str]) -> Path:
    """Claude Code's own convention: `CLAUDE_CONFIG_DIR`, else `~/.claude`."""
    configured = environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".claude"


def plugin_agent_dirs(environ: Mapping[str, str]) -> list[tuple[str, Path]]:
    """`(plugin, agents dir)` for every plugin Claude Code records as installed.

    Read from `plugins/installed_plugins.json` rather than by walking the cache:
    a marketplace checkout holds plugins nobody installed, and listing their
    agents as available would be the guess this module avoids.
    """
    manifest = claude_config_dir(environ) / "plugins" / "installed_plugins.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return []
    out: list[tuple[str, Path]] = []
    for key, installs in plugins.items():
        if not isinstance(key, str) or not isinstance(installs, list):
            continue
        plugin = key.split("@", 1)[0]
        for install in installs:
            path = install.get("installPath") if isinstance(install, dict) else None
            if isinstance(path, str):
                out.append((plugin, Path(path) / "agents"))
    return out


def agent_definitions(
    cwd: Path,
    environ: Mapping[str, str],
    extra_plugin_dirs: Sequence[Path] = (),
) -> list[AgentDefinition]:
    """Agent definitions visible to a session started in `cwd`.

    Project (`<cwd>/.claude/agents`), user (`<config>/agents`), then installed
    plugins and any plugin directories passed explicitly, named `plugin:agent`
    as Claude Code namespaces them.
    """
    found = _definitions_in(cwd / ".claude" / "agents", "project")
    found += _definitions_in(claude_config_dir(environ) / "agents", "user")
    for plugin, directory in plugin_agent_dirs(environ):
        found += _definitions_in(directory, f"plugin:{plugin}", prefix=f"{plugin}:")
    for plugin_dir in extra_plugin_dirs:
        plugin = plugin_dir.resolve().name
        found += _definitions_in(plugin_dir / "agents", f"plugin:{plugin}", prefix=f"{plugin}:")
    return found


def resolve_subagents(
    patterns: Sequence[str], definitions: Sequence[AgentDefinition]
) -> list[tuple[str, list[AgentDefinition]]]:
    """Each declared name or glob, with the definitions it matched — possibly none."""
    out = []
    for pattern in patterns:
        unique: dict[str, AgentDefinition] = {}
        for definition in definitions:
            if fnmatch.fnmatchcase(definition.name, pattern):
                unique.setdefault(definition.name, definition)  # first source wins
        out.append((pattern, list(unique.values())))
    return out


# --------------------------------------------------------------------------- #
# Live sessions
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LiveSession:
    name: str
    cwd: str
    session_id: str | None
    kind: str | None
    status: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "cwd": self.cwd,
            "session_id": self.session_id,
            "kind": self.kind,
            "status": self.status,
        }


@dataclass(frozen=True)
class LiveView:
    known: bool
    reason: str
    sessions: tuple[LiveSession, ...] = ()


Runner = Callable[[Sequence[str], float], tuple[int, str]]
"""`(argv, timeout) -> (exit code, stdout)`. Raises `FileNotFoundError` or `TimeoutError`."""


def _subprocess_runner(argv: Sequence[str], timeout: float) -> tuple[int, str]:
    try:
        done = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(str(exc)) from exc
    return done.returncode, done.stdout


def parse_live(stdout: str) -> LiveView:
    """Parse `claude agents --json`. Any shape we do not recognise is *unknown*.

    Recognised: a JSON array of objects each carrying a string `name` and a
    string `cwd` (sample captured from Claude Code 2.1.x; `sessionId`, `kind`
    and `status` are read when present). One malformed entry makes the whole
    answer unknown — a list we half understood would report a session as
    missing because we failed to read it.
    """
    try:
        data = json.loads(stdout)
    except ValueError:
        return LiveView(False, "`claude agents --json` did not print JSON")
    if not isinstance(data, list):
        return LiveView(False, "`claude agents --json` did not print a JSON array")
    sessions = []
    for entry in data:
        if not isinstance(entry, dict):
            return LiveView(False, "an entry of `claude agents --json` is not an object")
        name, cwd = entry.get("name"), entry.get("cwd")
        if not isinstance(name, str) or not isinstance(cwd, str):
            return LiveView(False, "an entry of `claude agents --json` lacks a string name/cwd")

        def text(key: str, source: dict[str, Any] = entry) -> str | None:
            value = source.get(key)
            return value if isinstance(value, str) else None

        sessions.append(LiveSession(name, cwd, text("sessionId"), text("kind"), text("status")))
    return LiveView(True, "from `claude agents --json`", tuple(sessions))


def live_sessions(
    runner: Runner | None = None, *, timeout: float = LIVE_TIMEOUT_SECONDS
) -> LiveView:
    """The sessions Claude Code reports as active, or an explicit *unknown*."""
    run = runner or _subprocess_runner
    try:
        code, stdout = run(["claude", "agents", "--json"], timeout)
    except FileNotFoundError:
        return LiveView(False, "`claude` is not installed or not on PATH")
    except TimeoutError:
        return LiveView(False, f"`claude agents --json` did not answer within {timeout:g}s")
    except OSError as exc:
        return LiveView(False, f"`claude agents --json` could not run: {exc}")
    if code != 0:
        return LiveView(False, f"`claude agents --json` exited {code}")
    return parse_live(stdout)


# --------------------------------------------------------------------------- #
# Status
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SessionStatus:
    name: str
    policy: str
    state: str
    matches: tuple[LiveSession, ...] = ()

    @property
    def failing(self) -> bool:
        return self.policy in ("ensure", "verify") and self.state in (
            STATE_MISSING,
            STATE_DUPLICATE,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "policy": self.policy,
            "state": self.state,
            "failing": self.failing,
            "live": [m.as_dict() for m in self.matches],
        }


@dataclass(frozen=True)
class StatusReport:
    registry: Registry
    live: LiveView
    sessions: tuple[SessionStatus, ...]
    undeclared: tuple[LiveSession, ...] = field(default=())

    @property
    def failing(self) -> list[str]:
        return [s.name for s in self.sessions if s.failing]

    def as_dict(self) -> dict[str, Any]:
        return {
            "registry": str(self.registry.path),
            "project": self.registry.project,
            "live": "known" if self.live.known else STATE_UNKNOWN,
            "reason": self.live.reason,
            "sessions": [s.as_dict() for s in self.sessions],
            "undeclared": [{**u.as_dict(), "state": STATE_UNDECLARED} for u in self.undeclared],
            "failing": self.failing,
        }


def _inside(path: str, roots: Sequence[Path]) -> bool:
    try:
        candidate = Path(path).resolve()
    except (OSError, RuntimeError):
        return False
    return any(candidate == root or root in candidate.parents for root in roots)


def status(registry: Registry, live: LiveView) -> StatusReport:
    """Classify every declared session against what is live.

    Undeclared sessions are reported only when they run inside this project —
    the registry root or a declared `cwd`. Every other session on the machine
    belongs to some other project's map, and listing it here would bury the one
    undeclared session that matters.
    """
    if not live.known:
        return StatusReport(
            registry,
            live,
            tuple(SessionStatus(s.name, s.policy, STATE_UNKNOWN) for s in registry.sessions),
        )
    by_name: dict[str, list[LiveSession]] = {}
    for entry in live.sessions:
        by_name.setdefault(entry.name, []).append(entry)
    rows = []
    for session in registry.sessions:
        matches = tuple(by_name.get(session.name, ()))
        state = (
            STATE_MISSING if not matches else STATE_ALIVE if len(matches) == 1 else STATE_DUPLICATE
        )
        rows.append(SessionStatus(session.name, session.policy, state, matches))
    declared = {s.name for s in registry.sessions}
    roots = [registry.root, *(s.cwd for s in registry.sessions)]
    undeclared = tuple(e for e in live.sessions if e.name not in declared and _inside(e.cwd, roots))
    return StatusReport(registry, live, tuple(rows), undeclared)


# --------------------------------------------------------------------------- #
# Render (Markdown, for people)
# --------------------------------------------------------------------------- #


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(registry: Registry, definitions_for: Callable[[Session], list[AgentDefinition]]) -> str:
    """The registry as Markdown: one section per session, the hand-off graph, subagents."""
    out = [
        f"# Agent registry — {registry.project}",
        "",
        f"`{registry.path}` · {len(registry.sessions)} session(s) · project root `{registry.root}`",
        "",
    ]
    subagent_rows: list[tuple[str, str, str, str]] = []
    for session in registry.sessions:
        out += [f"## `{session.name}`", "", session.role, ""]
        out.append(f"- **policy:** `{session.policy}`")
        out.append(f"- **cwd:** `{session.cwd}`")
        out.append(f"- **start:** `{session.start}`")
        for label, items in (("owns", session.owns), ("never", session.never)):
            if items:
                out.append(f"- **{label}:**")
                out += [f"  - {item}" for item in items]
        handoff = ", ".join(f"`{t}`" for t in session.handoff_to) or "—"
        out.append(f"- **hands off to:** {handoff}")
        if session.subagents:
            out.append(f"- **subagents:** {', '.join(f'`{p}`' for p in session.subagents)}")
            for pattern, matched in resolve_subagents(session.subagents, definitions_for(session)):
                if not matched:
                    subagent_rows.append((session.name, pattern, "—", "no definition found"))
                for d in matched:
                    subagent_rows.append((session.name, d.name, d.source, d.description))
        if session.mcp_tools:
            out.append(f"- **MCP tools:** {', '.join(f'`{t}`' for t in session.mcp_tools)}")
        if session.notes:
            out += ["", session.notes.strip()]
        out.append("")

    out += ["## Hand-off graph", "", "| from | to | to's role | to's policy |", "|---|---|---|---|"]
    edges = 0
    for session in registry.sessions:
        for target_name in session.handoff_to:
            target = registry.get(target_name)
            if target is None:  # validation forbids it; kept so render never crashes
                continue
            out.append(
                f"| `{session.name}` | `{target.name}` | {_md(target.role)} | `{target.policy}` |"
            )
            edges += 1
    if not edges:
        out.append("| — | — | no hand-offs declared | — |")
    out.append("")

    out += ["## Subagents", ""]
    if subagent_rows:
        out += ["| session | subagent | source | description |", "|---|---|---|---|"]
        for owner, name, source, description in subagent_rows:
            out.append(f"| `{owner}` | `{name}` | {source} | {_md(description) or '—'} |")
    else:
        out.append("No session declares subagents.")
    out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Context (compact, for injection at session start)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Identity:
    name: str | None
    basis: str
    candidates: tuple[str, ...] = ()


def identify(
    registry: Registry,
    *,
    cwd: Path,
    session_id: str | None = None,
    session_title: str | None = None,
    live: LiveView | None = None,
) -> Identity:
    """Which declared session this probably is, and on what evidence.

    In order of strength: the live entry carrying our own session id, a custom
    session title, then the declared `cwd` that contains ours most specifically.
    A cwd shared by two declared sessions is reported as ambiguous with both
    names — picking one would hand this session somebody else's rules.
    """
    if session_id and live and live.known:
        for entry in live.sessions:
            if entry.session_id == session_id and registry.get(entry.name):
                return Identity(entry.name, "its own session id in `claude agents --json`")
    if session_title and registry.get(session_title):
        return Identity(session_title, "its session title")
    here = cwd.resolve()
    scored = []
    for session in registry.sessions:
        if here == session.cwd or session.cwd in here.parents:
            scored.append((len(session.cwd.parts), session.name))
    if not scored:
        return Identity(None, f"no declared cwd contains {here}")
    best = max(depth for depth, _ in scored)
    names = tuple(sorted(name for depth, name in scored if depth == best))
    if len(names) == 1:
        return Identity(names[0], "its working directory")
    return Identity(None, "its working directory is declared for several sessions", names)


def _clip(line: str) -> str:
    return line if len(line) <= CONTEXT_MAX_LINE_CHARS else line[: CONTEXT_MAX_LINE_CHARS - 1] + "…"


def context(
    registry: Registry,
    report: StatusReport,
    identity: Identity,
    definitions: Sequence[AgentDefinition] = (),
    *,
    max_lines: int = CONTEXT_MAX_LINES,
) -> str:
    """A compact, factual block — at most `max_lines` lines — describing the map.

    Written as statements rather than orders: Claude Code's documentation warns
    that context phrased as system commands can trip prompt-injection defences,
    and the hand-off convention reads just as well as a description.
    """
    states = {s.name: s.state for s in report.sessions}
    live_line = (
        "Live status: from `claude agents --json`."
        if report.live.known
        else f"Live status: unknown ({report.live.reason})."
    )
    head = [
        f'Agent registry for project "{registry.project}" ({registry.path}): '
        f"{len(registry.sessions)} declared session(s). {live_line}",
    ]
    if identity.name:
        me = registry.get(identity.name)
        assert me is not None
        head.append(f'This session is probably "{me.name}" (matched by {identity.basis}).')
        head.append(f"Its role: {me.role}")
        if me.owns:
            head.append(f"It owns: {'; '.join(me.owns)}")
        if me.never:
            head.append(f"It never: {'; '.join(me.never)}")
        if me.handoff_to:
            head.append(f"It hands off to: {', '.join(me.handoff_to)}")
        if me.subagents:
            parts = []
            for pattern, matched in resolve_subagents(me.subagents, definitions):
                parts += [d.name for d in matched] or [f"{pattern} (no definition found)"]
            head.append(f"Its subagents: {', '.join(parts)}")
        if me.mcp_tools:
            head.append(f"Its MCP tools (the only ones it is served): {', '.join(me.mcp_tools)}")
    elif identity.candidates:
        head.append(
            f"This session is one of {', '.join(identity.candidates)} ({identity.basis}); "
            "which one is not determined."
        )
    else:
        head.append(f"This session matches no declared session ({identity.basis}).")

    tail = []
    if report.undeclared:
        names = ", ".join(sorted({u.name for u in report.undeclared}))
        tail.append(f"Live here but not declared: {names}.")
    tail += [
        *HANDOFF_CONVENTION,
        f"Full map: agentctl registry render {registry.path}",
    ]

    rows = []
    for session in registry.sessions:
        state = states.get(session.name, STATE_UNKNOWN)
        line = f"- {session.name} [{session.policy}, {state}] — {session.role}"
        if session.handoff_to:
            line += f" → hands off to {', '.join(session.handoff_to)}"
        rows.append(line)

    budget = max_lines - len(head) - len(tail) - 1  # one line for "Sessions:"
    if budget < len(rows):
        keep = max(budget - 1, 0)
        rows = rows[:keep] + [f"- … and {len(rows) - keep} more session(s); see the full map."]
    lines = head + ["Sessions:"] + rows + tail
    return "\n".join(_clip(line) for line in lines[:max_lines])


# --------------------------------------------------------------------------- #
# The SessionStart hook
# --------------------------------------------------------------------------- #


def hook_main(
    stdin_text: str,
    environ: Mapping[str, str],
    *,
    fallback_cwd: Path,
    runner: Runner | None = None,
) -> str | None:
    """What the SessionStart hook prints: a JSON object, or nothing at all.

    Nothing when the project has no registry — most projects do not, and they
    should pay nothing for this plugin. A registry that is named but missing, or
    present but invalid, produces a one-line context saying so: the session
    starts either way, and it is better that it knows the map is broken than
    that it believes there is none.
    """
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    raw_cwd = payload.get("cwd") or environ.get("CLAUDE_PROJECT_DIR")
    cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd else fallback_cwd
    path = find_registry(cwd, environ)
    if path is None:
        return None

    try:
        registry = load(path)
    except (NotFoundError, ValidationError) as exc:
        text = f"Agent registry: {exc}. Hand-offs by session name are unverified until it is fixed."
    else:
        live = live_sessions(runner)
        session_id = payload.get("session_id")
        title = payload.get("session_title")
        identity = identify(
            registry,
            cwd=cwd,
            session_id=session_id if isinstance(session_id, str) else None,
            session_title=title if isinstance(title, str) else None,
            live=live,
        )
        me = registry.get(identity.name) if identity.name else None
        definitions = agent_definitions(me.cwd, environ) if me and me.subagents else []
        text = context(registry, status(registry, live), identity, definitions)
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    )


def run_hook() -> int:
    """Entry point for `hooks/session_start.py`. Always exits 0.

    A failure here must never cost a session its start, so even an unexpected
    exception is reported on stderr — which Claude Code shows the user, not the
    model — and swallowed.
    """
    try:
        out = hook_main(sys.stdin.read(), os.environ, fallback_cwd=Path.cwd())
        if out:
            sys.stdout.write(out + "\n")
    except Exception as exc:  # noqa: BLE001 - see the docstring
        sys.stderr.write(f"agent registry hook skipped: {type(exc).__name__}: {exc}\n")
    return 0
