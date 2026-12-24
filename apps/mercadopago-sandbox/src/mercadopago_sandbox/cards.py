"""Published test cards per country, and the outcome each cardholder name asks for (README).

Any card goes with any outcome. The set has changed over time: read the page before a run.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from opscore.errors import ValidationError

EXPIRY = "11/30"


@dataclass(frozen=True)
class Card:
    site: str
    kind: str
    brand: str
    number: str
    cvv: str = "123"
    expiry: str = EXPIRY

    def row(self) -> dict[str, Any]:
        return asdict(self)


def _amex(site: str, number: str) -> Card:
    return Card(site, "credit", "American Express", number, "1234")


CARDS = (
    Card("ar", "credit", "Mastercard", "5031755734530604"),
    Card("ar", "credit", "Visa", "4509953566233704"),
    _amex("ar", "371180303257522"),
    Card("ar", "debit", "Mastercard", "5287338310253304"),
    Card("ar", "debit", "Visa", "4002768694395619"),
    Card("br", "credit", "Mastercard", "5480832801033311"),
    Card("br", "credit", "Visa", "4235647728025682"),
    _amex("br", "375365153556885"),
    Card("br", "debit", "Elo", "5067766783888311"),
    Card("cl", "credit", "Mastercard", "5416752602582580"),
    Card("cl", "credit", "Visa", "4998470470658262"),
    _amex("cl", "375778174461804"),
    Card("cl", "debit", "Mastercard", "5597791754640466"),
    Card("co", "credit", "Mastercard", "5254133674403564"),
    Card("co", "credit", "Visa", "4013540682746260"),
    Card("co", "debit", "Visa", "4912684063091904"),
    Card("mx", "credit", "Mastercard", "5474925432670366"),
    Card("mx", "credit", "Visa", "4075595716483764"),
    _amex("mx", "371180303257522"),
    Card("mx", "debit", "Mastercard", "5579053461482647"),
    Card("mx", "debit", "Visa", "4189141221267633"),
    Card("pe", "credit", "Mastercard", "5031755734530604"),
    Card("pe", "credit", "Visa", "4009175332806176"),
    _amex("pe", "371180303257522"),
    Card("pe", "debit", "Mastercard", "5178781622202455"),
    Card("uy", "credit", "Mastercard", "5031755734530604"),
    Card("uy", "credit", "Visa", "4509953566233704"),
    Card("uy", "debit", "Visa", "4410103672436886"),
)
SITES = tuple(sorted({c.site for c in CARDS}))

OUTCOMES = {
    "APRO": "approved",
    "OTHE": "declined: general error",
    "CONT": "pending",
    "CALL": "declined: needs authorisation",
    "FUND": "declined: insufficient amount",
    "SECU": "declined: security code",
    "EXPI": "declined: due date",
    "FORM": "declined: form error",
    "CARD": "rejected: missing card_number",
    "INST": "rejected: invalid installments",
    "DUPL": "rejected: duplicate payment",
    "LOCK": "rejected: disabled card",
    "CTNA": "rejected: card type not permitted",
    "ATTE": "rejected: PIN attempts exceeded",
    "BLAC": "rejected: blacklist",
    "UNSU": "not supported",
    "TEST": "applies amount rules",
}
"""Typed as the cardholder's first and last name."""

DOCUMENT = "123456789"
"""Document number published for APRO and OTHE; none is for the others."""


def of(site: str) -> list[Card]:
    if site not in SITES:
        raise ValidationError(f"site: expected one of: {', '.join(SITES)}")
    return [c for c in CARDS if c.site == site]


def outcomes() -> list[dict[str, str]]:
    return [
        {"name": n, "outcome": o, "document": DOCUMENT if n in ("APRO", "OTHE") else ""}
        for n, o in OUTCOMES.items()
    ]
