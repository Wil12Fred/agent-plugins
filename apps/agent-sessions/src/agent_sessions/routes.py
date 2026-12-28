"""Alert routes: which watched channel's alerts go to which named worker session.

A route is one channel group -> one worker, kept alive by a worker runtime. Routes live in the
``routes_file`` (``routes example`` prints a template, ``routes check`` validates one); when it
is absent, the variables from before the file existed are one equivalent route
(:mod:`agent_sessions.legacy`). With both, the file wins and one warning names the variables
ignored.
A routes file somebody asked for that does not exist is an error, not a quiet fall back.

Several projects may declare workers on one machine: the ``projects_file``
(:mod:`agent_sessions.projects`) lists their checkouts and each one's own routes files are read
in place, each validated by itself and then together. It is used unless a ``routes_file`` is set
by name, and then the default ``routes.toml`` is not read.

A worker is declared once, as a **profile** (``[profile.<name>]``): which runtime (``engine``)
starts it, where, with which launch keys, and how many live sessions of it may exist
(``instances``). A route names the profile it hands its alerts to (``worker_profile =
"<name>"``; not ``profile``, which a runtime may use for a launch option of its own). A
profile of one instance is one session, named after the profile. A profile no route names is a
worker too: with ``enabled = false`` it is not started when the service starts, only when asked
for, and it may have several sessions, each started by name (``<profile>-<more>``). A profile
with ``keyed = true`` (:mod:`agent_sessions.keyed`) is a pool of sessions, one per key a channel
gives: no route names it and the service never starts it. A route may still carry its
worker keys itself (``session``, ``cwd``, ``worker``…): that is a profile of one instance named
after its ``session``.

The channel half of a route is validated here. The worker half belongs to the runtime the
route chooses with ``worker`` (default: the only one installed): its keys go to
:meth:`agent_sessions.ports.WorkerRuntime.parse` and come back as an opaque spec.

Validation refuses anything that would otherwise route silently wrong, and every error names
the file, the route and the key. An unknown key is only a warning: a typo in an optional key
must not take the listener down, but it must not go unnoticed either.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from opscore import agentprofile
from opscore.errors import ConfigError

from agent_sessions import keyed as keyed_mod
from agent_sessions import legacy
from agent_sessions import projects as projects_mod
from agent_sessions import routevalues as values
from agent_sessions.ports import Channel, WorkerRuntime
from agent_sessions.settings import Settings

ANY = "*"
"""A trigger meaning: every top-level human message is an alert (a Q&A channel)."""
DEFAULT_FOLLOW_DAYS = 5.0
DEFAULT_BACKFILL_HOURS = 24.0
TOP_KEYS = frozenset({"workspace_url", "route", "profile", "agents_dir", "mcp_servers", "identify"})
AGENT_KEYS = frozenset({"agent", "mcp_servers"})
"""A profile's agent and the servers its capabilities map to: given to every engine of the
profile, since the same agent runs on whichever engine starts it."""
MOST_APP = 40
"""The longest name an application is given."""
PROFILE_KEYS = frozenset(
    {
        "engine",
        "instances",
        "cwd",
        "enabled",
        "app",
        "limit",
        "alternative",
        "slack_read_all_channels",
    }
) | keyed_mod.KEYS
"""A profile's own keys; the rest are its runtime's."""
WORKER_KEYS = frozenset({"session", "cwd", "worker"})
"""A route's keys that a profile holds instead, when the route names one."""
MAX_INSTANCES = 64
"""How many live sessions a profile may declare at most."""
ROUTED_INSTANCES = 1
"""How many a profile that routes name may have: one, for now. More, each holding its own
threads, is the next step; a larger number is refused rather than read as one. A profile no
route names may have more: each is started by name (``workers start --profile``)."""
REQUIRED_KEYS = ("name", "channels", "session", "cwd", "instructions")
SHARED_KEYS = frozenset({"session", "cwd"})
"""The session manager's keys that a runtime is given as well."""
ROUTE_KEYS = frozenset(REQUIRED_KEYS) | {
    "trigger",
    "channel_triggers",
    "test_channels",
    "ignore_users",
    "follow_thread_days",
    "backfill_hours",
    "seed_state",
    "from",
    "worker",
    "via",
    "worker_profile",
    "instances",
    "enabled",
}


def _usable(profile: Profile, session: str, engine: str) -> Worker | None:
    """The session on the engine it was started on; ``None`` when its profile has no keys for
    that engine any more (or the engine is gone): one such session must not stop every listing.
    ``workers status`` shows it as unusable, and ``workers forget`` drops it."""
    try:
        return profile.instance(session, engine)
    except ConfigError:
        return None


@dataclass(frozen=True)
class Worker:
    """One live session of a profile: what is started, handed prompts, inspected, restarted."""

    session: str
    profile: str
    runtime: WorkerRuntime = field(compare=False, repr=False)
    spec: Any = None
    via: str = ""
    """The channel plugin its notices go to; ``""`` = the first."""
    enabled: bool = True
    """Started and kept up when the service starts; ``False``: only when asked for by name."""
    by_name: bool = False
    """One of several sessions of a profile: started only when asked for by its name, and
    never more of them at once than the profile's ``instances``."""
    engine_reason: str = ""


