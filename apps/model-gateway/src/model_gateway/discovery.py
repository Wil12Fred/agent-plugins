"""Backends and translators, found by entry point. One that fails to load is logged and skipped."""

from __future__ import annotations

from importlib.metadata import entry_points
from logging import getLogger
from typing import Any

from model_gateway.ports import BackendKind, Translator

BACKENDS = "model_gateway.backends"
TRANSLATORS = "model_gateway.translators"

_log = getLogger(__name__)


def _load(group: str, port: type[Any]) -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    for point in entry_points(group=group):
        try:
            loaded = point.load()
        except Exception as exc:  # noqa: BLE001 - a broken plugin must not stop the others
            _log.warning("%s: %s failed to load: %s", group, point.name, exc)
            continue
        if not isinstance(loaded, port):
            _log.warning("%s: %s does not satisfy %s; skipped", group, point.name, port.__name__)
            continue
        found.append((point.name, loaded))
    return found


def backends() -> dict[str, BackendKind]:
    """Every installed backend kind, by its key."""
    return {kind.key: kind for _, kind in _load(BACKENDS, BackendKind)}


def translators() -> list[Translator]:
    return [t for _, t in _load(TRANSLATORS, Translator)]
