"""``app-channel``: serve the keyed profiles, list their sessions, show the configuration."""

from __future__ import annotations

import threading
from typing import Annotated, Any

import typer
from agent_sessions import core
from agent_sessions import routes as routes_mod
from agent_sessions import settings as settings_mod
from opscore.config import Config
from opscore.errors import ConfigError
from opscore.output import Output, get_output, set_output

from app_channel import config
from app_channel.lifecycle import Channel

app = typer.Typer(
    name="app-channel",
    help="An application's end users as a channel: one keyed session per user, over HTTP.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(config_app, name="config")


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _config(**options: Any) -> Config:
    found = config.load({k: v for k, v in options.items() if v is not None})
    for warning in found.warnings:
        get_output().warn(warning)
    return found


def _channel(found: Config) -> Channel:
    """The keyed profiles of the session manager's routes file, each with its pool."""
    settings = settings_mod.load()
    loaded = routes_mod.load(settings, core.registry(settings).workers())
    for warning in loaded.warnings:
        get_output().warn(warning)
    channel = Channel.build(loaded.profiles, found["state_dir"], only=tuple(found["profiles"]))
    if not channel.pools:
        raise ConfigError(
            f"no keyed profile in {loaded.source or 'the routes file'}",
            detail="declare [profile.<name>] with keyed = true (`app-channel config example`)",
        )
    return channel


@app.command()
def serve(
    port: Annotated[int | None, typer.Option("--port", help="Port; required.")] = None,
    profile: Annotated[
        list[str] | None, typer.Option("--profile", help="Serve only this keyed profile.")
    ] = None,
) -> None:
    """Serve until stopped. Refuses without a port, without a key, and off loopback."""
    from app_channel.server import ChannelServer, sweeper

    found = _config(port=port, profiles=",".join(profile) if profile else None)
    bound = config.require_port(found)
    key = config.require_key(found)
    address = config.require_loopback(found)
    channel = _channel(found)
    server = ChannelServer((address, bound), channel, key, found["ping_seconds"])
    stop = threading.Event()
    sweeper(channel, found["sweep_seconds"], stop)
    get_output().info(
        f"app-channel on http://{address}:{bound} — keyed profiles: {', '.join(channel.pools)}"
    )
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()


@app.command()
def sessions(
    profile: Annotated[str, typer.Argument(help="A keyed profile.")],
) -> None:
    """Every key of a keyed profile: its state and times (the timers are applied first)."""
    found = _config()
    rows = _channel(found).pool(profile).rows()
    out = get_output()
    if out.json_mode:
        out.result({"profile": profile, "sessions": rows})
    else:
        out.table(rows)


@config_app.command("show")
def config_show() -> None:
    """Every value in use and where it came from."""
    get_output().table(_config().show())


@config_app.command("example")
def config_example() -> None:
    """A commented template, and what a keyed profile looks like."""
    typer.echo(config.example())


def main() -> None:
    from opscore.cli import run

    run(app)
