"""What ``totalpass`` can be configured with. The default hosts are the documented staging ones."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from opscore import config, rest
from opscore.config import Config, Product, Setting

BOOKING = {
    "production": "booking-api.totalpass.com",
    "staging": "booking-api.staging.totalpass.com",
}
CHECKIN = {
    "production": "gym-service-api.totalpass.com",
    "staging": "gym-service-api.staging.totalpass.com",
}
PRODUCTION = frozenset({BOOKING["production"], CHECKIN["production"]})


def booking(value: Any) -> str:
    return rest.endpoint(value, BOOKING.values())


def checkin(value: Any) -> str:
    return rest.endpoint(value, CHECKIN.values())


def margin(value: Any) -> int:
    found = config.integer(value)
    if not 0 <= found < 24 * 3600:
        raise ValueError("expected 0 to 86399 seconds")
    return found


PRODUCT = Product(
    "totalpass",
    (
        Setting(
            "booking_url",
            booking,
            f"https://{BOOKING['staging']}",
            "Base URL of the booking API. Production needs --confirm-production too.",
            "TOTALPASS_BOOKING_URL",
        ),
        Setting(
            "checkin_url",
            checkin,
            f"https://{CHECKIN['staging']}",
            "Base URL of the check-in API. Production needs --confirm-production too.",
            "TOTALPASS_CHECKIN_URL",
        ),
        Setting(
            "partner_api_key",
            rest.secret,
            None,
            "The integrator's key, given by TotalPass.",
            "TOTALPASS_PARTNER_API_KEY",
            secret=True,
        ),
        Setting(
            "place_api_key",
            rest.secret,
            None,
            "The place's key, given by the gym.",
            "TOTALPASS_PLACE_API_KEY",
            secret=True,
        ),
        Setting(
            "cache_tokens",
            config.flag,
            True,
            "Keep tokens on disk (readable by you only) so each command does not log in again.",
            "TOTALPASS_CACHE_TOKENS",
        ),
        Setting(
            "cache_dir",
            config.path,
            None,
            "Where; empty is $XDG_CACHE_HOME/totalpass.",
            "TOTALPASS_CACHE_DIR",
        ),
        Setting(
            "token_margin",
            margin,
            300,
            "Seconds before the documented 24 hours at which a token is renewed.",
            "TOTALPASS_TOKEN_MARGIN",
        ),
        Setting("timeout", rest.seconds, 30.0, "Seconds a call may take.", "TOTALPASS_TIMEOUT"),
        Setting(
            "retries", rest.retries, 2, "Times a read is repeated; a write never.",
            "TOTALPASS_RETRIES",
        ),
    ),
)  # fmt: skip


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)


def is_production(url: str) -> bool:
    return urlsplit(url).hostname in PRODUCTION


def cache_file(found: Config) -> Path | None:
    if not found["cache_tokens"]:
        return None
    if found["cache_dir"]:
        return Path(found["cache_dir"]) / "tokens.json"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".cache"
    return base / "totalpass" / "tokens.json"
