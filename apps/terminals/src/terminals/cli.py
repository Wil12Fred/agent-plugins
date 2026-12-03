"""``terminals`` — find, type into, interrupt and open terminals."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import BridgeError, NotFoundError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

import terminals
from terminals import config, hosts

app = typer.Typer(
    name="terminals",
    help="Type into, interrupt or open the terminal that hosts a process.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(config_app, name="config")

Pid = Annotated[int, typer.Argument(min=1, help="A process running in the terminal.")]
DryRun = Annotated[bool, typer.Option("--dry-run", help="Say what would happen; do nothing.")]
Confirm = Annotated[bool, typer.Option("--confirm-prod-write", help="Really do it.")]


@app.callback()
def _root(
    ctx: typer.Context,
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
    host_names: Annotated[
        str | None, typer.Option("--hosts", help="Hosts to try, in order (comma separated).")
    ] = None,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))
    ctx.obj = {"hosts": host_names}
    _configure(ctx.obj)


def _configure(options: dict[str, Any]) -> None:
    """Resolve once per invocation, warning once, with the command line on top."""
    loaded: list[config.Settings] = []

    def provide() -> config.Settings:
        if not loaded:
            found = config.resolve(options=options)
            for warning in found.warnings:
                get_output().warn(warning)
            loaded.append(config.settings(found))
        return loaded[0]

    config.use(provide)


def _located(pid: int) -> tuple[hosts.Host, Any]:
    found = terminals.locate(pid)
    if found is None:
        raise NotFoundError(f"no terminal for pid {pid}", detail=terminals.no_route(pid))
    return found


@app.command("hosts")
def list_hosts() -> None:
    """Every kind of terminal: enabled, in what order, and usable here."""
    get_output().table(hosts.known())


@app.command()
def locate(pid: Pid) -> None:
    """Which terminal runs a process. Reads only."""
    host, target = _located(pid)
    route = host.describe(target)
    get_output().result(
        {"pid": pid, "host": host.name, "route": route}, human=f"{host.name}: {route}"
    )


@app.command()
def send(
    pid: Pid,
    text: Annotated[str, typer.Argument(help="Typed on one line, then Enter.")],
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Type a text and Enter into the terminal running a process."""
    if not text.strip():
        raise ValidationError("nothing to type: the text is empty")
    host, target = _located(pid)
    route = host.describe(target)
    intent = WriteIntent(f"type into pid {pid}", route, Consequence.SESSION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _done({"pid": pid, "dry_run": True, "route": route}, route)
        return
    ok, info = terminals.send(pid, text, hosts=(host,))
    if not ok:
        raise BridgeError(info)
    _done({"pid": pid, "dry_run": False, "route": info}, info)


@app.command()
def interrupt(pid: Pid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Press ESC in the terminal running a process."""
    host, target = _located(pid)
    route = host.describe(target)
    intent = WriteIntent(f"press ESC for pid {pid}", route, Consequence.SESSION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _done({"pid": pid, "dry_run": True, "route": route}, route)
        return
    ok, info = terminals.interrupt(pid, hosts=(host,))
    if not ok:
        raise BridgeError(info)
    _done({"pid": pid, "dry_run": False, "route": info}, info)


@app.command("open")
def open_(
    ctx: typer.Context,
    command: Annotated[str, typer.Argument(help="Shell command to run in it.")],
    cwd: Annotated[Path, typer.Option("--cwd", help="Directory it starts in.")],
    name: Annotated[str, typer.Option("--name", help="Tab name, where there is one.")] = "",
    open_in: Annotated[
        str | None, typer.Option("--in", help="Host to open it in; overrides `open_in`.")
    ] = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Run a command in a new visible terminal."""
    if not cwd.is_dir():
        raise ValidationError(f"--cwd {cwd}: not a directory")
    _configure({**ctx.obj, "open_in": open_in})
    where = config.current().open_in
    intent = WriteIntent(f"run {command!r}", f"a new terminal ({where})", Consequence.LOCAL_PROCESS)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _done({"dry_run": True, "open_in": where}, f"would open in {where}")
        return
    ok, info = terminals.open_terminal(command, cwd.resolve(), name=name or command[:20])
    if not ok:
        raise BridgeError(info)
    _done({"dry_run": False, "opened": info}, info)


@config_app.command()
def show(ctx: typer.Context) -> None:
    """Every setting, its value and where it came from."""
    found = config.resolve(options=ctx.obj)
    for warning in found.warnings:
        get_output().warn(warning)
    get_output().table(found.show(), columns=["key", "value", "source", "deprecated"])


@config_app.command()
def example() -> None:
    """A commented configuration file."""
    out = get_output()
    text = config.PRODUCT.example()
    if out.json_mode:
        out.result({"example": text})
    else:
        typer.echo(text)


def _done(data: dict[str, Any], human: str) -> None:
    get_output().result(data, human=human)


def main() -> None:
    from opscore.cli import run

    run(app)
