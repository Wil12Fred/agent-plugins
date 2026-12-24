"""The ``x-signature`` of a notification: verify one, or make one for your own receiver.

The manifest covers the id, the request id and the time, **not the body**: a valid signature
says a notification about that id was sent, so read the resource before acting.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from opscore.errors import ValidationError

_HEX = re.compile(r"[0-9a-f]{64}")
_TS = re.compile(r"[0-9]{1,16}")
MILLISECONDS = 10**11
"""At or above this a ``ts`` is milliseconds (what the text says); below, seconds (what its
example shows). As seconds it is the year 5138; as milliseconds, 1973."""


@dataclass(frozen=True)
class Verdict:
    valid: bool
    reason: str = ""


def manifest(data_id: str, request_id: str, ts: str) -> str:
    """``data_id`` is the query's ``data.id``, lower-cased; an absent part is left out."""
    parts = [("id", data_id.lower()), ("request-id", request_id), ("ts", ts)]
    return "".join(f"{name}:{value};" for name, value in parts if value)


def _digest(secret: str, message: str) -> str:
    if not secret:
        raise ValidationError("the webhook secret is empty")
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def sign(secret: str, *, data_id: str = "", request_id: str = "", ts: str) -> str:
    """The header a notification would carry."""
    if not _TS.fullmatch(ts):
        raise ValidationError("ts: expected digits")
    return f"ts={ts},v1={_digest(secret, manifest(data_id, request_id, ts))}"


def _header(value: str) -> dict[str, str] | None:
    found: dict[str, str] = {}
    for part in value.split(","):
        name, sep, rest = part.strip().partition("=")
        if not sep or name in found:  # two keys of one name: which one counts is a guess
            return None
        found[name] = rest.strip()
    return found


def verify(
    secret: str,
    header: str,
    *,
    data_id: str = "",
    request_id: str = "",
    max_age: float | None = None,
    now: Callable[[], float] = time.time,
) -> Verdict:
    """Whether ``header`` signs that id, request and time.

    ``max_age`` (seconds) also refuses one that is older, or further in the future, than that.
    """
    fields = _header(header)
    if fields is None:
        return Verdict(False, "the header is malformed")
    ts, given = fields.get("ts", ""), fields.get("v1", "")
    if not _TS.fullmatch(ts) or not _HEX.fullmatch(given):
        return Verdict(False, "the header has no usable ts and v1")
    if not hmac.compare_digest(_digest(secret, manifest(data_id, request_id, ts)), given):
        return Verdict(False, "the signature does not match")
    if max_age is not None:
        sent = int(ts) / 1000 if int(ts) >= MILLISECONDS else int(ts)
        if not abs(now() - sent) <= max_age:
            return Verdict(False, "the notification is too old, or from the future")
    return Verdict(True)
