"""An events payload in a few numbers, without calling anything."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from opscore.errors import ValidationError


def summarise(payload: Any) -> dict[str, Any]:
    """Totals and one row per event.

    Dates are the text the API sent: its ``Z`` is not assumed to mean UTC (see README).
    A deleted occurrence is counted as deleted and as nothing else.
    """
    if not isinstance(payload, list):
        raise ValidationError("expected the list the events endpoint answers")
    rows = [_event(i, event) for i, event in enumerate(payload)]
    totals: Counter[str] = Counter()
    for row in rows:
        totals.update(row["by_status"])
    dates = [d for r in rows for d in (r["first"], r["last"]) if d]
    return {
        "events": len(rows),
        "events_by_status": dict(Counter(str(r["status"]) for r in rows)),
        "occurrences": sum(r["occurrences"] for r in rows),
        "occurrences_by_status": dict(totals),
        "deleted_occurrences": sum(r["deleted"] for r in rows),
        "slots": sum(r["slots"] for r in rows),
        "first": min(dates, default=None),
        "last": max(dates, default=None),
        "rows": rows,
    }


def _event(index: int, event: Any) -> dict[str, Any]:
    found = event.get("EventOccurrences", []) if isinstance(event, Mapping) else None
    if not isinstance(found, list) or not all(isinstance(o, Mapping) for o in found):
        raise ValidationError(f"event {index}: not an event with EventOccurrences")
    live = [o for o in found if not o.get("deletedAt")]
    days = sorted(str(o["eventDate"])[:10] for o in live if o.get("eventDate"))
    # A status that was not sent is unknown, not active.
    status = Counter(str(o.get("status") or "unknown") for o in live)
    return {
        "id": event.get("id"),
        "title": event.get("title"),
        "status": event.get("status") or "unknown",
        "occurrences": len(live),
        "by_status": dict(status),
        "deleted": len(found) - len(live),
        "slots": sum(o["slots"] for o in live if isinstance(o.get("slots"), int)),
        "first": days[0] if days else None,
        "last": days[-1] if days else None,
    }
