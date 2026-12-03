"""Integration only, exact amounts, no approval taken for granted. Answers are hand-written."""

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

from transbank_sandbox import cards, cli, config, operations, results
from transbank_sandbox.client import Client
from transbank_sandbox.operations import Detail

CODE = "000000000001"
STORE = "000000000002"
SECRET = "secret-of-a-test"  # namegate: allow
USER = "user-of-a-test"
TOKEN = "0a" * 32
ENV = {
    "TRANSBANK_SANDBOX_ONECLICK_CODE": CODE,
    "TRANSBANK_SANDBOX_WEBPAY_CODE": "000000000003",
    "TRANSBANK_SANDBOX_API_SECRET": SECRET,
    "TRANSBANK_SANDBOX_TBK_USER": USER,
}
PAID = {"response_code": 0, "status": "AUTHORIZED", "amount": 100}
FORM = f"https://{config.INTEGRATION}/webpayserver/x"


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
    return Client(config.load(environ=ENV), service, lambda _: None)


# --- where it may go --------------------------------------------------------------
@pytest.mark.parametrize(
    "bad",
    [
        f"https://{config.PRODUCTION}",
        f"http://{config.PRODUCTION}",
        f"https://{config.PRODUCTION.upper()}",
        "https://example.com",
        f"http://{config.INTEGRATION}",
        f"https://{config.INTEGRATION}.example.com",
    ],
)
def test_only_integration_can_be_configured(bad: str) -> None:
    """Rule: there is no flag that opens production. Control: the default is integration."""
    with pytest.raises(ConfigError, match="BASE_URL"):
        config.load(environ={"TRANSBANK_SANDBOX_BASE_URL": bad})
    assert config.load(environ={})["base_url"] == f"https://{config.INTEGRATION}"


def test_a_settings_object_built_by_hand_does_not_get_around_it() -> None:
    service = Service({})
    one = client(service)
    values = {**one.settings.values, "base_url": Value(f"https://{config.PRODUCTION}", "here")}
    one.settings = Config("x", values, one.settings.settings)
    with pytest.raises(GuardError, match="production"):
        one.perform(operations.status("o"), "oneclick")
    assert service.seen == []


@pytest.mark.parametrize("name", ["ONECLICK_CODE", "API_SECRET"])
def test_nothing_is_built_in(name: str) -> None:
    """Rule: not even the published integration codes. The refusal names the variable."""
    variable = f"TRANSBANK_SANDBOX_{name}"
    found = config.load(environ={k: v for k, v in ENV.items() if k != variable})
    with pytest.raises(ConfigError, match=variable):
        Client(found, Service({})).perform(operations.status("o"), "oneclick")


def test_each_family_sends_its_own_code() -> None:
    service = Service({}, {})
    one = client(service)
    one.perform(operations.status("o"), "oneclick")
    one.perform(operations.webpay_status(TOKEN), "webpay")
    assert [r.headers["Tbk-Api-Key-Id"] for r in service.seen] == [CODE, "000000000003"]
    assert service.seen[0].headers["Tbk-Api-Key-Secret"] == SECRET


# --- what is sent -----------------------------------------------------------------
def test_the_documented_requests() -> None:
    one = "/rswebpaytransaction/api/oneclick/v1.2"
    web = "/rswebpaytransaction/api/webpay/v1.2"
    detail = Detail(STORE, "d", Decimal(1000), 5)
    found = [
        operations.start("u", "u@example.com", "https://a.test/r"),
        operations.finish(TOKEN),
        operations.delete(USER, "u"),
        operations.authorize("u", USER, "o", [detail]),
        operations.status("o"),
        operations.refund("o", STORE, "d", Decimal(10)),
        operations.create("o", "s", Decimal(10), "https://a.test/r"),
        operations.commit(TOKEN),
        operations.webpay_status(TOKEN),
        operations.webpay_refund(TOKEN, Decimal(10)),
    ]
    assert [(c.method, c.path) for c in found] == [
        ("POST", f"{one}/inscriptions"),
        ("PUT", f"{one}/inscriptions/{TOKEN}"),
        ("DELETE", f"{one}/inscriptions"),
        ("POST", f"{one}/transactions"),
        ("GET", f"{one}/transactions/o"),
        ("POST", f"{one}/transactions/o/refunds"),
        ("POST", f"{web}/transactions"),
        ("PUT", f"{web}/transactions/{TOKEN}"),
        ("GET", f"{web}/transactions/{TOKEN}"),
        ("POST", f"{web}/transactions/{TOKEN}/refunds"),
    ]
    assert found[1].body == {} and found[7].body is None
    assert found[3].body["details"] == [
        {"commerce_code": STORE, "buy_order": "d", "amount": 1000, "installments_number": 5}
    ]
    assert found[5].body == {"commerce_code": STORE, "detail_buy_order": "d", "amount": 10}


