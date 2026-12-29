"""The long-running service: serve every channel, with what must run beside them."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from logging import Logger, getLogger
from queue import SimpleQueue
from typing import Any

from opscore.errors import ConfigError

from agent_sessions.conversation import handle
from agent_sessions.core import Core
from agent_sessions.ports import CHANNELS, ENGINES, WORKERS, Channel, Engine, Message
from agent_sessions.registry import Registry
from agent_sessions.watchdog import Watchdog

NEEDED = {
    CHANNELS: "a channel: nothing can receive or send a message without one",
    ENGINES: "an engine: no session can be opened or answered without one",
    WORKERS: "a worker runtime: no alert route can be delivered without one",
}


# --- what would stop it -------------------------------------------------------
def blocked(engine: Engine) -> list[dict[str, Any]]:
    """The programs ``engine`` cannot work without and does not find."""
    return [
        r
        for r in engine.requirements()
        if not r.get("satisfied") and str(r.get("level")) == "required"
    ]


def lacking(engine: Engine) -> list[dict[str, Any]]:
    """Everything ``engine`` does not find, required or not."""
    return [r for r in engine.requirements() if not r.get("satisfied")]


def missing_groups(plugins: Registry) -> list[str]:
    """The plugin groups without which there is nothing to serve.

    A channel always; an engine or a worker runtime, because either gives messages somewhere
    to go. With neither, both are named.
    """
    groups = [] if plugins.channels() else [CHANNELS]
    if not plugins.engines() and not plugins.workers():
        groups += [ENGINES, WORKERS]
    return groups


def check_plugins(plugins: Registry) -> None:
    """Refuse to serve without the plugins it takes, naming every missing group at once.

    Every one, not the first: somebody who fixes one, restarts, and is then told about the
    next has been made to do the work twice for no reason.
    """
    groups = missing_groups(plugins)
    if not groups:
        return
    lines = [f"  {group} — {NEEDED[group]}" for group in groups]
    failed = [f"  {f.group}: {f.name!r} {f.problem}" for f in plugins.all() if f.problem]
    raise ConfigError(
        "cannot serve: no plugin for " + ", ".join(groups),
        detail="\n" + "\n".join(lines + failed) + "\n`agent-sessions plugins` lists what is found",
    )


def explain_row(row: dict[str, Any]) -> str:
    marker = "REQUIRED" if str(row.get("level")) == "required" else "optional"
    return (
        f"  {marker}: {row.get('program')} — {row.get('purpose')}\n"
        f"      install: {row.get('install')}"
    )


def check(core: Core) -> list[str]:
    """Refuse what cannot serve; returns what is worth a warning."""
    check_plugins(core.registry)
    for channel in core.registry.channels():
        if not core.settings.control_channel(channel.key):
            raise ConfigError(
                f"no control channel for {channel.key!r}: set control_channels "
                f"(AGENT_SESSIONS_CONTROL_CHANNELS={channel.key}=<id>)"
            )
    where: dict[tuple[str, str], str] = {}
    for channel in core.registry.channels():
        if not getattr(channel, "takes_messages", True):
            continue
        place = (channel.key.partition(":")[0], core.settings.control_channel(channel.key))
        if where.setdefault(place, channel.key) != channel.key:
            raise ConfigError(
                f"{where[place]} and {channel.key} have the same control channel, {place[1]}",
                detail="both would answer every message in it: give each its own",
            )
    warnings = [*core.settings.warnings, *core.routes.warnings, *check_requirements(core.registry)]
    for channel in core.registry.channels():
        if not core.settings.allowed(channel.key):
            warnings.append(
                f"allowed_users is empty for {channel.key!r}: anybody in its control channel "
                "drives sessions"
            )
    return warnings


def check_requirements(plugins: Registry) -> list[str]:
    """Refuse when no engine can run; say what a reduced one cannot do."""
    engines = plugins.engines()
    if engines and all(blocked(e) for e in engines):
        rows = [r for e in engines for r in lacking(e)]
        names = sorted({str(r.get("program")) for e in engines for r in blocked(e)})
        raise ConfigError(
            f"cannot start: {', '.join(names)} not installed",
            detail="\n" + "\n".join(dict.fromkeys(explain_row(r) for r in rows)),
        )
    return list(
        dict.fromkeys(
            f"{r.get('program')} is not installed — {r.get('purpose')}. Install: {r.get('install')}"
            for e in engines
            for r in lacking(e)
        )
    )


# --- running --------------------------------------------------------------------
def serve(core: Core, logger: Logger | None = None, *, start_workers: bool = True) -> None:
    """Serve every channel until one ends. Long-running: this call does not return.

    When one channel ends, all end: half a service looks alive to whoever restarts it.
    """
    logger = logger or getLogger("agent_sessions.service")
    for warning in check(core):
        logger.warning("%s", warning)
    _log_routes(core, logger)
    channels = core.registry.channels()
    for channel in channels:
        where = core.settings.control_channel(channel.key)
        dog = Watchdog(core.seen_by(channel.key).sessions, partial(channel.post, where))
        interval = core.settings["watchdog_seconds"]
        core.start(partial(dog.run, interval, core.seams.sleep), "agent-sessions-watchdog")
    if core.routes.routes:
        # What arrived meanwhile is not redelivered; what was queued is still queued.
        core.start(lambda: start_up(core, start_workers=start_workers), "agent-sessions-catch-up")
        core.start(lambda: drain_forever(core, logger), "agent-sessions-drainer")
    listen(core, channels)


def start_up(core: Core, *, start_workers: bool = True) -> None:
    """Catch up after ensuring workers, unless their startup is managed separately."""
    if start_workers:
        core.delivery.ensure()
    catch_up = core.catch_up()
    for channel in core.registry.channels():
        catch_up.run(channel)


def drain_once(core: Core, logger: Logger) -> None:
    try:
        core.delivery.drain()
    except Exception as exc:  # noqa: BLE001 - the drainer must outlive one bad pass
        logger.error("alert drainer: %s", exc)


def drain_forever(core: Core, logger: Logger) -> None:
    while True:
        drain_once(core, logger)
        core.seams.sleep(core.settings["drain_seconds"])


def handler(core: Core, channel: Channel) -> Callable[[Message], None]:
    """What a channel calls with each message it receives."""
    return lambda message: handle(message, channel, core)


def listen(core: Core, channels: tuple[Channel, ...]) -> None:
    if len(channels) == 1:
        channels[0].serve(handler(core, channels[0]))
        return
    ended: SimpleQueue[BaseException | None] = SimpleQueue()

    def run(channel: Channel) -> None:
        try:
            channel.serve(handler(core, channel))
            ended.put(None)
        except BaseException as exc:  # noqa: BLE001 - re-raised by the waiting thread
            ended.put(exc)

    for channel in channels:
        core.start(partial(run, channel), f"agent-sessions-{channel.key}")
    problem = ended.get()
    if problem is not None:
        raise problem


def _log_routes(core: Core, logger: Logger) -> None:
    for route in core.routes.routes:
        plan = core.routes.planned.get(route.worker_profile)
        reason = f" — {plan.reason}" if plan is not None and plan.reason else ""
        logger.info(
            "alert route %r from %s: %d channel(s) (+%d test) -> worker %r (%s)%s",
            route.name,
            core.routes.source,
            len(route.channels),
            len(route.test_channels),
            route.session,
            route.runtime.key,
            reason,
        )
