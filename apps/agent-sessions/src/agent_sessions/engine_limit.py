"""Choose a worker's engine at launch from the configured plan usage."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from opscore.errors import ConfigError

TIMEOUT = 45.0


@dataclass(frozen=True)
class Choice:
    engine: str
    reason: str = ""


def _rows(output: str) -> list[Mapping[str, Any]] | None:
    try:
        data: Any = json.loads(output)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data.get("data")
    if not isinstance(data, list) or not all(isinstance(row, Mapping) for row in data):
        return None
    return list(data)


def usage(
    command: Sequence[str], *, now: float | None = None, run: Callable[..., Any] = subprocess.run
) -> tuple[dict[str, float], str]:
    """Return the highest fresh percentage per engine, or an explanation for unknown data."""
    try:
        result = run(
            list(command), capture_output=True, text=True, timeout=TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, FileNotFoundError):
            return {}, f"limits command not found: {command[0] if command else '<empty>'}"
        return {}, f"limits unavailable: {exc}"
    if result.returncode != 0:
        return {}, f"limits command failed ({result.returncode})"
    rows = _rows(result.stdout)
    if rows is None:
        return {}, "limits returned invalid JSON"
    current = time.time() if now is None else now
    found: dict[str, float] = {}
    for row in rows:
        engine = row.get("engine")
        percent = row.get("percent")
        resets_at = row.get("resets_at")
        if not isinstance(engine, str) or not isinstance(percent, int | float):
            continue
        if not isinstance(resets_at, int | float) or float(resets_at) <= current:
            continue
        found[engine] = max(found.get(engine, 0.0), float(percent))
    return found, "" if found else "limits unknown or stale"


def choices(
    profiles: Mapping[str, Any], command: Sequence[str], *, now: float | None = None
) -> dict[str, Choice]:
    """Plan a choice for every limited profile; malformed profiles are refused during parsing."""
    limited = {name: profile for name, profile in profiles.items() if profile.limit is not None}
    if not limited:
        return {}
    found, problem = usage(command, now=now)
    planned: dict[str, Choice] = {}
    for name, profile in limited.items():
        default, limit = profile.engine, int(profile.limit)
        percent = found.get(default)
        if percent is None:
            planned[name] = Choice(
                default,
                f"{problem or f'{default} limit unknown'}; using {default}",
            )
            continue
        if percent < limit:
            planned[name] = Choice(default, f"{default} at {percent:g}%, limit {limit}: {default}")
            continue
        alternative = profile.alternative
        if alternative is None:
            raise ConfigError(f"{profile.where}: key 'alternative' is required with 'limit'")
        covered_keys = tuple(getattr(alternative, "covered", ()))
        covered = f"; covered keys: {', '.join(covered_keys)}" if covered_keys else ""
        alt_percent = found.get(alternative.engine)
        if alt_percent is None:
            reason = (
                f"{default} at {percent:g}%, limit {limit}: "
                f"{alternative.engine} limit unknown; using {alternative.engine}{covered}"
            )
            planned[name] = Choice(alternative.engine, reason)
        elif alt_percent >= 100:
            reason = (
                f"{default} at {percent:g}%, limit {limit}: "
                f"{alternative.engine} is also over its limit; using {default}"
            )
            planned[name] = Choice(default, reason)
        else:
            planned[name] = Choice(
                alternative.engine,
                f"{default} at {percent:g}%, limit {limit}: {alternative.engine}{covered}",
            )
    return planned
