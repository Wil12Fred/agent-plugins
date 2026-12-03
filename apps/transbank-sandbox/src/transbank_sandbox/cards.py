"""The test cards Transbank publishes for its integration environment (README, source T1)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Card:
    kind: str
    number: str
    cvv: str
    expiry: str
    outcome: str

    def row(self) -> dict[str, Any]:
        return asdict(self)


ANY = "any"
NONE = ""
CARDS = (
    Card("Visa", "4051885600446623", "123", ANY, "approved"),
    Card("American Express", "370000000002032", "1234", ANY, "approved"),
    Card("Mastercard", "5186059559590568", "123", ANY, "rejected"),
    Card("Redcompra (debit)", "4051884239937763", NONE, NONE, "approved"),
    Card("Redcompra (debit)", "4511346660037060", NONE, NONE, "approved"),
    Card("Redcompra (debit)", "5186008541233829", NONE, NONE, "rejected"),
    Card("Prepaid Visa", "4051886000056590", "123", ANY, "approved"),
    Card("Prepaid Mastercard", "5186174110629480", "123", ANY, "rejected"),
)

AUTHENTICATION = {"rut": "11.111.111-1", "password": "123"}
"""What the bank's test form asks for."""
