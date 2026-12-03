"""Every endpoint as a :class:`opscore.rest.Call`: validated, printable, not yet made.

Amounts are ``Decimal``: whole pesos, or dollars with two decimals at most. Never a float.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlsplit

from opscore.errors import ValidationError
from opscore.rest import Call

from transbank_sandbox.config import code

ONECLICK = "/rswebpaytransaction/api/oneclick/v1.2"
WEBPAY = "/rswebpaytransaction/api/webpay/v1.2"
CURRENCIES = {"CLP": 0, "USD": 2}
"""Decimals each admits."""
_ORDER = re.compile(r"[A-Za-z0-9|_=&%.,~:/?\[+!@()>-]{1,26}")
_TOKEN = re.compile(r"[A-Za-z0-9]{64}")


def amount(value: Any, currency: str = "CLP") -> Decimal:
    """Money, exactly as written. A float is refused: it already lost what was written."""
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise ValidationError("amount: expected text, int or Decimal")
    if isinstance(value, str) and not re.fullmatch(r"[0-9]{1,17}(\.[0-9]+)?", value):
        raise ValidationError("amount: expected digits, with a point for decimals")
    if currency not in CURRENCIES:
        raise ValidationError(f"currency: expected one of: {', '.join(CURRENCIES)}")
    found = Decimal(value)
    if not found.is_finite() or found <= 0 or found.adjusted() > 17:
        raise ValidationError("amount: expected more than 0 and 17 digits at most")
    if len(format(found, "f")) > 17:
        raise ValidationError("amount: 17 characters at most")
    if found != found.quantize(Decimal(1).scaleb(-CURRENCIES[currency])):
        raise ValidationError(f"amount: {currency} admits {CURRENCIES[currency]} decimals")
    return found


def limited(field: str, value: str, limit: int) -> str:
    if not value.strip() or len(value) > limit:
        raise ValidationError(f"{field}: expected 1 to {limit} characters")
    return value


def order(field: str, value: str) -> str:
    if not _ORDER.fullmatch(value):
        raise ValidationError(f"{field}: 1 to 26 unaccented letters, digits or |_=&%.,~:/?[+!@()>-")
    return value


def token(value: str) -> str:
    if not _TOKEN.fullmatch(value):
        raise ValidationError("token: expected 64 letters and digits")
    return value


def back(field: str, value: str, limit: int) -> str:
    parts = urlsplit(limited(field, value, limit))
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValidationError(f"{field}: expected an http(s) URL")
    return value


def store(value: str) -> str:
    try:
        return code(value)
    except ValueError as exc:
        raise ValidationError(f"store: {exc}") from None


def _order_path(value: str) -> str:
    """One segment: "." and ".." are valid orders and not valid segments."""
    if order("buy_order", value) in {".", ".."}:
        raise ValidationError("buy_order: cannot be put in a URL")
    return quote(value, safe="")


# --- Oneclick Mall ------------------------------------------------------------
def start(username: str, email: str, response_url: str) -> Call:
    body = {
        "username": limited("username", username, 40),
        "email": limited("email", email, 100),
        "response_url": back("response_url", response_url, 255),
    }
    return Call("POST", f"{ONECLICK}/inscriptions", "start an inscription", body)


def finish(inscription: str) -> Call:
    """An empty body: anything else answers 422. Within 60 seconds of the return."""
    path = f"{ONECLICK}/inscriptions/{token(inscription)}"
    return Call("PUT", path, "finish the inscription", {}, secrets=(inscription,))


def delete(tbk_user: str, username: str) -> Call:
    body = {
        "tbk_user": limited("tbk_user", tbk_user, 40),
        "username": limited("username", username, 40),
    }
    what = f"delete the inscription of {username}"
    return Call("DELETE", f"{ONECLICK}/inscriptions", what, body, secrets=(tbk_user,))


@dataclass(frozen=True)
class Detail:
    """What one store of the mall collects."""

    store: str
    buy_order: str
    amount: Decimal
    installments: int = 0
    currency: str = "CLP"

    @classmethod
    def parse(cls, text: str, currency: str = "CLP") -> Detail:
        """``STORE:BUY_ORDER:AMOUNT[:INSTALLMENTS]``, for an order without a colon."""
        first, _, rest = text.partition(":")
        fields = rest.split(":")
        if len(fields) == 2:
            return cls(first, fields[0], amount(fields[1], currency), 0, currency)
        if len(fields) == 3 and fields[2].isascii() and fields[2].isdigit():
            return cls(first, fields[0], amount(fields[1], currency), int(fields[2]), currency)
        raise ValidationError("detail: expected STORE:BUY_ORDER:AMOUNT[:INSTALLMENTS]")

    def body(self) -> dict[str, Any]:
        if not 0 <= self.installments <= 99:
            raise ValidationError("installments: expected 0 to 99")
        return {
            "commerce_code": store(self.store),
            "buy_order": order("detail buy_order", self.buy_order),
            "amount": amount(self.amount, self.currency),
            "installments_number": self.installments,
        }


def authorize(username: str, tbk_user: str, buy_order: str, details: Sequence[Detail]) -> Call:
    orders = [buy_order, *(d.buy_order for d in details)]
    if not details or len(set(orders)) != len(orders):
        raise ValidationError("details: one or more, and every buy order different")
    body = {
        "username": limited("username", username, 40),
        "tbk_user": limited("tbk_user", tbk_user, 40),
        "buy_order": order("buy_order", buy_order),
        "details": [d.body() for d in details],
    }
    what = f"authorize {buy_order}"
    return Call("POST", f"{ONECLICK}/transactions", what, body, secrets=(tbk_user,))


def status(buy_order: str) -> Call:
    path = f"{ONECLICK}/transactions/{_order_path(buy_order)}"
    return Call("GET", path, f"read the status of {buy_order}")


def refund(buy_order: str, store_code: str, detail_order: str, value: Decimal) -> Call:
    body = {
        "commerce_code": store(store_code),
        "detail_buy_order": order("detail_buy_order", detail_order),
        "amount": value,
    }
    path = f"{ONECLICK}/transactions/{_order_path(buy_order)}/refunds"
    return Call("POST", path, f"refund {value} of {buy_order}", body)


# --- Webpay Plus --------------------------------------------------------------
def create(buy_order: str, session: str, value: Decimal, return_url: str) -> Call:
    body = {
        "buy_order": order("buy_order", buy_order),
        "session_id": limited("session_id", session, 61),
        "amount": value,
        "return_url": back("return_url", return_url, 256),
    }
    return Call("POST", f"{WEBPAY}/transactions", f"create {buy_order}", body)


def _webpay(method: str, what: str, value: str, tail: str = "", body: Any = None) -> Call:
    path = f"{WEBPAY}/transactions/{token(value)}{tail}"
    return Call(method, path, what, body, secrets=(value,))


def commit(value: str) -> Call:
    return _webpay("PUT", "commit the transaction", value)


def webpay_status(value: str) -> Call:
    return _webpay("GET", "read the status of the transaction", value)


def webpay_refund(value: str, money: Decimal) -> Call:
    what = f"refund {money} of the transaction"
    return _webpay("POST", what, value, "/refunds", {"amount": money})
