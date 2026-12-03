"""What a project calls things: its people aliases and its saved queries.

Read from `.jiractl.toml`, so the tool knows none of them. `JIRACTL_CONFIG` names the
file; otherwise it is the one at the project root.

**The site, the account and the token are never read from here.** They come from the
environment or the keyring: a file found in whatever repository the caller is standing
in must not decide where a credential is sent.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.env import project_root
from opscore.errors import ConfigError, ValidationError

FILENAME = ".jiractl.toml"


@dataclass(frozen=True)
class Alias:
    account_id: str
    name: str


@dataclass(frozen=True)
class Profile:
    """A saved query. `pending` is the extra clause `--pending` adds."""

    jql: str
    pending: str = ""
    order: str = ""

    def build(self, *, pending: bool) -> str:
        if pending and not self.pending:
            raise ValidationError("this profile declares no `pending` clause")
        where = f"({self.jql}) AND ({self.pending})" if pending else self.jql
        return f"{where} ORDER BY {self.order}" if self.order else where


@dataclass(frozen=True)
class Project:
    aliases: Mapping[str, Alias] = field(default_factory=dict)
    profiles: Mapping[str, Profile] = field(default_factory=dict)

    def profile(self, name: str) -> Profile:
        found = self.profiles.get(name)
        if found is None:
            known = ", ".join(sorted(self.profiles)) or "none declared"
            raise ValidationError(f"unknown JIRA profile {name!r}; available: {known}")
        return found


def _file() -> Path | None:
    override = os.environ.get("JIRACTL_CONFIG", "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise ConfigError(f"JIRACTL_CONFIG names a file that does not exist: {path}")
        return path
    path = project_root() / FILENAME
    return path if path.is_file() else None


def _tables(data: Mapping[str, Any], section: str, path: Path) -> dict[str, dict[str, str]]:
    rows = data.get(section, {})
    if not isinstance(rows, dict) or not all(
        isinstance(row, dict) and all(isinstance(v, str) for v in row.values())
        for row in rows.values()
    ):
        raise ConfigError(f"{path}: [{section}.<name>] must be a table of text values")
    return rows


def load(path: Path | None = None) -> Project:
    """The project's names, or an empty :class:`Project` when it declares none."""
    source = path or _file()
    if source is None:
        return Project()
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{source} is not valid TOML: {exc}") from None
    unknown = sorted(set(data) - {"aliases", "profiles"})
    if unknown:
        raise ConfigError(
            f"{source}: unknown section(s): {', '.join(unknown)}",
            detail="only [aliases.<name>] and [profiles.<name>]; the site and the token "
            "come from the environment",
        )
    try:
        return Project(
            aliases={
                name.lower(): Alias(**row) for name, row in _tables(data, "aliases", source).items()
            },
            profiles={
                name: Profile(**row) for name, row in _tables(data, "profiles", source).items()
            },
        )
    except TypeError as exc:
        raise ConfigError(f"{source}: {exc}") from None
