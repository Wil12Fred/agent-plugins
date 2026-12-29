"""The machine's config: which services, groups, checkouts, heavy-job limits and ports there are.

Nothing is assumed. The file is ``$XDG_CONFIG_HOME/warden/config.toml`` (``~/.config/...``), or
the one ``WARDEN_CONFIG`` names; without it every command that needs it refuses, naming both.
An unknown key is refused, naming it: a misspelt ``health_timout`` read as "no timeout given"
would be a guess that looks like an answer.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.config import Product, Provider
from opscore.errors import ConfigError

PRODUCT = Product(
    "warden",
    (),
    tables=frozenset({"services", "groups", "checkouts", "heavy", "ports"}),
)
VARIABLE = PRODUCT.file_variable
"""``WARDEN_CONFIG``."""

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
"""A resource name: also a file name under the runtime dir, so nothing that climbs or nests."""

Argv = tuple[str, ...]


@dataclass(frozen=True)
class Checkout:
    name: str
    path: Path
    sync: tuple[Argv, ...] = ()
    restart: tuple[str, ...] = ()
    """Services or groups restarted after a sync."""
    timer: str | None = None


@dataclass(frozen=True)
class Service:
    name: str
    unit: str
    checkout: str | None = None
    health: str | None = None
    health_timeout: float = 60.0
    idle: str | Argv | None = None
    """A URL answering ``{"idle": bool, ...}``, or a command whose exit 0 means idle."""
    idle_timeout: float = 60.0
    before: tuple[Argv, ...] = ()
    before_cwd: str | None = None
    """A checkout name or an absolute path."""


@dataclass(frozen=True)
class Group:
    name: str
    services: tuple[str, ...]


@dataclass(frozen=True)
class Heavy:
    slots: int
    max_load: float
    min_mem_gb: float
    min_tmp_gb: float
    sides: Mapping[str, int] = field(default_factory=dict)
    nice: int | None = None
    cpu_weight: int | None = None
    memory_high: str | None = None
    interval: float = 15.0
    tmp: str = "/tmp"


@dataclass(frozen=True)
class Ports:
    low: int
    high: int


@dataclass(frozen=True)
class Machine:
    source: Path
    services: Mapping[str, Service] = field(default_factory=dict)
    groups: Mapping[str, Group] = field(default_factory=dict)
    checkouts: Mapping[str, Checkout] = field(default_factory=dict)
    heavy: Heavy | None = None
    ports: Ports | None = None

    def group_of(self, service: str) -> Group | None:
        return next((g for g in self.groups.values() if service in g.services), None)

    def need_heavy(self) -> Heavy:
        if self.heavy is None:
            raise ConfigError(
                f"config file {self.source}: no [heavy] table",
                detail="declare slots, max_load, min_mem_gb and min_tmp_gb under [heavy]",
            )
        return self.heavy

    def need_ports(self) -> Ports:
        if self.ports is None:
            raise ConfigError(
                f"config file {self.source}: no [ports] table",
                detail="declare the range warden may hand out: [ports] range = [A, B]",
            )
        return self.ports


def default_path(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    xdg = env.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "warden" / "config.toml"


class _Table:
    """One TOML table, read key by key; whatever is left unread is refused by :meth:`done`."""

    def __init__(self, raw: Any, label: str) -> None:
        if not isinstance(raw, dict):
            raise ConfigError(f"{label} is not a table")
        self.raw: dict[str, Any] = raw
        self.label = label

    def done(self, *known: str) -> None:
        unknown = sorted(set(self.raw) - set(known))
        if unknown:
            raise ConfigError(
                f"{self.label}: unknown key {unknown[0]!r}", detail="keys: " + ", ".join(known)
            )

    def _bad(self, key: str, what: str) -> ConfigError:
        return ConfigError(f"{self.label}: `{key}` must be {what}, got {self.raw.get(key)!r}")

    def name(self, key: str = "name") -> str:
        value = self.raw.get(key)
        if not isinstance(value, str) or not NAME.match(value):
            raise self._bad(key, "a name (letters, digits, '.', '_', '-')")
        return value

    def text(self, key: str, *, required: bool = False) -> str | None:
        value = self.raw.get(key)
        if value is None and not required:
            return None
        if not isinstance(value, str) or not value.strip() or value.startswith("-"):
            raise self._bad(key, "non-empty text")
        return value

    def number(self, key: str, default: float | None = None, *, required: bool = False) -> float:
        value = self.raw.get(key)
        if value is None:
            if required or default is None:
                raise self._bad(key, "a number")
            return default
        if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
            raise self._bad(key, "a number, 0 or more")
        return float(value)

    def integer(self, key: str, *, required: bool = False, low: int = 0) -> int | None:
        value = self.raw.get(key)
        if value is None and not required:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < low:
            raise self._bad(key, f"a whole number, {low} or more")
        return value

    def commands(self, key: str) -> tuple[Argv, ...]:
        value = self.raw.get(key, [])
        if not isinstance(value, list) or not all(_is_argv(v) for v in value):
            raise self._bad(key, 'a list of commands, each a list of words: [["git", "pull"]]')
        return tuple(tuple(v) for v in value)

    def names(self, key: str) -> tuple[str, ...]:
        value = self.raw.get(key, [])
        if not isinstance(value, list) or not all(
            isinstance(v, str) and NAME.match(v) for v in value
        ):
            raise self._bad(key, "a list of names")
        return tuple(value)


def _is_argv(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(w, str) for w in value)
        and bool(value[0].strip())
    )


def _url(value: str | None, label: str) -> str | None:
    if value is not None and not value.startswith(("http://", "https://")):
        raise ConfigError(f"{label}: expected an http:// or https:// URL, got {value!r}")
    return value


def _list(data: Mapping[str, Any], key: str, where: str) -> list[Any]:
    found = data.get(key, [])
    if not isinstance(found, list):
        raise ConfigError(f"config file {where}: `{key}` is a list of tables ([[{key}]])")
    return found


def _checkout(raw: Any, label: str) -> Checkout:
    t = _Table(raw, label)
    name = t.name()
    t.label = f"{label} ({name})"
    path = Path(str(t.text("path", required=True))).expanduser()
    if not path.is_absolute():
        raise ConfigError(f"{t.label}: `path` must be absolute, got {str(path)!r}")
    timer = t.text("timer")
    if timer is not None and not timer.endswith(".timer"):
        raise ConfigError(f"{t.label}: `timer` names a systemd timer unit (*.timer)")
    found = Checkout(name, path, t.commands("sync"), t.names("restart"), timer)
    t.done("name", "path", "sync", "restart", "timer")
    return found


def _service(raw: Any, label: str) -> Service:
    t = _Table(raw, label)
    name = t.name()
    t.label = f"{label} ({name})"
    unit = str(t.text("unit", required=True))
    if any(c.isspace() for c in unit):
        raise ConfigError(f"{t.label}: `unit` is one systemd unit name, got {unit!r}")
    idle_raw = t.raw.get("idle")
    idle: str | Argv | None
    if idle_raw is None:
        idle = None
    elif isinstance(idle_raw, str):
        idle = _url(idle_raw, f"{t.label}: idle")
    elif _is_argv(idle_raw):
        idle = tuple(idle_raw)
    else:
        raise ConfigError(f"{t.label}: `idle` is a URL or a command (a list of words)")
    before_cwd = t.text("before_cwd")
    found = Service(
        name=name,
        unit=unit,
        checkout=t.name("checkout") if "checkout" in t.raw else None,
        health=_url(t.text("health"), f"{t.label}: health"),
        health_timeout=t.number("health_timeout", 60.0),
        idle=idle,
        idle_timeout=t.number("idle_timeout", 60.0),
        before=t.commands("before"),
        before_cwd=before_cwd,
    )
    t.done(
        "name",
        "unit",
        "checkout",
        "health",
        "health_timeout",
        "idle",
        "idle_timeout",
        "before",
        "before_cwd",
    )
    return found


def _heavy(raw: Any, where: str) -> Heavy:
    t = _Table(raw, f"config file {where}: [heavy]")
    sides_raw = t.raw.get("sides", {})
    s = _Table(sides_raw, f"config file {where}: [heavy.sides]")
    sides: dict[str, int] = {}
    for side in s.raw:
        if not NAME.match(side):
            raise ConfigError(f"{s.label}: {side!r} is not a name")
        sides[side] = int(s.integer(side, required=True, low=1) or 0)
    memory_high = t.text("memory_high")
    found = Heavy(
        slots=int(t.integer("slots", required=True, low=1) or 0),
        max_load=t.number("max_load", required=True),
        min_mem_gb=t.number("min_mem_gb", required=True),
        min_tmp_gb=t.number("min_tmp_gb", required=True),
        sides=sides,
        nice=t.integer("nice"),
        cpu_weight=t.integer("cpu_weight", low=1),
        memory_high=memory_high,
        interval=t.number("interval", 15.0) or 15.0,
        tmp=str(t.text("tmp") or "/tmp"),
    )
    if found.nice is not None and found.nice > 19:
        raise ConfigError(f"{t.label}: `nice` is 0 to 19")
    t.done(
        "slots",
        "max_load",
        "min_mem_gb",
        "min_tmp_gb",
        "sides",
        "nice",
        "cpu_weight",
        "memory_high",
        "interval",
        "tmp",
    )
    return found


def _ports(raw: Any, where: str) -> Ports:
    t = _Table(raw, f"config file {where}: [ports]")
    span = t.raw.get("range")
    t.done("range")
    if (
        not isinstance(span, list)
        or len(span) != 2
        or not all(isinstance(p, int) and not isinstance(p, bool) for p in span)
        or not 1024 <= span[0] <= span[1] <= 65535
    ):
        raise ConfigError(
            f"{t.label}: `range` is [low, high], 1024 <= low <= high <= 65535, got {span!r}"
        )
    return Ports(span[0], span[1])


def parse(data: Mapping[str, Any], source: Path) -> Machine:
    """The machine described by ``data``, every reference checked."""
    where = str(source)
    unknown = sorted(set(data) - PRODUCT.tables)
    if unknown:
        raise ConfigError(
            f"config file {where}: unknown key {unknown[0]!r}",
            detail="keys: " + ", ".join(sorted(PRODUCT.tables)),
        )
    checkouts = [
        _checkout(r, f"config file {where}: checkout {i}")
        for i, r in enumerate(_list(data, "checkouts", where), 1)
    ]
    services = [
        _service(r, f"config file {where}: service {i}")
        for i, r in enumerate(_list(data, "services", where), 1)
    ]
    groups: list[Group] = []
    for i, raw in enumerate(_list(data, "groups", where), 1):
        t = _Table(raw, f"config file {where}: group {i}")
        name = t.name()
        members = t.names("services")
        t.done("name", "services")
        if not members:
            raise ConfigError(f"{t.label} ({name}): `services` lists at least one service")
        groups.append(Group(name, members))
    seen: dict[str, str] = {}
    for kind, names in (
        ("checkout", [c.name for c in checkouts]),
        ("service", [s.name for s in services]),
        ("group", [g.name for g in groups]),
    ):
        for name in names:
            if name in seen:
                raise ConfigError(
                    f"config file {where}: {name!r} is declared as a {seen[name]} and a {kind}",
                    detail="one name is one resource: services, groups and checkouts share them",
                )
            seen[name] = kind
    by_service = {s.name: s for s in services}
    by_checkout = {c.name: c for c in checkouts}
    member_of: dict[str, str] = {}
    for g in groups:
        for member in g.services:
            if member not in by_service:
                raise ConfigError(f"config file {where}: group {g.name}: no service {member!r}")
            if member in member_of:
                raise ConfigError(
                    f"config file {where}: service {member} is in groups {member_of[member]} "
                    f"and {g.name}",
                    detail="a service restarts with one group",
                )
            member_of[member] = g.name
    for s in services:
        if s.checkout is not None and s.checkout not in by_checkout:
            raise ConfigError(f"config file {where}: service {s.name}: no checkout {s.checkout!r}")
        if (
            s.before_cwd is not None
            and s.before_cwd not in by_checkout
            and not Path(s.before_cwd).is_absolute()
        ):
            raise ConfigError(
                f"config file {where}: service {s.name}: `before_cwd` is a checkout name or an "
                f"absolute path, got {s.before_cwd!r}"
            )
    for c in checkouts:
        for target in c.restart:
            if seen.get(target) not in ("service", "group"):
                raise ConfigError(
                    f"config file {where}: checkout {c.name}: `restart` names no service or "
                    f"group {target!r}"
                )
            if target in member_of:
                raise ConfigError(
                    f"config file {where}: checkout {c.name}: `restart` names {target}, which "
                    f"restarts with group {member_of[target]}: name the group"
                )
    heavy = _heavy(data["heavy"], where) if "heavy" in data else None
    ports = _ports(data["ports"], where) if "ports" in data else None
    return Machine(
        source,
        by_service,
        {g.name: g for g in groups},
        by_checkout,
        heavy,
        ports,
    )


def load(environ: Mapping[str, str] | None = None) -> Machine:
    """The machine's config, or a refusal naming ``WARDEN_CONFIG`` and the default path."""
    target = PRODUCT.file(environ)
    if target is None:
        raise ConfigError(
            f"no warden config: write {default_path(environ)} or set {VARIABLE} to a file",
            detail="warden knows no services, checkouts or limits of its own: see `warden "
            "--help` and the README's config reference",
        )
    data, _ = PRODUCT.read(environ)
    return parse(data, target)


SOURCE = Provider("warden_machine", load)
current = SOURCE.current
use = SOURCE.use