@dataclass(frozen=True)
class Route:
    """One channel group and the worker its alerts are handed to."""

    name: str
    channels: frozenset[str]
    trigger: str
    session: str
    cwd: Path
    instructions: str
    runtime: WorkerRuntime = field(compare=False, repr=False)
    spec: Any = None
    channel_triggers: Mapping[str, str] = field(default_factory=dict)
    test_channels: frozenset[str] = frozenset()
    ignore_users: frozenset[str] = frozenset()
    from_users: frozenset[str] = frozenset()
    """TOML ``from``: when set, only these authors open items, and their thread replies are
    routed; the route's items are then requests from the operator, not reports."""
    follow_thread_days: float = DEFAULT_FOLLOW_DAYS
    backfill_hours: float = DEFAULT_BACKFILL_HOURS
    seed_state: Path | None = None
    via: str = ""
    """The channel plugin its channels belong to; ``""`` = any."""
    profile: str = ""
    """The profile its worker is an instance of; ``""``: the route declared the worker itself,
    a profile of one named after its session."""
    instances: int = 1
    enabled: bool = True

    @property
    def worker_profile(self) -> str:
        return self.profile or self.session

    @property
    def worker(self) -> Worker:
        """The session its alerts are handed to."""
        return Worker(
            self.session, self.worker_profile, self.runtime, self.spec, self.via, self.enabled
        )

    @property
    def all_channels(self) -> frozenset[str]:
        return self.channels | self.test_channels

    @property
    def follow_seconds(self) -> float:
        return self.follow_thread_days * 24 * 3600

    def watches(self, channel: str, plugin: str) -> bool:
        return channel in self.all_channels and self.via in ("", plugin)

    def trigger_for(self, channel: str) -> str:
        """The trigger in ``channel``: its own override, else the route's phrase."""
        return self.channel_triggers.get(channel, self.trigger)

    def is_test(self, channel: str) -> bool:
        """True for a channel listed under ``test_channels``: the prompt says so."""
        return channel in self.test_channels

    def summary(self, instructions_cap: int = 80) -> dict[str, Any]:
        """JSON-friendly view for ``routes check``: instructions truncated, never in full."""
        text = " ".join(self.instructions.split())
        if len(text) > instructions_cap:
            text = text[: instructions_cap - 1] + "…"
        return {
            **self.runtime.summary(self.spec),
            "name": self.name,
            "channels": sorted(self.channels),
            "test_channels": sorted(self.test_channels),
            "trigger": self.trigger,
            "channel_triggers": dict(sorted(self.channel_triggers.items())),
            "ignore_users": sorted(self.ignore_users),
            "from": sorted(self.from_users),
            "session": self.session,
            "profile": self.worker_profile,
            "instances": self.instances,
            "cwd": str(self.cwd),
            "worker": self.runtime.key,
            "via": self.via,
            "follow_thread_days": self.follow_thread_days,
            "backfill_hours": self.backfill_hours,
            "seed_state": str(self.seed_state) if self.seed_state else None,
            "instructions": text,
        }


@dataclass(frozen=True)
class Routes:
    """Every route in use, where they came from, and what was worth warning about."""

    routes: tuple[Route, ...] = ()
    source: str = ""
    workspace_url: str = ""
    """The file's own ``workspace_url``, for a channel that builds links with it."""
    warnings: tuple[str, ...] = ()
    profiles: Mapping[str, Profile] = field(default_factory=dict)
    agents_dir: Path | None = None
    """Where agent profiles are looked up by name."""
    planned: Mapping[str, Any] = field(default_factory=dict)

    def find(self, channel: str, plugin: str) -> Route | None:
        """The route watching ``channel`` of that channel plugin, or ``None``."""
        return next((r for r in self.routes if r.watches(channel, plugin)), None)

    def workers(
        self, named: Mapping[str, str] | None = None, engines: Mapping[str, str] | None = None
    ) -> dict[str, Worker]:
        """Every session there is to manage: the routes' (routes that share a session share
        its spec), each profile of one session no route names, and the sessions started by name
        from a profile (``named``: ``{session: profile}``, as the state file keeps them; on the
        engine ``engines`` says, else the profile's own)."""
        chosen = engines or {}
        found = {r.session: r.worker for r in self.routes}
        routed = {r.profile for r in self.routes}
        for name, profile in sorted(self.profiles.items()):
            # A keyed profile's sessions are a channel's to start, one per key, never ours.
            single = name not in routed and profile.instances == 1 and profile.keyed is None
            plan = self.planned.get(name)
            selected = chosen.get(name, "") or getattr(plan, "engine", plan or "")
            if single and (one := _usable(profile, name, selected)) is not None:
                found.setdefault(name, one)
        for session, name in sorted((named or {}).items()):
            mine = self.profiles.get(name)
            if mine is None or mine.keyed is not None:
                continue
            if session in found or not mine.may_name(session):
                continue
            # Started by name, so started by name only, whatever `instances` says now.
            plan = self.planned.get(name)
            selected = chosen.get(session, "") or getattr(plan, "engine", plan or "")
            if (one := _usable(mine, session, selected)) is not None:
                found[session] = replace(one, by_name=True)
        for session, worker in list(found.items()):
            plan = self.planned.get(worker.profile)
            selected = chosen.get(session, "") or getattr(plan, "engine", plan or "")
            if selected and selected != worker.runtime.key:
                candidate = self.profiles.get(worker.profile)
                if candidate is not None:
                    found[session] = replace(
                        candidate.instance(session, selected),
                        by_name=worker.by_name,
                        engine_reason=str(getattr(plan, "reason", "")),
                    )
            elif worker.profile in self.planned:
                found[session] = replace(
                    worker, engine_reason=str(getattr(plan, "reason", ""))
                )
        return found

    @property
    def seeds(self) -> tuple[Path, ...]:
        return tuple(r.seed_state for r in self.routes if r.seed_state)


# --- one route --------------------------------------------------------------
def _channels(raw: Mapping[str, Any], where: str) -> dict[str, Any]:
    channels = values.ids(raw, "channels", where, required=True)
    tests = values.ids(raw, "test_channels", where, required=False)
    if both := channels & tests:
        raise ConfigError(
            f"{where}: key 'test_channels' repeats {', '.join(sorted(both))} from 'channels'",
            detail="a channel is either a real alerts channel or a test one",
        )
    per_channel = values.channel_triggers(raw.get("channel_triggers", {}), where)
    if stray := sorted(set(per_channel) - (channels | tests)):
        raise ConfigError(
            f"{where}: key 'channel_triggers' names {', '.join(stray)}, which the route "
            "does not watch",
            detail="a trigger for an unwatched channel would never fire; add the channel "
            "to 'channels' or drop it from 'channel_triggers'",
        )
    trigger = values.text(raw["trigger"], where, "trigger") if "trigger" in raw else ""
    if not trigger and (uncovered := sorted((channels | tests) - set(per_channel))):
        raise ConfigError(
            f"{where}: missing key 'trigger' for {', '.join(uncovered)}",
            detail="set 'trigger', or give every channel its own in 'channel_triggers'",
        )
    return {
        "channels": channels,
        "test_channels": tests,
        "channel_triggers": per_channel,
        "trigger": trigger,
    }


def _authors(raw: Mapping[str, Any], where: str) -> dict[str, Any]:
    ignore = values.ids(raw, "ignore_users", where, required=False)
    authors = values.ids(raw, "from", where, required=False)
    if both := authors & ignore:
        raise ConfigError(
            f"{where}: key 'from' repeats {', '.join(sorted(both))} from 'ignore_users'",
            detail="an author is either the one whose messages are routed or one who is "
            "never routed, not both",
        )
    return {"ignore_users": ignore, "from_users": authors}


