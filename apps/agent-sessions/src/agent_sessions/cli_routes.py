"""``agent-sessions routes`` and ``workers``: where alerts go, and who receives them."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import ValidationError
from opscore.guard import Consequence
from opscore.output import get_output

from agent_sessions import cli_common, core, engine_limit, liveness, starting
from agent_sessions import routes as routes_mod
from agent_sessions import settings as settings_mod
from agent_sessions.cli_common import (
    ConfirmOption,
    DryRunOption,
    JsonOption,
    json_after,
    permitted,
)
from agent_sessions.ports import Outcome, WorkerRuntime
from agent_sessions.queue import AlertStore
from agent_sessions.routes import Routes, Worker
from agent_sessions.routesexample import example
from agent_sessions.settings import Settings

routes_app = cli_common.group("routes", "Alert routes: validate them, print a template.")
workers_app = cli_common.group(
    "workers", "Routes' workers: start them, their state, restart, diagnosis."
)


def _with_model(worker: Worker, model: str | None) -> Worker:
    if not model:
        return worker
    if not getattr(worker.runtime, "chooses_model", False):
        raise ValidationError("--model is not supported by this worker")
    return replace(worker, spec=replace(worker.spec, model=model))


def _workers(settings: Settings) -> dict[str, WorkerRuntime]:
    return core.registry(settings, cli_common.current()).workers()


def _loaded() -> tuple[Settings, Routes]:
    settings = settings_mod.load()
    routes = routes_mod.load(settings, _workers(settings))
    return settings, replace(
        routes, planned=engine_limit.choices(routes.profiles, settings["limits_command"])
    )


def _store(settings: Settings, routes: Routes) -> AlertStore:
    return core.store(settings, routes, cli_common.current())


def _known(routes: Routes, store: AlertStore) -> dict[str, Worker]:
    """Every session there is to manage, those started by name from a profile included."""
    known = starting.known(routes, store)
    for name, worker in list(known.items()):
        profile = routes.profiles.get(worker.profile)
        current = store.engines().get(name)
        if profile is not None and current and current not in profile.engines:
            known.pop(name)
            continue
        probe = liveness.find(routes, store, worker)
        if probe.worker is not None:
            plan = routes.planned.get(worker.profile)
            known[name] = replace(
                probe.worker,
                by_name=worker.by_name,
                engine_reason=(
                    f"live on {probe.worker.runtime.key}; next start would choose "
                    f"{plan.engine} ({plan.reason})" if plan is not None else "live"
                ),
            )
            continue
        if not probe.readable:
            known[name] = replace(worker, engine_reason=f"{probe.reason}; no launch")
            continue
        plan = routes.planned.get(worker.profile)
        if (
            plan is not None
            and current
            and current != plan.engine
            and profile is not None
            and not _running(
                worker,
                store,
                0.0,
                profile.engine,
            )
        ):
            known[name] = replace(
                profile.instance(name, plan.engine),
                by_name=worker.by_name,
                engine_reason=plan.reason,
            )
    return known


def _running(
    worker: Worker, store: AlertStore, grace: float, default_engine: str = ""
) -> bool:
    """Whether a session of it is up: launched within the grace (it may not be listed yet), or
    the next hand-over would not have to launch it."""
    ago = store.since_launch(worker.session)
    if ago is not None and 0 <= ago < grace:
        return True
    live, readable, _ = liveness.probe(
        worker.runtime,
        worker.spec,
        store.worker_record(
            worker.session,
            worker.runtime.key,
            default_engine=default_engine,
        ),
    )
    return live or not readable


def inspect(route: Worker, store: AlertStore, default_engine: str = "") -> dict[str, Any]:
    """What the next hand-over would do to a worker. Reads, never writes."""
    record = store.worker_record(
        route.session,
        route.runtime.key,
        default_engine=default_engine,
    )
    try:
        step = route.runtime.inspect(route.spec, record)
    except Exception as exc:  # noqa: BLE001 - one worker that cannot be read is a row too
        step = Outcome("error", f"worker failed: {exc}")
    row = {**record, "next": step.action, "reason": step.reason}
    return {**row, "advice": step.advice} if step.advice else row


@routes_app.command("check")
def check(
    file: Annotated[
        Path | None, typer.Option("--file", help="Validate this file instead of the one in use.")
    ] = None,
    workers: Annotated[
        bool, typer.Option("--workers", help="Also what the next hand-over would do to each.")
    ] = False,
    json_mode: JsonOption = False,
) -> None:
    """Validate the alert routes exactly as ``serve`` would, and show what they resolve to."""
    json_after(json_mode)
    settings = settings_mod.load()
    runtimes = _workers(settings)
    if file is not None:
        loaded = routes_mod.load_file(
            file.expanduser(), runtimes, settings.environ, settings["default_worker"]
        )
    else:
        loaded = routes_mod.load(settings, runtimes)
    loaded = replace(
        loaded, planned=engine_limit.choices(loaded.profiles, settings["limits_command"])
    )
    for warning in loaded.warnings:
        get_output().warn(warning)
    rows = [route.summary() for route in loaded.routes]
    for row, route in zip(rows, loaded.routes, strict=True):
        if plan := loaded.planned.get(route.worker_profile):
            row["engine"] = plan.engine
            row["engine_reason"] = plan.reason
    if workers:
        store = _store(settings, loaded)
        for row, route in zip(rows, loaded.routes, strict=True):
            # ``worker`` named the runtime; the hand-over's answer takes its place, as always.
            row["runtime"], row["worker"] = row["worker"], inspect(
                route.worker,
                store,
                loaded.profiles[route.worker.profile].engine
                if route.worker.profile in loaded.profiles
                else "",
            )
    bad_alternative = next(
        (
            warning
            for warning in loaded.warnings
            if "alternative" in warning and "using " in warning
        ),
        None,
    )
    get_output().result(
        {"source": loaded.source or None, "routes": rows, "warnings": list(loaded.warnings)},
        ok=bad_alternative is None,
        message=bad_alternative,
    )


@routes_app.command("example")
def routes_example() -> None:
    """Print a commented ``routes.toml`` template, with the keys of every installed runtime."""
    text = example(_workers(settings_mod.load()))
    if get_output().json_mode:
        get_output().result({"example": text})
        return
    typer.echo(text, nl=False)


@workers_app.command("status")
def status(json_mode: JsonOption = False) -> None:
    """One row per session a profile has: its profile, whether the service keeps it up
    (``enabled``), what the next hand-over would do to it, and why."""
    json_after(json_mode)
    settings, routes = _loaded()
    store = _store(settings, routes)
    known = _known(routes, store)
    rows = [
        {
            "worker": name,
            "profile": route.profile,
            "enabled": route.enabled,
            "runtime": route.runtime.key,
            "pending": len(store.pending(name)),
            **inspect(
                route,
                store,
                routes.profiles[route.profile].engine
                if route.profile in routes.profiles
                else "",
            ),
        }
            for name, route in sorted(known.items())
    ]
    engines = store.engines()
    rows += [
        {
            "worker": name,
            "profile": profile,
            "enabled": False,
            "runtime": engines.get(name, ""),
            "pending": len(store.pending(name)),
            "next": "unusable",
            "reason": f"its profile has no launch keys for {engines.get(name, '')!r} any more; "
            "`workers forget` drops it",
        }
        for name, profile in sorted(store.instances().items())
            if name not in known
    ]
    for row, worker in zip(rows, [known[name] for name in sorted(known)], strict=False):
        if worker.engine_reason:
            row["engine_reason"] = worker.engine_reason
    get_output().table(rows, title="workers")


@workers_app.command("start")
def start(
    session: Annotated[
        str | None,
        typer.Option("--session", help="Worker name. Default: every enabled worker."),
    ] = None,
    profile: Annotated[
        str | None,
        typer.Option(
            "--profile",
            help="Start a session of this profile, named by --session (<profile>-<more>), or under "
            "a new name.",
        ),
    ] = None,
    engine: Annotated[
        str | None,
        typer.Option(
            "--engine",
            help="The engine (worker runtime) to start it on: one its profile has keys for. "
            "Default: the profile's own, or the one it last ran on.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="Replace the model for this start."),
    ] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
    json_mode: JsonOption = False,
) -> None:
    """Start each worker that is not running, from its profile's configuration.

    Without --session, every enabled one; a disabled profile's sessions start only by name.
    With --profile, the session named by --session is started as one of that profile's, up to
    its ``instances`` running at once.

    A running one is left as it is (``idle``); one that cannot be used is reported, and exits 1.
    The worker's own runtime does the starting: this reads the configuration and records what
    was started, exactly as ``serve`` does when it comes up.
    """
    json_after(json_mode)
    settings, routes = _loaded()
    store = _store(settings, routes)
    known = _known(routes, store)
    capped = ""
    """The profile whose count is checked: one of several sessions is being started."""
    if profile is not None or (session in known and known[session].by_name):
        capped = profile or known[str(session)].profile
        name, worker = starting.of_profile(routes, known, capped, session)
        if engine is not None and name in {r.session for r in routes.routes}:
            raise ValidationError(
                f"{name!r} is a route's worker: it runs on its profile's engine "
                f"({routes.profiles[capped].engine!r}), not one chosen with --engine"
            )
        if engine is not None and engine != worker.runtime.key:
            worker = starting.on_engine(
                routes, store, capped, name, engine, float(settings["launch_grace"])
            )
        known[name] = worker
        chosen = [name]
    elif engine is not None:
        raise ValidationError(
            "--engine chooses the engine of a session started by name: use it with --profile",
            detail="a route's worker runs on its profile's `engine`",
        )
    elif session is not None:
        if session not in known:
            raise ValidationError(
                f"{session!r} is not a worker; known: {sorted(known)}",
                detail="a new session of a profile is started with --profile",
            )
        chosen = [session]
    else:
        chosen = sorted(n for n, w in known.items() if w.enabled and not w.by_name)
    if not chosen:
        raise ValidationError(
            "no enabled worker to start", detail="`agent-sessions workers status`"
        )
    if model and engine not in (None, "codex"):
        raise ValidationError("--model is supported for Codex workers")
    if not permitted(
        Consequence.LOCAL_PROCESS,
        "start the workers that are not running",
        ", ".join(chosen),
        {"workers": chosen},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    grace = float(settings["launch_grace"])
    rows = []
    for name in chosen:
        route = known[name]
        route = _with_model(route, model)
        probe = liveness.find(routes, store, route)
        if not probe.readable:
            outcome = Outcome("error", f"worker liveness unknown: {probe.reason}")
            rows.append(
                {
                    "worker": name,
                    "ok": False,
                    "action": outcome.action,
                    "reason": outcome.reason,
                    "advice": "try again when worker liveness can be read",
                }
            )
            continue
        # Counting and launching under one lock per profile: two starts at once would both
        # find room for one more.
        held = store.profile_lock(capped) if capped else nullcontext()
        with held:
            if capped:
                if engine is not None:
                    # Again under the lock: another start may have moved it meanwhile.
                    route = starting.on_engine(routes, store, capped, name, engine, grace)
                    route = _with_model(route, model)
                    if store.engines().get(name, "") not in ("", engine):
                        store.reset_worker(name, preserve_record=capped in routes.planned)
                # Read again under the lock: another start may have added one meanwhile.
                starting.room(
                    routes, store, _known(routes, store) | {name: route}, capped, name, grace
                )
            # The service's lock too: deciding together, both would start the worker.
            with store.worker_lock(name):
                ago = store.since_launch(name)
                recent = ago is not None and 0 <= ago < grace
                try:
                    limited = route.profile in routes.planned
                    default_engine = (
                        routes.profiles[route.profile].engine
                        if limited and route.profile in routes.profiles
                        else ""
                    )
                    outcome = route.runtime.ensure(
                        route.spec,
                        store.worker_record(
                            name,
                            route.runtime.key,
                            default_engine=default_engine,
                        ),
                        recent=recent,
                    )
                except Exception as exc:  # noqa: BLE001 - one worker that fails is a row
                    outcome = Outcome("error", f"worker failed: {exc}")
                if outcome.record is not None:
                    record_engine = route.runtime.key if limited else ""
                    store.remember_worker(name, outcome.record, record_engine)
                if limited:
                    store.remember_engine(name, route.runtime.key)
                if outcome.launched:
                    store.remember_launch(name)
                if capped and (outcome.ok or outcome.launched or outcome.record is not None):
                    # Anything that may be running is counted: only a start that did nothing
                    # leaves no session behind.
                    # The engine itself, not "the profile's": editing the profile's `engine`
                    # must not move a session that runs.
                    store.remember_instance(name, capped, route.runtime.key)
        for warning in outcome.warnings:
            get_output().warn(f"worker {name!r}: {warning}")
        row = {"worker": name, "ok": outcome.ok, "action": outcome.action}
        rows.append({**row, "reason": outcome.reason, "advice": outcome.advice})
    ok = all(r["ok"] for r in rows)
    get_output().result(
        {"workers": rows}, ok=ok, message=None if ok else "a worker could not be started"
    )
    if not ok:
        raise SystemExit(1)


@workers_app.command("forget")
def forget(
    session: Annotated[str, typer.Option("--session", help="The session to forget.")],
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
    json_mode: JsonOption = False,
) -> None:
    """Forget a session started by name from a profile: it is not listed any more. Refused
    while it runs; nothing is stopped."""
    json_after(json_mode)
    settings, routes = _loaded()
    store = _store(settings, routes)
    named = store.instances()
    if session not in named:
        raise ValidationError(
            f"{session!r} is not a session started by name; those are: {sorted(named)}"
        )
    grace = float(settings["launch_grace"])
    _not_running(routes, store, session, grace)  # before the dry run, so that it tells the truth
    if not permitted(
        Consequence.LOCAL_PROCESS,
        "forget the session",
        session,
        {"session": session, "profile": named[session]},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    with store.profile_lock(named[session]), store.worker_lock(session):
        _not_running(routes, store, session, grace)  # again: a start may have come between
        if not store.forget_instance(session):
            raise ValidationError(
                f"{session!r} is forgotten here, but the state file could not be written: "
                f"{store.problem}",
                detail="fix the file's permissions or space; it is saved with the next change",
            )
    get_output().result({"session": session, "forgotten": True})


@workers_app.command("restart")
def restart(
    session: Annotated[
        str | None, typer.Option("--session", help="Worker name. Default: the only one.")
    ] = None,
    wait: Annotated[
        float, typer.Option("--wait", help="Seconds to wait for the worker to be idle.")
    ] = 0.0,
    fresh: Annotated[
        bool, typer.Option("--fresh", help="Start an empty conversation instead.")
    ] = False,
    engine: Annotated[
        str | None, typer.Option("--engine", help="Explicitly restart on this engine.")
    ] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
    json_mode: JsonOption = False,
) -> None:
    """Restart a worker on its recorded session: the conversation continues, unless --fresh."""
    json_after(json_mode)
    settings, routes = _loaded()
    known = _known(routes, _store(settings, routes))
    candidates = _default(routes, known)
    if session is None and len(candidates) != 1:
        raise ValidationError(f"pass --session: workers are {sorted(known)}")
    name = session or candidates[0]
    route = known.get(name)
    if route is None:
        raise ValidationError(f"{name!r} is not a worker; known: {sorted(known)}")
    if engine is not None:
        profile = routes.profiles.get(route.profile)
        if profile is None or engine not in profile.engines:
            raise ValidationError(f"worker {name!r} has no launch keys for engine {engine!r}")
        route = profile.instance(name, engine)
    if fresh and not getattr(route.runtime, "restarts_fresh", False):
        raise ValidationError(f"worker {name!r} cannot be restarted with --fresh")
    store = _store(settings, routes)
    record = store.worker_record(
        name,
        route.runtime.key,
        default_engine=routes.profiles[route.profile].engine
        if route.profile in routes.profiles
        else "",
    )
    if not permitted(
        Consequence.LOCAL_PROCESS,
        "restart the worker",
        name,
        {"session": name, "record": record},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    how = {"fresh": True} if fresh else {}
    with store.worker_lock(name):  # the service hands nothing over mid-restart
        outcome = route.runtime.restart(route.spec, record, wait=wait, **how)
        if outcome.record is not None:
            # Read again: the listener may have queued something while the worker restarted.
            record_engine = route.runtime.key if route.profile in routes.planned else ""
            store.remember_worker(name, outcome.record, record_engine)
        if route.profile in routes.planned:
            store.remember_engine(name, route.runtime.key)
        if outcome.launched:
            store.remember_launch(name)
    shown = {
        "session": name,
        **dict(outcome.record or record),
        "ok": outcome.ok,
        "action": outcome.action,
        "reason": outcome.reason,
        "advice": outcome.advice,
        "steps": list(outcome.steps),
    }
    get_output().result(shown, ok=outcome.ok, message=None if outcome.ok else outcome.reason)
    if not outcome.ok:
        raise SystemExit(1)


@workers_app.command("doctor")
def doctor(json_mode: JsonOption = False) -> None:
    """Every runtime's own diagnosis of its workers. Changes nothing; exits 1 when one fails."""
    json_after(json_mode)
    settings, routes = _loaded()
    specs: dict[str, list[Any]] = {}
    runtimes: dict[str, WorkerRuntime] = {}
    for route in _known(routes, _store(settings, routes)).values():
        runtimes[route.runtime.key] = route.runtime
        specs.setdefault(route.runtime.key, []).append(route.spec)
    reports = {key: runtimes[key].doctor(found) for key, found in sorted(specs.items())}
    ok = all(bool(r.get("ok")) for r in reports.values())
    get_output().result({"ok": ok, "runtimes": reports}, ok=ok)
    if not ok:
        # The runner calls the app with standalone_mode=False, where typer.Exit(1) only
        # becomes a return value nobody reads. SystemExit gets through.
        raise SystemExit(1)


