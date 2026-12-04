"""Alert routes: which watched channel's alerts go to which named worker session.

A route is one channel group -> one worker, kept alive by a worker runtime. Routes live in the
``routes_file`` (``routes example`` prints a template, ``routes check`` validates one); when it
is absent, the variables from before the file existed are one equivalent route
(:mod:`agent_sessions.legacy`). With both, the file wins and one warning names the variables
ignored.
A routes file somebody asked for that does not exist is an error, not a quiet fall back.

The channel half of a route is validated here. The worker half belongs to the runtime the
route chooses with ``worker`` (default: the only one installed): its keys go to
:meth:`agent_sessions.ports.WorkerRuntime.parse` and come back as an opaque spec.

Validation refuses anything that would otherwise route silently wrong, and every error names
the file, the route and the key. An unknown key is only a warning: a typo in an optional key
must not take the listener down, but it must not go unnoticed either.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

from agent_sessions import legacy
from agent_sessions import routevalues as values
from agent_sessions.ports import WorkerRuntime
from agent_sessions.settings import Settings

ANY = "*"
"""A trigger meaning: every top-level human message is an alert (a Q&A channel)."""
DEFAULT_FOLLOW_DAYS = 5.0
DEFAULT_BACKFILL_HOURS = 24.0
TOP_KEYS = frozenset({"workspace_url", "route"})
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
}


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

    def find(self, channel: str, plugin: str) -> Route | None:
        """The route watching ``channel`` of that channel plugin, or ``None``."""
        return next((r for r in self.routes if r.watches(channel, plugin)), None)

    def workers(self) -> dict[str, Route]:
        """One route per worker: routes that share a session share its spec."""
        return {r.session: r for r in self.routes}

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
    raw: Mapping[str, Any], where: str, runtimes: Mapping[str, WorkerRuntime], default: str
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
    named = "worker" in raw
    chosen = values.text(raw["worker"], where, "worker") if named else default
    if chosen and chosen not in runtimes:
        key = "key 'worker'" if named else "default_worker"
        raise ConfigError(f"{where}: {key} is {chosen!r}", detail=f"expected: {known}")
    if chosen:
        return runtimes[chosen], []
    first = next(iter(runtimes))
    if len(runtimes) == 1:
        return runtimes[first], []
    return runtimes[first], [
        f"{where}: several worker runtimes are installed ({known}) and it names none: using "
        f"{first!r}; add worker = {first!r} to the route, or set default_worker"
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


def _tables(text: str, source: str) -> tuple[dict[str, Any], list[Any]]:
    """The file's data and its ``[[route]]`` tables."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"routes file {source}: not valid TOML: {exc}") from None
    tables = data.get("route", [])
    if not isinstance(tables, list) or not tables:
        raise ConfigError(
            f"routes file {source}: no [[route]] defined",
            detail="add at least one [[route]]; `routes example` prints a template",
        )
    return data, tables


def parse(
    text: str, source: str, runtimes: Mapping[str, WorkerRuntime], default: str = ""
) -> Routes:
    """Parse and validate a routes file's text. ``source`` names it in every error."""
    data, tables = _tables(text, source)
    warnings = [
        f"routes file {source}: unknown key {k!r} ignored" for k in sorted(set(data) - TOP_KEYS)
    ]
    found: list[Route] = []
    for index, raw in enumerate(tables):
        route, more = from_table(raw, _label(raw, index, source), runtimes, default)
        found.append(route)
        warnings += more
    check_unique(tuple(found), source)
    url = data.get("workspace_url", "")
    if not isinstance(url, str):
        raise ConfigError(f"routes file {source}: key 'workspace_url' must be a string")
    return Routes(tuple(found), source, url.strip(), tuple(warnings))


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
) -> Routes:
    """Read and validate one routes file; warn about the old variables it overrides."""
    text = _read(path)
    loaded = parse(text, str(path), runtimes, default)
    if ignored := [v for v in legacy.ROUTE_VARIABLES if environ.get(v, "").strip()]:
        warning = (
            f"routes file {path} is present: the env alert vars are ignored ({', '.join(ignored)})"
        )
        return Routes(
            loaded.routes, loaded.source, loaded.workspace_url, (*loaded.warnings, warning)
        )
    return loaded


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


def load(settings: Settings, runtimes: Mapping[str, WorkerRuntime]) -> Routes:
    """The routes in use: the file's, else the old variables' one, else none."""
    target, default = _source(settings), settings["default_worker"]
    if target is not None:
        return load_file(target, runtimes, settings.environ, default)
    table = _old_table(settings)
    if table is None:
        return Routes()
    where = f"routes file {legacy.ENV_ROUTE_NAME}: route {legacy.ENV_ROUTE_NAME!r}"
    route, warnings = from_table(table, where, runtimes, default)
    return Routes((route,), legacy.ENV_ROUTE_NAME, "", tuple(warnings))


def watched(settings: Settings, plugin: str) -> frozenset[str]:
    """Every channel of ``plugin`` some route watches, with no worker runtime needed to know."""
    target = _source(settings)
    if target is None:
        table = _old_table(settings)
        tables = [table] if table else []
        source = legacy.ENV_ROUTE_NAME
    else:
        source = str(target)
        tables = _tables(_read(target), source)[1]
    found: frozenset[str] = frozenset()
    for index, raw in enumerate(tables):
        where = _label(raw, index, source)
        via = values.text(raw["via"], where, "via") if "via" in raw else ""
        if via in ("", plugin):
            mine = _channels(raw, where)
            found |= mine["channels"] | mine["test_channels"]
    return found
