"""Which models there are: what each engine discovers at run time, numbered, as ``engine:model``.

An engine that can answer keyed sessions may have ``models(keys) -> [{id, label, available,
reason, context_window?}]`` (:class:`agent_sessions.ports.WorkerRuntime`): the models it can be
given now, each with whether it can answer and why not, and how many tokens it holds at once
when the engine can say. ``keys`` are a profile's launch keys for it (an engine that asks a
service which models there are reads its address there); ``{}`` when no profile is in
question. One that raises cannot answer at all now: its message is the reason every model
of it is unavailable. What it says is kept :data:`TTL` seconds: a listing asked for on every
request must not start a process each time.

A keyed profile that offers models (:class:`agent_sessions.keyed.Models`) offers those of the
discovered ones it allows, and the ones it names itself (``default``, ``[[models]]``),
discovered or not: an engine that cannot list its models still runs the ones its owner named,
and says so. A profile of one ``engine`` offers one model, ``<engine>:<its model key's value,
or "default">``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from agent_sessions import keyed as keyed_mod

TTL = 60.0
DEFAULT_MODEL = "default"
"""The model part of a one-engine profile's id when it sets no model: the engine's own."""
NOT_LISTED = "not in the models the engine lists; offered because the profile names it"
NOT_CHECKED = "the engine lists no models: offered because the profile names it"


@dataclass(frozen=True)
class Found:
    """What one engine said: its models, or why it cannot answer now."""

    rows: tuple[dict[str, Any], ...] = ()
    problem: str = ""
    at: float = field(default=0.0, compare=False)


_lock = threading.Lock()
_cache: dict[tuple[str, str], Found] = {}
clock: Callable[[], float] = time.monotonic
"""A seam: tests move time."""


def forget() -> None:
    """Drop what was discovered (tests; a caller that must see a change at once)."""
    with _lock:
        _cache.clear()


def discover(runtime: Any, keys: Mapping[str, Any] | None = None) -> Found:
    """What ``runtime`` lists now (``id`` without its engine), kept :data:`TTL` seconds.
    Discovery never raises: an engine that fails is a :attr:`Found.problem`."""
    lister = getattr(runtime, "models", None)
    if not callable(lister):
        return Found()
    mark = (str(runtime.key), json.dumps(dict(keys or {}), sort_keys=True, default=str))
    now = clock()
    with _lock:
        hit = _cache.get(mark)
        if hit is not None and now - hit.at < TTL:
            return hit
    try:
        listed = [_row(r) for r in lister(dict(keys or {})) if isinstance(r, Mapping)]
        found = Found(tuple(r for r in listed if r["id"]), at=now)
    except Exception as exc:  # noqa: BLE001 - an engine that cannot answer is a reason
        found = Found(problem=str(exc) or type(exc).__name__, at=now)
    with _lock:
        _cache[mark] = found
    return found


def _row(raw: Mapping[str, Any]) -> dict[str, Any]:
    window, category = raw.get("context_window"), raw.get("category")
    row = {
        "id": str(raw.get("id") or ""),
        "label": str(raw.get("label") or raw.get("id") or ""),
        "available": bool(raw.get("available", True)),
        "reason": str(raw.get("reason") or ""),
        # The most tokens the model holds at once as its engine runs it; None: not said.
        "context_window": (
            window
            if isinstance(window, int) and not isinstance(window, bool) and window > 0
            else None
        ),
    }
    # The engine's own word for the group; never guessed here, where no engine is known.
    return {**row, "category": category} if isinstance(category, str) and category else row


def engine_models(runtimes: Mapping[str, Any], engines: Sequence[str] = ()) -> list[dict[str, Any]]:
    """Every model the conversing engines (or those named) list, as ``engine:model`` rows,
    numbered from 1 in that order; an engine that cannot answer is one row, ``<engine>:*``."""
    rows: list[dict[str, Any]] = []
    for key, runtime in runtimes.items():
        if (engines and key not in engines) or not keyed_mod.conversant(runtime):
            continue
        found = discover(runtime)
        if found.problem:
            rows.append(_down(key, "*", "*", found.problem))
        for one in found.rows:
            rows.append({**one, "id": f"{key}:{one['id']}", "engine": key})
    return _numbered(rows)


def default_model(profile: Any) -> str:
    """The model a keyed profile's new transcripts run on unless one is asked for."""
    keyed = profile.keyed
    if keyed is not None and keyed.models is not None:
        return str(keyed.models.default)
    runtime, own = profile.engines[profile.engine]
    model_key = str(getattr(runtime, "model_key", "") or "")
    name = str(own.get(model_key) or DEFAULT_MODEL) if model_key else DEFAULT_MODEL
    return f"{profile.engine}:{name}"


def offers(profile: Any, model: str) -> bool:
    """Whether a keyed profile offers ``model`` (``engine:model``)."""
    keyed = profile.keyed
    if keyed is not None and keyed.models is not None:
        return bool(keyed.models.allows(model))
    return model == default_model(profile)


def profile_models(profile: Any) -> tuple[list[dict[str, Any]], str]:
    """``(rows, default id)`` of what a keyed profile offers now, numbered from 1, the models
    it names first."""
    keyed = profile.keyed
    models = keyed.models if keyed is not None else None
    if models is None:
        runtime, own = profile.engines[profile.engine]
        model = default_model(profile)
        name = keyed_mod.split(model)[1]
        return _numbered([_named(discover(runtime, own), profile.engine, name, name)]), model
    rows: dict[str, dict[str, Any]] = {}
    found: dict[str, Found] = {}
    for engine, (runtime, own) in profile.engines.items():
        found[engine] = discover(runtime, own)
        for one in found[engine].rows:
            model = f"{engine}:{one['id']}"
            if models.allows(model):
                rows[model] = {**one, "id": model, "engine": engine}
    named = list(dict.fromkeys([models.default, *(c.id for c in models.listed)]))
    for model in named:
        engine, name = keyed_mod.split(model)
        choice = models.choice(model)
        label = choice.label if choice is not None and choice.label else ""
        row = rows.get(model) or _named(found.get(engine, Found()), engine, name, name)
        rows[model] = {**row, "label": label or row["label"]}
    ordered = [rows.pop(m) for m in named] + list(rows.values())
    return _numbered(ordered), models.default


def _named(found: Found, engine: str, name: str, label: str) -> dict[str, Any]:
    """A model a profile names: as its engine lists it, else available as the engine is."""
    if found.problem:
        return _down(engine, name, label, found.problem)
    row = next((r for r in found.rows if r["id"] == name), None)
    if row is not None:
        return {**row, "id": f"{engine}:{name}", "engine": engine}
    base = {"id": f"{engine}:{name}", "engine": engine, "label": label}
    if not found.rows:
        return {**base, "available": True, "reason": NOT_CHECKED}
    up = any(r["available"] for r in found.rows)
    reasons = [r["reason"] for r in found.rows if r["reason"]]
    return {**base, "available": up, "reason": NOT_LISTED if up else (reasons or [""])[0]}


def _down(engine: str, name: str, label: str, problem: str) -> dict[str, Any]:
    return {
        "id": f"{engine}:{name}",
        "engine": engine,
        "label": label,
        "available": False,
        "reason": problem,
    }


def _numbered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"number": index, **{k: v for k, v in row.items() if k != "number"}}
        for index, row in enumerate(rows, start=1)
    ]
