"""``agent-sessions items``: the ledger, and what a worker records in it."""

from __future__ import annotations

import os
from typing import Annotated

import typer
from opscore.errors import NotFoundError, ValidationError
from opscore.output import get_output

from agent_sessions import cli_common, core, items
from agent_sessions import settings as settings_mod
from agent_sessions.cli_common import JsonOption, json_after
from agent_sessions.items import ItemLedger

app = cli_common.group(
    "items", "The ledger: alerts and questions handed to a worker, and their status."
)
COLUMNS = ["key", "kind", "ticket", "status", "handler", "updated_at", "note"]
KeyArgument = Annotated[
    str, typer.Argument(help="CHANNEL:MESSAGE of the top-level message, or a link to it.")
]


def _open(raw: str = "") -> tuple[ItemLedger, str]:
    settings = settings_mod.load()
    ledger = core.ledger(settings)
    if not raw:
        return ledger, ""
    channels = core.registry(settings, cli_common.current()).channels()
    return ledger, items.parse_key(raw, ledger, [c.parse_link for c in channels])


@app.command("list")
def list_(
    status: Annotated[str | None, typer.Option("--status", help="Only this status.")] = None,
    kind: Annotated[str | None, typer.Option("--kind", help="alert | question.")] = None,
    json_mode: JsonOption = False,
) -> None:
    """List the ledger, oldest message first."""
    json_after(json_mode)
    if kind is not None and kind not in items.KINDS:
        raise ValidationError(f"unknown kind {kind!r}; expected one of {', '.join(items.KINDS)}")
    rows = [
        row
        for row in _open()[0].all()
        if (status is None or row.get("status") == status)
        and (kind is None or row.get("kind") == kind)
    ]
    get_output().table(rows, columns=COLUMNS, title="items")


@app.command("get")
def get(key: KeyArgument, json_mode: JsonOption = False) -> None:
    """Show one item, history included."""
    json_after(json_mode)
    ledger, parsed = _open(key)
    entry = ledger.get(parsed)
    if entry is None:
        raise NotFoundError(f"no item {parsed} in the ledger ({ledger.path})")
    get_output().result({"key": parsed, **entry})


@app.command("set")
def set_(
    key: KeyArgument,
    status: Annotated[str | None, typer.Option("--status", help="The item's new status.")] = None,
    note: Annotated[str | None, typer.Option("--note", help="Free text kept with it.")] = None,
    handler: Annotated[
        str | None, typer.Option("--handler", help="Id of the sub-agent handling the item.")
    ] = None,
    by: Annotated[str, typer.Option("--by", help="Who records it (history).")] = "",
    json_mode: JsonOption = False,
) -> None:
    """Record what happened to an item; appends to its history. Unknown keys are refused.

    A question takes ``in-progress``, ``done`` or ``skipped``; an alert takes any non-empty
    status. ``--handler`` names the sub-agent working the item, so replies in its thread are
    forwarded to it. Not guarded: it is how a worker keeps its own record, many times a day.
    """
    json_after(json_mode)
    if status is None and note is None and handler is None:
        raise ValidationError("nothing to set: pass --status, --note and/or --handler")
    ledger, parsed = _open(key)
    entry = ledger.get(parsed)
    if entry is None:
        raise NotFoundError(
            f"no item {parsed} in the ledger",
            detail=f"`items list` shows what is there ({ledger.path})",
        )
    value = None if status is None else items.validate_status(str(entry.get("kind") or ""), status)
    if handler is not None and not handler.strip():
        raise ValidationError("empty --handler")
    updated = ledger.set_status(
        parsed,
        value,
        note=note,
        handler=handler.strip() if handler else None,
        by=by or os.environ.get("USER", ""),
    )
    get_output().result(updated, human=f"{parsed} → {updated.get('status')}")
