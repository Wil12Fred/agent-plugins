"""``mercadopago-sandbox`` — test cards, webhook signatures, payment lookup and refund."""

from __future__ import annotations

import time
from typing import Annotated, Any

import typer
from opscore.config import Config
from opscore.errors import AuthenticationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from mercadopago_sandbox import cards, config, operations, signature
from mercadopago_sandbox.client import Client

app = typer.Typer(
    name="mercadopago-sandbox",
    help="Mercado Pago test tooling. A write is refused until confirmed.",
    no_args_is_help=True,
)
payment_app = typer.Typer(help="Payments made in test mode.", no_args_is_help=True)
webhook_app = typer.Typer(help="Notification signatures. Calls nothing.", no_args_is_help=True)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(payment_app, name="payment")
app.add_typer(webhook_app, name="webhook")
app.add_typer(config_app, name="config")

DataId = Annotated[str, typer.Option("--data-id", help="data.id of the URL's query.")]
RequestId = Annotated[str, typer.Option("--request-id", help="The x-request-id header.")]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares, before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _config(options: dict[str, Any] | None = None) -> Config:
    found = config.load(options=options)
    for warning in found.warnings:
        get_output().warn(warning)
    return found


@app.command("cards")
def list_cards(
    site: Annotated[str | None, typer.Option("--site", help=" | ".join(cards.SITES))] = None,
) -> None:
    """The published test cards of a country."""
    get_output().table([c.row() for c in cards.of(_config({"site": site}).need("site"))])


@app.command("outcomes")
def list_outcomes() -> None:
    """The cardholder name that asks for each outcome."""
    get_output().table(cards.outcomes())


# --- payments -------------------------------------------------------------------
@payment_app.command("show")
def payment_show(payment: str) -> None:
    """One payment, without the person who paid."""
    found = Client(_config()).perform(operations.payment(payment))
    get_output().result(operations.view(found))


@payment_app.command("refunds")
def payment_refunds(payment: str) -> None:
    """The refunds of a payment."""
    found = Client(_config()).perform(operations.payment(payment))
    get_output().table(operations.refund_rows(found))


@payment_app.command("refund")
def payment_refund(
    payment: str,
    amount: Annotated[
        str | None, typer.Option("--amount", help="Part of it; all of it when not given.")
    ] = None,
    key: Annotated[
        str | None, typer.Option("--idempotency-key", help="Repeat with the same one.")
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show the request; send nothing.")
    ] = False,
    confirm: Annotated[bool, typer.Option("--confirm-prod-write", help="Really send it.")] = False,
) -> None:
    """Refund a payment the service says is a test one."""
    money = None if amount is None else operations.amount(amount)
    call = operations.refund(payment, money, operations.idempotency_key(key))
    found = _config()
    target = found["base_url"]
    intent = WriteIntent(call.what, target, Consequence.EXTERNAL)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"dry_run": True, "target": target, "request": call.view()})
        return
    used = call.headers["X-Idempotency-Key"]
    answer = operations.refund_view(Client(found).refund(payment, money, used))
    get_output().result({"dry_run": False, "idempotency_key": used, **answer})


# --- webhook --------------------------------------------------------------------
@webhook_app.command("verify")
def webhook_verify(
    header: Annotated[str, typer.Option("--signature", help="The x-signature header.")],
    data_id: DataId = "",
    request_id: RequestId = "",
    max_age: Annotated[
        float | None, typer.Option("--max-age", min=0, help="Seconds; unchecked when not given.")
    ] = None,
) -> None:
    """Whether a notification is signed with the configured secret (exit 3 when not)."""
    verdict = signature.verify(
        _config().need("webhook_secret"),
        header,
        data_id=data_id,
        request_id=request_id,
        max_age=max_age,
    )
    if not verdict.valid:
        raise AuthenticationError(f"invalid signature: {verdict.reason}")
    get_output().result({"valid": True})


@webhook_app.command("sign")
def webhook_sign(
    data_id: DataId = "",
    request_id: RequestId = "",
    ts: Annotated[str, typer.Option("--ts", help="Milliseconds; now when not given.")] = "",
) -> None:
    """The x-signature a notification would carry, to test your own receiver."""
    header = signature.sign(
        _config().need("webhook_secret"),
        data_id=data_id,
        request_id=request_id,
        ts=ts or str(time.time_ns() // 1_000_000),
    )
    get_output().result({"x-signature": header})


# --- config ---------------------------------------------------------------------
@config_app.command()
def show() -> None:
    """Every setting, its value and where it came from."""
    get_output().table(_config().show(), columns=["key", "value", "source", "deprecated"])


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
