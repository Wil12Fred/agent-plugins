"""What a gateway-chat session is declared with: its keys and their validation.

Nothing has a default: the gateway's address, the variable holding its key, its profile and
the instructions are each refused when missing, naming the key that fixes it. The key itself
is read when a turn needs it, never stored in the spec.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from opscore.errors import ConfigError

REQUIRED_KEYS = (
    "session",
    "cwd",
    "gateway_url",
    "gateway_key_env",
    "gateway_profile",
    "instructions_file",
)
KEYS = frozenset({*REQUIRED_KEYS, "max_tokens"})
VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class ChatSpec:
    """One keyed session's engine keys."""

    session: str
    cwd: Path
    gateway_url: str
    gateway_key_env: str
    gateway_profile: str
    instructions_file: Path
    max_tokens: int | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "session": self.session,
            "cwd": str(self.cwd),
            "gateway_url": self.gateway_url,
            "gateway_key_env": self.gateway_key_env,
            "gateway_profile": self.gateway_profile,
            "instructions_file": str(self.instructions_file),
            "max_tokens": self.max_tokens,
        }


def _text(raw: Mapping[str, Any], key: str, where: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: key {key!r} must be a non-empty string")
    return value.strip()


def _url(value: str, where: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query:
        raise ConfigError(
            f"{where}: key 'gateway_url' is {value!r}",
            detail="expected the gateway's base address, http(s)://<host>:<port>, no path to "
            "/v1/chat and no query",
        )
    return value.rstrip("/")


def parse(raw: Mapping[str, Any], where: str) -> tuple[ChatSpec, list[str]]:
    """A spec from its own keys, and warnings. ``where`` names the declaration."""
    for key in REQUIRED_KEYS:
        if key not in raw:
            raise ConfigError(
                f"{where}: missing required key {key!r}",
                detail="required: " + ", ".join(REQUIRED_KEYS) + "; none has a default",
            )
    warnings = [f"{where}: unknown key {key!r} ignored" for key in sorted(set(raw) - KEYS)]
    variable = _text(raw, "gateway_key_env", where)
    if not VARIABLE.match(variable):
        raise ConfigError(
            f"{where}: key 'gateway_key_env' is {variable!r}",
            detail="the name of the environment variable that holds the gateway key, not the key",
        )
    instructions = Path(_text(raw, "instructions_file", where)).expanduser()
    if not instructions.is_absolute() or not instructions.is_file():
        raise ConfigError(
            f"{where}: key 'instructions_file' — {instructions} is not an absolute path to a file",
            detail="its text is every turn's system prompt",
        )
    cwd = Path(_text(raw, "cwd", where)).expanduser()
    max_tokens = raw.get("max_tokens")
    if max_tokens is not None and (
        not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1
    ):
        raise ConfigError(f"{where}: key 'max_tokens' must be a whole number above 0")
    spec = ChatSpec(
        session=_text(raw, "session", where),
        cwd=cwd,
        gateway_url=_url(_text(raw, "gateway_url", where), where),
        gateway_key_env=variable,
        gateway_profile=_text(raw, "gateway_profile", where),
        instructions_file=instructions,
        max_tokens=max_tokens,
    )
    return spec, warnings
