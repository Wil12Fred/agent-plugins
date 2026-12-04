"""What every command group shares: options, and the one place plugins and time come from."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from agent_sessions.core import Seams

DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: show what would run, change nothing.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually perform the action.")
]
JsonOption = Annotated[
    bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
]

seams: Seams = Seams()
"""Replaced by tests, so a command runs over fake plugins."""


def current() -> Seams:
    return seams


def json_after(json_mode: bool) -> None:
    """Honour ``--json`` given after the subcommand, as well as before it."""
    if json_mode:
        set_output(Output(json_mode=True, quiet=get_output().quiet))


def group(name: str, help_: str) -> typer.Typer:
    return typer.Typer(name=name, help=help_, no_args_is_help=True)


def permitted(
    consequence: Consequence,
    action: str,
    target: str,
    rehearsal: dict[str, Any],
    *,
    dry_run: bool,
    confirm: bool,
) -> bool:
    """The write guard, answering a rehearsal with its own envelope: a ``--dry-run`` that
    prints nothing is indistinguishable from a crash to a ``--json`` caller."""
    intent = WriteIntent(action=action, target=target, consequence=consequence)
    if check_write(intent, dry_run=dry_run, confirmed=confirm):
        return True
    get_output().result({**rehearsal, "would": intent.describe(), "dry_run": True})
    return False