def _runtime(
    raw: Mapping[str, Any],
    where: str,
    runtimes: Mapping[str, WorkerRuntime],
    default: str,
    key: str = "worker",
) -> tuple[WorkerRuntime, list[str]]:
    """The route's runtime, and a warning when it was chosen for it.

    Installing a second runtime must not break the routes there are: one that names none keeps
    the configured default, else the first installed, and is told so.
    """
    known = ", ".join(sorted(runtimes))
    if not runtimes:
        raise ConfigError(
            f"{where}: no worker runtime is installed, so nothing can receive its alerts",
            detail="install a package with an `agent_sessions.workers` plugin "
            "(`agent-sessions plugins`)",
        )
    named = key in raw
    chosen = values.text(raw[key], where, key) if named else default
    if chosen and chosen not in runtimes:
        which = f"key {key!r}" if named else "default_worker"
        raise ConfigError(f"{where}: {which} is {chosen!r}", detail=f"expected: {known}")
    if chosen:
        return runtimes[chosen], []
    first = next(iter(runtimes))
    if len(runtimes) == 1:
        return runtimes[first], []
    return runtimes[first], [
        f"{where}: several worker runtimes are installed ({known}) and it names none: using "
        f"{first!r}; add {key} = {first!r} to it, or set default_worker"
    ]


def from_table(
    raw: Mapping[str, Any],
    where: str,
    runtimes: Mapping[str, WorkerRuntime],
    default: str = "",
) -> tuple[Route, list[str]]:
    """One route's table, validated, and what was worth warning about."""
    for key in REQUIRED_KEYS:
        if key not in raw:
            raise ConfigError(
                f"{where}: missing required key {key!r}",
                detail="required: " + ", ".join(REQUIRED_KEYS),
            )
    profile_only = {"instances", "enabled", *AGENT_KEYS}
    stray = sorted(profile_only & set(raw)) if "worker_profile" not in raw else []
    if stray:
        raise ConfigError(
            f"{where}: key {stray[0]!r} belongs to a profile",
            detail="declare the worker as [profile.<name>] with `instances`, and name it in the "
            "route with `worker_profile`",
        )
    runtime, warnings = _runtime(raw, where, runtimes, default)
    warnings += [
        f"{where}: unknown key {key!r} ignored"
        for key in sorted(set(raw) - ROUTE_KEYS - runtime.keys())
    ]
    cwd = values.absolute(raw["cwd"], where, "cwd")
    if not cwd.is_dir():
        raise ConfigError(f"{where}: key 'cwd' — {cwd} is not a directory")
    session = values.text(raw["session"], where, "session")
    own = {k: v for k, v in raw.items() if k in (runtime.keys() - ROUTE_KEYS) | SHARED_KEYS}
    spec, more = runtime.parse(own, where)
    seed = raw.get("seed_state")
    route = Route(
        name=values.text(raw["name"], where, "name"),
        **_channels(raw, where),
        **_authors(raw, where),
        session=session,
        cwd=cwd,
        runtime=runtime,
        spec=spec,
        follow_thread_days=values.number(
            raw, "follow_thread_days", DEFAULT_FOLLOW_DAYS, where, zero=False
        ),
        backfill_hours=values.number(
            raw, "backfill_hours", DEFAULT_BACKFILL_HOURS, where, zero=True
        ),
        seed_state=values.absolute(seed, where, "seed_state") if seed else None,
        instructions=values.text(raw["instructions"], where, "instructions"),
        via=values.text(raw["via"], where, "via") if "via" in raw else "",
        profile=(
            values.text(raw["worker_profile"], where, "worker_profile")
            if "worker_profile" in raw
            else ""
        ),
        instances=_instances(raw.get("instances", 1), where),
        enabled=_enabled(raw.get("enabled", True), where),
    )
    return route, [*warnings, *more]


def check_unique(routes: tuple[Route, ...], source: str) -> None:
    """Refuse a duplicate route name, a channel two routes claim, or a session two routes
    would launch differently."""
    named: set[str] = set()
    owner: dict[tuple[str, str], str] = {}
    sessions: dict[str, Route] = {}
    for route in routes:
        where = f"routes file {source}: route {route.name!r}"
        if route.name in named:
            raise ConfigError(
                f"{where}: key 'name' is duplicated", detail="route names must be unique"
            )
        named.add(route.name)
        for channel in sorted(route.all_channels):
            taken = [
                o
                for (c, via), o in owner.items()
                if c == channel and (via == route.via or "" in (via, route.via))
            ]
            if taken:
                raise ConfigError(
                    f"{where}: key 'channels' — {channel} is already routed by {taken[0]!r}",
                    detail="a channel belongs to exactly one route",
                )
            owner[(channel, route.via)] = route.name
        other = sessions.setdefault(route.session, route)
        if other.runtime is not route.runtime or not route.runtime.same(other.spec, route.spec):
            raise ConfigError(
                f"{where}: key 'session' — {route.session!r} is also the session of route "
                f"{other.name!r}, with a different cwd, terminal or launch options",
                detail="one worker has one mode; give each route its own session name, or "
                "make their cwd/permission keys identical",
            )


# --- profiles ---------------------------------------------------------------
@dataclass(frozen=True)
class Alternative:
    engine: str
    model: str = ""
    covered: tuple[str, ...] = ()


