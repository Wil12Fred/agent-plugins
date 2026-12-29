"""The composition root: everything wired once, from the settings and the registry."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from logging import getLogger
from pathlib import Path
from typing import Any

from agent_sessions import engine_limit
from agent_sessions import routes as routes_mod
from agent_sessions import scope as scope_mod
from agent_sessions import settings as settings_mod
from agent_sessions.alerts import Limits
from agent_sessions.catchup import CatchUp
from agent_sessions.conversation import Dedup, Start, in_thread
from agent_sessions.delivery import Delivery
from agent_sessions.following import Follower
from agent_sessions.items import ItemLedger
from agent_sessions.managed import RoutedWorkers
from agent_sessions.notices import Notices
from agent_sessions.opening import Opener
from agent_sessions.ports import Channel
from agent_sessions.prompts import Prompts
from agent_sessions.queue import AlertStore
from agent_sessions.registry import Points, Registry, installed_points
from agent_sessions.routes import Routes
from agent_sessions.sessions import Sessions
from agent_sessions.settings import Settings


@dataclass(frozen=True)
class Seams:
    """Time, threads and plugins: what a test replaces."""

    points: Points = installed_points
    start: Start = in_thread
    clock: Callable[[], float] = time.time
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class Core:
    """One session manager: what :func:`agent_sessions.conversation.handle` and the service
    work with."""

    settings: Settings
    registry: Registry
    routes: Routes
    sessions: Sessions
    store: AlertStore
    delivery: Delivery
    opener: Opener
    follower: Follower
    limits: Limits
    dedup: Dedup
    seams: Seams
    views: dict[str, Core] = field(default_factory=dict, compare=False, repr=False)

    def seen_by(self, client: str) -> Core:
        """This session manager as the channel ``client`` sees it: the sessions of its projects.
        The same one each time: what it follows is remembered there."""
        if client not in self.views:
            sessions = self.sessions.seen_by(scope_mod.of(self.settings, client))
            self.views[client] = replace(
                self,
                sessions=sessions,
                opener=Opener(sessions, self.seams.sleep, self.seams.monotonic),
                follower=Follower(
                    sessions, self.seams.start, self.seams.sleep, self.seams.monotonic
                ),
            )
        return self.views[client]

    @property
    def ledger(self) -> ItemLedger:
        return self.store.ledger

    @property
    def start(self) -> Start:
        return self.seams.start

    def catch_up(self) -> CatchUp:
        return CatchUp(
            self.routes,
            self.store,
            self.limits,
            self.delivery.dispatch,
            self.seams.clock,
            self.delivery.logger,
        )


def ledger(settings: Settings) -> ItemLedger:
    return ItemLedger(settings.ledger_file, settings["terminal_statuses"])


def store(settings: Settings, routes: Routes, seams: Seams) -> AlertStore:
    return AlertStore(settings.state_file, ledger(settings), routes.seeds, clock=seams.clock)


def registry(settings: Settings, seams: Seams | None = None) -> Registry:
    return Registry((seams or Seams()).points, settings.enabled)


def worker_of(routes: Routes, records: AlertStore) -> Callable[[str], str | None]:
    """Who asks "is this session a worker's?" gets the worker's name, or ``None``."""

    def find(sid: str) -> str | None:
        for name, route in sorted(routes.workers(records.instances(), records.engines()).items()):
            profile = routes.profiles.get(route.profile)
            record = records.worker_record(
                name,
                route.runtime.key,
                default_engine=profile.engine if profile is not None else "",
            )
            if route.runtime.owns(record, sid):
                return name
        return None

    return find


