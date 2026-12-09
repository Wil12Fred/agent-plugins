"""Ollama as a model-gateway backend.

* **Turns** go to the native ``/api/chat`` (NDJSON stream). A JSON Schema is forced with its
  ``format`` field, Ollama's structured output.
* **Exchanges** in the coding agent's format go to Ollama's own ``/v1/messages``, unchanged:
  Ollama serves that format itself, so no translator is involved.

Profile keys: ``base_url_env`` (required: the variable holding Ollama's address; there is no
default address), ``keep_alive`` (optional, passed to ``/api/chat``).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from model_gateway import upstream
from model_gateway.ports import (
    Event,
    Exchange,
    Profile,
    Reply,
    Requirement,
    Stop,
    TextDelta,
    Turn,
    UpstreamFailure,
    Usage,
)
from opscore.errors import ConfigError

OPTIONS = frozenset({"base_url_env", "keep_alive"})
LOSSES = (
    "count_tokens is whatever the server answers (it may be 404, and the client estimates)",
    "the client's betas, prompt caching and signed thinking depend on the server's support",
    "a refusal is plain text: the server has no refusal stop reason",
)


@dataclass
class OllamaBackend:
    base_url: str
    profile: Profile
    keep_alive: str | None = None
    transport: httpx.BaseTransport | None = None
    key: str = "ollama"
    formats: frozenset[str] = frozenset({"messages"})
    structured: bool = True
    streaming: bool = True
    full_fidelity: bool = False
    losses: tuple[str, ...] = LOSSES
    _http: httpx.Client | None = field(default=None, repr=False)

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            self._http = upstream.client(self.transport)
        return self._http

    def models(self) -> list[str]:
        try:
            found = self.http.get(f"{self.base_url}/api/tags", timeout=5).json()
        except (httpx.HTTPError, json.JSONDecodeError):
            return list(self.profile.known_models)
        names = [m.get("name") for m in found.get("models", []) if isinstance(m, dict)]
        return [n for n in names if isinstance(n, str)]

    def body(self, turn: Turn) -> dict[str, Any]:
        messages = [{"role": "system", "content": turn.system}] if turn.system else []
        messages += [{"role": m.role, "content": m.content} for m in turn.messages]
        body: dict[str, Any] = {
            "model": turn.model,
            "messages": messages,
            "stream": True,
            "options": {"num_predict": turn.max_tokens},
        }
        if turn.schema is not None:
            body["format"] = dict(turn.schema)
        if self.keep_alive:
            body["keep_alive"] = self.keep_alive
        return body

    def turn(self, turn: Turn) -> Iterator[Event]:
        body = self.body(turn)
        with upstream.opened(self.http, f"{self.base_url}/api/chat", body, {}) as response:
            try:
                for line in response.iter_lines():
                    if line.strip():
                        yield from _events(json.loads(line))
            except json.JSONDecodeError as exc:
                raise UpstreamFailure(f"not NDJSON: {exc}") from exc
            except httpx.HTTPError as exc:
                raise UpstreamFailure(f"the stream broke: {exc}", retryable=True) from exc

    def send(self, exchange: Exchange) -> Reply:
        if exchange.format not in self.formats:
            raise UpstreamFailure(f"ollama does not speak {exchange.format}")
        path = "/v1/messages" if exchange.operation == "generate" else "/v1/messages/count_tokens"
        return upstream.forward(self.http, self.base_url + path, exchange, {})

    def requirements(self) -> list[Requirement]:
        return [
            Requirement(
                self.profile.options.get("base_url_env", ""),
                bool(self.base_url),
                "Ollama's address",
                "set it, e.g. to the address `ollama serve` listens on",
            ),
            Requirement(
                f"model {self.profile.model}",
                self.profile.model in self.models(),
                "the profile's model is pulled",
                f"ollama pull {self.profile.model}",
            ),
        ]

    def healthy(self) -> bool:
        try:
            return self.http.get(f"{self.base_url}/api/version", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False


def _events(chunk: Mapping[str, Any]) -> Iterator[Event]:
    if "error" in chunk:
        raise UpstreamFailure(str(chunk["error"]))
    message = chunk.get("message") or {}
    text = message.get("content") if isinstance(message, dict) else None
    if isinstance(text, str) and text:
        yield TextDelta(text)
    if chunk.get("done"):
        yield Usage(int(chunk.get("prompt_eval_count", 0)), int(chunk.get("eval_count", 0)))
        yield Stop("max_tokens" if chunk.get("done_reason") == "length" else "end")


@dataclass(frozen=True)
class Kind:
    key: str = "ollama"
    transport: httpx.BaseTransport | None = None

    def open(self, profile: Profile, environ: Mapping[str, str]) -> OllamaBackend:
        unknown = sorted(set(profile.options) - OPTIONS)
        if unknown:
            raise ConfigError(
                f"profile {profile.name}: unknown key(s) for ollama: {', '.join(unknown)}",
                detail=f"known: {', '.join(sorted(OPTIONS))}",
            )
        variable = profile.options.get("base_url_env")
        if not isinstance(variable, str) or not variable:
            raise ConfigError(
                f"profile {profile.name}: `base_url_env` is required",
                detail="name the variable that holds Ollama's address; there is no default",
            )
        base_url = environ.get(variable, "").strip().rstrip("/")
        if not base_url:
            raise ConfigError(f"profile {profile.name}: {variable} is not set (Ollama's address)")
        keep_alive = profile.options.get("keep_alive")
        return OllamaBackend(
            base_url, profile, str(keep_alive) if keep_alive else None, self.transport
        )


KIND = Kind()
