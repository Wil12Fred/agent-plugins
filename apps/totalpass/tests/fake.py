"""Answers written by hand after the public reference; nothing here was recorded."""

from __future__ import annotations

import json
from typing import Any

from opscore.rest import Request, Response

PARTNER = "partner-key-of-a-test"
PLACE = "place-key-of-a-test"

EVENTS: list[dict[str, Any]] = [
    {
        "id": 1,
        "title": "Yoga",
        "status": "ACTIVE",
        "Places": {"id": 1, "placeApiKey": PLACE},
        "EventOccurrences": [
            {"id": 1, "eventDate": "2030-01-02T03:00:00.000Z", "status": "ACTIVE", "slots": 4},
            {"id": 2, "eventDate": "2030-01-01T03:00:00.000Z", "status": "HIDDEN", "slots": 2},
            {
                "id": 3,
                "eventDate": "2029-01-01T03:00:00.000Z",
                "status": "ACTIVE",
                "slots": 9,
                "deletedAt": "2029-01-01T00:00:00.000Z",
            },
        ],
    },
    {"id": 2, "title": "Box", "status": "HIDDEN", "EventOccurrences": [{"slots": 1}]},
]
SLOT = {
    "_id": "s1",
    "userId": 7,
    "status": "active",
    "user": {"name": "A Person", "email": "person@example.com", "document_number": "000"},
}
BOOKING = {
    "event": {"id": "e1", "title": "Yoga", "plan_code": "P1"},
    "place": {"place": "p1", "name": "A place"},
    "user": {"name": "A Person", "email": "person@example.com"},
    "slot": {
        "id": "s1",
        "status": "active",
        "date": "2030-01-01T00:00:00.000Z",
        "seat": {"externalReference": "A1"},
        "confirmation_url": "https://example.com/confirm/s1",
    },
}
CHECK_IN = {
    "type": "CHECK_IN_CREATED",
    "endpoint": "https://example.com/secret-token",
    "check_in": {"started_at": "t1", "plan_code": "P1", "expires_at": "t2"},
    "place": {"place": "p1"},
    "user": {"name": "A Person"},
}
OCCURRENCE: dict[str, Any] = {
    "title": "Yoga",
    "responsible": "Somebody",
    "duration": 45,
    "slots": 1,
    "planId": 1,
    "timezone": "pt-BR",
    "eventDate": "2030-01-01",
    "startTime": "08:30 AM",
}
EVENT: dict[str, Any] = {
    "title": "Yoga",
    "responsible": "Somebody",
    "duration": 45,
    "slots": 1,
    "planId": 1,
    "timezone": "es-MX",
    "startDate": "2030-01-01",
    "endDate": "2030-02-01",
    "frequencyOptions": [{"weekday": 4, "startTime": ["03:00 PM"]}],
}


class Service:
    """Logs in, numbering its tokens, and answers the rest from ``answers``."""

    def __init__(self, *answers: Response) -> None:
        self.answers = list(answers)
        self.logins = 0
        self.seen: list[Request] = []

    def __call__(self, request: Request) -> Response:
        self.seen.append(request)
        if request.url.endswith("/partner/auth"):
            self.logins += 1
            return Response(201, json.dumps({"token": f"token-{self.logins}"}).encode())
        return self.answers.pop(0) if self.answers else Response(200, b"{}")

    @property
    def calls(self) -> list[Request]:
        return [r for r in self.seen if not r.url.endswith("/partner/auth")]


def ok(data: Any) -> Response:
    return Response(200, json.dumps(data).encode())
