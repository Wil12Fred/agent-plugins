"""``agent-sessions`` — channels, engines and workers, joined by routes, a queue and a ledger."""

from __future__ import annotations

import logging
from typing import Annotated, Any

import typer
from opscore.guard import Consequence
from opscore.output import Output, get_output, set_output

from agent_sessions import (
    cli_common,
    cli_items,
    cli_routes,
    cli_sessions,
    core,
    service,
)
from agent_sessions import settings as settings_mod
from agent_sessions.cli_common import ConfirmOption, DryRunOption, permitted
from agent_sessions.ports import Engine
from agent_sessions.settings import PRODUCT

app = typer.Typer(
    name="agent-sessions",
    help="Conversation channels, agent engines and worker sessions behind one session manager.",
    no_args_is_help=True,
)
config_app = cli_common.group("config", "Configuration: what is in use, and a template.")
for each in (
    cli_sessions.app,
    cli_items.app,
    cli_routes.routes_app,
    cli_routes.workers_app,
    config_app,
):
    app.add_typer(each)
app.add_typer(cli_routes.workers_app, name="worker", hidden=True)


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


@app.command("plugins")
def plugins() -> None:
    """Every plugin found, by group, and why one is not in use. Works with none installed."""
    found = core.registry(settings_mod.load(), cli_common.current()).all()
    get_output().table([f.as_dict() for f in found], title="plugins")


def _engine_row(engine: Engine) -> dict[str, Any]:
    return {
        "key": engine.key,
        "label": engine.label,
        "order": engine.order,
        "wake_word": engine.wake_word or None,
        "healthy": engine.healthy(),
        "requirements": engine.requirements(),
    }


@app.command("engines")
def engines() -> None:
    """Every installed engine, whether it answers and what it needs."""
    found = core.registry(settings_mod.load(), cli_common.current()).engines()
    get_output().table([_engine_row(e) for e in found], title="engines")


@app.command("models")
def models(
    engine: Annotated[
        list[str] | None, typer.Option("--engine", help="Only this engine's (repeatable).")
    ] = None,
    profile: Annotated[
        str, typer.Option("--profile", help="Only what this keyed profile offers.")
    ] = "",
    json_mode: cli_common.JsonOption = False,
) -> None:
    """The models the engines discover now, numbered, as ``engine:model`` ids.

    With ``--profile``: those a keyed profile of the routes file offers (its ``allow``, its
    ``[[models]]`` and its ``default``), the default marked. A number is this listing's only.
    """
    from opscore.errors import ConfigError

    from agent_sessions import catalog
    from agent_sessions import routes as routes_mod

    cli_common.json_after(json_mode)
    settings = settings_mod.load()
    workers = core.registry(settings, cli_common.current()).workers()
    columns = ["number", "id", "label", "available", "reason"]
    if not profile:
        rows = catalog.engine_models(workers, tuple(engine or ()))
        get_output().table(rows, columns=columns, title="models")
        return
    loaded = routes_mod.load(settings, workers).profiles.get(profile)
    if loaded is None or loaded.keyed is None:
        raise ConfigError(
            f"no keyed profile {profile!r} in the routes file",
            detail="`agent-sessions routes check` lists the profiles",
        )
    rows, default = catalog.profile_models(loaded)
    rows = [
        {**r, "default": r["id"] == default} for r in rows if not engine or r["engine"] in engine
    ]
    get_output().table(rows, columns=[*columns, "default"], title=f"models of {profile}")


@app.command("health")
def health() -> None:
    """Probe every installed engine and report the programs each one needs."""
    settings = settings_mod.load()
    sessions = core.sessions_only(settings, cli_common.current())
    rows = [{"engine": e.key, **r} for e in sessions.engines() for r in e.requirements()]
    usable = [e.key for e in sessions.engines() if not service.blocked(e)]
    get_output().result({**sessions.health(), "requirements": rows, "can_start": bool(usable)})


@app.command("serve")
def serve(
    log_level: Annotated[
        str, typer.Option("--log-level", help="DEBUG | INFO | WARNING | ERROR.")
    ] = "INFO",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Serve every enabled channel until interrupted (long-running service).

    Starting the service IS the authorisation: individual dispatches are not re-confirmed, so
    the confirmation is required here, once. ``--dry-run`` checks everything and stops before
    connecting. It refuses to start when something required is missing, naming all of it.
    """
    # Before the routes are read: with nothing installed, that is what to say.
    service.check_plugins(core.registry(settings_mod.load(), cli_common.current()))
    built = core.build(seams=cli_common.current())
    warnings = service.check(built)
    channels = [c.key for c in built.registry.channels()]
    if not permitted(
        Consequence.EXTERNAL,
        "serve the channels, dispatching every message to a session",
        ", ".join(channels),
        {"channels": channels, "would_serve": True, "warnings": warnings},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    logging.basicConfig(level=getattr(logging, log_level.upper(), logging.INFO))
    get_output().info("serving (Ctrl-C to stop)")
    service.serve(built)


@app.command("mcp")
def mcp() -> None:
    """Serve the item tools (item_get, item_set) over MCP stdio, for the session handed an item.

    Needs the ``mcp`` extra. ``mcp-hub`` serves the same tools at ``/items/mcp``.
    """
    from agent_sessions import mcp_server

    mcp_server.serve()


@config_app.command("show")
def config_show() -> None:
    """Every value in use and where it came from."""
    settings = settings_mod.load()
    for warning in settings.warnings:
        get_output().warn(warning)
    get_output().table(settings.show(), columns=["key", "value", "source", "deprecated"])


@config_app.command("example")
def config_example() -> None:
    """A commented configuration template."""
    text = PRODUCT.example()
    if get_output().json_mode:
        get_output().result({"example": text})
        return
    typer.echo(text)


def main() -> None:
    """Console-script entry point. See :mod:`opscore.cli`."""
    from opscore.cli import run

    run(app)
