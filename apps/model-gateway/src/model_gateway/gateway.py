"""The router: profiles -> opened backends, and which translator joins a format pair."""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from opscore.errors import ConfigError

from model_gateway.errors import GatewayError
from model_gateway.ports import FRONTEND_FORMAT, Backend, BackendKind, Profile, Translator
from model_gateway.usage import Ledger


@dataclass
class Gateway:
    profiles: Mapping[str, Profile]
    kinds: Mapping[str, BackendKind]
    translators: Sequence[Translator]
    ledger: Ledger
    key: str
    active: str = ""
    """The profile ``/v1/messages`` serves without a ``/profiles/<name>`` prefix."""
    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    ping_seconds: float = 10.0

    def __post_init__(self) -> None:
        self._opened: dict[str, Backend] = {}
        self._lock = threading.Lock()

    def profile(self, name: str) -> Profile:
        if name not in self.profiles:
            known = ", ".join(sorted(self.profiles)) or "none configured"
            raise GatewayError("unknown_profile", f"no profile {name!r}; known: {known}")
        return self.profiles[name]

    def backend(self, profile: Profile) -> Backend:
        """The profile's backend, opened once. A missing kind or setting is ``unconfigured``
        in the contract's terms, which it spells ``upstream`` with the reason."""
        with self._lock:
            if profile.name in self._opened:
                return self._opened[profile.name]
            kind = self.kinds.get(profile.backend)
            if kind is None:
                installed = ", ".join(sorted(self.kinds)) or "none installed"
                raise ConfigError(
                    f"profile {profile.name}: backend {profile.backend!r} is not installed "
                    f"(installed: {installed})",
                    detail="install the package that provides it",
                )
            opened = kind.open(profile, self.environ)
            self._opened[profile.name] = opened
            return opened

    def translator(self, backend: Backend, source: str = FRONTEND_FORMAT) -> Translator | None:
        """``None`` when the backend speaks ``source`` itself; refuses when nothing joins them."""
        if source in backend.formats:
            return None
        for found in self.translators:
            if found.source == source and found.target in backend.formats:
                return found
        raise ConfigError(
            f"backend {backend.key!r} speaks {', '.join(sorted(backend.formats)) or 'nothing'}"
            f" and no installed translator turns {source} into it",
            detail="install the package that provides that translator",
        )

    def profile_for_messages(self, name: str) -> Profile:
        if name:
            return self.profile(name)
        if not self.active:
            raise GatewayError(
                "unknown_profile",
                "no profile for this path: use /profiles/<name>/v1/messages, or start with "
                "--profile (MODEL_GATEWAY_PROFILE)",
            )
        return self.profile(self.active)