def _not_running(routes: Routes, store: AlertStore, session: str, grace: float) -> None:
    worker = _known(routes, store).get(session)
    if worker is not None and _running(worker, store, grace):
        raise ValidationError(f"{session!r} is running: stop it first, then forget it")


def _on_engine(
    routes: Routes, store: AlertStore, profile: str, session: str, engine: str, grace: float
) -> Worker:
    """Session ``session`` of ``profile`` on ``engine``: refused while it runs on another, which
    would leave that one running unseen."""
    declared = routes.profiles[profile]
    if engine not in declared.engines:
        raise ValidationError(
            f"profile {profile!r} has no launch keys for engine {engine!r}",
            detail=f"its engines: {', '.join(sorted(declared.engines))}; add "
            f"[profile.{profile}.{engine}] to the routes file",
        )
    current = _known(routes, store).get(session)
    if current is not None and current.runtime.key != engine and _running(current, store, grace):
        raise ValidationError(
            f"{session!r} is running on {current.runtime.key!r}: stop it first to start it on "
            f"{engine!r}"
        )
    return declared.instance(session, engine)


def _default(routes: Routes, known: dict[str, Worker]) -> list[str]:
    """The workers ``restart`` may mean when none is named: the routes', else those not
    started by name."""
    routed = sorted({r.session for r in routes.routes} & set(known))
    return routed or sorted(n for n, w in known.items() if not w.by_name)


