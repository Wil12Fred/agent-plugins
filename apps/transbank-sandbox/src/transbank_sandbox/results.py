"""What an answer means. HTTP 200 is not an approval."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from opscore.errors import ApiError

CODES = {
    -96: "the tbk_user does not exist",
    -97: "Oneclick limit: daily amount",
    -98: "Oneclick limit: amount of one payment",
    -99: "Oneclick limit: payments per day",
}
"""Codes the Oneclick reference lists itself; the rest are on another page (README)."""


def _object(found: Any) -> Mapping[str, Any]:
    if not isinstance(found, Mapping):
        raise ApiError("the answer is not an object")
    return found


def zero(value: Any) -> bool:
    """``response_code == 0``; a missing one is not zero, and neither is ``False``."""
    return isinstance(value, int) and not isinstance(value, bool) and value == 0


def approved(row: Mapping[str, Any]) -> bool:
    return zero(row.get("response_code")) and row.get("status") == "AUTHORIZED"


def inscription(found: Any, *, reveal: bool) -> dict[str, Any]:
    """Approved only with code 0 **and** a user to charge."""
    answer = dict(_object(found))
    user = answer.pop("tbk_user", None)
    shown = {**answer, "approved": zero(answer.get("response_code")) and bool(user)}
    shown["tbk_user"] = (user if reveal else "<redacted>") if user else None
    return shown


def oneclick(found: Any) -> dict[str, Any]:
    """Each store on its own: one can be approved and another rejected in the same call."""
    answer = _object(found)
    details = answer.get("details")
    if not isinstance(details, list) or not all(isinstance(d, Mapping) for d in details):
        raise ApiError("the answer has no details")
    rows = [
        {**d, "approved": approved(d), "meaning": CODES.get(d.get("response_code", 0), "")}
        for d in details
    ]
    return {**answer, "details": rows, "approved": bool(rows) and all(r["approved"] for r in rows)}


def webpay(found: Any) -> dict[str, Any]:
    answer = _object(found)
    return {**answer, "approved": approved(answer)}


def refund(found: Any) -> dict[str, Any]:
    """A reversal carries only its type; a nullification needs code 0."""
    answer = _object(found)
    kind = answer.get("type")
    done = kind == "REVERSED" or (kind == "NULLIFIED" and zero(answer.get("response_code")))
    return {**answer, "refunded": done}


def returned(params: Mapping[str, str]) -> dict[str, Any]:
    """How the browser came back from the Oneclick form. Coming back is not an approval."""
    if not params.get("TBK_TOKEN"):
        kind, act = "unknown", "no TBK_TOKEN: not a return of the inscription form"
    elif params.get("TBK_ORDEN_COMPRA") or params.get("TBK_ID_SESION"):
        kind, act = "abandoned", "the customer cancelled: there is nothing to finish"
    else:
        kind, act = "completed or timed out", "call finish within 60 seconds; only it tells"
    return {"return": kind, "next": act}
