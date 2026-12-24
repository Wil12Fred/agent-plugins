"""``totalpass`` — read and change what a place publishes."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore import rest
from opscore.errors import ValidationError
from opscore.guard import PRODUCTION_FLAG, Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output
from opscore.rest import Call

from totalpass import config, operations, payloads, webhooks
from totalpass.client import Api, Client, without_people
from totalpass.summary import summarise

app = typer.Typer(
    name="totalpass", help="The TotalPass partner API. A write is a dry run until confirmed.",
    no_args_is_help=True,
)  # fmt: skip


def _group(name: str, text: str) -> typer.Typer:
    found = typer.Typer(help=text, no_args_is_help=True)
    app.add_typer(found, name=name)
    return found


auth_app = _group("auth", "The token.")
events_app = _group("events", "Classes, recurring or not.")
occurrences_app = _group("occurrences", "One day of a class.")
slots_app = _group("slots", "Reservations.")
plans_app = _group("plans", "The place's plans.")
place_app = _group("place", "The place's configuration.")
hooks_app = _group("webhooks", "Booking webhook, and reading notifications.")
checkin_app = _group("checkin-webhooks", "Check-in webhooks (another API, another host).")
config_app = _group("config", "What is configured, and from where.")

Body = Annotated[str, typer.Option("--file", help="JSON file with the body, or - for stdin.")]
DryRun = Annotated[bool, typer.Option("--dry-run", help="Show the request; send nothing.")]
Confirm = Annotated[bool, typer.Option("--confirm-prod-write", help="Really send it.")]
People = Annotated[bool, typer.Option("--personal-data", help="Show names, emails, documents.")]


@app.callback()
def _root(
    ctx: typer.Context,
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
    production: Annotated[
        bool, typer.Option(PRODUCTION_FLAG, help="Allow a configured production host.")
    ] = False,
) -> None:
    """Options every command shares, before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))
    ctx.obj = production


def client(ctx: typer.Context) -> Client:
    found = config.load()
    for warning in found.warnings:
        get_output().warn(warning)
    return Client.load(found, production_confirmed=bool(ctx.find_root().obj))


def _read(ctx: typer.Context, call: Call, api: Api = "booking") -> Any:
    return client(ctx).perform(call, api)


def _write(
    ctx: typer.Context, call: Call, dry_run: bool, confirm: bool, api: Api = "booking"
) -> None:
    """Refused without ``--confirm-prod-write``; ``--dry-run`` shows the request, sends nothing."""
    target = config.load()[f"{api}_url"]
    intent = WriteIntent(call.what, target, Consequence.EXTERNAL)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"dry_run": True, "target": target, "request": call.view()})
        return
    found = without_people(_read(ctx, call, api))
    get_output().result({"dry_run": False, "target": target, "answer": found})


def _json(source: str) -> Any:
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
        return rest.loads(text)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"--file {source}: {type(exc).__name__}") from None


# --- auth -------------------------------------------------------------------
@auth_app.command()
def login(
    ctx: typer.Context,
    checkin: Annotated[bool, typer.Option("--checkin", help="The check-in API.")] = False,
) -> None:
    """Get a token if there is none. Never prints it."""
    api: Api = "checkin" if checkin else "booking"
    get_output().result({"api": api, "logged_in": True, "cached": client(ctx).login(api)})


@auth_app.command()
def forget(ctx: typer.Context) -> None:
    """Drop this place's cached tokens."""
    client(ctx).forget()
    get_output().result({"forgotten": True})


# --- events -----------------------------------------------------------------
@events_app.command("list")
def events_list(ctx: typer.Context) -> None:
    """Every event of the place, with its occurrences."""
    get_output().result(_read(ctx, operations.events()))


@events_app.command("summarise")
def events_summarise(
    ctx: typer.Context,
    file: Annotated[
        str | None, typer.Option("--file", help="A saved answer (or -) instead of asking.")
    ] = None,
) -> None:
    """Counts by status, slots and dates."""
    payload = _json(file) if file else _read(ctx, operations.events())
    get_output().result(summarise(payload))


