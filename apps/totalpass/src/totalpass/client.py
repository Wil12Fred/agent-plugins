"""Logs in, keeps the token, and performs calls."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from opscore.config import Config
from opscore.errors import ApiError, AuthenticationError
from opscore.rest import Call, Rest, Transport, mask, network

from totalpass import config
from totalpass.tokens import Tokens, key

Api = Literal["booking", "checkin"]

SECRET_KEYS = frozenset(
    {"token", "placeapikey", "partnerapikey", "place_api_key", "partner_api_key"}
)
PERSONAL_KEYS = frozenset({"user"})
"""A slot's ``user`` holds name, email, phone and document number."""


@dataclass
class Client:
    """One place, seen by one integrator."""

    settings: Config
    production_confirmed: bool = False
    transport: Transport = network
    sleep: Callable[[float], None] = time.sleep
    tokens: Tokens = field(default_factory=Tokens)

    @classmethod
    def load(cls, settings: Config | None = None, *, production_confirmed: bool = False) -> Client:
        found = settings or config.load()
        store = Tokens(config.cache_file(found), found["token_margin"])
        return cls(found, production_confirmed, tokens=store)

    def perform(self, call: Call, api: Api = "booking") -> Any:
        """The decoded answer, without the API keys the service repeats in it.

        A cached token that is refused is forgotten. A read then logs in once more and tries
        again; a write does not, it says so.
        """
        rest = self._rest(api)
        name, token, cached = self._token(rest)
        try:
            found = rest.perform(call, self._bearer(token))
        except AuthenticationError as exc:
            if exc.status_code != 401:
                raise
            self.tokens.drop(name)
            if not (cached and call.reads):
                raise
            _, token, _ = self._token(rest)
            found = rest.perform(call, self._bearer(token))
        return mask(found, SECRET_KEYS)

    def login(self, api: Api = "booking") -> bool:
        """Make sure there is a token. Returns whether it was already there."""
        return self._token(self._rest(api))[2]

    def forget(self) -> None:
        """Drop the tokens of this place from both APIs."""
        for api in ("booking", "checkin"):
            self.tokens.drop(self._name(self.settings[f"{api}_url"]))

    def _rest(self, api: Api) -> Rest:
        url = self.settings[f"{api}_url"]
        return Rest(
            url,
            secrets=(self.settings.need("partner_api_key"), self.settings.need("place_api_key")),
            timeout=self.settings["timeout"],
            retries=self.settings["retries"],
            production=config.is_production(url),
            production_confirmed=self.production_confirmed,
            transport=self.transport,
            sleep=self.sleep,
        )

    def _name(self, url: str) -> str:
        return key(url, self.settings.need("partner_api_key"), self.settings.need("place_api_key"))

    def _token(self, rest: Rest) -> tuple[str, str, bool]:
        name = self._name(rest.base_url)
        if found := self.tokens.get(name):
            return name, found, True
        body = {k: self.settings.need(k) for k in ("place_api_key", "partner_api_key")}
        answer = rest.perform(Call("POST", "/partner/auth", "log in", body))
        token = answer.get("token") if isinstance(answer, dict) else None
        good = isinstance(token, str) and token.strip() and token.isascii() and token.isprintable()
        if not isinstance(token, str) or not good:
            raise ApiError("the login answer has no token")
        self.tokens.put(name, token)
        return name, token, False

    @staticmethod
    def _bearer(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}


def without_people(found: Any) -> Any:
    """``found`` with personal data hidden."""
    return mask(found, PERSONAL_KEYS)
