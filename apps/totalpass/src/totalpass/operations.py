"""Every endpoint as a :class:`opscore.rest.Call`: validated, printable, not yet made."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from opscore.errors import ValidationError
from opscore.rest import Call

from totalpass import payloads
from totalpass.payloads import segment


# --- events -----------------------------------------------------------------
def events() -> Call:
    return Call("GET", "/partner/events", "list the events")


def create_event(body: Any) -> Call:
    return Call("POST", "/partner/events", "create an event", payloads.event(body))


def update_event(event: int, body: Any) -> Call:
    path = f"/partner/events/{payloads.whole('event', event)}"
    what = f"rewrite event {event} and all of its occurrences"
    return Call("PUT", path, what, payloads.event_update(body))


def delete_event(event: str) -> Call:
    return Call("DELETE", f"/partner/events/{segment('event', event)}", f"delete event {event}")


# --- occurrences ------------------------------------------------------------
def occurrence(uuid: str) -> Call:
    return Call("GET", f"/partner/events/{segment('occurrence', uuid)}", f"read occurrence {uuid}")


def create_occurrence(body: Any) -> Call:
    what = "create an occurrence"
    return Call("POST", "/partner/event-occurrence", what, payloads.occurrence(body))


def update_occurrence(uuid: str, body: Any) -> Call:
    path = f"/partner/event-occurrence/{segment('occurrence', uuid)}"
    return Call("PUT", path, f"update occurrence {uuid}", payloads.occurrence_update(body))


def delete_occurrence(uuid: str) -> Call:
    path = f"/partner/event-occurrence/{segment('occurrence', uuid)}"
    return Call("DELETE", path, f"delete occurrence {uuid}")


def set_capacity(uuid: str, slots: int | None, positions: Sequence[str] | None = None) -> Call:
    body: dict[str, Any] = {}
    if slots is not None:
        body["slots"] = slots
    if positions is not None:
        body["availablePositions"] = list(positions)
    path = f"/partner/event-occurrence/{segment('occurrence', uuid)}/slot"
    what = f"change the capacity of occurrence {uuid}"
    return Call("PUT", path, what, payloads.slot_update(body))


def set_status(ids: Sequence[str], status: str, *, accept_deleted: bool = False) -> Call:
    """``INACTIVE`` deletes the reservations already made, so it has to be accepted by name."""
    body = payloads.statuses(ids, status)
    if status == "INACTIVE" and not accept_deleted:
        raise ValidationError(
            "INACTIVE deletes the reservations already made; HIDDEN keeps them",
            detail="pass --accept-deleted-reservations if that is what you want",
        )
    what = f"set {len(ids)} occurrence(s) to {status}"
    if status == "INACTIVE":
        what += ", deleting their reservations"
    return Call("POST", "/partner/event-occurrence/status", what, body)


# --- slots ------------------------------------------------------------------
def slots(**query: str) -> Call:
    return Call("GET", "/partner/slot", "list the slots", params=payloads.slot_query(**query))


def cancel_slot(slot: str) -> Call:
    return Call("DELETE", f"/partner/slot/{segment('slot', slot)}", f"cancel slot {slot}")


def confirm_slot(slot: str, state: str, reason: str = "") -> Call:
    body = {"state": payloads.one_of(payloads.STATES)("state", state)}
    if reason:
        body["reason"] = payloads.one_of(payloads.REASONS)("reason", reason)
    path = f"/partner/slot/confirmSlot/{segment('slot', slot)}"
    return Call("PUT", path, f"mark slot {slot} as {state}", body)


# --- place ------------------------------------------------------------------
def plans(plan: str = "") -> Call:
    return Call("GET", "/partner/plans", "list the plans", params={"id": plan} if plan else {})


def slot_confirmation(enabled: bool) -> Call:
    what = f"turn slot confirmation {'on' if enabled else 'off'} for the place"
    return Call("PUT", "/partner/places/update-configs", what, {"hasSlotConfirmation": enabled})


# --- webhooks of the booking API ---------------------------------------------
def webhook() -> Call:
    return Call("GET", "/partner/webhook", "read the booking webhook")


def subscribe(url: str) -> Call:
    body = {"webhook_url": payloads.target(url)}
    return Call("POST", "/partner/webhook/subscribe", "set the booking webhook", body)


def unsubscribe() -> Call:
    return Call("DELETE", "/partner/webhook", "remove the booking webhook")


# --- webhooks of the check-in API --------------------------------------------
TYPE = "CHECKIN"
"""The only type the documentation says exists."""


def checkin_webhooks() -> Call:
    return Call("GET", "/partner/webhook/get", "list the check-in webhooks")


def _checkin(url: str) -> dict[str, str]:
    return {"webhook_url": payloads.target(url), "webhook_type": TYPE}


def create_checkin_webhook(url: str) -> Call:
    return Call("POST", "/partner/webhook/create", "create the check-in webhook", _checkin(url))


def update_checkin_webhook(url: str) -> Call:
    return Call("PUT", "/partner/webhook/update", "update the check-in webhook", _checkin(url))


def delete_checkin_webhook() -> Call:
    return Call("DELETE", f"/partner/webhook/delete/{TYPE}", "delete the check-in webhook")