@events_app.command("create")
def events_create(
    ctx: typer.Context, file: Body, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Create a recurring event."""
    _write(ctx, operations.create_event(_json(file)), dry_run, confirm)


@events_app.command("update")
def events_update(
    ctx: typer.Context,
    event: Annotated[int, typer.Argument(min=0)],
    file: Body,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Rewrite an event and all of its occurrences. Slots can only grow."""
    _write(ctx, operations.update_event(event, _json(file)), dry_run, confirm)


@events_app.command("delete")
def events_delete(
    ctx: typer.Context, event: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Delete an event."""
    _write(ctx, operations.delete_event(event), dry_run, confirm)


# --- occurrences ------------------------------------------------------------
@occurrences_app.command("show")
def occurrences_show(ctx: typer.Context, uuid: str) -> None:
    """One occurrence."""
    get_output().result(_read(ctx, operations.occurrence(uuid)))


@occurrences_app.command("create")
def occurrences_create(
    ctx: typer.Context, file: Body, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Create a class that happens once."""
    _write(ctx, operations.create_occurrence(_json(file)), dry_run, confirm)


@occurrences_app.command("update")
def occurrences_update(
    ctx: typer.Context, uuid: str, file: Body, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Change one occurrence."""
    _write(ctx, operations.update_occurrence(uuid, _json(file)), dry_run, confirm)


@occurrences_app.command("capacity")
def occurrences_capacity(
    ctx: typer.Context,
    uuid: str,
    slots: Annotated[int | None, typer.Option("--slots", min=0)] = None,
    position: Annotated[
        list[str] | None, typer.Option("--position", help="Seat position; repeat.")
    ] = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Change the number of slots. Never below the reservations made."""
    _write(ctx, operations.set_capacity(uuid, slots, position), dry_run, confirm)


@occurrences_app.command("status")
def occurrences_status(
    ctx: typer.Context,
    status: Annotated[str, typer.Argument(help=" | ".join(payloads.STATUSES))],
    uuids: Annotated[list[str], typer.Argument(help=f"Up to {payloads.BATCH}.")],
    accept: Annotated[
        bool, typer.Option("--accept-deleted-reservations", help="INACTIVE deletes them.")
    ] = False,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Show, hide or deactivate occurrences."""
    call = operations.set_status(uuids, status, accept_deleted=accept)
    _write(ctx, call, dry_run, confirm)


@occurrences_app.command("delete")
def occurrences_delete(
    ctx: typer.Context, uuid: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Delete one occurrence."""
    _write(ctx, operations.delete_occurrence(uuid), dry_run, confirm)


# --- slots ------------------------------------------------------------------
@slots_app.command("list")
def slots_list(
    ctx: typer.Context,
    slot: Annotated[str, typer.Option("--id", help="One slot; the rest is ignored.")] = "",
    user: Annotated[str, typer.Option("--user")] = "",
    occurrence: Annotated[str, typer.Option("--occurrence")] = "",
    start: Annotated[str, typer.Option("--from", help="YYYY-MM-DD, with --to.")] = "",
    end: Annotated[str, typer.Option("--to", help="YYYY-MM-DD, 30 days at most.")] = "",
    people: People = False,
) -> None:
    """Reservations. With no dates the service answers the next 6 days only."""
    call = operations.slots(slot=slot, user=user, occurrence=occurrence, start=start, end=end)
    found = _read(ctx, call)
    get_output().result(found if people else without_people(found))


@slots_app.command("cancel")
def slots_cancel(
    ctx: typer.Context, slot: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Cancel a reservation."""
    _write(ctx, operations.cancel_slot(slot), dry_run, confirm)


@slots_app.command("confirm")
def slots_confirm(
    ctx: typer.Context, slot: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Confirm a reservation (within 5 minutes of it, where confirmation is on)."""
    _write(ctx, operations.confirm_slot(slot, "confirmed"), dry_run, confirm)


@slots_app.command("deny")
def slots_deny(
    ctx: typer.Context,
    slot: str,
    reason: Annotated[str, typer.Option("--reason", help=" | ".join(payloads.REASONS))] = "",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Deny a reservation: the person sees it as cancelled."""
    _write(ctx, operations.confirm_slot(slot, "denied", reason), dry_run, confirm)


# --- plans and place ----------------------------------------------------------
@plans_app.command("list")
def plans_list(
    ctx: typer.Context, plan: Annotated[str, typer.Option("--code", help="One plan's code.")] = ""
) -> None:
    """The place's active plans."""
    get_output().result(_read(ctx, operations.plans(plan)))


@place_app.command("slot-confirmation")
def place_slot_confirmation(
    ctx: typer.Context,
    state: Annotated[str, typer.Argument(help="on | off")],
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Whether every reservation waits for a confirmation."""
    payloads.one_of(("on", "off"))("state", state)
    _write(ctx, operations.slot_confirmation(state == "on"), dry_run, confirm)


# --- webhooks -----------------------------------------------------------------
@hooks_app.command("get")
def hooks_get(ctx: typer.Context) -> None:
    """The registered booking URL."""
    get_output().result(_read(ctx, operations.webhook()))


@hooks_app.command("subscribe")
def hooks_subscribe(
    ctx: typer.Context, url: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Set the booking URL."""
    _write(ctx, operations.subscribe(url), dry_run, confirm)


@hooks_app.command("delete")
def hooks_delete(ctx: typer.Context, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Remove the booking URL."""
    _write(ctx, operations.unsubscribe(), dry_run, confirm)


@hooks_app.command("read")
def hooks_read(file: Body) -> None:
    """What a received notification says, without the person in it."""
    get_output().result(webhooks.read(_json(file)))


@checkin_app.command("list")
def checkin_list(ctx: typer.Context) -> None:
    """The registered check-in URLs."""
    get_output().result(_read(ctx, operations.checkin_webhooks(), "checkin"))


@checkin_app.command("create")
def checkin_create(
    ctx: typer.Context, url: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Register a check-in URL."""
    _write(ctx, operations.create_checkin_webhook(url), dry_run, confirm, "checkin")


@checkin_app.command("update")
def checkin_update(
    ctx: typer.Context, url: str, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Change the check-in URL."""
    _write(ctx, operations.update_checkin_webhook(url), dry_run, confirm, "checkin")


@checkin_app.command("delete")
def checkin_delete(ctx: typer.Context, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Remove the check-in URL."""
    _write(ctx, operations.delete_checkin_webhook(), dry_run, confirm, "checkin")


# --- config -------------------------------------------------------------------
@config_app.command()
def show() -> None:
    """Every setting, its value and where it came from."""
    found = config.load()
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


def main() -> None:
    from opscore.cli import run

    run(app)
