"""Performs calls with the headers Transbank asks for."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from opscore.config import Config
from opscore.errors import GuardError
from opscore.rest import Call, Rest, Transport, network

from transbank_sandbox import config

Family = Literal["oneclick", "webpay"]


@dataclass
class Client:
    settings: Config
    transport: Transport = network
    sleep: Callable[[float], None] = time.sleep

    def perform(self, call: Call, family: Family) -> Any:
        url = self.settings["base_url"]
        try:
            # Again here: a Config can be built by hand, and this is the last door.
            config.base_url(url)
        except ValueError as exc:
            raise GuardError(f"base_url: {exc}") from None
        code, secret = self.settings.need(f"{family}_code"), self.settings.need("api_secret")
        rest = Rest(
            url,
            {"Tbk-Api-Key-Id": code, "Tbk-Api-Key-Secret": secret},
            secrets=(secret,),
            timeout=self.settings["timeout"],
            retries=self.settings["retries"],
            transport=self.transport,
            sleep=self.sleep,
        )
        return rest.perform(call)
