"""One configuration loader for every product: option → environment → file → default.

A product declares its settings once, as :class:`Setting` values, and gets the precedence,
the errors, ``config show`` and ``config example`` from here. Two rules:

* **every value knows where it came from** — "why is it using that?" is answered by
  ``config show``, not by reading code;
* **an old name keeps working and says so** — a renamed variable is an alias, reported as
  deprecated, never a silent break.
"""

from __future__ import annotations

import math
import os
import tomllib
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from logging import getLogger
from pathlib import Path
from typing import Any, Generic, TypeVar

from opscore.errors import ConfigError
from opscore.secrets import redact

T = TypeVar("T")


def text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("expected text")
    return value


def number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("expected a number")
    return float(value)


def integer(value: Any) -> int:
    if isinstance(value, bool) or float(value) != int(float(value)):
        raise ValueError("expected a whole number")
    return int(float(value))


def seconds(value: Any) -> float:
    found = number(value)
    if not math.isfinite(found) or found < 0:
        raise ValueError("expected a number of seconds, 0 or more")
    return found


def period(value: Any) -> float:
    found = seconds(value)
    if not found:
        raise ValueError("expected more than 0 seconds")
    return found


def count(value: Any) -> int:
    found = integer(value)
    if found < 0:
        raise ValueError("expected 0 or more")
    return found


def size(value: Any) -> int:
    found = integer(value)
    if found < 1:
        raise ValueError("expected 1 or more")
    return found


def program(value: Any) -> str:
    found = text(value).strip()
    if not found:
        raise ValueError("expected a program name or path")
    return found


def flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ValueError("expected true or false")


def path(value: Any) -> Path:
    found = (value if isinstance(value, Path) else Path(text(value))).expanduser()
    # ``Path("")`` is the working directory: an empty value must not become one.
    if not str(value).strip() or not found.is_absolute():
        raise ValueError("expected an absolute path")
    return found


def words(value: Any) -> tuple[str, ...]:
    """A TOML list, or a comma/space separated string."""
    if isinstance(value, str):
        return tuple(value.replace(",", " ").split())
    if isinstance(value, list | tuple) and all(isinstance(v, str) for v in value):
        return tuple(value)
    raise ValueError("expected a list of text")


class Provider(Generic[T]):
    """Where a product's settings come from now: :meth:`current` asks every time it is called,
    never at import, and :meth:`use` replaces the answer (a CLI's options, a test's values)."""

    def __init__(self, name: str, load: Callable[[], T]) -> None:
        self._source: ContextVar[Callable[[], T]] = ContextVar(name, default=load)

    def current(self) -> T:
        """The settings in force now."""
        return self._source.get()()

    def use(self, source: Callable[[], T]) -> None:
        """Take settings from ``source`` in this context instead of reading them each time."""
        self._source.set(source)


@dataclass(frozen=True)
class Setting:
    """One configurable value."""

    key: str
    parse: Callable[[Any], Any]
    default: Any
    help: str
    env: str = ""
    aliases: tuple[str, ...] = ()
    """Older variable names, still read (after ``env``) and reported as deprecated."""
    secret: bool = False


@dataclass(frozen=True)
class Value:
    value: Any = field(repr=False)
    """Not in the repr: some are secrets, and a logged or asserted object prints them."""
    source: str
    deprecated: str = ""


@dataclass(frozen=True)
class Config:
    """The resolved settings of one product."""

    product: str
    values: Mapping[str, Value]
    settings: tuple[Setting, ...]
    warnings: tuple[str, ...] = ()
    file: Path | None = None

    def __getitem__(self, key: str) -> Any:
        return self.values[key].value

    def need(self, key: str) -> Any:
        """The value, or a refusal naming what sets it. For anything with no safe default."""
        found = self.values[key].value
        if found not in (None, "", ()):
            return found
        setting = next(s for s in self.settings if s.key == key)
        raise ConfigError(f"{key} is not set: set {setting.env or key}", detail=setting.help)

    def show(self) -> list[dict[str, Any]]:
        """Rows for ``config show``: every value with its source, secrets redacted."""
        rows = []
        for setting in self.settings:
            found = self.values[setting.key]
            shown = redact(str(found.value)) if setting.secret and found.value else found.value
            if isinstance(shown, Path):
                shown = str(shown)
            row = {"key": setting.key, "value": shown, "source": found.source}
            if found.deprecated:
                row["deprecated"] = found.deprecated
            rows.append(row)
        return rows


