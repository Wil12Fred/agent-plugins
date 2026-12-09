"""The Anthropic API (Messages) as a model-gateway backend.

* **Exchanges** in the messages format are passed through as bytes: the caller's headers
  (``anthropic-version``, ``anthropic-beta``, any other) go unchanged, only the credential is
  replaced by the profile's API key. ``count_tokens`` is forwarded to the API's own endpoint.
* **Turns** use the Messages API with streaming; a JSON Schema is forced with
  ``output_config.format`` (structured outputs, public docs:
  platform.claude.com/docs/en/build-with-claude/structured-outputs). The API refuses
  constraints it cannot compile (numeric and string bounds, ``oneOf``, ``not``...), so the
  schema sent is :func:`compilable`'s simplification; the gateway still validates the answer
  against the caller's full schema. A schema with a map (an object whose
  ``additionalProperties`` is not ``false``) cannot be forced (:func:`forceable`): it goes in
  the system prompt and the gateway's validation with retry holds the answer to it.

Profile keys: ``key_env`` (required: the variable holding the API key), ``base_url_env``
(optional: a variable holding another address; otherwise the public API host),
``api_version`` (optional: the version header for the gateway's own turns).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from model_gateway import sse, upstream
from model_gateway.ports import (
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

PUBLIC_API = "https://api.anthropic.com"
API_VERSION = "2026-10-21"
"""The version the structured-outputs documentation uses (read 2026-12-08)."""
OPTIONS = frozenset({"key_env", "base_url_env", "api_version"})
STOPS = {"max_tokens": "max_tokens", "refusal": "refusal"}
UNSUPPORTED = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "maxItems",
        "uniqueItems",
        "pattern",
        "not",
        "minProperties",
        "maxProperties",
        "patternProperties",
        "propertyNames",
        "dependencies",
        "contains",
        "if",
        "then",
        "else",
        "additionalItems",
    }
)


def compilable(schema: Any) -> Any:
    """``schema`` with what the structured-output compiler refuses taken out: bounds, ``not``,
    ``oneOf`` (as ``anyOf``), ``minItems`` above 1. An object that lists its keys and says
    nothing of others is closed (``additionalProperties: false``); a schema-valued or ``true``
    ``additionalProperties`` (a map) is kept, compiled, and an object that lists no keys is
    left open - closing either would leave ``{}`` the only answer. Looser than the original,
    never stricter. Whether the result can be forced at all is :func:`forceable`'s question."""
    if isinstance(schema, list):
        return [compilable(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in UNSUPPORTED:
            continue
        if key == "oneOf":
            out["anyOf"] = compilable(value)
        elif key == "minItems":
            out[key] = min(int(value), 1)
        elif key in ("properties", "definitions", "$defs"):
            out[key] = {k: compilable(v) for k, v in value.items()}
        elif key in ("items", "anyOf", "allOf", "additionalProperties"):
            out[key] = compilable(value)
        else:
            out[key] = value
    if "properties" in out and "additionalProperties" not in out:
        out["additionalProperties"] = False
    return out


def _is_object(schema: Mapping[str, Any]) -> bool:
    """An object schema: ``type`` ``object`` or a type list holding it, or ``properties``."""
    kind = schema.get("type")
    return (
        kind == "object"
        or (isinstance(kind, list) and "object" in kind)
        or ("properties" in schema)
    )


def forceable(schema: Any) -> bool:
    """Whether the structured-output compiler takes ``schema`` (as :func:`compilable` gave
    it): every object closed. The public documentation ("JSON Schema limitations", read
    2026-12-08) says ``additionalProperties`` must be ``false`` for objects - anything else
    is a 400 - and that an object listing no keys can only be answered ``{}``. A map is
    therefore not forced: the schema is put in the system prompt instead, and the gateway
    validates the answer against the full schema and asks again (validation with retry)."""
    if isinstance(schema, list):
        return all(forceable(s) for s in schema)
    if not isinstance(schema, dict):
        return True
    is_object = _is_object(schema)
    if is_object and schema.get("additionalProperties") is not False:
        return False
    named = [
        v
        for key in ("properties", "definitions", "$defs")
        if isinstance(schema.get(key), dict)
        for v in schema[key].values()
    ]
    nested = [schema[k] for k in ("items", "anyOf", "allOf") if k in schema]
    return all(forceable(v) for v in named + nested)


def _schema_prompt(system: str, schema: Any) -> str:
    asked = (
        "Answer with one JSON object that matches this JSON Schema, and nothing else:\n"
        + json.dumps(schema, ensure_ascii=False)
    )
    return f"{system}\n\n{asked}" if system else asked


@dataclass
class MessagesBackend:
    base_url: str
    api_key: str
    profile: Profile
    api_version: str = API_VERSION
    transport: httpx.BaseTransport | None = None
    key: str = "anthropic"
    formats: frozenset[str] = frozenset({"messages"})
    structured: bool = True
    streaming: bool = True
    full_fidelity: bool = True
    losses: tuple[str, ...] = ()
    _http: httpx.Client | None = field(default=None, repr=False)

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            self._http = upstream.client(self.transport)
        return self._http

    @property
    def credentials(self) -> dict[str, str]:
        return {"x-api-key": self.api_key}

    def models(self) -> list[str]:
        return list(self.profile.known_models)

    def body(self, turn: Turn) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": turn.model,
            "max_tokens": turn.max_tokens,
            "stream": True,
            "messages": [{"role": m.role, "content": m.content} for m in turn.messages],
        }
        system = turn.system
        if turn.schema is not None:
            sent = compilable(dict(turn.schema))
            if forceable(sent):
                body["output_config"] = {"format": {"type": "json_schema", "schema": sent}}
            else:
                system = _schema_prompt(system, turn.schema)
        if system:
            body["system"] = system
        return body

    def turn(self, turn: Turn) -> Iterator[Event]:
        headers = {**self.credentials, "anthropic-version": self.api_version}
        url = f"{self.base_url}/v1/messages"
        with upstream.opened(self.http, url, self.body(turn), headers) as response:
            yield Status("prompt")  # answering; the API says nothing of its stages
            for event in sse.parse(response.iter_bytes()):
                yield from _events(event.event, event.data)

    def send(self, exchange: Exchange) -> Reply:
        if exchange.format not in self.formats:
            raise UpstreamFailure(f"the Messages API does not speak {exchange.format}")
        path = "/v1/messages" if exchange.operation == "generate" else "/v1/messages/count_tokens"
        return upstream.forward(self.http, self.base_url + path, exchange, self.credentials)

    def requirements(self) -> list[Requirement]:
        return [
            Requirement(
                str(self.profile.options.get("key_env", "")),
                bool(self.api_key),
                "the API key",
                "set the variable key_env names",
            )
        ]

    def healthy(self) -> bool:
        return bool(self.api_key)


def _events(name: str, data: str) -> Iterator[Event]:
    if name == "ping":
        return
    try:
        found = json.loads(data)
    except json.JSONDecodeError as exc:
        raise UpstreamFailure(f"not JSON in event {name}: {exc}") from exc
    if name == "error":
        error = found.get("error", {})
        kind = str(error.get("type", ""))
        raise UpstreamFailure(
            str(error.get("message", data)),
            retryable=kind in ("overloaded_error", "api_error", "rate_limit_error"),
        )
    if name == "message_start":
        usage = found.get("message", {}).get("usage", {})
        yield Usage(int(usage.get("input_tokens", 0)), 0)
    elif name == "content_block_delta":
        delta = found.get("delta", {})
        if delta.get("type") == "text_delta" and delta.get("text"):
            yield TextDelta(str(delta["text"]))
    elif name == "message_delta":
        usage = found.get("usage", {})
        # The output count here is the total so far; message_start's is not added to it.
        yield Usage(0, int(usage.get("output_tokens", 0)))
        reason = found.get("delta", {}).get("stop_reason")
        if reason:
            yield Stop(STOPS.get(str(reason), "end"))


@dataclass(frozen=True)
class Kind:
    key: str = "anthropic"
    transport: httpx.BaseTransport | None = None

    def open(self, profile: Profile, environ: Mapping[str, str]) -> MessagesBackend:
        unknown = sorted(set(profile.options) - OPTIONS)
        if unknown:
            raise ConfigError(
                f"profile {profile.name}: unknown key(s) for anthropic: {', '.join(unknown)}",
                detail=f"known: {', '.join(sorted(OPTIONS))}",
            )
        key_env = profile.options.get("key_env")
        if not isinstance(key_env, str) or not key_env:
            raise ConfigError(
                f"profile {profile.name}: `key_env` is required",
                detail="name the variable that holds the API key",
            )
        api_key = environ.get(key_env, "").strip()
        if not api_key:
            raise ConfigError(f"profile {profile.name}: {key_env} is not set (the API key)")
        base_env = profile.options.get("base_url_env")
        base_url = PUBLIC_API
        if base_env:
            base_url = environ.get(str(base_env), "").strip().rstrip("/")
            if not base_url:
                raise ConfigError(f"profile {profile.name}: {base_env} is not set")
        version = str(profile.options.get("api_version") or API_VERSION)
        return MessagesBackend(base_url, api_key, profile, version, self.transport)


KIND = Kind()
