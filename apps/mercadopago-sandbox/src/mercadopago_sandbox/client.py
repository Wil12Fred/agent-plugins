"""Performs calls with a test access token, or not at all."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from opscore.config import Config
from opscore.errors import GuardError
from opscore.rest import Call, Rest, Transport, network

from mercadopago_sandbox import config, operations


@dataclass
class Client:
    settings: Config
    transport: Transport = network
    sleep: Callable[[float], None] = time.sleep

    def perform(self, call: Call) -> Any:
        token = self.settings.need("access_token")
        try:
            # Again here: a Config can be built by hand, and this is the last door.
            config.test_token(token)
        except ValueError:
            raise GuardError("access_token: not a TEST- token, refusing to use it") from None
        rest = Rest(
            self.settings["base_url"],
            {"Authorization": f"Bearer {token}"},
            secrets=(token,),
            timeout=self.settings["timeout"],
            retries=self.settings["retries"],
            transport=self.transport,
            sleep=self.sleep,
        )
        return rest.perform(call)

    def refund(self, payment: str, money: Decimal | None, key: str) -> Any:
        """Reads the payment first, and refunds only one the service says is a test."""
        call = operations.refund(payment, money, key)
        operations.check_refundable(self.perform(operations.payment(payment)), money)
        return self.perform(call)
