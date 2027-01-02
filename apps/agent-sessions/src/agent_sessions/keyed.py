"""A keyed profile: one session per key a channel gives, live while its owner writes.

``keyed = true`` in a ``[profile.<name>]`` turns the profile into a pool of sessions named
``<profile>-<key>``, one per key, which a channel creates on the key's first message and
makes it dormant when its owner goes away or stops writing. ``instances`` is then how many may be
**live** at once. Every answer is an object validated against ``output_schema``.

There are no built-in timers: ``archive_offline_after`` and ``archive_idle_after`` are the
owner's choice and both are required, because a guessed value is an answer nobody chose (a
session put to sleep mid-conversation, or one that never is).

A keyed profile's sessions are never started by the service, a route or ``workers start``:
only a channel that talks to keys does, through the runtime's ``converse``.

**Several models.** Instead of one ``engine``, a keyed profile may offer models, each an
``engine:model`` id (``model`` is what the engine's ``model_key`` launch key is given):

.. code-block:: toml

    allow = ["<engine>:*", "<other engine>:<model>"]   # globs over engine:model ids
    default = "<engine>:<model>"                        # required with allow or models
    [[profile.<name>.models]]                           # optional: labels and overrides
    id = "<engine>:<model>"
    label = "Shown to the user"
    # ...any launch key of that engine

Which models there are is discovered at run time (:mod:`agent_sessions.catalog`, each
runtime's ``models``); ``allow`` and the list say which of them the profile offers. Each key's
transcript runs on one model; a new transcript may choose another.
"""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore import jsonschema
from opscore.errors import ConfigError

MODEL_KEYS = frozenset({"allow", "default", "models"})
"""A keyed profile's keys for offering several models instead of one ``engine``."""
KEYS = (
    frozenset({"keyed", "output_schema", "archive_offline_after", "archive_idle_after"})
    | frozenset({"sessions_in", "answer_field", "activity_labels"})
    | MODEL_KEYS
)
"""A profile's own keys for this; all but ``keyed`` are refused on a profile that is not."""
MODEL_ID = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(\S+)$")
"""``engine:model``; the model part may hold anything but spaces (``:`` included)."""
REQUIRED = ("output_schema", "archive_offline_after", "archive_idle_after")
HEADLESS = "headless"
"""The only ``terminal`` a keyed session runs in, for a runtime that has terminals: a turn
answers and exits, so nothing stays open between messages."""
KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
"""A key as a channel may give it: also a file name and part of a session name."""
DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(s|m|h|d)?\s*$")
UNITS = {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0, None: 1.0}


def split(model: str) -> tuple[str, str]:
    """``(engine, model)`` of an ``engine:model`` id; ``ValueError`` when it is not one."""
    found = MODEL_ID.match(model)
    if not found:
        raise ValueError(f"{model!r} is not an engine:model id")
    return found.group(1), found.group(2)


@dataclass(frozen=True)
class Choice:
    """One ``[[models]]`` entry: a label, and launch keys of its engine for that model."""

    id: str
    label: str = ""
    keys: Mapping[str, Any] = field(default_factory=dict)

    @property
    def engine(self) -> str:
        return split(self.id)[0]

    @property
    def model(self) -> str:
        return split(self.id)[1]


@dataclass(frozen=True)
class Models:
    """The models a keyed profile offers: ``allow`` globs, the ``[[models]]`` list, a default."""

    default: str
    allow: tuple[str, ...] = ()
    listed: tuple[Choice, ...] = ()

    def allows(self, model: str) -> bool:
        """Whether ``model`` (``engine:model``) is offered: the default, listed, or allowed."""
        if not MODEL_ID.match(model):
            return False
        return (
            model == self.default
            or any(c.id == model for c in self.listed)
            or any(fnmatch.fnmatchcase(model, pattern) for pattern in self.allow)
        )

    def choice(self, model: str) -> Choice | None:
        return next((c for c in self.listed if c.id == model), None)

    def engines(self, installed: Sequence[str]) -> list[str]:
        """The installed engines any of its models may run on, in ``installed``'s order."""
        named = {split(self.default)[0], *(c.engine for c in self.listed)}
        patterns = [p.split(":", 1)[0] for p in self.allow]
        return [
            e for e in installed if e in named or any(fnmatch.fnmatchcase(e, p) for p in patterns)
        ]

    def summary(self) -> dict[str, Any]:
        return {
            "default": self.default,
            "allow": list(self.allow),
            "models": [{"id": c.id, "label": c.label} for c in self.listed],
        }


