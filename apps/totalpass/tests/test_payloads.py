"""What the documentation allows, refused before it is sent."""

from __future__ import annotations

from typing import Any

import pytest
from fake import BOOKING, CHECK_IN, EVENT, EVENTS, OCCURRENCE
from opscore.errors import ValidationError

from totalpass import operations, payloads, webhooks
from totalpass.summary import summarise


def test_documented_bodies_are_accepted_as_they_are() -> None:
    assert operations.create_event(EVENT).body == EVENT
    assert operations.create_occurrence(OCCURRENCE).body == OCCURRENCE
    window = {"minTimeToBook": "2029-12-01 08:00 AM", "maxTimeToBook": "2030-01-01 08:29 AM"}
    full = {
        **OCCURRENCE,
        "bookingWindow": window,
        "maxTimeToCancel": "2029-12-31 08:00 PM",
        "status": "HIDDEN",
        "seatMapId": None,
        "externalReference": "x",
    }
    assert operations.create_occurrence(full).body == full


@pytest.mark.parametrize(
    "change",
    [
        {"title": " "},
        {"duration": 0},
        {"duration": 1.5},
        {"slots": -1},
        {"slots": True},
        {"timezone": "UTC"},
        {"status": "active"},
        {"eventDate": "2030-1-1"},
        {"eventDate": "01/01/2030"},
        {"startTime": "15:00"},
        {"startTime": "13:00 PM"},
        {"maxTimeToCancel": "2030-01-01T08:00:00Z"},
        {"unknown": 1},
        {"bookingWindow": {"minTimeToBook": "2029-12-01 08:00 AM"}},
        {
            "bookingWindow": {
                "minTimeToBook": "2029-12-02 08:00 AM",
                "maxTimeToBook": "2029-12-01 08:00 AM",
            }
        },
        {  # at the class, not a minute before
            "bookingWindow": {
                "minTimeToBook": "2029-12-01 08:00 AM",
                "maxTimeToBook": "2030-01-01 08:30 AM",
            }
        },
    ],
)
def test_a_wrong_occurrence_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        operations.create_occurrence({**OCCURRENCE, **change})


@pytest.mark.parametrize("missing", sorted(OCCURRENCE))
def test_a_required_field_is_named(missing: str) -> None:
    body = {k: v for k, v in OCCURRENCE.items() if k != missing}
    with pytest.raises(ValidationError, match=missing):
        operations.create_occurrence(body)


@pytest.mark.parametrize(
    "change",
    [
        {"endDate": "2029-01-01"},
        {"frequencyOptions": []},
        {"frequencyOptions": [{"weekday": 7, "startTime": ["03:00 PM"]}]},
        {"frequencyOptions": [{"weekday": 1, "startTime": ["15:00"]}]},
        {"frequencyOptions": [{"weekday": 1}]},
    ],
)
def test_a_wrong_event_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        operations.create_event({**EVENT, **change})


def test_deactivating_says_that_it_deletes_reservations() -> None:
    """Rule: it has to be accepted by name. Control: hiding asks nothing."""
    with pytest.raises(ValidationError, match="deletes the reservations"):
        operations.set_status(["a"], "INACTIVE")
    assert "deleting" in operations.set_status(["a"], "INACTIVE", accept_deleted=True).what
    assert operations.set_status(["a"], "HIDDEN").body == {
        "occurrencesToUpdate": [{"occurrenceUuid": "a", "status": "HIDDEN"}]
    }


def test_a_status_batch_is_1_to_20_different_occurrences() -> None:
    operations.set_status([str(i) for i in range(20)], "ACTIVE")
    for ids in ([], [str(i) for i in range(21)], ["a", "a"]):
        with pytest.raises(ValidationError):
            operations.set_status(ids, "ACTIVE")


def test_a_period_has_two_ends_and_30_days() -> None:
    call = operations.slots(start="2030-01-01", end="2030-01-31", occurrence="o")
    assert call.params == {
        "eventOccurrenceUuid": "o",
        "slotDateFrom": "2030-01-01",
        "slotDateTo": "2030-01-31",
    }
    for query in (
        {"start": "2030-01-01"},
        {"end": "2030-01-01"},
        {"start": "2030-01-01", "end": "2030-02-01"},
        {"start": "2030-01-02", "end": "2030-01-01"},
    ):
        with pytest.raises(ValidationError):
            operations.slots(**query)


def test_a_denial_gives_an_enumerated_reason_or_none() -> None:
    assert operations.confirm_slot("s", "denied", "class_overbooked").body == {
        "state": "denied",
        "reason": "class_overbooked",
    }
    assert operations.confirm_slot("s", "confirmed").body == {"state": "confirmed"}
    for state, reason in (("denied", "because"), ("maybe", "")):
        with pytest.raises(ValidationError):
            operations.confirm_slot("s", state, reason)


@pytest.mark.parametrize("bad", ["", " ", "..", "."])
def test_an_id_stays_one_segment(bad: str) -> None:
    """Rule: an id can never reach another endpoint. Control: an odd one is escaped."""
    with pytest.raises(ValidationError):
        operations.cancel_slot(bad)
    assert operations.cancel_slot("../events/1?x").path == "/partner/slot/..%2Fevents%2F1%3Fx"


@pytest.mark.parametrize("bad", ["http://a.test", "https://", "ftp://a.test", "https://u:p@a.test"])
def test_people_are_only_sent_to_https(bad: str) -> None:
    for make in (operations.subscribe, operations.create_checkin_webhook):
        with pytest.raises(ValidationError):
            make(bad)
        assert make("https://a.test/hook").body


def test_capacity_changes_something() -> None:
    assert operations.set_capacity("o", 0).body == {"slots": 0}
    assert operations.set_capacity("o", None, ["A1"]).body == {"availablePositions": ["A1"]}
    with pytest.raises(ValidationError):
        operations.set_capacity("o", None)


# --- summary and notifications --------------------------------------------------
def test_a_summary_counts_what_lives() -> None:
    """Rule: a deleted occurrence is nothing else; an unsent status is unknown, not active."""
    found = summarise(EVENTS)
    assert found["events"] == 2 and found["events_by_status"] == {"ACTIVE": 1, "HIDDEN": 1}
    assert found["occurrences"] == 3 and found["deleted_occurrences"] == 1
    assert found["occurrences_by_status"] == {"ACTIVE": 1, "HIDDEN": 1, "unknown": 1}
    assert found["slots"] == 7
    assert (found["first"], found["last"]) == ("2030-01-01", "2030-01-02")


def test_an_empty_place_is_not_an_error_and_another_shape_is() -> None:
    assert summarise([])["events"] == 0
    for bad in ({}, None, [1], [{"EventOccurrences": 1}], [{"EventOccurrences": [1]}]):
        with pytest.raises(ValidationError):
            summarise(bad)


def test_a_notification_is_read_without_the_person() -> None:
    found = webhooks.read(BOOKING)
    assert found["slot"] == "s1" and found["seat"] == "A1" and found["asks_confirmation"]
    check = webhooks.read(CHECK_IN)
    assert check["kind"] == "check-in" and check["expires_at"] == "t2"
    for shown in (found, check):
        assert "Person" not in str(shown) and "secret-token" not in str(shown)


@pytest.mark.parametrize("bad", [[], {}, {"type": "OTHER"}, {**BOOKING, "slot": {}}, {"event": 1}])
def test_an_unknown_notification_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        webhooks.read(bad)


def test_reasons_are_the_published_ones() -> None:
    assert len(payloads.REASONS) == 9 and "user_not_elegible" in payloads.REASONS
