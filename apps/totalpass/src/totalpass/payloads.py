"""What the documentation allows in a body, checked before anything is sent.

Required fields are the ``required`` list of each published schema. The prose above some of
them says "all fields are mandatory", which the schemas do not.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlsplit

from opscore.errors import ValidationError

STATUSES = ("ACTIVE", "INACTIVE", "HIDDEN")
TIMEZONES = ("pt-BR", "es-MX")
STATES = ("confirmed", "denied")
REASONS = (
    "reason_not_provided",
    "class_overbooked",
    "api_error",
    "denied_by_gym",
    "user_not_elegible",  # spelled so by the API
    "monthly_limit_exceeded",
    "unavailable_spot",
    "user_already_in_class",
    "canceled_event",
)
BATCH = 20
SLOT_DAYS = 30
LOCAL = "%Y-%m-%d %I:%M %p"

Check = Callable[[str, Any], Any]


def bad(field: str, why: str) -> ValidationError:
    return ValidationError(f"{field}: {why}")


def text(field: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise bad(field, "expected text")
    return value


def whole(field: str, value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise bad(field, "expected a whole number, 0 or more")
    return value


def positive(field: str, value: Any) -> int:
    if whole(field, value) < 1:
        raise bad(field, "expected 1 or more")
    return int(value)


def one_of(allowed: Sequence[str]) -> Check:
    def check(field: str, value: Any) -> str:
        if value not in allowed:
            raise bad(field, f"expected one of: {', '.join(allowed)}")
        return str(value)

    return check


def day(field: str, value: Any) -> date:
    try:
        found = datetime.strptime(text(field, value), "%Y-%m-%d").date()
    except ValueError:
        raise bad(field, "expected YYYY-MM-DD") from None
    if found.isoformat() != value:
        raise bad(field, "expected YYYY-MM-DD")
    return found


def clock(field: str, value: Any) -> datetime:
    """``hh:mm AM/PM``. The reference also shows "15:00" in examples; its text rules that out."""
    try:
        return datetime.strptime(text(field, value), "%I:%M %p")
    except ValueError:
        raise bad(field, "expected hh:mm AM or PM, as in 08:30 AM") from None


def moment(field: str, value: Any) -> datetime:
    try:
        return datetime.strptime(text(field, value), LOCAL)
    except ValueError:
        raise bad(field, "expected YYYY-MM-DD hh:mm AM or PM") from None


def window(field: str, value: Any) -> None:
    if not isinstance(value, Mapping) or set(value) != {"minTimeToBook", "maxTimeToBook"}:
        raise bad(field, "expected minTimeToBook and maxTimeToBook, both or no window")
    first, last = (moment(f"{field}.{k}", value[k]) for k in ("minTimeToBook", "maxTimeToBook"))
    if first >= last:
        raise bad(field, "minTimeToBook must be before maxTimeToBook")


def frequency(field: str, value: Any) -> None:
    if not isinstance(value, list) or not value:
        raise bad(field, "expected a list of weekdays and times")
    for i, row in enumerate(value):
        where = f"{field}[{i}]"
        if not isinstance(row, Mapping) or set(row) != {"startTime", "weekday"}:
            raise bad(where, "expected startTime and weekday")
        if whole(f"{where}.weekday", row["weekday"]) > 6:
            raise bad(f"{where}.weekday", "expected 0 to 6")
        if not isinstance(row["startTime"], list) or not row["startTime"]:
            raise bad(f"{where}.startTime", "expected a list of times")
        for found in row["startTime"]:
            clock(f"{where}.startTime", found)


def nullable(check: Check) -> Check:
    return lambda field, value: None if value is None else check(field, value)


def texts(field: str, value: Any) -> None:
    if not isinstance(value, list):
        raise bad(field, "expected a list of text")
    for found in value:
        text(field, found)


CLASS: dict[str, Check] = {
    "title": text,
    "responsible": text,
    "duration": positive,
    "slots": whole,
    "description": text,
}
EVENT: dict[str, Check] = {
    **CLASS,
    "planId": whole,
    "timezone": one_of(TIMEZONES),
    "startDate": day,
    "endDate": day,
    "seatMapId": nullable(whole),
    "status": one_of(STATUSES),
    "frequencyOptions": frequency,
}
OCCURRENCE: dict[str, Check] = {
    **CLASS,
    "planId": whole,
    "timezone": one_of(TIMEZONES),
    "eventDate": day,
    "startTime": clock,
    "bookingWindow": window,
    "maxTimeToCancel": moment,
    "seatMapId": nullable(whole),
    "status": one_of(STATUSES),
    "externalReference": text,
}
OCCURRENCE_UPDATE: dict[str, Check] = {
    **{k: v for k, v in CLASS.items() if k != "slots"},
    "bookingWindow": window,
    "externalReference": text,
}
SLOT_UPDATE: dict[str, Check] = {"slots": whole, "availablePositions": texts}


def body(value: Any, fields: Mapping[str, Check], required: Sequence[str]) -> dict[str, Any]:
    """``value``, with every field known and valid. An unknown one is a typo, not an extra."""
    if not isinstance(value, Mapping) or not value:
        raise ValidationError("expected an object with fields")
    if unknown := sorted(set(value) - set(fields)):
        raise ValidationError(f"unknown field: {', '.join(map(str, unknown))}")
    if missing := [k for k in required if k not in value]:
        raise ValidationError(f"missing field: {', '.join(missing)}")
    for name, found in value.items():
        fields[name](name, found)
    return dict(value)


def event(value: Any) -> dict[str, Any]:
    required = [k for k in EVENT if k not in ("seatMapId", "status", "description")]
    found = body(value, EVENT, required)
    if day("startDate", found["startDate"]) > day("endDate", found["endDate"]):
        raise bad("endDate", "is before startDate")
    return found


def event_update(value: Any) -> dict[str, Any]:
    return body(value, CLASS, ("title", "responsible", "duration", "slots"))


def occurrence(value: Any) -> dict[str, Any]:
    optional = ("description", "bookingWindow", "maxTimeToCancel", "seatMapId", "status")
    required = [k for k in OCCURRENCE if k not in (*optional, "externalReference")]
    found = body(value, OCCURRENCE, required)
    if "bookingWindow" in found:
        start = clock("startTime", found["startTime"])
        starts = datetime.combine(day("eventDate", found["eventDate"]), start.time())
        last = moment("maxTimeToBook", found["bookingWindow"]["maxTimeToBook"])
        if last > starts - timedelta(minutes=1):
            raise bad("bookingWindow", "maxTimeToBook must be a minute before the class or more")
    return found


def occurrence_update(value: Any) -> dict[str, Any]:
    return body(value, OCCURRENCE_UPDATE, ())


def slot_update(value: Any) -> dict[str, Any]:
    return body(value, SLOT_UPDATE, ())


def statuses(ids: Sequence[str], status: str) -> dict[str, Any]:
    if not 1 <= len(ids) <= BATCH:
        raise ValidationError(f"expected 1 to {BATCH} occurrences")
    if len(set(ids)) != len(ids):
        raise ValidationError("an occurrence is repeated")
    one_of(STATUSES)("status", status)
    rows = [{"occurrenceUuid": text("occurrenceUuid", i), "status": status} for i in ids]
    return {"occurrencesToUpdate": rows}


def slot_query(
    *, slot: str = "", user: str = "", occurrence: str = "", start: str = "", end: str = ""
) -> dict[str, str]:
    if bool(start) != bool(end):
        raise ValidationError("a period needs both ends: --from and --to")
    if start:
        days = (day("to", end) - day("from", start)).days
        if not 0 <= days <= SLOT_DAYS:
            raise ValidationError(f"a period is 0 to {SLOT_DAYS} days")
    asked = {
        "id": slot,
        "userId": user,
        "eventOccurrenceUuid": occurrence,
        "slotDateFrom": start,
        "slotDateTo": end,
    }
    return {k: v for k, v in asked.items() if v}


def target(value: str) -> str:
    """An https URL: what arrives there carries people's names, emails and documents."""
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise bad("webhook_url", "expected an https URL without credentials")
    return value


def segment(field: str, value: Any) -> str:
    """One path segment: an id can never reach another endpoint."""
    found = text(field, value)
    if found in {".", ".."}:
        raise bad(field, "not an id")
    return quote(found, safe="")
