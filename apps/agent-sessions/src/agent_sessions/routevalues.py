"""The values a routes file may hold; every refusal names the file, the route and the key."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError


def ids(raw: Mapping[str, Any], key: str, where: str, *, required: bool) -> frozenset[str]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise ConfigError(
            f"{where}: key {key!r} must be a list of non-empty strings",
            detail=f'example: {key} = ["C0123456789"]',
        )
    ids = frozenset(x.strip() for x in value)
    if required and not ids:
        raise ConfigError(f"{where}: key {key!r} must not be empty")
    return ids


def text(value: Any, where: str, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: key {key!r} must be a non-empty string")
    return value.strip()


def absolute(value: Any, where: str, key: str) -> Path:
    path = Path(text(value, where, key)).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            f"{where}: key {key!r} must be an absolute path, got {str(path)!r}",
            detail="the listener and the worker run in different directories; a relative "
            "path would mean two different files",
        )
    return path


def number(raw: Mapping[str, Any], key: str, default: float, where: str, *, zero: bool) -> float:
    value = raw.get(key, default)
    ok = not isinstance(value, bool) and isinstance(value, int | float)
    if not ok or value < 0 or (value == 0 and not zero):
        bound = ">= 0 (0 turns it off)" if zero else "> 0"
        raise ConfigError(f"{where}: key {key!r} must be a number {bound}, got {value!r}")
    return float(value)


def channel_triggers(value: Any, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ConfigError(
            f"{where}: key 'channel_triggers' must be a table",
            detail='example: channel_triggers = { C0123456789 = "*" }',
        )
    return {
        text(channel, where, "channel_triggers"): text(trigger, where, "channel_triggers")
        for channel, trigger in value.items()
    }
