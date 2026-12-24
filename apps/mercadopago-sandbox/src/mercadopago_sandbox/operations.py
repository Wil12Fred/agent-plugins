"""Payment lookup and refund as :class:`opscore.rest.Call`, and what their answers mean."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from opscore.errors import ApiError, GuardError, ValidationError
from opscore.rest import Call

SHOWN = (
    "id", "status", "status_detail", "live_mode", "currency_id", "transaction_amount",
    "transaction_amount_refunded", "payment_method_id", "payment_type_id", "installments",
    "external_reference", "date_created", "date_approved", "date_last_updated",
)  # fmt: skip
"""What is shown of a payment: no payer, no card, nothing somebody adds later."""
REFUND_SHOWN = ("id", "payment_id", "amount", "status", "refund_mode", "date_created", "reason")


def payment_id(value: str) -> str:
    if not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValidationError("payment: expected digits")
    return value


def amount(value: Any) -> Decimal:
    """Money, exactly as written, two decimals at most. A float is refused."""
    if isinstance(value, Decimal) and value.is_finite() and value.adjusted() < 15:
        value = format(value, "f")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,15}(\.[0-9]{1,2})?", value):
        raise ValidationError("amount: expected digits, with a point and two decimals at most")
    found = Decimal(value)
    if found <= 0:
        raise ValidationError("amount: expected more than 0")
    return found


def idempotency_key(value: str | None = None) -> str:
    """The caller's key, or a new one. Repeating a refund needs the **same** one."""
    found = value if value is not None else str(uuid.uuid4())
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", found):
        raise ValidationError("idempotency key: expected 8 to 64 letters, digits or dashes")
    return found


def payment(value: str) -> Call:
    return Call("GET", f"/v1/payments/{payment_id(value)}", f"read payment {value}")


def refund(value: str, money: Decimal | None, key: str) -> Call:
    """Partial with an amount, total without one."""
    body = {} if money is None else {"amount": amount(money)}
    what = f"refund {'all' if money is None else money} of payment {value}"
    return Call(
        "POST",
        f"/v1/payments/{payment_id(value)}/refunds",
        f"{what} (idempotency key {idempotency_key(key)})",
        body,
        headers={"X-Idempotency-Key": key},
    )


def _object(found: Any) -> Mapping[str, Any]:
    if not isinstance(found, Mapping):
        raise ApiError("the answer is not an object")
    return found


def view(found: Any) -> dict[str, Any]:
    answer = _object(found)
    return {k: answer[k] for k in SHOWN if k in answer}


def refund_view(found: Any) -> dict[str, Any]:
    answer = _object(found)
    shown = {k: answer[k] for k in REFUND_SHOWN if k in answer}
    return {**shown, "approved": answer.get("status") == "approved"}


def refund_rows(found: Any) -> list[dict[str, Any]]:
    """The refunds of a payment, from the payment itself.

    The documented ``GET …/refunds`` answers 405 (allow: POST) to a test token (2026-12-03). A
    payment without the list is an error: absent is not "none".
    """
    rows = _object(found).get("refunds")
    if not isinstance(rows, list):
        raise ApiError("the payment does not carry its refunds")
    return [refund_view(r) for r in rows]


def check_refundable(found: Any, money: Decimal | None) -> None:
    """Refuse unless the service itself says the payment is a test one.

    The token's prefix says what was configured; ``live_mode`` says what was charged. Absent is
    not false.
    """
    answer = _object(found)
    if answer.get("live_mode") is not False:
        raise GuardError("refusing to refund: the payment does not say live_mode is false")
    if money is None:
        return
    try:
        total = Decimal(str(answer["transaction_amount"]))
        left = total - Decimal(str(answer.get("transaction_amount_refunded") or 0))
    except (KeyError, ArithmeticError):
        raise ApiError("the payment has no readable amount") from None
    if money > left:
        raise ValidationError(f"amount: {money} is more than the {left} left to refund")
