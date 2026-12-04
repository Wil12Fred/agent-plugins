"""What ``mcp-hub`` can be configured with."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from opscore import config
from opscore.config import Config, Product, Provider, Setting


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
)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    only: tuple[str, ...]


def resolve(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    found = resolve(options=options, environ=environ)
    return Settings(found["host"], found["port"], tuple(found["only"]))


SOURCE = Provider("mcphub_settings", load)
current = SOURCE.current
use = SOURCE.use
