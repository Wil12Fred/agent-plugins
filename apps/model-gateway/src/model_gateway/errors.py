"""The contract's error codes (``specs/model-gateway/contract.md``, version 1)."""

from __future__ import annotations

from typing import Any

from opscore.errors import BridgeError

STATUS = {
    "unauthorized": 401,
    "invalid_request": 400,
    "unknown_profile": 404,
    "invalid_schema": 422,
    "unreachable": 503,
    "schema_mismatch": 502,
    "refusal": 200,
    "budget": 429,
    "upstream": 502,
}
RETRYABLE = {"unreachable": True, "schema_mismatch": True}


class GatewayError(Exception):
    """One contract error: its code decides the HTTP status and, by default, ``retryable``."""

    def __init__(self, code: str, message: str, *, retryable: bool | None = None) -> None:
        if code not in STATUS:
            raise ValueError(f"not a contract error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = RETRYABLE.get(code, False) if retryable is None else retryable

    @property
    def status(self) -> int:
        return STATUS[self.code]

    def data(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}

    def body(self) -> dict[str, Any]:
        return {"error": self.data()}


class SchemaMismatch(BridgeError):
    """``model-gateway task``: the answer failed the schema after the retries."""

    exit_code = 3
