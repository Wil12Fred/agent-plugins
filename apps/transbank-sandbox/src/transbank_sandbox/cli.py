"""``transbank-sandbox`` — drive the integration environment."""

from __future__ import annotations

from typing import Annotated, Any
from urllib.parse import parse_qsl, urlsplit

import typer
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output
from opscore.rest import Call

from transbank_sandbox import cards, config, operations, results
from transbank_sandbox.client import Client, Family

app = typer.Typer(
    name="transbank-sandbox",
    help="Transbank's integration environment. A write is refused until confirmed.",
    no_args_is_help=True,
)
inscription_app = typer.Typer(help="Oneclick Mall: a customer's card.", no_args_is_help=True)
oneclick_app = typer.Typer(help="Oneclick Mall: charges.", no_args_is_help=True)
webpay_app = typer.Typer(help="Webpay Plus.", no_args_is_help=True)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(inscription_app, name="inscription")
app.add_typer(oneclick_app, name="oneclick")
app.add_typer(webpay_app, name="webpay")
app.add_typer(config_app, name="config")

DryRun = Annotated[bool, typer.Option("--dry-run", help="Show the request; send nothing.")]
Confirm = Annotated[bool, typer.Option("--confirm-prod-write", help="Really send it.")]
Currency = Annotated[str, typer.Option("--currency", help="CLP | USD")]
Username = Annotated[str, typer.Option("--username", help="The customer's id in your shop.")]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares, before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _send(call: Call, family: Family) -> Any:
    found = config.load()
    for warning in found.warnings:
        get_output().warn(warning)
    return Client(found).perform(call, family)


def _write(call: Call, family: Family, dry_run: bool, confirm: bool) -> Any | None:
    """Refused unconfirmed; ``--dry-run`` shows the request, sends nothing, answers ``None``."""
    target = config.load()["base_url"]
    intent = WriteIntent(call.what, target, Consequence.EXTERNAL)
    if check_write(intent, dry_run=dry_run, confirmed=confirm):
        return _send(call, family)
    get_output().result({"dry_run": True, "target": target, "request": call.view()})
    return None


def _done(data: dict[str, Any] | None) -> None:
    if data is not None:
        get_output().result({"dry_run": False, **data})


def _form(found: Any, url_key: str, field: str) -> dict[str, Any]:
    """Where the browser goes next. An answer may name a host; whether it is integration is told."""
    data = dict(found) if isinstance(found, dict) else {}
    url = str(data.get(url_key) or "")
    good = urlsplit(url).hostname == config.INTEGRATION
    if not good:
        get_output().warn("the form is not on the integration host: do not open it")
    form = {"method": "POST", "action": url, "field": field, "value": data.get("token")}
    return {"form": form, "integration": good}


@app.command("cards")
def list_cards() -> None:
    """The published test cards and what each does."""
    get_output().table([c.row() for c in cards.CARDS])


@app.command("authentication")
def authentication() -> None:
    """What to type in the bank's test form."""
    get_output().result(cards.AUTHENTICATION)


# --- inscription ----------------------------------------------------------------
@inscription_app.command("start")
def inscription_start(
    username: Username,
    email: Annotated[str, typer.Option("--email")],
    response_url: Annotated[str, typer.Option("--response-url")],
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Start an inscription and say where the browser goes."""
    call = operations.start(username, email, response_url)
    found = _write(call, "oneclick", dry_run, confirm)
    _done(None if found is None else _form(found, "url_webpay", "TBK_TOKEN"))


@inscription_app.command("returned")
def inscription_returned(
    query: Annotated[str, typer.Argument(help="The parameters of the return, as a query string.")],
) -> None:
    """What a browser's return means. Calls nothing."""
    get_output().result(results.returned(dict(parse_qsl(query.lstrip("?")))))


@inscription_app.command("finish")
def inscription_finish(
    token: str,
    reveal: Annotated[bool, typer.Option("--reveal", help="Show the tbk_user.")] = False,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Finish an inscription. Transbank drops it 60 seconds after the return."""
    found = _write(operations.finish(token), "oneclick", dry_run, confirm)
    _done(None if found is None else results.inscription(found, reveal=reveal))


@inscription_app.command("delete")
def inscription_delete(
    username: Username, dry_run: DryRun = False, confirm: Confirm = False
) -> None:
    """Delete the configured tbk_user."""
    call = operations.delete(config.load().need("tbk_user"), username)
    found = _write(call, "oneclick", dry_run, confirm)
    _done(None if found is None else {"deleted": True})


# --- oneclick -------------------------------------------------------------------
@oneclick_app.command("authorize")
def oneclick_authorize(
    buy_order: str,
    username: Username,
    detail: Annotated[
        list[str], typer.Option("--detail", help="STORE:BUY_ORDER:AMOUNT[:INSTALLMENTS]; repeat.")
    ],
    currency: Currency = "CLP",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Charge the configured tbk_user. After a timeout, ask `status` before repeating."""
    details = [operations.Detail.parse(d, currency) for d in detail]
    user = config.load().need("tbk_user")
    call = operations.authorize(username, user, buy_order, details)
    found = _write(call, "oneclick", dry_run, confirm)
    _done(None if found is None else results.oneclick(found))


@oneclick_app.command("status")
def oneclick_status(buy_order: str) -> None:
    """The state of a charge, by its parent buy order."""
    get_output().result(results.oneclick(_send(operations.status(buy_order), "oneclick")))


@oneclick_app.command("refund")
def oneclick_refund(
    buy_order: str,
    store: Annotated[str, typer.Option("--store", help="The store's commerce code.")],
    detail_order: Annotated[str, typer.Option("--detail-order", help="The store's buy order.")],
    amount: Annotated[str, typer.Option("--amount")],
    currency: Currency = "CLP",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Reverse or nullify one store's charge; `type` in the answer says which happened."""
    value = operations.amount(amount, currency)
    call = operations.refund(buy_order, store, detail_order, value)
    found = _write(call, "oneclick", dry_run, confirm)
    _done(None if found is None else results.refund(found))


# --- webpay ---------------------------------------------------------------------
@webpay_app.command("create")
def webpay_create(
    buy_order: str,
    amount: Annotated[str, typer.Option("--amount")],
    session: Annotated[str, typer.Option("--session")],
    return_url: Annotated[str, typer.Option("--return-url")],
    currency: Currency = "CLP",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Create a transaction and say where the browser goes."""
    value = operations.amount(amount, currency)
    call = operations.create(buy_order, session, value, return_url)
    found = _write(call, "webpay", dry_run, confirm)
    _done(None if found is None else _form(found, "url", "token_ws"))


@webpay_app.command("commit")
def webpay_commit(token: str, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Confirm a transaction after the browser returned."""
    found = _write(operations.commit(token), "webpay", dry_run, confirm)
    _done(None if found is None else results.webpay(found))


@webpay_app.command("status")
def webpay_status(token: str) -> None:
    """The state of a transaction."""
    get_output().result(results.webpay(_send(operations.webpay_status(token), "webpay")))


@webpay_app.command("refund")
def webpay_refund(
    token: str,
    amount: Annotated[str, typer.Option("--amount")],
    currency: Currency = "CLP",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Reverse or nullify a transaction; `type` in the answer says which happened."""
    call = operations.webpay_refund(token, operations.amount(amount, currency))
    found = _write(call, "webpay", dry_run, confirm)
    _done(None if found is None else results.refund(found))


# --- config ---------------------------------------------------------------------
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
