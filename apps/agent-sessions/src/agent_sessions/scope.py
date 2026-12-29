"""What a client may see: the sessions of the projects it was given, and no other.

A client is whoever asks for sessions on somebody's behalf: a channel plugin, by its key, or a
program that calls ``agent-sessions sessions --as <name>``. The setting ``projects`` gives each
its projects, by their names in the projects index::

    projects = ["chat=shop", "chat=library", "phone=shop"]

A channel nobody gave a project sees every session, as before there was a setting.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from opscore.errors import ConfigError

from agent_sessions import projects
from agent_sessions.settings import Settings


@dataclass(frozen=True)
class Scope:
    """The folders a client's sessions work in, each with everything below it."""

    roots: tuple[Path, ...]

    def holds(self, folder: str | Path) -> bool:
        """Whether ``folder`` is one of them or is below one. A session whose folder is not
        known is not shown: nothing says it is the client's."""
        if not str(folder).strip():
            return False
        where = Path(folder).expanduser().resolve()
        return any(where.is_relative_to(root) for root in self.roots)


def of(settings: Settings, client: str, *, required: bool = False) -> Scope | None:
    """The scope of ``client``; ``None``: every session. ``required``: a client that names itself
    must have been given one, since a misspelt name would see everything."""
    names = settings.projects(client)
    if not names:
        if required:
            raise ConfigError(
                f"no project is given to client {client!r}",
                detail=f'set projects = ["{client}=<project>"], a name of {settings.projects_file}',
            )
        return None
    file = settings.projects_file
    if not file.is_file():
        raise ConfigError(
            f"projects of {client!r}: {file} does not exist",
            detail="it says where each named project is",
        )
    known = {p.name: p.path.resolve() for p in projects.load(file)}
    if unknown := sorted(set(names) - set(known)):
        raise ConfigError(
            f"projects of {client!r}: {unknown[0]!r} is not a project of {file}",
            detail=f"declared: {', '.join(sorted(known))}",
        )
    return Scope(tuple(known[n] for n in names))
