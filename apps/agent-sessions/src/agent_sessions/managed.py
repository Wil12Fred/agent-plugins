"""The workers, as whoever handles sessions has to know them: whose a session is, what may be
done to it, and which a client may start.

A worker the service keeps (a route's, or the only one of its profile) is found by its name and
resumed at its next launch: nobody ends, hides or renames it from a client. One of several,
started by name for a piece of work, may be closed and archived when the work is done.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from opscore.errors import ValidationError

from agent_sessions import openers, starting
from agent_sessions.queue import AlertStore
from agent_sessions.routes import Profile, Routes
from agent_sessions.scope import Scope


@dataclass(frozen=True)
class Owned:
    """The worker whose own session an id is."""

    name: str
    kept: bool = True
    """The service keeps it; ``False``: one of several, started by name."""


@dataclass(frozen=True)
class Started:
    """A worker a client started."""

    name: str
    ok: bool
    why: str = ""
    sid: str = ""
    """Its session, when its runtime says it at once."""


Find = Callable[[str], Owned | None]


class Workers(Protocol):
    def finder(self) -> Find: ...
    def taken(self, name: str) -> bool: ...
    def forget(self, name: str, sid: str) -> None: ...
    def startable(self, scope: Scope | None) -> list[dict[str, Any]]: ...
    def start(self, profile: str, prompt: str, *, engine: str, scope: Scope | None) -> Started: ...


class NoWorkers:
    """Where there are none."""

    def finder(self) -> Find:
        return lambda sid: None

    def taken(self, name: str) -> bool:
        return False

    def forget(self, name: str, sid: str) -> None:
        return None

    def startable(self, scope: Scope | None) -> list[dict[str, Any]]:
        return []

    def start(self, profile: str, prompt: str, *, engine: str, scope: Scope | None) -> Started:
        raise ValidationError(f"{profile!r} is not a profile")


@dataclass(frozen=True)
class RoutedWorkers:
    """Those of the routes file. ``load`` is asked each time: a command reads the file only when
    it has to, since one that does not validate must not stop a listing."""

    load: Callable[[], tuple[Routes, AlertStore]]
    grace: float

    def finder(self) -> Find:
        routes, store = self.load()
        there = [
            (worker, store.worker_record(name))
            for name, worker in sorted(starting.known(routes, store).items())
        ]

        ended = openers.read(store.path, openers.ENDED)

        def find(sid: str) -> Owned | None:
            for worker, record in there:
                if worker.runtime.owns(record, sid):
                    return Owned(worker.session, kept=not worker.by_name)
            return Owned(ended[sid], kept=False) if sid in ended else None

        return find

    def taken(self, name: str) -> bool:
        """Whether a worker has that name or a profile would give it to one: whoever reads
        ``<profile>-<more>`` takes it for that profile's."""
        routes, store = self.load()
        wanted = name.casefold()
        names = [n.casefold() for n in (*routes.profiles, *starting.known(routes, store))]
        return any(wanted == n or wanted.startswith(f"{n}-") for n in names)

    def forget(self, name: str, sid: str) -> None:
        """One started by name is over: its name and its place are free, and nothing resumes it.
        That ``sid`` was its session is still known. Another session may have the name by now
        (``sid`` was brought back and archived again): that one is left alone."""
        routes, store = self.load()
        openers.note(store.path, sid, name, openers.ENDED)
        profile = store.instances().get(name)
        worker = starting.known(routes, store).get(name)
        if profile is None or worker is None:
            return
        if not worker.runtime.owns(store.worker_record(name), sid):
            return
        with store.profile_lock(profile), store.worker_lock(name):
            store.forget_instance(name)

    def startable(self, scope: Scope | None) -> list[dict[str, Any]]:
        """The profiles a client may start a session of: ``{profile, engines, engine, cwd,
        running, instances}``."""
        routes, store = self.load()
        there = starting.known(routes, store)
        return [
            {
                "profile": name,
                "engine": profile.engine,
                "engines": sorted(profile.engines),
                "cwd": str(profile.keys["cwd"]),
                "running": sum(
                    w.profile == name and starting.running(w, store, self.grace)
                    for w in there.values()
                ),
                "instances": profile.instances,
            }
            for name, profile in sorted(routes.profiles.items())
            if _offered(routes, profile, scope)
        ]

    def start(self, profile: str, prompt: str, *, engine: str, scope: Scope | None) -> Started:
        """A new session of ``profile``, under a name of its own."""
        routes, store = self.load()
        declared = routes.profiles.get(profile)
        if declared is None or not _offered(routes, declared, scope):
            raise ValidationError(f"{profile!r} is not a profile that can be started here")
        there = starting.known(routes, store)
        name = starting.free_name(declared, there)
        worker = (
            starting.on_engine(routes, store, profile, name, engine, self.grace)
            if engine
            else declared.instance(name)
        )
        worker, outcome = starting.launch(
            routes, store, name, worker, self.grace, profile=profile, engine=engine, prompt=prompt
        )
        read = getattr(worker.runtime, "session_of", None)
        sid = read(worker.spec, store.worker_record(name)) if read and outcome.ok else ""
        return Started(name, outcome.ok, outcome.reason, sid or "")


def _offered(routes: Routes, profile: Profile, scope: Scope | None) -> bool:
    """Several sessions, none of them a route's or a channel's key's, in the client's projects."""
    routed = profile.name in {r.profile for r in routes.routes}
    several = profile.instances > 1 and profile.keyed is None and not routed
    return several and (scope is None or scope.holds(str(profile.keys["cwd"])))
