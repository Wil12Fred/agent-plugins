"""``device-watch`` — the device an agent needs: its state, asking for it, a guarded screenshot."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.config import Config
from opscore.errors import ConfigError
from opscore.output import Output, get_output, set_output

from device_watch import config, runner, watchers
from device_watch.android import Android
from device_watch.notifiers import Command, DryRun, KdeConnect, Silent
from device_watch.ports import NEEDS, Need, Notifier, State

app = typer.Typer(
    name="device-watch",
    help="A physical device an agent needs: is it ready, ask its owner for it, watch it.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(config_app, name="config")


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="One JSON envelope on stdout; `watch`: JSON Lines.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares, before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _load(**options: Any) -> Config:
    found = config.load(options=options)
    for warning in found.warnings:
        get_output().warn(warning)
    return found


def _device(found: Config) -> Android:
    return Android(
        adb=runner.locate(found["adb"], "DEVICE_WATCH_ADB"),
        run=runner.run,
        serial=found["serial"],
        emulators=found["emulators"],
        mdns=found["mdns_connect"],
        timeout=found["adb_timeout_seconds"],
        shot_timeout=found["shot_timeout_seconds"],
    )


def _notifier(found: Config, *, required: bool) -> Notifier | None:
    """The configured notifier; ``required`` refuses an unset one, and a missing program."""
    kind = found["notifier"]
    chosen: Notifier
    if kind is None:
        if required:
            raise ConfigError(
                "notifier is not set: set DEVICE_WATCH_NOTIFIER",
                detail="kdeconnect, command, or none to wait without pushing",
            )
        return None
    if kind == "kdeconnect":
        program = found["kdeconnect"]
        if required:
            program = runner.locate(program, "DEVICE_WATCH_KDECONNECT")
        chosen = KdeConnect(program, runner.run, found["kde_device"])
    elif kind == "command":
        chosen = Command(found.need("notify_command"), runner.run)
    else:
        chosen = Silent()
    return DryRun(chosen) if found["dry_run"] else chosen


def _result(data: dict[str, Any], human: str) -> None:
    """The envelope under --json; otherwise plain lines. Rich would wrap them at the terminal
    width, and a monitor or a script reading one line per fact gets half a line."""
    out = get_output()
    if out.json_mode:
        out.result(data)
    else:
        print(human, flush=True)


def _line(state: State) -> str:
    if not state.notifier_kind:
        return state.summary()
    return f"{state.summary()}; {state.notifier_summary()}"


@app.command()
def status() -> None:
    """What is true now: adb, wireless debugging, screen, lock, notifier. Changes nothing."""
    found = _load()
    state = watchers.observe(_device(found), _notifier(found, required=False))
    _result(state.as_dict(), f"{state.summary()}\n{state.notifier_summary()}")


@app.command()
def need(
    what: Annotated[str, typer.Argument(help="adb: connected. screen: and on and unlocked.")],
    reason: Annotated[str, typer.Option("--reason", help="Why: the push says it.")] = "",
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run", help="Print the push; send nothing.")
    ] = None,
) -> None:
    """Return when WHAT is met. Otherwise push the reason once, remind, give up (exit 8)."""
    if what not in NEEDS:
        raise typer.BadParameter(f"expected one of {', '.join(NEEDS)}", param_hint="WHAT")
    if not reason.strip():
        raise typer.BadParameter("required: it is what the push says", param_hint="--reason")
    found = _load(dry_run=dry_run)
    device = _device(found)
    notifier = _notifier(found, required=True)
    assert notifier is not None
    out = get_output()

    def say(kind: str, text: str) -> None:
        if kind == "warn":
            out.warn(text)
        elif out.json_mode:
            if not out.quiet:
                print(text, file=sys.stderr, flush=True)
        else:
            print(text, flush=True)

    what_: Need = "adb" if what == "adb" else "screen"
    timing = watchers.Timing(
        found["poll_seconds"], found["remind_seconds"], found["timeout_seconds"]
    )
    result = watchers.need(
        device,
        notifier,
        what_,
        reason,
        prefix=found["prefix"],
        timing=timing,
        dry_run=found["dry_run"],
        say=say,
    )
    if out.json_mode:
        out.result(result)


@app.command()
def watch(
    count: Annotated[
        int, typer.Option("--count", min=0, help="Stop after this many lines; 0 never stops.")
    ] = 0,
) -> None:
    """One line per change of the state `status` shows, the first one at once. For a monitor."""
    found = _load()
    device = _device(found)
    notifier = _notifier(found, required=False)
    json_mode = get_output().json_mode
    ready_message = found["ready_message"]
    previous: State | None = None

    def emit(state: State) -> None:
        nonlocal previous
        became_ready = state.satisfies("adb") and (
            previous is None or not previous.satisfies("adb")
        )
        became_screen_ready = state.satisfies("screen") and (
            previous is None or not previous.satisfies("screen")
        )
        action = ready_message if ready_message and (became_ready or became_screen_ready) else None
        if json_mode:
            event: dict[str, Any] = {
                "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                **state.as_dict(),
            }
            if action:
                event["action"] = action
            line = json.dumps(event)
        else:
            line = f"{time.strftime('%H:%M:%S')} {_line(state)}"
        print(line, flush=True)
        if action and not json_mode:
            print(f"action: {action}", flush=True)
        previous = state

    watchers.watch(device, notifier, emit, poll=found["poll_seconds"], count=count)


@app.command()
def shot(
    file: Annotated[Path, typer.Argument(help="Where the PNG goes.", dir_okay=False)],
    package: Annotated[
        str | None, typer.Option("--package", help="The only app that may be in front.")
    ] = None,
) -> None:
    """A screenshot, only while PACKAGE is in front before and after the capture (else exit 5)."""
    found = _load(shot_package=package)
    chosen = found["shot_package"] or ""
    watchers.require_package(chosen)  # before adb is even located: exit 5, not 2
    written = watchers.shot(_device(found), chosen, file)
    _result({"file": str(written), "package": chosen}, str(written))


@config_app.command()
def show() -> None:
    """Every setting, its value and where it came from."""
    get_output().table(_load().show(), columns=["key", "value", "source", "deprecated"])


@config_app.command()
def example() -> None:
    """A commented configuration file."""
    out = get_output()
    text = config.PRODUCT.example()
    if out.json_mode:
        out.result({"example": text})
    else:
        typer.echo(text)


def main() -> None:
    from opscore.cli import run

    run(app)
