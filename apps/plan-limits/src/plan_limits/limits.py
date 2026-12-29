"""The limits of a plan, asked of each program when they are asked for. Nothing is kept here.

Measured on Claude Code 2.1.357 and Codex 0.13x, 2026-12-25:

- **Claude Code** answers ``claude -p /usage --output-format json --no-session-persistence``
  without a request to the model (``num_turns: 0``, cost 0) and without saving a session, in
  about 3.5 s. Its ``result`` is text: ``Current week (all models): 1% used · day 3 of 7 ·
  resets Dec 30, 1am (America/Lima)``. It is read now, so ``at`` is now. ``--bare`` is not
  used: it does not sign in, and the text then has no limits.
- **Codex** writes ``rate_limits`` in each ``token_count`` event of a session's rollout,
  ``primary`` and ``secondary`` with ``used_percent``, ``window_minutes`` and ``resets_at``;
  a reading is as old as that answer.

A window whose ``resets_at`` has passed has started again, at a use not known: its percent is
not given (``state: reset``) rather than an old one.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WINDOWS = {300: "5h", 10080: "week"}
"""Codex's window, in minutes, by its name here."""
CLAUDE_ASK = ("-p", "/usage", "--output-format", "json", "--no-session-persistence")
CLAUDE_TIMEOUT = 30
CLAUDE_LINES = {
    "Current session": "5h",
    "Current week (all models)": "week",
}
"""The lines of ``/usage`` by their window here. The week's is measured; the session's is how
Claude Code names the 5 h window, not yet seen in this text: a line not found is not given."""
_LINE = re.compile(r"^(?P<name>[^:]+): (?P<percent>\d+(?:\.\d+)?)% used(?P<rest>.*)$")
_RESETS = re.compile(
    r"resets (?:(?P<month>[A-Z][a-z]{2}) (?P<day>\d{1,2}), )?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?P<half>am|pm) \((?P<zone>[^)]+)\)"
)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
TAIL = 512 * 1024
"""Bytes of a rollout's end that are read: its last events."""
ROLLOUTS = 5
"""Newest rollouts looked into: one just begun has none yet."""
SENSORS = ("claude.5h", "claude.week", "codex.5h", "codex.week")


@dataclass(frozen=True)
class Limit:
    engine: str
    window: str
    percent: float | None
    """Of the window used; ``None`` once it has reset."""
    resets_at: float | None
    at: float
    """When it was read by its program: epoch seconds."""
    state: str
    """``ok``, or ``reset``: the window began again after it was read."""

    @property
    def sensor(self) -> str:
        return f"{self.engine}.{self.window}"

    def shown(self) -> dict[str, Any]:
        return {"sensor": self.sensor, **asdict(self)}


def claude_program(environ: dict[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    return env.get("PLAN_LIMITS_CLAUDE") or "claude"


def codex_home(environ: dict[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("CODEX_HOME") or Path.home() / ".codex")


def _limit(engine: str, window: str, percent: Any, resets: Any, at: float, now: float) -> Limit:
    resets_at = float(resets) if isinstance(resets, int | float) else None
    gone = resets_at is not None and resets_at <= now
    used = float(percent) if isinstance(percent, int | float) and not gone else None
    return Limit(engine, window, used, resets_at, at, "reset" if gone else "ok")


def ask_claude(program: str) -> str | None:
    """The text of ``/usage``; ``None`` when Claude Code is not there or does not answer. It runs
    in a folder of its own, made and removed here, so that no project's settings are read."""
    with tempfile.TemporaryDirectory(prefix="plan-limits-") as folder:
        try:
            done = subprocess.run(
                [program, *CLAUDE_ASK],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        return None
    result = answer.get("result") if isinstance(answer, dict) else None
    return result if isinstance(result, str) and not answer.get("is_error") else None


def resets_at(text: str, now: float) -> float | None:
    """``resets Dec 30, 1am (America/Lima)`` as epoch seconds: the next such moment. Without a
    date it is the next such hour; a zone not known is no time rather than a wrong one."""
    found = _RESETS.search(text)
    if found is None:
        return None
    try:
        zone = ZoneInfo(found["zone"])
    except (ZoneInfoNotFoundError, ValueError):
        return None
    hour = int(found["hour"]) % 12 + (12 if found["half"] == "pm" else 0)
    minute = int(found["minute"] or 0)
    here = datetime.fromtimestamp(now, zone)
    try:
        if found["month"]:
            month = _MONTHS.index(found["month"]) + 1
            when = here.replace(
                month=month,
                day=int(found["day"]),
                hour=hour,
                minute=minute,
                second=0,
                microsecond=0,
            )
            if when.timestamp() < now - 86400:
                when = when.replace(year=when.year + 1)
        else:
            when = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if when.timestamp() < now:
                when += timedelta(days=1)
    except ValueError:
        return None
    return when.timestamp()


def claude(text: str | None, now: float | None = None) -> list[Limit]:
    """The windows of ``/usage``'s text; nothing when there is none."""
    now = time.time() if now is None else now
    found = []
    for line in (text or "").splitlines():
        match = _LINE.match(line.strip())
        window = CLAUDE_LINES.get(match["name"]) if match else None
        if match and window:
            found.append(
                _limit(
                    "claude",
                    window,
                    float(match["percent"]),
                    resets_at(match["rest"], now),
                    now,
                    now,
                )
            )
    return sorted(found, key=lambda one: one.window != "5h")


def codex(home: Path, now: float | None = None) -> list[Limit]:
    """The last ``rate_limits`` of the newest rollouts that have one."""
    now = time.time() if now is None else now
    try:
        rollouts = sorted(
            (home / "sessions").glob("*/*/*/*.jsonl"), key=lambda one: one.stat().st_mtime
        )
    except OSError:
        return []
    for rollout in reversed(rollouts[-ROLLOUTS:]):
        found = _last_limits(rollout)
        if found is None:
            continue
        at, limits = found
        out = []
        for key in ("primary", "secondary"):
            one = limits.get(key)
            if isinstance(one, dict) and one.get("window_minutes") in WINDOWS:
                window = WINDOWS[one["window_minutes"]]
                out.append(
                    _limit("codex", window, one.get("used_percent"), one.get("resets_at"), at, now)
                )
        if out:
            return out
    return []


def _last_limits(rollout: Path) -> tuple[float, dict[str, Any]] | None:
    try:
        with rollout.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - TAIL))
            tail = handle.read().decode("utf-8", "replace")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        if '"rate_limits"' not in line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue  # the first line of the tail is cut
        payload = event.get("payload") if isinstance(event, dict) else None
        limits = payload.get("rate_limits") if isinstance(payload, dict) else None
        stamp = event.get("timestamp")
        if isinstance(limits, dict) and isinstance(stamp, str):
            try:
                return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp(), limits
            except ValueError:
                continue
    return None


def everything(environ: dict[str, str] | None = None, now: float | None = None) -> list[Limit]:
    """Every limit known, Claude's first; one never read is not there."""
    return [
        *claude(ask_claude(claude_program(environ)), now),
        *codex(codex_home(environ), now),
    ]