@dataclass(frozen=True)
class Keyed:
    """What a keyed profile adds: the answers' schema and when a live session goes dormant."""

    output_schema: Path
    schema: Mapping[str, Any] = field(compare=False, repr=False)
    offline_after: float = 0.0
    """Seconds its owner may be away (no presence) before a live session goes dormant."""
    idle_after: float = 0.0
    """Seconds without a message before a live session goes dormant, online or not."""
    models: Models | None = None
    """Set when it offers several models; ``None``: its one ``engine``, as configured."""
    sessions_in: str = ""
    """The engine that keeps the sessions of those that have none of their own; ``""``: nobody
    does, and only the application has what was said."""
    keeper: Any = field(default=None, compare=False, repr=False)
    """That engine's runtime."""
    folder: Path = Path()
    """The profile's ``cwd``: the project those sessions belong to."""
    answer_field: str = ""
    """The text field of the answer that is kept there as what was said; ``""``: all of it."""
    activity_labels: Mapping[str, str] = field(default_factory=dict)
    """What a turn's ``activity`` events say: a tool's name (whole, or after its last ``__``)
    to the words shown for it, and ``thinking``, ``writing`` and ``*`` (any other tool).
    Only these words leave the channel, never a tool's name."""

    def summary(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "output_schema": str(self.output_schema),
            "archive_offline_after": self.offline_after,
            "archive_idle_after": self.idle_after,
        }
        if self.sessions_in:
            found["sessions_in"] = self.sessions_in
            found["answer_field"] = self.answer_field
        if self.models is not None:
            found["models"] = self.models.summary()
        if self.activity_labels:
            found["activity_labels"] = dict(self.activity_labels)
        return found


def duration(value: Any, where: str, key: str) -> float:
    """``"10m"``, ``"30s"``, ``"2h"``, ``"1d"`` or a number of seconds; more than zero."""
    if isinstance(value, bool):
        found = None
    elif isinstance(value, int | float):
        found = float(value)
    elif isinstance(value, str) and (match := DURATION.match(value)):
        found = float(match.group(1)) * UNITS[match.group(2)]
    else:
        found = None
    if found is None or not found > 0:
        raise ConfigError(
            f"{where}: key {key!r} is {value!r}",
            detail='expected a duration above zero: "45s", "10m", "2h", "1d" or seconds',
        )
    return found


def schema_file(value: Any, where: str) -> tuple[Path, Mapping[str, Any]]:
    """``output_schema``: an absolute path to a JSON Schema (draft-07) whose root is an object."""
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: key 'output_schema' must be a path")
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            f"{where}: key 'output_schema' must be an absolute path, got {str(path)!r}"
        )
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(
            f"{where}: key 'output_schema' — {path} cannot be read: {exc.strerror or exc}"
        ) from None
    except ValueError as exc:
        raise ConfigError(f"{where}: key 'output_schema' — {path} is not JSON: {exc}") from None
    if problems := jsonschema.check(loaded):
        raise ConfigError(
            f"{where}: key 'output_schema' — {path} is not a usable schema",
            detail="; ".join(problems[:5]),
        )
    return path, loaded


def offers_models(raw: Mapping[str, Any]) -> bool:
    """The profile offers several models (``allow``, ``default`` or ``[[models]]``)."""
    return bool(set(raw) & MODEL_KEYS)


def conversant(runtime: Any) -> bool:
    """The runtime can answer a keyed session (it has ``converse``)."""
    return callable(getattr(runtime, "converse", None))