@dataclass(frozen=True)
class Profile:
    """A worker as declared once: the keys every route that names it is given."""

    name: str
    runtime: WorkerRuntime
    keys: Mapping[str, Any]
    """Its route keys: ``session`` (its name), ``worker`` (its engine), ``cwd`` and the
    runtime's own, plus ``instances`` and ``enabled``."""
    where: str = ""
    engines: Mapping[str, tuple[WorkerRuntime, Mapping[str, Any]]] = field(default_factory=dict)
    """Every engine it may be started on: its runtime and its launch keys (``cwd`` included).
    Its own ``engine`` is one of them, and routes use that one."""
    identify: tuple[str, ...] = ()
    """The MCP servers (by capability) told who each of its sessions is: the routes file's
    ``identify``."""
    signer: Callable[[str], str] | None = field(default=None, compare=False, repr=False)
    """Signs a session's name for those servers (:mod:`agent_sessions.caller`)."""
    keyed: keyed_mod.Keyed | None = None
    """Set for a keyed profile: one session per key a channel gives, ``<profile>-<key>``."""
    app: str = ""
    """The application its sessions work for, in its own words: listings say it and can be asked
    for it. Nothing here knows any; ``""``: the profile does not say."""
    limit: int | None = None
    """Percent of the default engine's plan at which ``alternative`` is launched."""
    alternative: Alternative | None = None
    slack_read_all_channels: bool = False

    @property
    def engine(self) -> str:
        return str(self.keys["worker"])

    @property
    def instances(self) -> int:
        return int(self.keys["instances"])

    @property
    def enabled(self) -> bool:
        return bool(self.keys["enabled"])

    def may_name(self, session: str) -> bool:
        """A session of this profile is named after it: ``<profile>`` or ``<profile>-<more>``."""
        return session == self.name or (
            session.startswith(self.name + "-") and len(session) > len(self.name) + 1
        )

    def instance(self, session: str, engine: str = "", model: str = "") -> Worker:
        """The session ``session`` of this profile on ``engine`` (``""``: its own), its launch
        keys checked by that engine's runtime. ``model`` (``engine:model``, a keyed profile
        that offers models) chooses the engine and gives it that model, with the overrides
        its ``[[models]]`` entry has."""
        offered = self.keyed.models if self.keyed is not None else None
        extra: dict[str, Any] = {}
        if model:
            if offered is None or not offered.allows(model):
                raise ConfigError(f"{self.where}: does not offer model {model!r}")
            engine, name = keyed_mod.split(model)
            choice = offered.choice(model)
            runtime_of = self.engines.get(engine, (None, {}))[0]
            extra = {
                **(choice.keys if choice else {}),
                str(getattr(runtime_of, "model_key", "") or "model"): name,
            }
        elif offered is not None and not engine:
            return self.instance(session, model=offered.default)
        chosen = engine or self.engine
        if not engine and self.alternative is not None and chosen != self.engine:
            chosen = self.alternative.engine
        if chosen not in self.engines:
            raise ConfigError(
                f"{self.where}: has no launch keys for engine {chosen!r}",
                detail=f"its engines: {', '.join(sorted(self.engines))}; add "
                f"[profile.{self.name}.{chosen}]",
            )
        runtime, own = self.engines[chosen]
        if not model and self.alternative is not None and chosen == self.alternative.engine:
            model_key = str(getattr(runtime, "model_key", "") or "model")
            extra[model_key] = self.alternative.model
        own = self._identified({**own, **extra}, session)
        spec, _ = runtime.parse({**own, "session": session}, f"{self.where} ({chosen})")
        several = self.instances > 1
        return Worker(session, self.name, runtime, spec, "", self.enabled, by_name=several)

    def _identified(self, own: Mapping[str, Any], session: str) -> Mapping[str, Any]:
        """``own`` with a signed caller header on each server in :attr:`identify`."""
        servers = own.get("mcp_servers")
        if not self.identify or self.signer is None or not isinstance(servers, Mapping):
            return own
        from agent_sessions.caller import HEADER

        signed = self.signer(session)
        marked: dict[str, Any] = dict(servers)
        for name in self.identify:
            entry = marked.get(name)
            headers = {HEADER: signed}
            if isinstance(entry, str):
                marked[name] = {"url": entry, "headers": headers}
            elif isinstance(entry, Mapping) and "url" in entry:
                merged = dict(entry.get("headers") or {})
                merged.update(headers)
                marked[name] = {**entry, "headers": merged}
        return {**own, "mcp_servers": marked}