def app_of(routes: Routes, records: AlertStore) -> Callable[[dict[str, Any]], str]:
    """Which application a listed session works for, as the profile that started it declares
    (``app``). A worker's own session is known by its record; a keyed profile's by its folder,
    which is its sessions' alone. Two that say different things of one folder: neither."""
    folders: dict[str, str] = {}
    for profile in routes.profiles.values():
        if profile.keyed is not None and profile.app:
            folder = str(Path(str(profile.keys["cwd"])).expanduser().resolve())
            same = folders.setdefault(folder, profile.app) == profile.app
            folders[folder] = profile.app if same else ""
    named = [
        (worker, records.worker_record(name), app)
        for name, worker in sorted(routes.workers(records.instances(), records.engines()).items())
        if (app := routes.profiles[worker.profile].app if worker.profile in routes.profiles else "")
    ]

    def find(row: dict[str, Any]) -> str:
        if app := folders.get(str(row.get("project") or "").rstrip("/")):
            return app
        sid = str(row.get("sid") or "")
        return next((app for worker, record, app in named if worker.runtime.owns(record, sid)), "")

    return find


def audience(plugins: Registry) -> Callable[[], str]:
    """The label of the channel people read answers in when the caller does not say."""

    def label() -> str:
        channels = plugins.channels()
        return channels[0].label if channels else "chat"

    return label


def sessions_only(settings: Settings, seams: Seams | None = None, *, client: str = "") -> Sessions:
    """Sessions without the rest: a routes file that does not validate must not stop a listing.
    The routes are read when something is archived, and then they must."""
    seams = seams or Seams()
    plugins = registry(settings, seams)

    def load() -> tuple[Routes, AlertStore]:
        routes = routes_mod.load(settings, plugins.workers())
        return routes, store(settings, routes, seams)

    def apps() -> Callable[[dict[str, Any]], str]:
        return app_of(*load())

    workers = RoutedWorkers(load, settings["launch_grace"])
    found = Sessions(plugins.engines, settings, workers, audience(plugins), apps)
    return found.seen_by(scope_mod.of(settings, client, required=True)) if client else found


def build(
    options: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    defaults: Mapping[str, Any] | None = None,
    seams: Seams | None = None,
) -> Core:
    """Resolve the configuration, find the plugins and wire everything. Starts nothing."""
    seams = seams or Seams()
    settings = settings_mod.load(options, environ, defaults)
    plugins = registry(settings, seams)
    settings = settings.with_channels(plugins.channels())
    routes = routes_mod.load(settings, plugins.workers())
    routes = replace(
        routes,
        planned=engine_limit.choices(routes.profiles, settings["limits_command"]),
    )
    routes_mod.check_via(routes, plugins.channels())
    records = store(settings, routes, seams)
    sessions = Sessions(
        plugins.engines,
        settings,
        RoutedWorkers(lambda: (routes, records), settings["launch_grace"]),
        audience(plugins),
        lambda: app_of(routes, records),
    )
    core = Core(
        settings=settings,
        registry=plugins,
        routes=routes,
        sessions=sessions,
        store=records,
        delivery=_delivery(settings, plugins.channels, routes, records, seams),
        opener=Opener(sessions, seams.sleep, seams.monotonic),
        follower=Follower(sessions, seams.start, seams.sleep, seams.monotonic),
        limits=Limits(
            settings["reply_cap"], settings["question_cap"], frozenset(settings["commands"])
        ),
        dedup=Dedup(settings["dedup_max"]),
        seams=seams,
    )
    for channel in plugins.channels():
        seen = core.seen_by(channel.key)  # one given a project that is not there stops the start
        bind = getattr(channel, "bind", None)
        if bind is not None:
            bind(seen)
    return core


def _delivery(
    settings: Settings,
    channels: Callable[[], tuple[Channel, ...]],
    routes: Routes,
    records: AlertStore,
    seams: Seams,
) -> Delivery:
    notices = Notices(
        settings.texts,
        settings.control_channel,
        settings["command"],
        settings["failure_cooldown"],
        seams.monotonic,
        getLogger("agent_sessions.alerts"),
    )
    return Delivery(
        routes,
        records,
        Prompts(settings.texts, settings["command"]),
        notices,
        channels,
        settings["launch_grace"],
        seams.clock,
        seams.monotonic,
    )