@dataclass(frozen=True)
class Product:
    """A product's name and everything it can be configured with."""

    name: str
    settings: tuple[Setting, ...] = field(default_factory=tuple)
    tables: frozenset[str] = frozenset()
    """Top-level TOML tables the product reads itself (``routes``, ``workers`` …)."""

    @property
    def file_variable(self) -> str:
        return f"{self.name.upper().replace('-', '_')}_CONFIG"

    def file(self, environ: Mapping[str, str] | None = None) -> Path | None:
        """The TOML file in use. An explicit path that does not exist is refused."""
        env = os.environ if environ is None else environ
        override = env.get(self.file_variable, "").strip()
        if override:
            target = Path(override).expanduser()
            if not target.is_file():
                raise ConfigError(
                    f"config file {target}: does not exist ({self.file_variable} points at it)",
                    detail=f"fix the path, or unset {self.file_variable}",
                )
            return target
        xdg = env.get("XDG_CONFIG_HOME", "").strip()
        # The XDG spec says a relative value is invalid and must be ignored.
        base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
        target = base / self.name / "config.toml"
        return target if target.is_file() else None

    def read(self, environ: Mapping[str, str] | None = None) -> tuple[dict[str, Any], Path | None]:
        target = self.file(environ)
        if target is None:
            return {}, None
        try:
            data = tomllib.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            return _last_good(target, exc), target
        if target in _unreadable:
            _unreadable.discard(target)
            getLogger(__name__).warning("config file %s: readable again", target)
        _good[target] = data
        return data, target

    def load(
        self,
        *,
        options: Mapping[str, Any] | None = None,
        environ: Mapping[str, str] | None = None,
        defaults: Mapping[str, Any] | None = None,
    ) -> Config:
        """Resolve every setting; ``options`` are command-line values (``None`` = not given).

        ``defaults`` replaces documented defaults for a program built on this product.
        """
        env = os.environ if environ is None else environ
        data, target = self.read(env)
        known = {s.key for s in self.settings}
        warnings = [
            f"config file {target}: unknown key {key!r}"
            for key in sorted(data)
            if key not in known and key not in self.tables
        ]
        values = {
            s.key: _resolve(s, options or {}, env, data, str(target or ""), defaults or {})
            for s in self.settings
        }
        return Config(self.name, values, self.settings, tuple(warnings), target)

    def example(self) -> str:
        """A commented template naming every setting, its variable and its default."""
        lines = [f"# {self.name} — copy to $XDG_CONFIG_HOME/{self.name}/config.toml", ""]
        for s in self.settings:
            lines += [f"# {s.help}" + (f" [{s.env}]" if s.env else "")]
            lines += [f"# {s.key} = {_toml(s.default)}", ""]
        return "\n".join(lines)


_good: dict[Path, dict[str, Any]] = {}
_unreadable: set[Path] = set()


def _last_good(target: Path, exc: Exception) -> dict[str, Any]:
    """What ``target`` held when it last parsed, warning once; refused when it never did.

    A long-running process reads its file on every use: half a save must not take it down.
    """
    if target not in _good:
        raise ConfigError(f"config file {target}: {exc}", detail="fix the file") from exc
    if target not in _unreadable:
        _unreadable.add(target)
        getLogger(__name__).warning("config file %s: %s; keeping what it last held", target, exc)
    return _good[target]


def _resolve(
    setting: Setting,
    options: Mapping[str, Any],
    env: Mapping[str, str],
    data: Mapping[str, Any],
    target: str,
    defaults: Mapping[str, Any],
) -> Value:
    if options.get(setting.key) is not None:
        return Value(_parse(setting, options[setting.key], "option"), "option")
    for name in (setting.env, *setting.aliases):
        # An empty variable is how a shell says "unset".
        if name and env.get(name, "").strip():
            old = f"use {setting.env}" if name != setting.env and setting.env else ""
            return Value(_parse(setting, env[name], name), f"env {name}", old)
    if setting.key in data:
        where = f"{target}: {setting.key}"
        return Value(_parse(setting, data[setting.key], where), f"file {target}")
    default = defaults.get(setting.key, setting.default)
    # Parsed like any other value (``~`` is expanded, a list is a tuple); ``None`` is "no value".
    return Value(None if default is None else _parse(setting, default, "default"), "default")


def _parse(setting: Setting, raw: Any, where: str) -> Any:
    try:
        return setting.parse(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        if setting.secret:  # the reason of a failed conversion repeats the value
            raise ConfigError(f"{where}: {setting.key}: invalid", detail=setting.help) from None
        raise ConfigError(f"{where}: {setting.key}: {exc}", detail=setting.help) from exc


def _toml(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, Sequence) and not isinstance(value, str):
        return "[" + ", ".join(_toml(v) for v in value) + "]"
    return '"' + str("" if value is None else value).replace("\\", "\\\\").replace('"', '\\"') + '"'