def _of_profile(
    routes: Routes,
    known: dict[str, Worker],
    name: str,
    session: str | None,
) -> tuple[str, Worker]:
    """The session ``session`` of profile ``name``, refused when it cannot be one of its."""
    declared = routes.profiles.get(name)
    if declared is None:
        raise ValidationError(
            f"{name!r} is not a profile; declared: {sorted(routes.profiles)}",
            detail="declare it as [profile.<name>] in the routes file",
        )
    if declared.keyed is not None:
        raise ValidationError(
            f"profile {name!r} is keyed: its sessions start when a channel's key writes",
            detail="one session per key, started by the channel that serves them",
        )
    chosen = session or (name if declared.instances == 1 else None)
    if chosen is None:
        raise ValidationError(
            f"profile {name!r} has several sessions: name this one with --session {name}-<more>"
        )
    if not declared.may_name(chosen):
        raise ValidationError(
            f"{chosen!r} cannot be a session of profile {name!r}",
            detail=f"its sessions are named {name!r} or {name}-<more>",
        )
    if chosen in known and known[chosen].profile != name:
        raise ValidationError(f"{chosen!r} is already a session of {known[chosen].profile!r}")
    return chosen, known.get(chosen) or declared.instance(chosen)


def _room(
    routes: Routes,
    store: AlertStore,
    known: dict[str, Worker],
    name: str,
    session: str,
    grace: float,
) -> None:
    """Refuse when profile ``name`` already runs as many sessions as it may, ``session`` aside."""
    limit = routes.profiles[name].instances
    running = sorted(
        s
        for s, w in known.items()
        if w.profile == name and s != session and _running(w, store, grace)
    )
    if len(running) >= limit:
        raise ValidationError(
            f"profile {name!r} already has {len(running)} session(s) running, its limit "
            f"(instances = {limit}): {', '.join(running)}",
            detail="stop one, or raise `instances` in its profile",
        )