def _app(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.isprintable() or not 0 < len(value) <= MOST_APP:
        raise ConfigError(
            f"{where}: key 'app' must be a name of 1 to {MOST_APP} characters, got {value!r}"
        )
    return value


def _instances(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ConfigError(f"{where}: key 'instances' must be a whole number from 1")
    if value > MAX_INSTANCES:
        raise ConfigError(f"{where}: key 'instances' is {value}: at most {MAX_INSTANCES}")
    return value


def _enabled(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: key 'enabled' must be true or false, got {value!r}")
    return value


def _limit(value: Any, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 100:
        raise ConfigError(f"{where}: key 'limit' must be a whole number from 1 to 100")
    return value


def _alternative(value: Any, where: str) -> Alternative:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{where}: key 'alternative' must be a table with engine and model")
    engine, model = value.get("engine"), value.get("model", "")
    if not isinstance(engine, str) or not engine.strip():
        raise ConfigError(f"{where}: key 'alternative.engine' must be a non-empty string")
    if not isinstance(model, str):
        raise ConfigError(f"{where}: key 'alternative.model' must be a string")
    covered = value.get("covered", [])
    if not isinstance(covered, list) or not all(isinstance(key, str) and key for key in covered):
        raise ConfigError(f"{where}: key 'alternative.covered' must be a list of strings")
    if len(set(covered)) != len(covered):
        raise ConfigError(f"{where}: key 'alternative.covered' must not repeat keys")
    return Alternative(engine.strip(), model, tuple(covered))


@dataclass(frozen=True)
class Agents:
    """Where agent profiles live and what the deployment maps their capabilities to."""

    folder: Path | None = None
    servers: Mapping[str, Any] = field(default_factory=dict)

    def resolve(self, value: Any, where: str) -> Path:
        """An agent by name (under ``agents_dir``) or by absolute path, as a folder that exists."""
        text = values.text(value, where, "agent")
        if "/" in text:
            path = values.absolute(text, where, "agent")
            if path.name == "agent.toml":
                path = path.parent
        elif self.folder is None:
            raise ConfigError(
                f"{where}: agent {text!r} is a name, and the routes file sets no 'agents_dir'",
                detail="set agents_dir = <absolute folder of agent profiles>, or give the "
                "agent's absolute path",
            )
        elif not agentprofile.NAME.match(text):
            raise ConfigError(
                f"{where}: agent {text!r} is not an agent name",
                detail="lowercase letters, digits and '-', looked up under agents_dir",
            )
        else:
            path = self.folder / text
        if not (path / "agent.toml").is_file():
            raise ConfigError(f"{where}: agent {text!r} — no agent.toml in {path}")
        return path


def _agent_keys(raw: Mapping[str, Any], where: str, agents: Agents) -> dict[str, Any]:
    """``agent`` (resolved) and ``mcp_servers`` (the deployment's, then the profile's) for every
    engine of a profile; empty when the profile runs no agent."""
    if "agent" not in raw:
        if "mcp_servers" in raw:
            raise ConfigError(
                f"{where}: 'mcp_servers' maps an agent's capabilities, and no 'agent' is set"
            )
        return {}
    servers = raw.get("mcp_servers", {})
    if not isinstance(servers, Mapping):
        raise ConfigError(f"{where}: 'mcp_servers' must be a table of name = server")
    return {
        "agent": str(agents.resolve(raw["agent"], where)),
        "mcp_servers": {**agents.servers, **servers},
    }


def _mcp_tool_overrides(section: Mapping[str, Any], where: str) -> dict[str, Any]:
    """Turn per-server tool restrictions into ``--config`` overrides."""
    servers = section.get("mcp_servers")
    if servers is None:
        return dict(section)
    if not isinstance(servers, Mapping):
        raise ConfigError(f"{where}: key 'mcp_servers' must be a table")
    overrides = list(section.get("config", ()))
    if not isinstance(overrides, list | tuple) or not all(
        isinstance(one, str) for one in overrides
    ):
        raise ConfigError(f"{where}: key 'config' must be a list of 'key=value' strings")
    for name, server_values in servers.items():
        if not isinstance(name, str) or not isinstance(server_values, Mapping):
            raise ConfigError(f"{where}: key 'mcp_servers' must map names to tables")
        unknown = sorted(set(server_values) - {"enabled_tools", "disabled_tools"})
        if unknown:
            raise ConfigError(
                f"{where}: mcp_servers.{name}: unknown key {unknown[0]!r}",
                detail="only enabled_tools and disabled_tools are supported",
            )
        for key in ("enabled_tools", "disabled_tools"):
            if key not in server_values:
                continue
            tools = server_values[key]
            if not isinstance(tools, list) or not all(isinstance(tool, str) for tool in tools):
                raise ConfigError(f"{where}: mcp_servers.{name}.{key} must be a list of strings")
            overrides.append(f"mcp_servers.{name}.{key}={json.dumps(tools)}")
    converted = {**section, "config": overrides}
    converted.pop("mcp_servers", None)
    return converted


def _approval_warnings(
    section: Mapping[str, Any], servers: Mapping[str, Any], where: str
) -> list[str]:
    """Warn when a no-prompt engine cannot approve an MCP call in advance."""
    if section.get("approval") != "never" or not servers:
        return []
    config = section.get("config", ())
    if not isinstance(config, list | tuple) or not all(isinstance(item, str) for item in config):
        return []
    approved = {
        item.split("=", 1)[0][len("mcp_servers.") : -len(".default_tools_approval_mode")]
        for item in config
        if item.startswith("mcp_servers.")
        and ".default_tools_approval_mode=" in item
        and item.endswith('="approve"')
    }
    missing = sorted(set(servers) - approved)
    if not missing:
        return []
    return [
        f"{where}: approval is 'never' but MCP servers lack "
        f"default_tools_approval_mode=approve: {', '.join(missing)}"
    ]


def _profile(
    name: Any,
    raw: Any,
    source: str,
    runtimes: Mapping[str, WorkerRuntime],
    default: str,
    agents: Agents | None = None,
    identify: tuple[str, ...] = (),
    signer: Callable[[str], str] | None = None,
) -> tuple[Profile, list[str]]:
    """One ``[profile.<name>]``, validated as itself: every error names the profile, also when
    no route names it yet."""
    where = f"routes file {source}: profile {name!r}"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: must be a table")
    if not isinstance(name, str) or not name.strip() or name != name.strip():
        raise ConfigError(
            f"{where}: a profile's name is its session's: non-empty, with no spaces around it"
        )
    if misplaced := sorted(set(raw) & (WORKER_KEYS - {"cwd"})):
        raise ConfigError(
            f"{where}: key {misplaced[0]!r} does not belong in a profile",
            detail="a profile's session is its name, and its runtime is `engine`",
        )
    if "cwd" not in raw:
        raise ConfigError(f"{where}: missing required key 'cwd'")
    limit = _limit(raw["limit"], where) if "limit" in raw else None
    slack_read_all = raw.get("slack_read_all_channels", False)
    if not isinstance(slack_read_all, bool):
        raise ConfigError(f"{where}: key 'slack_read_all_channels' must be boolean")
    alternative = _alternative(raw["alternative"], where) if "alternative" in raw else None
    if limit is not None and alternative is None:
        raise ConfigError(f"{where}: key 'alternative' is required with 'limit'")
    agent = _agent_keys(raw, where, agents or Agents())
    warnings: list[str] = []
    alternative_raw = raw.get("alternative")
    if isinstance(alternative_raw, Mapping):
        warnings += _approval_warnings(
            alternative_raw, agent.get("mcp_servers", {}), f"{where} (alternative)"
        )
    raw = {k: v for k, v in raw.items() if k not in AGENT_KEYS | {"limit", "alternative"}}

    def runs_agents(engine: WorkerRuntime) -> None:
        if agent and not engine.keys() >= AGENT_KEYS:
            raise ConfigError(
                f"{where}: engine {engine.key!r} cannot run an agent profile",
                detail="it takes no 'agent' key; the profile would start without its agent",
            )

    offered: list[str] = []
    """A profile that offers models: the engines they may run on."""
    if keyed_mod.offers_models(raw):
        keyed = keyed_mod.parse(raw, where, None, runtimes)
        if keyed is None or keyed.models is None:  # parse refuses that; mypy cannot know
            raise ConfigError(f"{where}: allow/default/models belong to a keyed profile")
        offered = [
            e for e in keyed.models.engines(list(runtimes)) if keyed_mod.conversant(runtimes[e])
        ]
        runtime = runtimes[keyed_mod.split(keyed.models.default)[0]]
    else:
        runtime, warnings = _runtime(raw, where, runtimes, default, key="engine")
        keyed = keyed_mod.parse(raw, where, runtime, runtimes)
    # Only a table named after an installed engine is a section: any other table goes to the
    # runtime's parser, which refuses a launch key of the wrong shape as it always did.
    sections = {k: v for k, v in raw.items() if isinstance(v, dict) and k in runtimes}
    launch_keys = runtime.keys().union(*(runtimes[e].keys() for e in offered))
    for key, value in raw.items():
        if isinstance(value, dict) and key not in runtimes and key not in launch_keys:
            warnings.append(
                f"{where}: [{key}] names no installed engine ({', '.join(sorted(runtimes))}): "
                "ignored"
            )
    own_keys = launch_keys - ROUTE_KEYS
    warnings += [
        f"{where}: unknown key {key!r} ignored"
        for key in sorted(set(raw) - PROFILE_KEYS - own_keys - set(sections))
        if not isinstance(raw[key], dict)
    ]
    count = _instances(raw.get("instances", 1), where)
    cwd = values.absolute(raw["cwd"], where, "cwd")
    if not cwd.is_dir():
        raise ConfigError(f"{where}: key 'cwd' — {cwd} is not a directory")
    top = {k: v for k, v in raw.items() if k in own_keys and k not in sections}
    engines: dict[str, tuple[WorkerRuntime, Mapping[str, Any]]] = {}
    more: list[str] = []
    if offered and keyed is not None and keyed.models is not None:
        engines, more = _offered(keyed.models, offered, runtimes, raw, top, sections, agent, name)
        sections = {}
    for key, section in sorted(sections.items()):
        engine = runtimes[key]
        runs_agents(engine)
        label = f"{where} ({key})"
        if section.get("approval") == "never":
            warnings += _approval_warnings(section, agent.get("mcp_servers", {}), label)
        if alternative is not None and key == alternative.engine:
            section = _mcp_tool_overrides(section, label)
        mine = engine.keys() - ROUTE_KEYS
        if key == runtime.key and (twice := sorted(set(top) & set(section))):
            raise ConfigError(
                f"{where}: key {twice[0]!r} is set both in the profile and in its [{key}]",
                detail="keep each launch key in one place",
            )
        if inside := sorted(set(section) & AGENT_KEYS):
            raise ConfigError(
                f"{label}: key {inside[0]!r} belongs to the profile, not to one engine",
                detail="the same agent runs on whichever engine starts it",
            )
        unknown = sorted(set(section) - mine)
        if alternative is not None and key == alternative.engine and unknown:
            raise ConfigError(
                f"{label}: unknown key {unknown[0]!r}",
                detail=(
                    "unknown keys in an alternative are refused because they may "
                    "weaken a restriction"
                ),
            )
        warnings += [f"{label}: unknown key {k!r} ignored" for k in unknown]
        own = {**(top if key == runtime.key else {}), **section, **agent, "cwd": raw["cwd"]}
        own = {k: v for k, v in own.items() if k in mine | {"cwd"}}
        _, said = engine.parse({**own, "session": name}, label)
        engines[key], more = (engine, own), [*more, *said]
    if runtime.key not in engines:
        runs_agents(runtime)
        own = {**top, **agent, "cwd": raw["cwd"]}
        _, said = runtime.parse({**own, "session": name}, where)
        engines[runtime.key], more = (runtime, own), [*more, *said]
    if alternative is not None:
        if alternative.engine not in engines:
            warnings.append(
                f"{where}: key 'alternative.engine' is {alternative.engine!r}; "
                f"expected one of: {', '.join(sorted(engines))}; using {runtime.key}"
            )
            alternative = None
            limit = None
        else:
            default_keys = set(engines[runtime.key][1]) - {"cwd", "session", "terminal"}
            alternative_keys = set(engines[alternative.engine][1]) - {
                "cwd",
                "session",
                "terminal",
            }
            stale = sorted(
                (set(alternative.covered) - default_keys)
                | (set(alternative.covered) & alternative_keys)
            )
            if stale:
                raise ConfigError(
                    f"{where}: key 'alternative.covered' lists invalid keys: {', '.join(stale)}",
                    detail="each key must belong to the default and be absent from the alternative",
                )
            missing = default_keys - alternative_keys - set(alternative.covered)
            if "permission_mode" in missing and "approval" in alternative_keys:
                missing.remove("permission_mode")
            if missing:
                warnings.append(
                    f"{where}: alternative {alternative.engine!r} cannot carry "
                    f"keys {', '.join(sorted(missing))}; using {runtime.key}"
                )
                alternative = None
                limit = None
            elif alternative.covered:
                warnings.append(
                    f"{where}: alternative {alternative.engine!r} leaves out keys "
                    f"{', '.join(alternative.covered)}"
                )
    enabled = _enabled(raw.get("enabled", True), where)
    keys = {
        **engines[runtime.key][1],
        "session": name,
        "worker": runtime.key,
        "instances": count,
        "enabled": enabled,
    }
    profile = Profile(
        name,
        runtime,
        keys,
        where,
        engines,
        identify if agent else (),
        signer,
        keyed,
        _app(raw["app"], where) if "app" in raw else "",
        limit,
        alternative,
        slack_read_all,
    )
    return profile, [*warnings, *more]


def _offered(
    models: keyed_mod.Models,
    offered: list[str],
    runtimes: Mapping[str, WorkerRuntime],
    raw: Mapping[str, Any],
    top: Mapping[str, Any],
    sections: Mapping[str, Any],
    agent: Mapping[str, Any],
    name: str,
) -> tuple[dict[str, tuple[WorkerRuntime, Mapping[str, Any]]], list[str]]:
    """The launch keys of each engine a profile's models may run on: the profile's keys that
    engine takes, then its ``[<engine>]`` table. Each is checked by its runtime with a model
    of its own given (the default's, a listed one's, or a stand-in), so a key that is wrong
    for every model is refused now rather than at a key's first message."""
    where = f"profile {name!r}"
    engines: dict[str, tuple[WorkerRuntime, Mapping[str, Any]]] = {}
    said: list[str] = []
    for key in offered:
        engine = runtimes[key]
        mine = engine.keys() - ROUTE_KEYS
        section = sections.get(key, {})
        own = {**{k: v for k, v in top.items() if k in mine}, **section, **agent}
        own = {k: v for k, v in own.items() if k in mine} | {"cwd": raw["cwd"]}
        model_key = str(getattr(engine, "model_key", ""))
        sample = next(
            (c for c in models.listed if c.engine == key),
            None,
        )
        probe = keyed_mod.split(models.default)[1] if models.default.startswith(key + ":") else ""
        probe = probe or (sample.model if sample else "any")
        trial = {**own, **(sample.keys if sample else {}), model_key: probe, "session": name}
        _, more = engine.parse(trial, f"{where} ({key})")
        engines[key] = (engine, own)
        said += more
    return engines, said


def _profiles(
    data: Mapping[str, Any],
    source: str,
    runtimes: Mapping[str, WorkerRuntime],
    default: str,
    signer: Callable[[str], str] | None = None,
) -> tuple[dict[str, Profile], list[str]]:
    tables = data.get("profile", {})
    if not isinstance(tables, dict):
        raise ConfigError(f"routes file {source}: 'profile' must be tables: [profile.<name>]")
    where = f"routes file {source}"
    folder = (
        values.absolute(data["agents_dir"], where, "agents_dir") if "agents_dir" in data else None
    )
    servers = data.get("mcp_servers", {})
    if not isinstance(servers, Mapping):
        raise ConfigError(f"{where}: 'mcp_servers' must be a table of name = server")
    agents = Agents(folder, dict(servers))
    identify = _identify(data.get("identify", []), servers, where)
    found: dict[str, Profile] = {}
    warnings: list[str] = []
    for name, raw in tables.items():
        found[name], more = _profile(name, raw, source, runtimes, default, agents, identify, signer)
        warnings += more
    return found, warnings


def _identify(value: Any, servers: Mapping[str, Any], where: str) -> tuple[str, ...]:
    """``identify``: capabilities of ``mcp_servers`` told who each session is."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where}: 'identify' must be a list of capability names")
    if unknown := sorted(set(value) - set(servers)):
        raise ConfigError(
            f"{where}: 'identify' names {unknown[0]!r}, which [mcp_servers] does not map",
            detail="only a server this file maps can be told who calls it",
        )
    return tuple(dict.fromkeys(value))


def _with_profile(
    raw: Mapping[str, Any], where: str, profiles: Mapping[str, Profile]
) -> Mapping[str, Any]:
    """The route's table with its profile's keys in: a route either names a profile or
    declares its worker, never half of each — not even a launch key the profile left unset."""
    if "worker_profile" not in raw:
        return raw
    name = values.text(raw["worker_profile"], where, "worker_profile")
    if name not in profiles:
        known = ", ".join(sorted(profiles)) or "none is declared"
        raise ConfigError(
            f"{where}: key 'worker_profile' is {name!r}, which no [profile.{name}] declares",
            detail=f"declared: {known}",
        )
    profile = profiles[name]
    if profile.keyed is not None:
        raise ConfigError(
            f"{where}: profile {name!r} is keyed: its sessions answer a channel's keys",
            detail="a route needs a worker of its own; declare one, or drop keyed = true",
        )
    if profile.instances > ROUTED_INSTANCES:
        raise ConfigError(
            f"{where}: profile {name!r} has instances = {profile.instances}; a profile that "
            f"routes name may have {ROUTED_INSTANCES} session for now",
            detail="several sessions sharing a route's threads are not implemented; set "
            "instances = 1, or start its sessions by name and give it no route",
        )
    worker_keys = WORKER_KEYS | {"instances", "enabled"} | (profile.runtime.keys() - ROUTE_KEYS)
    if clash := sorted(set(raw) & worker_keys):
        raise ConfigError(
            f"{where}: key {clash[0]!r} belongs to profile {name!r}",
            detail="a route that names a profile takes its worker keys from it; move the key "
            "to the profile, or drop `worker_profile` and declare the worker in the route",
        )
    keys = profile._identified(profile.keys, str(profile.keys["session"]))
    return {**raw, **keys, "worker_profile": name}


# --- the file ---------------------------------------------------------------
def _label(raw: Any, index: int, source: str) -> str:
    if not isinstance(raw, dict):
        raise ConfigError(
            f"routes file {source}: route #{index + 1}: each [[route]] must be a table"
        )
    name = raw.get("name")
    if isinstance(name, str) and name.strip():
        return f"routes file {source}: route {name.strip()!r}"
    return f"routes file {source}: route #{index + 1}"


def _profile_tables(data: Mapping[str, Any]) -> bool:
    """The file declares a profile: it needs no route to be of use. A keyed one is a pool an
    application's channel fills; any other is a worker started by name (or kept up by the
    service when enabled), as a profile no route names always was. Each is checked as a profile."""
    tables = data.get("profile", {})
    return isinstance(tables, dict) and any(isinstance(t, dict) for t in tables.values())


def _tables(
    text: str, source: str, project: projects_mod.Project | None = None
) -> tuple[dict[str, Any], list[Any]]:
    """The file's data and its ``[[route]]`` tables; a project's, as this machine completes it."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"routes file {source}: not valid TOML: {exc}") from None
    if project is not None:
        data = project.complete(data)
    tables = data.get("route", [])
    if tables == [] and _profile_tables(data):
        return data, []
    if not isinstance(tables, list) or not tables:
        raise ConfigError(
            f"routes file {source}: no [[route]] defined",
            detail="add at least one [[route]]; `routes example` prints a template",
        )
    return data, tables


def parse(
    text: str,
    source: str,
    runtimes: Mapping[str, WorkerRuntime],
    default: str = "",
    signer: Callable[[str], str] | None = None,
    project: projects_mod.Project | None = None,
) -> Routes:
    """Parse and validate a routes file's text. ``source`` names it in every error; ``project``
    is the one it belongs to, when the projects file named it."""
    data, tables = _tables(text, source, project)
    warnings = [
        f"routes file {source}: unknown key {k!r} ignored" for k in sorted(set(data) - TOP_KEYS)
    ]
    profiles, more = _profiles(data, source, runtimes, default, signer)
    warnings += more
    found: list[Route] = []
    for index, raw in enumerate(tables):
        where = _label(raw, index, source)
        route, more = from_table(_with_profile(raw, where, profiles), where, runtimes, default)
        found.append(route)
        warnings += more
    routed = {r.profile for r in found}
    warnings += [
        f"routes file {source}: profile {name!r} is named by no route and is enabled: the "
        "service starts it and keeps it up; set enabled = false to start it only by name"
        for name, profile in sorted(profiles.items())
        if name not in routed and profile.enabled and profile.instances == 1 and not profile.keyed
    ]
    check_unique(tuple(found), source)
    url = data.get("workspace_url", "")
    if not isinstance(url, str):
        raise ConfigError(f"routes file {source}: key 'workspace_url' must be a string")
    folder = data.get("agents_dir")
    agents_dir = Path(folder).expanduser() if isinstance(folder, str) else None
    return Routes(tuple(found), source, url.strip(), tuple(warnings), profiles, agents_dir)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"routes file {path}: cannot be read: {exc.strerror or exc}") from None


def load_file(
    path: Path,
    runtimes: Mapping[str, WorkerRuntime],
    environ: Mapping[str, str],
    default: str = "",
    signer: Callable[[str], str] | None = None,
) -> Routes:
    """Read and validate one routes file; warn about the old variables it overrides."""
    text = _read(path)
    loaded = parse(text, str(path), runtimes, default, signer)
    said = _variables_ignored(f"routes file {path}", environ)
    return replace(loaded, warnings=(*loaded.warnings, *said))


def _variables_ignored(present: str, environ: Mapping[str, str]) -> list[str]:
    ignored = [v for v in legacy.ROUTE_VARIABLES if environ.get(v, "").strip()]
    if not ignored:
        return []
    return [f"{present} is present: the env alert vars are ignored ({', '.join(ignored)})"]


def check_via(routes: Routes, channels: Iterable[Channel]) -> None:
    """With several apps of one service, each route says which one it goes through.

    Two that both took a channel's messages would both answer them, and a ``via`` that names none
    would match nothing, which reads exactly like a quiet channel.
    """
    families: dict[str, list[str]] = {}
    for channel in channels:
        if getattr(channel, "takes_messages", True):
            families.setdefault(channel.key.partition(":")[0], []).append(channel.key)
    for route in routes.routes:
        where = f"{routes.source}: route {route.name!r}"
        shared = next((keys for keys in families.values() if len(keys) > 1), None)
        if not route.via and shared:
            raise ConfigError(
                f"{where}: key 'via' is required: {' and '.join(sorted(shared))} could both answer",
                detail=f"add via = {sorted(shared)[0]!r}, or another of them",
            )
        keys = families.get(route.via.partition(":")[0], [])
        if route.via and keys and route.via not in keys:
            raise ConfigError(
                f"{where}: key 'via' — no channel {route.via!r}",
                detail=f"one of: {', '.join(sorted(keys))}",
            )


def _index(settings: Settings) -> Path | None:
    """The projects file in use; ``None`` when there is none, or a routes file was asked for."""
    if settings.routes_origin:
        return None
    target, origin = settings.projects_file, settings.projects_origin
    if target.is_file():
        return target
    if origin:
        raise ConfigError(
            f"projects file {target}: does not exist ({origin} points at it)",
            detail=f"fix the path, or unset {origin} to use the default location",
        )
    return None


def _only(found: list[Any], key: str, source: str) -> Any:
    """The one value the projects give to a key that is the whole machine's."""
    distinct = list(dict.fromkeys(v for v in found if v))
    if len(distinct) > 1:
        raise ConfigError(
            f"projects file {source}: two projects set {key!r} differently",
            detail=f"{distinct[0]} and {distinct[1]}: one listener has one; make them agree",
        )
    return distinct[0] if distinct else None


def load_projects(
    index: Path,
    runtimes: Mapping[str, WorkerRuntime],
    default: str = "",
    signer: Callable[[str], str] | None = None,
) -> Routes:
    """Every project's routes files, each validated by itself, then together: a profile, a route
    or a channel belongs to one project only."""
    source = str(index)
    parts: list[Routes] = []
    for project in projects_mod.load(index):
        mine = [
            parse(_read(file), str(file), runtimes, default, signer, project)
            for file in project.files
        ]
        named = set(project.machine.get("profile", {}))
        if stray := sorted(named.difference(*(part.profiles for part in mine))):
            raise ConfigError(
                f"projects file {source}: project {project.name!r} declares no profile "
                f"{stray[0]!r}",
                detail="machine.profile completes a profile of the project's files; fix the name",
            )
        parts += mine
    profiles: dict[str, Profile] = {}
    owner: dict[str, str] = {}
    for part in parts:
        for name, profile in part.profiles.items():
            if name in profiles:
                raise ConfigError(
                    f"projects file {source}: profile {name!r} is declared twice",
                    detail=f"in {owner[name]} and {part.source}: a session is named after its "
                    "profile, so the name must be unique on this machine",
                )
            profiles[name], owner[name] = profile, part.source
    routes = tuple(route for part in parts for route in part.routes)
    check_unique(routes, source)
    return Routes(
        routes,
        source,
        _only([p.workspace_url for p in parts], "workspace_url", source) or "",
        tuple(w for p in parts for w in p.warnings),
        profiles,
        _only([p.agents_dir for p in parts], "agents_dir", source),
    )


def _source(settings: Settings) -> Path | None:
    """The routes file in use; ``None`` when there is none. One asked for must exist."""
    target, origin = settings.routes_file, settings.routes_origin
    if target.is_file():
        return target
    if origin:
        raise ConfigError(
            f"routes file {target}: does not exist ({origin} points at it)",
            detail=f"fix the path, or unset {origin} to use the default location",
        )
    return None


def _old_table(settings: Settings) -> dict[str, Any] | None:
    return legacy.route_table(
        settings.environ,
        cwd=settings.new_session_cwd,
        default_instructions=settings.texts("default_instructions"),
    )


def signer(settings: Settings) -> Callable[[str], str]:
    """Signs session names with this machine's key, made on the first launch that needs it."""
    from agent_sessions import caller

    def sign(session: str) -> str:
        secret = caller.key(caller.key_path(settings.state_file), create=True)
        if secret is None:  # pragma: no cover - only a concurrent first launch
            raise ConfigError("the caller key is being created: try again")
        return caller.sign(secret, session)

    return sign


def load(settings: Settings, runtimes: Mapping[str, WorkerRuntime]) -> Routes:
    """The routes in use: a routes file's asked for by name, else the projects', else the
    default file's, else the old variables' one, else none."""
    default = settings["default_worker"]
    if (index := _index(settings)) is not None:
        loaded = load_projects(index, runtimes, default, signer(settings))
        said = _variables_ignored(f"projects file {index}", settings.environ)
        if settings.routes_file.is_file():
            said.append(
                f"projects file {index} is present: {settings.routes_file} is not read; remove "
                "it, or set routes_file to use it instead"
            )
        return replace(loaded, warnings=(*loaded.warnings, *said))
    target = _source(settings)
    if target is not None:
        return load_file(target, runtimes, settings.environ, default, signer(settings))
    table = _old_table(settings)
    if table is None:
        return Routes()
    where = f"routes file {legacy.ENV_ROUTE_NAME}: route {legacy.ENV_ROUTE_NAME!r}"
    route, warnings = from_table(table, where, runtimes, default)
    return Routes((route,), legacy.ENV_ROUTE_NAME, "", tuple(warnings))


def watched(settings: Settings, plugin: str) -> frozenset[str]:
    """Every channel of ``plugin`` some route watches, with no worker runtime needed to know."""
    labelled: list[tuple[Any, str]] = []
    if (index := _index(settings)) is not None:
        for project in projects_mod.load(index):
            for file in project.files:
                tables = _tables(_read(file), str(file), project)[1]
                labelled += [(raw, _label(raw, i, str(file))) for i, raw in enumerate(tables)]
    elif (target := _source(settings)) is not None:
        tables = _tables(_read(target), str(target))[1]
        labelled = [(raw, _label(raw, i, str(target))) for i, raw in enumerate(tables)]
    elif table := _old_table(settings):
        labelled = [(table, _label(table, 0, legacy.ENV_ROUTE_NAME))]
    found: frozenset[str] = frozenset()
    for raw, where in labelled:
        via = values.text(raw["via"], where, "via") if "via" in raw else ""
        if via in ("", plugin):
            mine = _channels(raw, where)
            found |= mine["channels"] | mine["test_channels"]
    return found
