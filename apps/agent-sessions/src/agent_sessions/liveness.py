"""One conservative answer to whether a worker is already owned by a live engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_sessions.queue import AlertStore
from agent_sessions.routes import Routes, Worker


@dataclass(frozen=True)
class Probe:
    worker: Worker | None
    readable: bool
    reason: str = ""


def probe(runtime: Any, spec: Any, record: dict[str, Any]) -> tuple[bool, bool, str]:
    method = getattr(runtime, "live", None)
    if not callable(method):
        return False, False, f"{runtime.key} cannot report worker liveness"
    try:
        return bool(method(spec, record)), True, ""
    except Exception as exc:  # noqa: BLE001
        return False, False, f"could not read {runtime.key} liveness: {exc}"


def find(routes: Routes, store: AlertStore, planned: Worker) -> Probe:
    """Find a live engine, or refuse to guess when one cannot be inspected."""
    profile = routes.profiles.get(planned.profile)
    if profile is None:
        return Probe(None, True)
    for engine in profile.engines:
        candidate = profile.instance(planned.session, engine)
        record = store.worker_record(planned.session, engine, default_engine=profile.engine)
        live, readable, reason = probe(candidate.runtime, candidate.spec, record)
        if not readable:
            return Probe(None, False, reason)
        if live:
            return Probe(candidate, True, f"live on {engine}")
    return Probe(None, True)
