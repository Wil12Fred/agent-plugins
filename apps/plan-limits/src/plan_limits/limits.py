"""The limits of a plan, as each program last saw them.

Neither program has a command that says so; each writes it somewhere as it works (measured on
Claude Code 2.1.357 and Codex 0.13x, 2026-12-25):

- **Claude Code** gives its status line command ``rate_limits.five_hour`` and ``.seven_day``,
  each ``{used_percentage, resets_at}``, on a plan that has them and once a session has answered.
  The status line keeps it in ``$XDG_STATE_HOME/plan-limits/claude.json`` as
  ``{rate_limits, at}``: nothing else writes it.
- **Codex** writes ``rate_limits`` in each ``token_count`` event of a session's rollout,
  ``primary`` and ``secondary`` with ``used_percent``, ``window_minutes`` and ``resets_at``.

A reading is as old as the last answer. A window whose ``resets_at`` has passed has started
again, at a use not known: its percent is not given (``state: reset``) rather than an old one.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

WINDOWS = {300: "5h", 10080: "week"}
"""Codex's window, in minutes, by its name here."""
CLAUDE_WINDOWS = {"five_hour": "5h", "seven_day": "week"}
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


def state_home(environ: dict[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")


def codex_home(environ: dict[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("CODEX_HOME") or Path.home() / ".codex")


def _limit(engine: str, window: str, percent: Any, resets: Any, at: float, now: float) -> Limit:
    resets_at = float(resets) if isinstance(resets, int | float) else None
    gone = resets_at is not None and resets_at <= now
    used = float(percent) if isinstance(percent, int | float) and not gone else None
    return Limit(engine, window, used, resets_at, at, "reset" if gone else "ok")


def claude(path: Path, now: float | None = None) -> list[Limit]:
    """What the status line kept; nothing when it never did."""
    now = time.time() if now is None else now
    try:
        kept = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    limits = kept.get("rate_limits") if isinstance(kept, dict) else None
    at = kept.get("at") if isinstance(kept, dict) else None
    if not isinstance(limits, dict) or not isinstance(at, int | float):
        return []
    found = []
    for key, window in CLAUDE_WINDOWS.items():
        one = limits.get(key)
        if isinstance(one, dict):
            found.append(
                _limit("claude", window, one.get("used_percentage"), one.get("resets_at"), at, now)
            )
    return found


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
        *claude(state_home(environ) / "plan-limits" / "claude.json", now),
        *codex(codex_home(environ), now),
    ]