@pytest.mark.parametrize("bad", ["0", "-1", "1.5", "1e3", "", "٣", "1_000", 1.5, True, "NaN"])
def test_pesos_are_whole_and_exact(bad: Any) -> None:
    with pytest.raises(ValidationError):
        operations.amount(bad)
    assert operations.amount("1000") == operations.amount(1000) == Decimal(1000)


def test_dollars_have_two_decimals() -> None:
    assert operations.amount("1.50", "USD") == Decimal("1.50")
    for bad, currency in (("1.505", "USD"), ("1", "EUR"), ("1" * 18, "CLP")):
        with pytest.raises(ValidationError):
            operations.amount(bad, currency)
    for huge in (Decimal("1E+999999"), Decimal("1E-999999"), Decimal("NaN")):
        with pytest.raises(ValidationError):
            operations.amount(huge, "USD")


def test_a_detail_is_read_or_refused() -> None:
    assert Detail.parse(f"{STORE}:d:100") == Detail(STORE, "d", Decimal(100))
    assert Detail.parse(f"{STORE}:d:100:3").installments == 3
    for bad in ("", STORE, f"{STORE}:d", f"{STORE}:d:1:x", f"{STORE}:a:b:1:2"):
        with pytest.raises(ValidationError):
            Detail.parse(bad)
    with pytest.raises(ValidationError):
        Detail.parse(f"{STORE}:d:1.50")


@pytest.mark.parametrize("orders", [("o", []), ("o", ["o"]), ("o", ["d", "d"])])
def test_every_buy_order_of_a_charge_is_different(orders: tuple[str, list[str]]) -> None:
    details = [Detail(STORE, d, Decimal(1)) for d in orders[1]]
    with pytest.raises(ValidationError):
        operations.authorize("u", USER, orders[0], details)


@pytest.mark.parametrize("bad", ["", "a" * 27, "ñ", "a b", ".", ".."])
def test_a_bad_order_is_refused(bad: str) -> None:
    """Rule: an order is one URL segment. Control: a documented odd one is escaped."""
    with pytest.raises(ValidationError):
        operations.status(bad)
    assert operations.status("a/../b?").path.endswith("/transactions/a%2F..%2Fb%3F")


@pytest.mark.parametrize("bad", ["", "x", "a" * 63, "a" * 63 + "/", "../" * 21 + "a"])
def test_a_bad_token_is_refused(bad: str) -> None:
    for make in (operations.finish, operations.commit, operations.webpay_status):
        with pytest.raises(ValidationError):
            make(bad)


def test_a_bad_store_or_url_is_refused() -> None:
    with pytest.raises(ValidationError):
        operations.refund("o", "12", "d", Decimal(1))
    for bad in ("", "ftp://a.test", "x" * 256):
        with pytest.raises(ValidationError):
            operations.start("u", "e@example.com", bad)


