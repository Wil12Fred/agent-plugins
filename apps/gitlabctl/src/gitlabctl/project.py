"""What a project calls things: the groups it works in, where its clones live, its ticket keys.

Read from ``.gitlabctl.toml`` at the project root, or the file ``GITLABCTL_CONFIG`` names.
Every value is also an option of the command that uses it, and the option wins.

**The host and the token are never read from here.** A file found in whatever repository the
caller stands in must not decide where a credential is sent.

.. code-block:: toml

    [repos]
    groups = ["my-group", "other-group/sub"]
    workspace = "~/src/my-group"

    [reviews]
    ticket_pattern = "[A-Z][A-Z0-9]+-[0-9]+"
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.env import project_root
from opscore.errors import ConfigError

FILENAME = ".gitlabctl.toml"
CONFIG_ENV = "GITLABCTL_CONFIG"
SECTIONS: Mapping[str, frozenset[str]] = {
    "repos": frozenset({"groups", "workspace"}),
    "reviews": frozenset({"ticket_pattern"}),
}


@dataclass(frozen=True)
class Project:
    groups: tuple[str, ...] = ()
    workspace: str | None = None
    ticket_pattern: str | None = None
    source: Path | None = None


def _file() -> Path | None:
    override = os.environ.get(CONFIG_ENV, "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise ConfigError(f"{CONFIG_ENV} names a file that does not exist: {path}")
        return path
    path = project_root() / FILENAME
    return path if path.is_file() else None


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be non-empty text")
    return value.strip()


def load(path: Path | None = None) -> Project:
    """The project's values, or an empty :class:`Project` when there is no file."""
    source = path or _file()
    if source is None:
        return Project()
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{source} is not valid TOML: {exc}") from None
    unknown = sorted(set(data) - set(SECTIONS))
    if unknown:
        raise ConfigError(
            f"{source}: unknown section(s): {', '.join(unknown)}",
            detail="only [repos] and [reviews]; the host and the token come from the environment",
        )
    for section, keys in SECTIONS.items():
        table = data.get(section, {})
        if not isinstance(table, dict):
            raise ConfigError(f"{source}: [{section}] must be a table")
        if extra := sorted(set(table) - keys):
            raise ConfigError(
                f"{source}: [{section}] has unknown key(s): {', '.join(extra)}",
                detail=f"known: {', '.join(sorted(keys))}",
            )
    repos, reviews = data.get("repos", {}), data.get("reviews", {})
    groups = repos.get("groups", [])
    if not isinstance(groups, list):
        raise ConfigError(f"{source}: [repos].groups must be a list of group paths")
    workspace = repos.get("workspace")
    pattern = reviews.get("ticket_pattern")
    return Project(
        groups=tuple(_text(g, f"{source}: [repos].groups[]") for g in groups),
        workspace=None if workspace is None else _text(workspace, f"{source}: [repos].workspace"),
        ticket_pattern=None
        if pattern is None
        else _text(pattern, f"{source}: [reviews].ticket_pattern"),
        source=source,
    )