def _converses(runtime: Any, raw: Mapping[str, Any], where: str) -> None:
    if not conversant(runtime):
        raise ConfigError(
            f"{where}: engine {runtime.key!r} cannot answer a keyed session",
            detail="choose an engine whose worker runtime has `converse`",
        )
    launch_keys: frozenset[str] = runtime.keys()
    if "terminal" in launch_keys and raw.get("terminal") != HEADLESS:
        raise ConfigError(
            f"{where}: a keyed profile runs headless: set terminal = {HEADLESS!r}",
            detail=f"terminal is {raw.get('terminal', 'unset')!r}; a turn answers and exits",
        )


def _model_id(value: Any, where: str, key: str) -> str:
    if not isinstance(value, str) or not MODEL_ID.match(value.strip()):
        raise ConfigError(
            f"{where}: key {key!r} is {value!r}",
            detail="expected an engine:model id, e.g. the engine's key, a colon, a model it "
            "lists (`agent-sessions models`)",
        )
    return value.strip()


def parse_models(raw: Mapping[str, Any], where: str, runtimes: Mapping[str, Any]) -> Models:
    """``allow``, ``default`` and ``[[models]]``. Every engine they name must be installed,
    converse, and run headless where it has terminals, and must say which launch key takes the
    model (``model_key``). ``default`` is required: there is no built-in choice."""
    if "engine" in raw:
        raise ConfigError(
            f"{where}: key 'engine' is the one-model form; with allow/default/models each "
            "model's engine is its id's",
            detail="drop engine, or drop allow, default and models",
        )
    if "default" not in raw:
        raise ConfigError(
            f"{where}: a profile that offers models needs 'default'",
            detail="the engine:model a key's first transcript runs on; there is no built-in value",
        )
    default = _model_id(raw["default"], where, "default")
    allow = raw.get("allow", [])
    if isinstance(allow, str):
        allow = [allow]
    if not isinstance(allow, list) or not all(
        isinstance(p, str) and ":" in p and p.strip() == p and p for p in allow
    ):
        raise ConfigError(
            f"{where}: key 'allow' must be a list of engine:model globs",
            detail='e.g. ["engine-a:*", "engine-b:model-x"]',
        )
    entries = raw.get("models", [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ConfigError(f"{where}: 'models' must be [[profile.<name>.models]] tables")
    listed: list[Choice] = []
    for index, entry in enumerate(entries):
        here = f"{where}: models #{index + 1}"
        if "id" not in entry:
            raise ConfigError(f"{here}: missing required key 'id'")
        model = _model_id(entry["id"], here, "id")
        if any(c.id == model for c in listed):
            raise ConfigError(f"{here}: id {model!r} is listed twice")
        label = entry.get("label", "")
        if not isinstance(label, str):
            raise ConfigError(f"{here}: key 'label' must be a string")
        if "engine" in entry and entry["engine"] != split(model)[0]:
            raise ConfigError(
                f"{here}: key 'engine' is {entry['engine']!r}, its id says {split(model)[0]!r}"
            )
        keys = {k: v for k, v in entry.items() if k not in ("id", "label", "engine")}
        listed.append(Choice(model, label.strip(), keys))
    found = Models(default, tuple(allow), tuple(listed))
    for model in (default, *(c.id for c in listed)):
        engine = split(model)[0]
        if engine not in runtimes:
            raise ConfigError(
                f"{where}: model {model!r} names engine {engine!r}, which is not installed",
                detail=f"installed: {', '.join(sorted(runtimes)) or 'none'}",
            )
    named = {split(m)[0] for m in (default, *(c.id for c in listed))}
    for engine in found.engines(list(runtimes)):
        runtime = runtimes[engine]
        if engine not in named and not conversant(runtime):
            continue  # a glob matched an engine that cannot answer keys: it offers nothing
        _converses(runtime, raw, f"{where} ({engine})")
        if not getattr(runtime, "model_key", ""):
            raise ConfigError(
                f"{where}: engine {engine!r} cannot be given a model",
                detail="its runtime names no `model_key`; use the one-engine form for it",
            )
    return found


def parse(
    raw: Mapping[str, Any],
    where: str,
    runtime: Any,
    runtimes: Mapping[str, Any] | None = None,
) -> Keyed | None:
    """The keyed part of a profile, or ``None`` for a profile that is not keyed.

    ``runtime`` is the profile's engine: it must be able to ``converse``, and when it has a
    ``terminal`` key the profile must run headless. A profile that offers models
    (:func:`offers_models`) is checked against every engine in ``runtimes`` they name.
    """
    flag = raw.get("keyed", False)
    if not isinstance(flag, bool):
        raise ConfigError(f"{where}: key 'keyed' must be true or false, got {flag!r}")
    if not flag:
        if stray := sorted(set(raw) & (KEYS - {"keyed"})):
            raise ConfigError(
                f"{where}: key {stray[0]!r} belongs to a keyed profile",
                detail="set keyed = true, or drop the key",
            )
        return None
    for key in REQUIRED:
        if key not in raw:
            raise ConfigError(
                f"{where}: a keyed profile needs {key!r}",
                detail="required: " + ", ".join(REQUIRED) + "; there is no built-in value",
            )
    models = None
    if offers_models(raw):
        models = parse_models(raw, where, runtimes or {runtime.key: runtime})
    else:
        _converses(runtime, raw, where)
    if "enabled" in raw:
        raise ConfigError(
            f"{where}: key 'enabled' does not apply to a keyed profile",
            detail="its sessions start when their key writes, never with the service",
        )
    path, loaded = schema_file(raw["output_schema"], where)
    sessions_in, keeper = _keeper(raw, where, runtimes or {})
    return Keyed(
        output_schema=path,
        schema=loaded,
        offline_after=duration(raw["archive_offline_after"], where, "archive_offline_after"),
        idle_after=duration(raw["archive_idle_after"], where, "archive_idle_after"),
        models=models,
        sessions_in=sessions_in,
        keeper=keeper,
        folder=Path(str(raw.get("cwd") or "")).expanduser(),
        answer_field=_answer_field(raw, where, loaded),
        activity_labels=_labels(raw, where),
    )


LABEL_MAX = 80


def _labels(raw: Mapping[str, Any], where: str) -> dict[str, str]:
    """``activity_labels``: a table of names to short words, one line each."""
    found = raw.get("activity_labels", {})
    if not isinstance(found, Mapping):
        raise ConfigError(
            f"{where}: key 'activity_labels' must be a table",
            detail='e.g. activity_labels = { knowledge_search = "Searching the lessons" }',
        )
    for name, label in found.items():
        if not isinstance(label, str) or not label.strip() or "\n" in label:
            raise ConfigError(
                f"{where}: activity_labels.{name} is {label!r}", detail="expected one line of words"
            )
        if len(label) > LABEL_MAX:
            raise ConfigError(
                f"{where}: activity_labels.{name} is {len(label)} characters",
                detail=f"at most {LABEL_MAX}",
            )
    return {str(k): v.strip() for k, v in found.items()}


def _keeper(raw: Mapping[str, Any], where: str, runtimes: Mapping[str, Any]) -> tuple[str, Any]:
    """``sessions_in``: an installed engine that can keep a conversation held by another."""
    if "sessions_in" not in raw:
        return "", None
    name = raw["sessions_in"]
    able = sorted(k for k, r in runtimes.items() if callable(getattr(r, "note", None)))
    if not isinstance(name, str) or name not in able:
        raise ConfigError(
            f"{where}: key 'sessions_in' is {name!r}",
            detail=f"engines that can keep another's sessions: {', '.join(able) or 'none'}",
        )
    return name, runtimes[name]


def _answer_field(raw: Mapping[str, Any], where: str, schema: Mapping[str, Any]) -> str:
    if "answer_field" not in raw:
        return ""
    name = raw["answer_field"]
    if "sessions_in" not in raw:
        raise ConfigError(f"{where}: key 'answer_field' goes with 'sessions_in'")
    if not isinstance(name, str) or name not in (schema.get("properties") or {}):
        raise ConfigError(
            f"{where}: key 'answer_field' is {name!r}: output_schema has no such field"
        )
    return name


def session(profile: str, key: str) -> str:
    """The session of ``key`` in ``profile``: ``<profile>-<key>``; refuses a key that is not
    one (:data:`KEY`)."""
    if not KEY.match(key):
        raise ConfigError(
            f"key {key!r} cannot name a session",
            detail="letters, digits, '-' and '_', starting with a letter or digit, at most 128",
        )
    return f"{profile}-{key}"
