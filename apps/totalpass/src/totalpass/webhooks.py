"""What a received notification says, without the person in it.

The public pages describe no signature: anybody who knows the URL can send one. Read the slot
back from the API before acting on it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from opscore.errors import ValidationError

CHECK_IN = "CHECK_IN_CREATED"


def read(payload: Any) -> dict[str, Any]:
    """The kind of notification and the ids to look up. No personal data."""
    if not isinstance(payload, Mapping):
        raise ValidationError("expected an object")
    if payload.get("type") == CHECK_IN:
        check_in, place = _part(payload, "check_in"), _part(payload, "place")
        return {
            "kind": "check-in",
            "place": place.get("place"),
            "plan_code": check_in.get("plan_code"),
            "started_at": check_in.get("started_at"),
            "expires_at": check_in.get("expires_at"),
        }
    if "type" in payload:
        raise ValidationError("a notification type the documentation does not describe")
    event, slot, place = (_part(payload, k) for k in ("event", "slot", "place"))
    if not slot.get("id"):
        raise ValidationError("a booking notification without a slot id")
    seat = slot.get("seat")
    return {
        "kind": "booking",
        "event": event.get("id"),
        "place": place.get("place"),
        "plan_code": event.get("plan_code"),
        "slot": slot["id"],
        "status": slot.get("status"),
        "date": slot.get("date"),
        "seat": seat.get("externalReference") if isinstance(seat, Mapping) else None,
        "asks_confirmation": bool(slot.get("confirmation_url")),
    }


def _part(payload: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    found = payload.get(name)
    if not isinstance(found, Mapping):
        raise ValidationError(f"not a notification: no {name}")
    return found
