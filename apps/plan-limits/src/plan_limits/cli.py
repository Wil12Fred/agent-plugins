"""``plan-limits``: how much of each plan limit Claude Code and Codex have used.

``list`` gives every window known; ``sensor claude.week`` gives one number alone, the shape a
system monitor's command sensor reads. A window never read, or one that has reset since, prints
nothing and exits 4: a sensor shows it as unknown rather than as 0, which would read as "all of it
left".
"""

from __future__ import annotations

import time
from typing import Annotated

import typer
from opscore.errors import NotFoundError, ValidationError
from opscore.output import get_output

from plan_limits import limits

app = typer.Typer(
    name="plan-limits",
    help="How much of each plan limit Claude Code and Codex have used, as last seen.",
    no_args_is_help=True,
)


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


def _age(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes} min" if minutes < 120 else f"{minutes // 60} h"


@app.command("list")
def list_() -> None:
    """Every window known: its percent used, when it resets, and how old the reading is."""
    now = time.time()
    found = limits.everything(now=now)
    lines = [
        f"{one.sensor:<12} "
        + (f"{one.percent:5.1f}%" if one.percent is not None else " reset")
        + f"   read {_age(now - one.at)} ago"
        for one in found
    ]
    get_output().result(
        [one.shown() for one in found],
        human="\n".join(lines)
        or "No limits read yet: a Claude Code or Codex session has to answer once.",
    )


@app.command("sensor")
def sensor(
    name: Annotated[str, typer.Argument(help=f"One of {', '.join(limits.SENSORS)}.")],
) -> None:
    """One window's percent used, the number alone."""
    if name not in limits.SENSORS:
        raise ValidationError(f"no sensor {name!r}: one of {', '.join(limits.SENSORS)}")
    found = next((one for one in limits.everything() if one.sensor == name), None)
    if found is None:
        raise NotFoundError(f"{name}: not read yet; a session of it has to answer once")
    if found.percent is None:
        raise NotFoundError(f"{name}: the window has reset since it was read")
    get_output().result(found.shown(), human=f"{found.percent:g}")


def main() -> None:
    """Console-script entry point: the shared runner renders errors as one envelope."""
    from opscore.cli import run

    run(app)
