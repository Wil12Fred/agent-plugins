"""Only test payments, only with a test token, exact to the cent. Answers are hand-written."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from opscore.cli import run
from opscore.config import Config, Value
from opscore.errors import ApiError, ConfigError, GuardError, UpstreamTimeoutError, ValidationError
from opscore.output import Output, set_output
from opscore.rest import NoAnswer, Request, Response

from mercadopago_sandbox import cards, cli, config, operations
from mercadopago_sandbox.client import Client

TOKEN = "TEST-token-of-a-test"  # namegate: allow
KEY = "key-of-a-test"
PAYMENT = {
    "id": 1,
    "status": "approved",
    "status_detail": "accredited",
    "live_mode": False,
    "transaction_amount": "24.50",
    "transaction_amount_refunded": 4.5,
    "payer": {"email": "person@example.com"},
    "card": {"last_four_digits": "0604"},
}


class Service:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.seen: list[Request] = []

    def __call__(self, request: Request) -> Response:
        self.seen.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return (
            answer if isinstance(answer, Response) else Response(200, json.dumps(answer).encode())
        )


def client(service: Service) -> Client:
    found = config.load(environ={"MERCADOPAGO_SANDBOX_ACCESS_TOKEN": TOKEN})
    return Client(found, service, lambda _: None)


@pytest.mark.parametrize("bad", ["APP_USR-1", "TEST-", "test-1", "XTEST-1", "Bearer TEST-1", " "])
def test_only_a_test_token_is_configured(bad: str) -> None:
    """Rule: and the refusal does not repeat it. Control: a TEST- one."""
    if bad.strip():
        with pytest.raises(ConfigError) as found:
            config.load(environ={"MERCADOPAGO_SANDBOX_ACCESS_TOKEN": bad})
        assert bad not in str(found.value)
    with pytest.raises(ValueError):
        config.test_token(bad)
    assert config.test_token(TOKEN) == TOKEN


def test_a_settings_object_built_by_hand_does_not_get_around_it() -> None:
    service = Service(PAYMENT)
    one = client(service)
    values = {**one.settings.values, "access_token": Value("APP_USR-1", "here")}
    one.settings = Config("x", values, one.settings.settings)
    with pytest.raises(GuardError):
        one.perform(operations.payment("1"))
    assert service.seen == []


def test_an_unset_token_is_named() -> None:
    with pytest.raises(ConfigError, match="MERCADOPAGO_SANDBOX_ACCESS_TOKEN"):
        Client(config.load(environ={}), Service()).perform(operations.payment("1"))


@pytest.mark.parametrize("bad", ["https://example.com", "http://api.mercadopago.com"])
def test_another_host_is_refused(bad: str) -> None:
    with pytest.raises(ConfigError):
        config.load(environ={"MERCADOPAGO_SANDBOX_BASE_URL": bad})


@pytest.mark.parametrize("live", [True, None, "false", 0])
def test_a_payment_that_is_not_surely_a_test_is_not_refunded(live: Any) -> None:
    """Rule: absent is not false. Control: false is refunded."""
    service = Service({**PAYMENT, "live_mode": live})
    with pytest.raises(GuardError, match="live_mode"):
        client(service).refund("1", None, KEY)
    assert [r.method for r in service.seen] == ["GET"]
    service = Service({k: v for k, v in PAYMENT.items() if k != "live_mode"})
    with pytest.raises(GuardError):
        client(service).refund("1", None, KEY)
    service = Service(PAYMENT, {"id": 9, "status": "approved"})
    assert client(service).refund("1", None, KEY)["id"] == 9
    assert [r.method for r in service.seen] == ["GET", "POST"]


def test_a_refund_sends_the_key_and_the_exact_amount() -> None:
    service = Service(PAYMENT, {})
    client(service).refund("1", Decimal("19.90"), KEY)
    sent = service.seen[1]
    assert sent.content == b'{"amount": 19.90}' and sent.headers["X-Idempotency-Key"] == KEY
    assert sent.url.endswith("/v1/payments/1/refunds")


def test_more_than_what_is_left_is_refused() -> None:
    """Rule: refunded money counts. Control: exactly what is left goes."""
    client(Service(PAYMENT, {})).refund("1", Decimal("20.00"), KEY)
    with pytest.raises(ValidationError):
        client(Service(PAYMENT)).refund("1", Decimal("20.01"), KEY)
    with pytest.raises(ApiError):
        client(Service({"live_mode": False})).refund("1", Decimal("1"), KEY)


def test_a_refund_is_never_repeated_and_names_its_key() -> None:
    service = Service(PAYMENT, NoAnswer("ReadTimeout"))
    with pytest.raises(UpstreamTimeoutError, match=KEY):
        client(service).refund("1", None, KEY)
    assert len(service.seen) == 2


@pytest.mark.parametrize("bad", ["0", "-1", "1.234", "1e3", "1,5", "", "٣", 1.5, 1, "NaN"])
def test_an_amount_that_is_not_exact_money_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        operations.amount(bad)
    assert operations.amount("1.50") == operations.amount(Decimal("1.50")) == Decimal("1.5")


@pytest.mark.parametrize("bad", ["", "1/refunds", "../x", "a", "1?x"])
def test_a_payment_id_is_digits(bad: str) -> None:
    with pytest.raises(ValidationError):
        operations.payment(bad)


def test_the_token_is_not_in_an_error() -> None:
    with pytest.raises(ApiError) as found:
        client(Service(Response(400, f"{TOKEN} why".encode()))).perform(operations.payment("1"))
    assert TOKEN not in str(found.value.as_dict()) and "why" in str(found.value.as_dict())


def test_a_payment_is_shown_without_the_payer() -> None:
    shown = operations.view(PAYMENT)
    assert shown["status"] == "approved"
    assert "payer" not in shown and "card" not in shown


def test_refunds_are_read_from_the_payment_and_absent_is_not_none() -> None:
    one = {"id": 1, "status": "approved", "source": ["a person"]}
    assert operations.refund_rows({"refunds": [one]}) == [
        {"id": 1, "status": "approved", "approved": True}
    ]
    assert len(operations.refund_rows({"refunds": [one, {**one, "status": "in_process"}]})) == 2
    assert operations.refund_rows({"refunds": []}) == []
    for absent in ({}, {"refunds": None}, []):
        with pytest.raises(ApiError):
            operations.refund_rows(absent)


def test_listing_refunds_asks_only_for_the_payment(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: `payment refunds` never calls the refunds address, which refuses a GET."""
    service.answers = [{**PAYMENT, "refunds": []}]
    assert call(capsys, "payment", "refunds", "1")[0] == 0
    assert [(r.method, r.url.rsplit("/v1", 1)[1]) for r in service.seen] == [("GET", "/payments/1")]


