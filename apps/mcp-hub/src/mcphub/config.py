"""What ``mcp-hub`` can be configured with."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from opscore import config
from opscore.config import Config, Product, Provider, Setting
from opscore.errors import ConfigError

NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
"""A name the hub serves at ``/<name>/mcp``: a path segment, nothing that climbs or nests."""


def port(value: Any) -> int:
    try:
        found = value if isinstance(value, int) else int(config.text(value))
    except ValueError:
        raise ValueError("expected a port number") from None
    if not 1 <= found <= 65535:
        raise ValueError("expected a port between 1 and 65535")
    return found


def host(value: Any) -> str:
    found = config.text(value).strip()
    if not found:
        raise ValueError("expected a host")
    return found


PRODUCT = Product(
    "mcp-hub",
    (
        Setting("host", host, "127.0.0.1", "Address to listen on.", "MCPHUB_HOST"),
        Setting("port", port, 8766, "Port to listen on.", "MCPHUB_PORT"),
        Setting(
            "only",
            config.words,
            (),
            "Serve only these servers (entry point names); empty serves every one installed.",
            "MCPHUB_ONLY",
        ),
    ),
    tables=frozenset({"mounts"}),
)


@dataclass(frozen=True)
class Mount:
    """One more place a server is served: ``/<name>/mcp`` is the entry point ``server``, built
    with ``options``. A server that some mount names is served only through its mounts."""

    name: str
    server: str
    options: Mapping[str, str | bool | int] = field(default_factory=dict)


def mounts(data: Mapping[str, Any], where: str) -> tuple[Mount, ...]:
    """The ``[[mounts]]`` of a config file. A mount that is not one is refused, naming it: a
    typo served as nothing would read as a library with no books."""
    found = data.get("mounts", [])
    if not isinstance(found, list):
        raise ConfigError(f"config file {where}: `mounts` is a list of tables ([[mounts]])")
    out: list[Mount] = []
    for i, raw in enumerate(found, 1):
        label = f"config file {where}: mount {i}"
        if not isinstance(raw, dict):
            raise ConfigError(f"{label} is not a table")
        unknown = sorted(set(raw) - {"name", "server", "options"})
        if unknown:
            raise ConfigError(
                f"{label}: unknown key {unknown[0]!r}", detail="keys: name, server, options"
            )
        name, server, options = raw.get("name"), raw.get("server"), raw.get("options", {})
        if not isinstance(name, str) or not NAME.match(name):
            raise ConfigError(f"{label}: `name` must be a path name (a-z, 0-9, -), got {name!r}")
        if not isinstance(server, str) or not server:
            raise ConfigError(f"{label} ({name}): `server` names an installed server")
        if not isinstance(options, dict) or not all(
            isinstance(v, (str, bool, int)) for v in options.values()
        ):
            raise ConfigError(
                f"{label} ({name}): `options` is a table of strings, numbers or booleans"
            )
        out.append(Mount(name, server, dict(options)))
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    only: tuple[str, ...]
    mounts: tuple[Mount, ...] = ()


def resolve(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    found = resolve(options=options, environ=environ)
    data, target = PRODUCT.read(environ)
    return Settings(
        found["host"], found["port"], tuple(found["only"]), mounts(data, str(target or ""))
    )


SOURCE = Provider("mcphub_settings", load)
current = SOURCE.current
use = SOURCE.use