def test_a_charge_without_an_answer_is_not_repeated_and_a_status_is() -> None:
    charge = operations.authorize("u", USER, "o", [Detail(STORE, "d", Decimal(1))])
    service = Service(NoAnswer("ReadTimeout"), {})
    with pytest.raises(UpstreamTimeoutError):
        client(service).perform(charge, "oneclick")
    assert len(service.seen) == 1
    service = Service(NoAnswer("ReadTimeout"), {})
    client(service).perform(operations.status("o"), "oneclick")
    assert len(service.seen) == 2


def test_no_secret_is_in_an_error_or_a_dry_run() -> None:
    charge = operations.authorize("u", USER, "o", [Detail(STORE, "d", Decimal(1))])
    assert USER not in str(charge.view()) and "'d'" in str(charge.view())
    assert TOKEN not in str(operations.finish(TOKEN).view())
    body = f'{{"error_message": "{USER} {SECRET} why"}}'.encode()
    with pytest.raises(ApiError) as found:
        client(Service(Response(422, body))).perform(charge, "oneclick")
    text = str(found.value.as_dict())
    assert "why" in text and USER not in text and SECRET not in text


def test_a_deletion_answers_nothing() -> None:
    call = operations.delete(USER, "u")
    assert client(Service(Response(204))).perform(call, "oneclick") == {}


# --- what an answer means ---------------------------------------------------------
@pytest.mark.parametrize(
    "row",
    [
        {**PAID, "response_code": -97},
        {**PAID, "response_code": None},
        {**PAID, "response_code": False},
        {**PAID, "status": "FAILED"},
        {"status": "AUTHORIZED"},
        {"response_code": 0},
    ],
)
def test_one_rejected_store_is_not_an_approval(row: dict[str, Any]) -> None:
    """Rule: both fields, in every detail. Control: two good ones."""
    assert results.oneclick({"details": [PAID, PAID]})["approved"] is True
    found = results.oneclick({"details": [PAID, row]})
    assert found["approved"] is False
    assert [d["approved"] for d in found["details"]] == [True, False]
    assert results.webpay(row)["approved"] is False


def test_limits_are_explained() -> None:
    found = results.oneclick({"details": [{"response_code": -98, "status": "FAILED"}]})
    assert "amount of one payment" in found["details"][0]["meaning"]


@pytest.mark.parametrize("bad", [[], {}, {"details": 1}, {"details": [1]}])
def test_another_shape_is_an_error(bad: Any) -> None:
    with pytest.raises(ApiError):
        results.oneclick(bad)
    assert results.oneclick({"details": []})["approved"] is False


def test_an_inscription_needs_a_user_and_hides_it() -> None:
    good = {"response_code": 0, "tbk_user": USER}
    assert results.inscription(good, reveal=True) == {
        "response_code": 0, "approved": True, "tbk_user": USER,
    }  # fmt: skip
    hidden = results.inscription(good, reveal=False)
    assert hidden["approved"] and USER not in str(hidden)
    for bad in ({"response_code": 0}, {"response_code": -1, "tbk_user": USER}, {"tbk_user": USER}):
        assert results.inscription(bad, reveal=False)["approved"] is False


@pytest.mark.parametrize(
    ("answer", "done"),
    [
        ({"type": "REVERSED"}, True),
        ({"type": "NULLIFIED", "response_code": 0}, True),
        ({"type": "NULLIFIED", "response_code": 304}, False),
        ({"type": "NULLIFIED"}, False),
        ({}, False),
    ],
)
def test_a_refund_is_done_when_it_says_so(answer: dict[str, Any], done: bool) -> None:
    assert results.refund(answer)["refunded"] is done


def test_a_return_is_not_an_approval() -> None:
    full = {"TBK_TOKEN": "t", "TBK_ORDEN_COMPRA": "o", "TBK_ID_SESION": "s"}
    kinds = [results.returned(p)["return"] for p in ({"TBK_TOKEN": "t"}, full, {})]
    assert kinds == ["completed or timed out", "abandoned", "unknown"]


def luhn(number: str) -> bool:
    digits = [int(d) for d in reversed(number)]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0