def luhn(number: str) -> bool:
    digits = [int(d) for d in reversed(number)]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0


def test_cards_were_copied_whole() -> None:
    """Rule: a mistyped number fails its check digit."""
    assert len(cards.CARDS) == 28 and len(cards.SITES) == 7
    assert [c.number for c in cards.CARDS if not luhn(c.number)] == []
    assert not luhn(cards.CARDS[0].number[:-1] + "0")
    for card in cards.CARDS:
        amex = card.brand == "American Express"
        assert (len(card.number), len(card.cvv)) == ((15, 4) if amex else (16, 3))


# --- the command ------------------------------------------------------------------
def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    set_output(Output())
    with pytest.raises(SystemExit) as done:
        run(cli.app, ["--json", *argv])
    [line] = capsys.readouterr().out.strip().splitlines()
    return int(done.value.code or 0), json.loads(line)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    found = Service(PAYMENT, {"id": 9, "status": "approved"})
    monkeypatch.setattr(cli, "Client", lambda settings: Client(settings, found))
    monkeypatch.setenv("MERCADOPAGO_SANDBOX_ACCESS_TOKEN", TOKEN)
    return found


def test_a_refund_is_refused_until_confirmed(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: nothing is sent, not even the lookup. Control: confirmed, it is."""
    refund = ["payment", "refund", "1", "--amount", "1.50", "--idempotency-key", KEY]
    code, out = call(capsys, *refund)
    assert code == 5 and "--confirm-prod-write" in out["message"] and service.seen == []
    for flags in (["--dry-run"], ["--dry-run", "--confirm-prod-write"]):
        code, out = call(capsys, *refund, *flags)
        assert code == 0 and out["data"]["dry_run"] and service.seen == []
        assert out["data"]["request"]["body"] == {"amount": "1.50"}
    code, out = call(capsys, *refund, "--confirm-prod-write")
    assert code == 0 and out["data"]["approved"] and out["data"]["idempotency_key"] == KEY
    assert len(service.seen) == 2


def test_every_refund_gets_its_own_key(capsys: pytest.CaptureFixture[str]) -> None:
    keys = {
        call(capsys, "payment", "refund", "1", "--dry-run")[1]["data"]["request"]["headers"][
            "X-Idempotency-Key"
        ]
        for _ in range(2)
    }
    assert len(keys) == 2
    assert call(capsys, "payment", "refund", "1", "--idempotency-key", "x y")[0] == 7


def test_verify_exits_3_on_a_bad_signature(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert call(capsys, "webhook", "sign", "--data-id", "1")[0] == 2  # no secret
    monkeypatch.setenv("MERCADOPAGO_SANDBOX_WEBHOOK_SECRET", "a-secret-of-a-test")
    header = call(capsys, "webhook", "sign", "--data-id", "1")[1]["data"]["x-signature"]
    verify = ["webhook", "verify", "--signature", header, "--max-age", "60", "--data-id"]
    assert call(capsys, *verify, "1")[1]["data"] == {"valid": True}
    assert call(capsys, *verify, "2")[0] == 3


def test_cards_need_a_country(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert call(capsys, "cards")[0] == 2
    assert len(call(capsys, "cards", "--site", "pe")[1]["data"]) == 4
    assert call(capsys, "cards", "--site", "xx")[0] == 7
    monkeypatch.setenv("MERCADOPAGO_SANDBOX_SITE", "uy")
    assert len(call(capsys, "cards")[1]["data"]) == 3
    names = {r["name"] for r in call(capsys, "outcomes")[1]["data"]}
    assert len(names) == 17 and "APRO" in names


def test_config_shows_no_secret(service: Service, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = call(capsys, "config", "show")
    assert code == 0 and TOKEN not in str(out) and len(out["data"]) == len(config.PRODUCT.settings)
    assert "access_token" in call(capsys, "config", "example")[1]["data"]["example"]
