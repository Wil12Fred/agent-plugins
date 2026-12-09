"""The usage log and the budgets that read it.

One JSON line per request: time, profile, backend, model, endpoint, tokens, cost estimate,
latency, status, and what a translator dropped. **No bodies**, unless ``log_bodies`` is on,
and then they go to a separate file created 0600.

Budgets (open decision 2 of the spec, decided **soft by default**): a profile whose spending
today (UTC) reached ``budget.daily_usd`` is warned about on stderr and in the log line
(``over_budget``); with ``mode = "hard"`` it is refused with ``budget`` instead. Soft is the
default because the cost is an *estimate* from configured prices: refusing work on an
estimate the operator never checked would stop a session on arithmetic, not on money.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from logging import getLogger
from pathlib import Path
from typing import Any

from model_gateway.errors import GatewayError
from model_gateway.ports import Prices, Profile

_log = getLogger(__name__)


def cost(prices: Prices | None, input_tokens: int, output_tokens: int) -> float:
    if prices is None:
        return 0.0
    return round((input_tokens * prices.input + output_tokens * prices.output) / 1_000_000, 6)


def _day(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d")


@dataclass
class Ledger:
    """Appends to the usage log and keeps today's spending per profile."""

    path: Path
    bodies: Path | None = None

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._spent: dict[tuple[str, str], float] = {}
        today = _day(time.time())
        for row in read(self.path):
            if _day(float(row.get("time", 0))) == today:
                key = (today, str(row.get("profile", "")))
                self._spent[key] = self._spent.get(key, 0.0) + float(row.get("cost_estimate", 0))

    def spent(self, profile: str) -> float:
        with self._lock:
            return self._spent.get((_day(time.time()), profile), 0.0)

    def admit(self, profile: Profile) -> bool:
        """Whether ``profile`` is within its budget. Hard: refuses. Soft: says so, admits."""
        if profile.budget is None:
            return True
        spent = self.spent(profile.name)
        if spent < profile.budget.daily_usd:
            return True
        message = (
            f"profile {profile.name}: today's estimated spending {spent:.4f} reached its "
            f"budget {profile.budget.daily_usd:g}"
        )
        if profile.budget.mode == "hard":
            raise GatewayError("budget", message)
        _log.warning("%s (soft budget: allowed)", message)
        return False

    def record(self, row: Mapping[str, Any], bodies: Mapping[str, Any] | None = None) -> None:
        stamp = float(row.get("time", time.time()))
        line = {"time": stamp, **row}
        with self._lock:
            key = (_day(stamp), str(row.get("profile", "")))
            self._spent[key] = self._spent.get(key, 0.0) + float(row.get("cost_estimate", 0))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, separators=(",", ":")) + "\n")
            if self.bodies is not None and bodies is not None:
                fd = os.open(self.bodies, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, "a", encoding="utf-8") as out:
                    out.write(json.dumps({"time": stamp, **bodies}) + "\n")


def read(path: Path) -> Iterator[dict[str, Any]]:
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield row


def since(text: str, now: float | None = None) -> float:
    """``30m``, ``12h``, ``1d``, ``2w`` -> the epoch seconds that long ago."""
    units = {"m": 60, "h": 3600, "d": 86400, "w": 604800}
    text = text.strip()
    if len(text) < 2 or text[-1] not in units or not text[:-1].isdigit():
        raise ValueError("expected a number and a unit: m, h, d or w (e.g. 1d)")
    span = timedelta(seconds=int(text[:-1]) * units[text[-1]])
    return (now if now is not None else time.time()) - span.total_seconds()


def summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per profile and model: requests, tokens, cost, failures."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (str(row.get("profile", "")), str(row.get("model", "")))
        found = out.setdefault(
            key,
            {
                "profile": key[0],
                "model": key[1],
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_estimate": 0.0,
                "failed": 0,
            },
        )
        found["requests"] += 1
        found["input_tokens"] += int(row.get("input_tokens", 0) or 0)
        found["output_tokens"] += int(row.get("output_tokens", 0) or 0)
        found["cost_estimate"] = round(
            found["cost_estimate"] + float(row.get("cost_estimate", 0)), 6
        )
        if str(row.get("status", "")) not in {"ok", "200"}:
            found["failed"] += 1
    return sorted(out.values(), key=lambda r: (r["profile"], r["model"]))
