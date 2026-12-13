"""``slack-bridge routes``, ``worker`` and ``remote-control``: what belongs to the session
manager, its worker runtimes and its engines, under the names this command always had."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from agent_sessions import cli_routes
from agent_sessions import core as manager_core
from agent_sessions import routes as routes_mod
from agent_sessions.cli_common import current
from agent_sessions.ports import WorkerRuntime
from agent_sessions.routes import Routes, Worker
from agent_sessions.routesexample import example
from agent_sessions.settings import Settings
from opscore.errors import ConfigError, ValidationError
from opscore.output import get_output

from slackbridge import cli_common
from slackbridge.cli_common import ConfirmOption, DryRunOption, JsonOption, json_after

routes_app = typer.Typer(
    name="routes",
    help="Alert routes (routes.toml): validate them, print a template.",
    no_args_is_help=True,
)
worker_app = typer.Typer(
    name="worker",
    help="A route's worker: restart it safely (new permissions need a restart), or check it is "
    "not linked to another session.",
    no_args_is_help=True,
)
remote_app = typer.Typer(
    name="remote-control",
    help="Remote Control: which named sessions are reachable from elsewhere.",
    no_args_is_help=True,
)
NEWER_KEYS = ("worker", "via", "profile", "instances")
"""Keys of a route's summary that this command's envelope does not carry."""


def _runtimes(settings: Settings) -> dict[str, WorkerRuntime]:
    return manager_core.registry(settings, current()).workers()


def _loaded(settings: Settings) -> Routes:
    return routes_mod.load(settings, _runtimes(settings))


def _session_of(route: Worker, record: dict[str, Any]) -> str | None:
    find = getattr(route.runtime, "session_of", None)
    found = find(route.spec, record) if find else record.get("sid")
    return str(found) if found else None


# --- routes -------------------------------------------------------------------------
@routes_app.command("check")
def routes_check(
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Validate this file instead of the resolved configuration."),
    ] = None,
    workers: Annotated[
        bool,
        typer.Option(
            "--workers",
            help="Also say what the next hand-over would do to each worker (changes nothing).",
        ),
    ] = False,
    json_mode: JsonOption = False,
) -> None:
    """Validate the alert routes exactly as ``serve`` would, and show what they resolve to.

    Without ``--file`` this is the listener's own resolution: ``SLACKBRIDGE_ROUTES_FILE``, else
    the projects file (``$XDG_CONFIG_HOME/agent-sessions/projects.toml``) when present, else the
    default routes file (``$XDG_CONFIG_HOME/slackbridge/routes.toml``), else the
    legacy ``SLACK_ALERTS_*`` variables as one route. An invalid file is an error here, as it
    is at startup. Instructions are shown truncated.
    """
    json_after(json_mode)
    settings = cli_common.settings()
    if file is not None:
        loaded = routes_mod.load_file(
            file.expanduser(), _runtimes(settings), settings.environ, settings["default_worker"]
        )
    else:
        loaded = _loaded(settings)
    for warning in loaded.warnings:
        get_output().warn(warning)
    rows = [
        {k: v for k, v in route.summary().items() if k not in NEWER_KEYS} for route in loaded.routes
    ]
    if workers:
        store = manager_core.store(settings, loaded, current())
        for row, route in zip(rows, loaded.routes, strict=True):
            row["worker"] = cli_routes.inspect(route.worker, store)
    get_output().result(
        {"source": loaded.source or None, "routes": rows, "warnings": list(loaded.warnings)}
    )


@routes_app.command("example")
def routes_example() -> None:
    """Print a commented ``routes.toml`` template (validate yours with ``routes check``)."""
    text = example(_runtimes(cli_common.settings())).replace(
        "agent-sessions routes", "slack-bridge routes"
    )
    typer.echo(text.replace("`agent-sessions config show`", "`slack-bridge config show`"), nl=False)


# --- workers --------------------------------------------------------------------------
@worker_app.command("restart")
def worker_restart(
    session: Annotated[
        str | None,
        typer.Option("--session", help="Worker (route session) name. Default: the only worker."),
    ] = None,
    wait: Annotated[
        float,
        typer.Option(
            "--wait", help="Seconds to wait for the worker to be idle (no turn, no subagent)."
        ),
    ] = 0.0,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
    json_mode: JsonOption = False,
) -> None:
    """Restart a worker on its recorded session: wait idle, stop, relaunch, verify.

    Its conversation continues (same session id, same route flags). Refuses while the worker
    is mid-turn or a subagent runs, unless ``--wait`` gives it time to finish.
    """
    json_after(json_mode)
    settings = cli_common.settings()
    routes = _loaded(settings)
    store = manager_core.store(settings, routes, current())
    known = {
        n: r
        for n, r in routes.workers(store.instances(), store.engines()).items()
        if _restartable(r)
    }
    if session is None:
        candidates = cli_routes._default(routes, known)
        if len(candidates) != 1:
            raise ValidationError(f"pass --session: workers are {sorted(known)}")
        session = candidates[0]
    route = known.get(session)
    if route is None:
        raise ValidationError(f"{session!r} is not a worker to restart; known: {sorted(known)}")
    record = manager_core.store(settings, routes, current()).worker_record(session)
    sid = _session_of(route, record)
    if not sid:
        raise ValidationError(f"no recorded session for worker {session!r}")
    if dry_run or not confirm:
        get_output().result({"session": session, "sid": sid, "would": "restart", "dry_run": True})
        return
    outcome = route.runtime.restart(route.spec, record, wait=wait)
    if outcome.record is not None:
        manager_core.store(settings, routes, current()).remember_worker(session, outcome.record)
        sid = _session_of(route, dict(outcome.record)) or sid
    get_output().result(
        {
            "session": session,
            "sid": sid,
            "ok": outcome.ok,
            "steps": list(outcome.steps),
            "error": "" if outcome.ok else settings.texts.say(outcome.reason, route.runtime),
        }
    )
    if not outcome.ok:
        raise SystemExit(1)


def _restartable(route: Worker) -> bool:
    asked = getattr(route.runtime, "restartable", None)
    return bool(asked(route.spec)) if asked else True


@worker_app.command("doctor")
def worker_doctor(json_mode: JsonOption = False) -> None:
    """Say whether each worker is linked to another session. Changes nothing.

    Every worker runtime diagnoses its own. Exits 1 when anything is tainted.
    """
    json_after(json_mode)
    settings = cli_common.settings()
    runtimes = _runtimes(settings)
    if not runtimes:
        raise ConfigError(
            "no worker runtime is installed, so there is nothing to diagnose",
            detail="install a package with an `agent_sessions.workers` plugin; "
            "see `agent-sessions plugins`",
        )
    routes = _loaded(settings).routes
    reports = {
        key: runtime.doctor([r.spec for r in routes if r.runtime is runtime])
        for key, runtime in sorted(runtimes.items())
    }
    ok = all(bool(r.get("ok")) for r in reports.values())
    only = next(iter(reports.values())) if len(reports) == 1 else None
    get_output().result(only or {"ok": ok, "runtimes": reports})
    if not ok:
        # The runner calls the app with standalone_mode=False, where typer.Exit(1) only
        # becomes a return value nobody reads (measured: exit 0). SystemExit gets through.
        raise SystemExit(1)


# --- remote control ---------------------------------------------------------------------
@remote_app.command("check")
def remote_control_check(
    session: Annotated[
        list[str] | None,
        typer.Option(
            "--session", help="Session name to check (repeatable). Default: every route's worker."
        ),
    ] = None,
    every: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Check every live session instead of names. Sessions that cannot have Remote "
            "Control are listed, but never fail the check.",
        ),
    ] = False,
    json_mode: JsonOption = False,
) -> None:
    """Say, for each named session (or ``--all`` live ones), whether it is connected to
    Remote Control.

    Exits 1 when any session that can have it is missing or not connected, so it can gate
    a script. Changes nothing.
    """
    json_after(json_mode)
    settings = cli_common.settings()
    engine = next(
        (e for e in manager_core.registry(settings, current()).engines() if _has_remote(e)), None
    )
    if engine is None:
        raise ConfigError(
            "no installed engine has Remote Control",
            detail="install one whose plugin offers it; "
            "`agent-sessions plugins` lists what is installed",
        )
    names = None if every else session or [r.session for r in _loaded(settings).routes]
    if names is not None:
        names = list(dict.fromkeys(names))
        if not names:
            raise ValidationError("no session to check: pass --session, --all or a route")
    found: dict[str, Any] = engine.remote_status(names)  # type: ignore[attr-defined]
    get_output().result({"sessions": found["sessions"], "ok": found["ok"]})
    if not found["ok"]:
        raise SystemExit(1)


def _has_remote(engine: object) -> bool:
    return callable(getattr(engine, "remote_status", None))