def test_cards_were_copied_whole() -> None:
    """Rule: a mistyped number fails its check digit. One is published with a wrong one."""
    assert len(cards.CARDS) == 8
    assert [c.number for c in cards.CARDS if not luhn(c.number)] == ["4511346660037060"]
    assert not luhn(cards.CARDS[0].number[:-1] + "0")


# --- the command ------------------------------------------------------------------
def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any], str]:
    set_output(Output())
    with pytest.raises(SystemExit) as done:
        run(cli.app, ["--json", *argv])
    out = capsys.readouterr()
    [line] = out.out.strip().splitlines()
    return int(done.value.code or 0), json.loads(line), out.err


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    found = Service()
    monkeypatch.setattr(cli, "Client", lambda settings: Client(settings, found))
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return found


WRITES = [
    "inscription start --username u --email e@example.com --response-url https://a.test",
    f"inscription finish {TOKEN}",
    "inscription delete --username u",
    f"oneclick authorize o --username u --detail {STORE}:d:100",
    f"oneclick refund o --store {STORE} --detail-order d --amount 100",
    "webpay create o --amount 100 --session s --return-url https://a.test",
    f"webpay commit {TOKEN}",
    f"webpay refund {TOKEN} --amount 100",
]


@pytest.mark.parametrize("write", WRITES)
def test_a_write_is_refused_until_confirmed(
    service: Service, capsys: pytest.CaptureFixture[str], write: str
) -> None:
    """Rule: nothing is sent. Control: the same command, confirmed, sends one request."""
    code, out, _ = call(capsys, *write.split())
    assert code == 5 and "--confirm-prod-write" in out["message"] and service.seen == []
    for flags in (["--dry-run"], ["--dry-run", "--confirm-prod-write"]):
        code, out, _ = call(capsys, *write.split(), *flags)
        assert code == 0 and out["data"]["dry_run"] is True and service.seen == []
    assert USER not in str(out)
    service.answers = [{"token": TOKEN, "url_webpay": FORM, "url": FORM, "details": [PAID]}]
    code, out, _ = call(capsys, *write.split(), "--confirm-prod-write")
    assert code == 0 and out["data"]["dry_run"] is False and len(service.seen) == 1


def test_a_form_elsewhere_is_pointed_out(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: the reference's own sample names a production form. Control: integration is quiet."""
    start = [*WRITES[0].split(), "--confirm-prod-write"]
    service.answers = [{"token": TOKEN, "url_webpay": u} for u in (FORM, FORM.replace("int", ""))]
    _, out, err = call(capsys, *start)
    assert out["data"]["integration"] is True and "do not open" not in err
    assert out["data"]["form"]["field"] == "TBK_TOKEN"
    _, out, err = call(capsys, *start)
    assert out["data"]["integration"] is False and "do not open" in err


def test_the_user_is_shown_only_when_asked(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    finish = ["inscription", "finish", TOKEN, "--confirm-prod-write"]
    service.answers = [{"response_code": 0, "tbk_user": "new-user"}] * 2
    assert "new-user" not in str(call(capsys, *finish))
    assert "new-user" in str(call(capsys, *finish, "--reveal"))


def test_reads_and_tables(service: Service, capsys: pytest.CaptureFixture[str]) -> None:
    service.answers = [{"details": [PAID]}, PAID]
    assert call(capsys, "oneclick", "status", "o")[1]["data"]["approved"] is True
    assert call(capsys, "webpay", "status", TOKEN)[1]["data"]["approved"] is True
    assert len(call(capsys, "cards")[1]["data"]) == 8
    assert "rut" in call(capsys, "authentication")[1]["data"]
    found = call(capsys, "inscription", "returned", "?TBK_TOKEN=t&TBK_ID_SESION=s")
    assert found[1]["data"]["return"] == "abandoned"


def test_config_shows_no_secret(service: Service, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "config", "show")
    assert code == 0 and SECRET not in str(out) and USER not in str(out)
    assert len(out["data"]) == len(config.PRODUCT.settings)
    assert "oneclick_code" in call(capsys, "config", "example")[1]["data"]["example"]
