"""The projects index: which checkouts declare workers on this machine.

Each project keeps its workers and routes in its own repository; this file, in the user's
configuration, only says where the checkouts are::

    [shop]
    path = "~/src/shop"                      # its workers/routes.toml

    [library]
    path = "~/src/library"
    routes = ["workers/desk/profile.toml"]   # other files, relative to path

A project's files are ordinary routes files, read where they are: nothing is copied, so an edit
in the repository is what the next start reads. ``{project}`` in any of their values is the
checkout's path, so the file can be committed without naming one machine's folders.

What is this machine's and not the project's, such as where a server listens or where a plugin's
folder is, goes here too, and completes the project's file when it is read::

    [shop.machine.mcp_servers]
    chat = "http://127.0.0.1:8766/chat/mcp"

    [shop.machine.profile.clerk]
    plugin_dirs = ["~/src/tools/plugins/chat"]

It completes profiles the project declares and says nothing of routes: what is watched, and who
answers, is the project's to say.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

from agent_sessions import routevalues as values

DEFAULT_ROUTES = ("workers/routes.toml",)
KEYS = frozenset({"path", "routes", "machine"})
MACHINE_KEYS = frozenset({"profile", "mcp_servers", "identify"})
"""What a machine may complete of a project's file."""
PLACEHOLDER = "{project}"


@dataclass(frozen=True)
class Project:
    """One checkout and the routes files it declares."""

    name: str
    path: Path
    files: tuple[Path, ...]
    machine: Mapping[str, Any] = field(default_factory=dict)
    """What this machine adds to the project's files; it wins where both say something."""

    def complete(self, data: dict[str, Any]) -> dict[str, Any]:
        """One of the project's files as it is used here: the machine's half in, then
        ``{project}`` filled. A profile is completed in the file that declares it."""
        declared = data.get("profile")
        declared = declared if isinstance(declared, dict) else {}
        mine = dict(self.machine)
        mine["profile"] = {n: t for n, t in mine.get("profile", {}).items() if n in declared}
        if not mine["profile"]:
            del mine["profile"]
        completed: dict[str, Any] = fill(merged(data, mine), self.path)
        return completed


def merged(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    """``base`` with ``over`` on top: tables are joined, any other value is replaced whole."""
    out = dict(base)
    for key, value in over.items():
        both = isinstance(value, dict) and isinstance(out.get(key), dict)
        out[key] = merged(out[key], value) if both else value
    return out


def _machine(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: key 'machine' must be a table")
    if unknown := sorted(set(raw) - MACHINE_KEYS):
        raise ConfigError(
            f"{where}: machine cannot set {unknown[0]!r}",
            detail=f"it completes {', '.join(sorted(MACHINE_KEYS))}; the rest is the project's",
        )
    profiles = raw.get("profile", {})
    if not isinstance(profiles, dict) or not all(isinstance(p, dict) for p in profiles.values()):
        raise ConfigError(
            f"{where}: machine.profile must be tables: [<project>.machine.profile.<name>]"
        )
    return raw


def _files(raw: Mapping[str, Any], path: Path, where: str) -> tuple[Path, ...]:
    listed = raw.get("routes", list(DEFAULT_ROUTES))
    if not isinstance(listed, list) or not listed:
        raise ConfigError(
            f"{where}: key 'routes' must be a non-empty list of files",
            detail=f'example: routes = ["{DEFAULT_ROUTES[0]}"] (the default)',
        )
    found: list[Path] = []
    for entry in listed:
        relative = Path(values.text(entry, where, "routes"))
        if relative.is_absolute() or ".." in relative.parts:
            raise ConfigError(
                f"{where}: key 'routes' - {str(relative)!r} is not inside the project",
                detail="give it relative to the project's path",
            )
        file = path / relative
        if not file.is_file():
            raise ConfigError(
                f"{where}: {file} does not exist",
                detail="fix 'path' or 'routes', or remove the project from the index",
            )
        found.append(file)
    return tuple(found)


def load(index: Path) -> tuple[Project, ...]:
    """Every project of the index, in its order; each error names the file and the project."""
    try:
        data = tomllib.loads(index.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"projects file {index}: cannot be read: {exc.strerror or exc}") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"projects file {index}: not valid TOML: {exc}") from None
    if not data:
        raise ConfigError(
            f"projects file {index}: names no project",
            detail="add a [<name>] table with its path, or remove the file",
        )
    found: list[Project] = []
    for name, raw in data.items():
        where = f"projects file {index}: project {name!r}"
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}: must be a table with a 'path'")
        if unknown := sorted(set(raw) - KEYS):
            raise ConfigError(
                f"{where}: unknown key {unknown[0]!r}",
                detail=f"expected: {', '.join(sorted(KEYS))}",
            )
        path = values.absolute(raw.get("path"), where, "path")
        if not path.is_dir():
            raise ConfigError(f"{where}: key 'path' - {path} is not a directory")
        machine = _machine(raw.get("machine", {}), where)
        found.append(Project(name, path, _files(raw, path, where), machine))
    return tuple(found)


def fill(value: Any, path: Path) -> Any:
    """``value`` with ``{project}`` replaced by the checkout's path in every string of it."""
    if isinstance(value, str):
        return value.replace(PLACEHOLDER, str(path))
    if isinstance(value, list):
        return [fill(v, path) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, path) for k, v in value.items()}
    return value
