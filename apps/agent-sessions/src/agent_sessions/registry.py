"""Plugins by entry point: which are installed, which loaded, which are enabled, in what order.

A plugin that fails to load is logged and skipped; :meth:`Registry.reload` tries again, so a
failure is never permanent in a long-lived process.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from logging import Logger, getLogger
from threading import Lock
from typing import Any

from agent_sessions.ports import (
    CHANNELS,
    ENGINES,
    PORTS,
    WORKERS,
    Channel,
    Engine,
    WorkerRuntime,
    missing,
)

Points = Callable[[str], Iterable[EntryPoint]]


OLD_GROUP_PREFIX = "agent_sessions."
"""Every group was ``gateway.<port>`` before the package was renamed."""


def installed_points(group: str) -> Iterable[EntryPoint]:
    """The group's entry points, and for one release those of its name before the rename.

    A plugin built against the old name is found and works, and the log says what to rename,
    rather than the plugin vanishing from every listing without a word.
    """
    found = list(entry_points(group=group))
    old = "gateway." + group.removeprefix(OLD_GROUP_PREFIX)
    for point in entry_points(group=old):
        getLogger(__name__).warning(
            "plugin %r registers under %r, the group's name before the rename: use %r",
            point.name,
            old,
            group,
        )
        found.append(point)
    return found


@dataclass(frozen=True)
class Found:
    """One plugin, and why it is not in use when it is not."""

    group: str
    name: str
    package: str = ""
    plugin: Any = None
    problem: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "name": self.name,
            "package": self.package or None,
            "status": self.problem or "loaded",
        }


class Registry:
    """The plugins of one process."""

    def __init__(
        self,
        points: Points = installed_points,
        enabled: Mapping[str, Sequence[str]] | None = None,
        logger: Logger | None = None,
    ) -> None:
        self._points = points
        self._enabled = dict(enabled or {})
        self._logger = logger or getLogger(__name__)
        self._lock = Lock()
        self._found: dict[str, tuple[Found, ...]] = {}

    def reload(self) -> None:
        """Forget what was found, failures included: the next use looks again."""
        with self._lock:
            self._found.clear()

    def found(self, group: str) -> tuple[Found, ...]:
        with self._lock:
            if group not in self._found:
                self._found[group] = self._discover(group)
            return self._found[group]

    def all(self) -> tuple[Found, ...]:
        return tuple(f for group in PORTS for f in self.found(group))

    def engines(self) -> tuple[Engine, ...]:
        return tuple(f.plugin for f in self.found(ENGINES) if f.plugin is not None)

    def workers(self) -> dict[str, WorkerRuntime]:
        return {f.plugin.key: f.plugin for f in self.found(WORKERS) if f.plugin is not None}

    def channels(self) -> tuple[Channel, ...]:
        return tuple(f.plugin for f in self.found(CHANNELS) if f.plugin is not None)

    # --- discovery ----------------------------------------------------------
    def _discover(self, group: str) -> tuple[Found, ...]:
        points = sorted(self._points(group), key=lambda p: p.name)
        wanted = tuple(self._enabled.get(group) or ())
        found = [
            each
            for p in points
            if not wanted or p.name in wanted
            for each in self._several(self._load(group, p))
        ]
        found = self._unique(found)
        if not wanted:
            # ``order`` is the engines' own; the sort is stable, so the rest stay by name.
            found.sort(key=lambda f: getattr(f.plugin, "order", 0))
            return tuple(found)
        found.sort(key=lambda f: wanted.index(f.name))
        names = {p.name for p in points}
        for name in wanted:
            if name not in names:
                self._logger.error("%s: %r is enabled but not installed", group, name)
                found.append(Found(group, name, problem="not installed"))
        found += [
            Found(group, p.name, _package(p), problem="disabled")
            for p in points
            if p.name not in wanted
        ]
        return tuple(found)

    def _load(self, group: str, point: EntryPoint) -> Found:
        package = _package(point)
        try:
            plugin = point.load()
            problem = _unfit(group, plugin)
        except Exception as exc:  # noqa: BLE001 - one broken plugin must not stop the session manager
            problem, plugin = f"does not load: {exc}", None
        if problem:
            self._logger.error("%s plugin %r %s", group, point.name, problem)
            plugin = None
        return Found(group, point.name, package, plugin, problem)

    def _several(self, one: Found) -> list[Found]:
        """The channels a plugin stands for: itself, unless it says it is several."""
        split = getattr(one.plugin, "several", None)
        if one.group != CHANNELS or split is None:
            return [one]
        try:
            return [Found(one.group, one.name, one.package, each) for each in split()]
        except Exception as exc:  # noqa: BLE001 - as a plugin that does not load
            problem = f"does not load: {exc}"
            self._logger.error("%s plugin %r %s", one.group, one.name, problem)
            return [Found(one.group, one.name, one.package, problem=problem)]

    def _unique(self, found: list[Found]) -> list[Found]:
        seen: set[str] = set()
        out: list[Found] = []
        for one in found:
            key = getattr(one.plugin, "key", None)
            if key is not None and key in seen:
                problem = f"repeats the key {key!r} of another plugin"
                self._logger.error("%s plugin %r %s", one.group, one.name, problem)
                one = Found(one.group, one.name, one.package, problem=problem)
            elif key is not None:
                seen.add(key)
            out.append(one)
        return out


def _unfit(group: str, plugin: Any) -> str:
    if isinstance(plugin, type):
        return "is a class: the entry point must name an instance"
    absent = missing(group, plugin)
    return f"does not satisfy its port: missing {', '.join(absent)}" if absent else ""


def _package(point: EntryPoint) -> str:
    dist = getattr(point, "dist", None)
    return str(dist.name) if dist else ""
