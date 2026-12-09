"""The Responses API as a model-gateway backend: an API key, no subscription sign-in.

Profile keys (``[profiles.<name>]``, besides the gateway's own ``backend``/``model``/...):

* ``key_env`` - required: the variable holding the API key. Refused when absent or unset.
* ``base_url_env`` - optional: a variable holding another base URL (a compatible server);
  without it, the provider's public API host.

A schema is forced natively with a ``json_schema`` text format, strict only where the schema
allows strict mode (every object closed, every property required); otherwise the gateway's
own validation and retry carry it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from model_gateway import sse, upstream
from model_gateway.ports import (
    Backend,
    Event,
    Exchange,
    Profile,
    Reply,
    Requirement,
    Status,
    Stop,
    TextDelta,
    Turn,
    UpstreamFailure,
    Usage,
)
from opscore.errors import ConfigError

from openai_models.translator import strict_compatible

PUBLIC_BASE_URL = "https://api.openai.com"
OPTIONS = frozenset({"key_env", "base_url_env"})
FORMAT = "responses"
LOSSES = (
    "prompt caching: cache_control has no equivalent and is dropped",
    "signed thinking blocks are not replayed across turns",
    "server tools (web search) are not translated",
    "citations are not returned",
    "documents other than PDF are not sent as files",
)


@dataclass
class OpenAIBackend:
    """One profile's view of the Responses API."""

    profile: Profile
    base_url: str
    key: str = field(repr=False)
    transport: httpx.BaseTransport | None = None
    formats: frozenset[str] = frozenset({FORMAT})
    structured: bool = True
    streaming: bool = True
    full_fidelity: bool = False
    losses: tuple[str, ...] = LOSSES

    def __post_init__(self) -> None:
        self.http = upstream.client(self.transport)

    @property
    def _auth(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.key}"}

    def models(self) -> list[str]:
        return list(self.profile.known_models)

    def body(self, turn: Turn) -> dict[str, Any]:
        found: dict[str, Any] = {
            "model": turn.model,
            "input": [{"role": m.role, "content": m.content} for m in turn.messages],
            "max_output_tokens": turn.max_tokens,
            "stream": True,
        }
        if turn.system:
            found["instructions"] = turn.system
        if turn.schema is not None:
            found["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "answer",
                    "schema": dict(turn.schema),
                    "strict": strict_compatible(turn.schema),
                }
            }
        return found

    def turn(self, turn: Turn) -> Iterator[Event]:
        url = f"{self.base_url}/v1/responses"
        with upstream.opened(self.http, url, self.body(turn), self._auth) as response:
            yield Status("prompt")  # answering; the API says nothing of its stages
            yield from events(sse.parse(_bytes(response)))

    def send(self, exchange: Exchange) -> Reply:
        if exchange.operation != "generate" or exchange.format != FORMAT:
            body = json.dumps({"error": {"message": "not served by this backend"}}).encode()
            return Reply(404, (("content-type", "application/json"),), iter([body]))
        return upstream.forward(self.http, f"{self.base_url}/v1/responses", exchange, self._auth)

    def requirements(self) -> list[Requirement]:
        return [
            Requirement(
                str(self.profile.options.get("key_env")),
                bool(self.key),
                "the API key",
                f"set {self.profile.options.get('key_env')}",
            )
        ]

    def healthy(self) -> bool:
        """The key is set and the API answers a model listing with it."""
        if not self.key:
            return False
        try:
            answer = self.http.get(f"{self.base_url}/v1/models", headers=self._auth, timeout=5.0)
        except httpx.HTTPError:
            return False
        return answer.status_code < 400


def _bytes(response: httpx.Response) -> Iterator[bytes]:
    try:
        yield from response.iter_bytes()
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"the stream broke: {exc}", retryable=True) from exc


def events(stream: Iterator[Any]) -> Iterator[Event]:
    """Neutral events from Responses stream events."""
    refused = False
    for item in stream:
        try:
            data = json.loads(item.data)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        kind = data.get("type")
        if kind == "response.output_text.delta":
            yield TextDelta(str(data.get("delta") or ""))
        elif kind == "response.refusal.delta":
            refused = True
            yield TextDelta(str(data.get("delta") or ""))
        elif kind in ("response.completed", "response.incomplete"):
            response = data.get("response") or {}
            usage = response.get("usage") or {}
            yield Usage(int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))
            reason = (response.get("incomplete_details") or {}).get("reason")
            if refused or reason == "content_filter":
                yield Stop("refusal")
            elif reason == "max_output_tokens":
                yield Stop("max_tokens")
            else:
                yield Stop("end")
            return
        elif kind in ("error", "response.failed"):
            error = data.get("error") or (data.get("response") or {}).get("error") or {}
            message = error.get("message") if isinstance(error, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            raise UpstreamFailure(
                str(message or code or "the response failed"),
                retryable=code in ("server_error", "rate_limit_exceeded"),
            )


class Kind:
    """The entry point: opens the backend for one profile."""

    key = "openai"
    transport: httpx.BaseTransport | None = None
    """Tests set this to an ``httpx.MockTransport``."""

    def open(self, profile: Profile, environ: Mapping[str, str]) -> Backend:
        unknown = sorted(set(profile.options) - OPTIONS)
        if unknown:
            raise ConfigError(
                f"profile {profile.name}: unknown keys for backend openai: {', '.join(unknown)}",
                detail=f"known: {', '.join(sorted(OPTIONS))}",
            )
        variable = profile.options.get("key_env")
        if not isinstance(variable, str) or not variable.strip():
            raise ConfigError(
                f"profile {profile.name}: key_env is required",
                detail="name the variable that holds the API key; there is no default",
            )
        key = environ.get(variable, "").strip()
        if not key:
            raise ConfigError(f"profile {profile.name}: no API key: set {variable}")
        base = PUBLIC_BASE_URL
        base_variable = profile.options.get("base_url_env")
        if base_variable is not None:
            if not isinstance(base_variable, str) or not environ.get(base_variable, "").strip():
                raise ConfigError(
                    f"profile {profile.name}: no base URL: set {base_variable}",
                    detail=f"set {base_variable}, or remove base_url_env",
                )
            base = environ[base_variable].strip()
        return OpenAIBackend(profile, base.rstrip("/"), key, self.transport)


KIND = Kind()
