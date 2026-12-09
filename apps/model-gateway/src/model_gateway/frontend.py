"""The coding agent's frontend: ``/v1/messages``, ``/v1/messages/count_tokens``, ``/v1/models``.

The rules (``specs/model-gateway/README.md``, "Contract with the client"):

1. ``count_tokens`` is served when the backend can count; otherwise 404, so the client
   estimates.
2. Headers are forwarded unchanged to a backend that speaks the format (only hop-by-hop
   headers and the gateway's own credential are removed); a translator lists what it drops,
   and the usage log says so.
3. ``ping`` events pass through; a translated stream gets its own when it falls silent.
4. An upstream error body is returned unchanged; a translated one in the client's shape.
5. Unknown fields pass through untouched; the body is re-encoded only when the model is
   rewritten to one the profile knows.
6. ``/v1/models`` lists the profile's models.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from opscore.errors import ConfigError

from model_gateway import sse
from model_gateway.errors import GatewayError
from model_gateway.gateway import Gateway
from model_gateway.ports import (
    FRONTEND_FORMAT,
    Exchange,
    Profile,
    Reply,
    SseEvent,
    Unreachable,
    UpstreamFailure,
)
from model_gateway.usage import cost

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)
CREDENTIALS = frozenset({"authorization", "x-api-key"})
PING = sse.encode(SseEvent("ping", '{"type": "ping"}'))


@dataclass(frozen=True)
class Answer:
    status: int
    headers: tuple[tuple[str, str], ...]
    chunks: Iterator[bytes]


def forwardable(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in HOP_BY_HOP | CREDENTIALS}


def error_body(kind: str, message: str) -> bytes:
    return json.dumps({"type": "error", "error": {"type": kind, "message": message}}).encode()


def _error(status: int, kind: str, message: str) -> Answer:
    return Answer(
        status, (("content-type", "application/json"),), iter([error_body(kind, message)])
    )


_KINDS = {
    "unknown_profile": (404, "not_found_error"),
    "budget": (429, "rate_limit_error"),
    "unreachable": (503, "api_error"),
    "upstream": (502, "api_error"),
    "invalid_request": (400, "invalid_request_error"),
}


def _from_gateway(exc: GatewayError) -> Answer:
    status, kind = _KINDS.get(exc.code, (500, "api_error"))
    return _error(status, kind, exc.message)


def resolve_model(profile: Profile, asked: str) -> str:
    """The model to send: a known one as asked, a tier name as its model, else the profile's
    own (logged as rewritten). The client sends background calls to its own default names;
    landing those on a real model is the point of ``tiers``."""
    if asked in profile.known_models:
        return asked
    if asked in profile.tiers:
        return profile.tiers[asked]
    return profile.model


def models(gateway: Gateway, profile_name: str) -> Answer:
    try:
        profile = gateway.profile_for_messages(profile_name)
    except GatewayError as exc:
        return _from_gateway(exc)
    data = [
        {"type": "model", "id": m, "display_name": m, "created_at": "1970-01-01T00:00:00Z"}
        for m in profile.known_models
    ]
    body = {
        "data": data,
        "has_more": False,
        "first_id": data[0]["id"] if data else None,
        "last_id": data[-1]["id"] if data else None,
    }
    return Answer(200, (("content-type", "application/json"),), iter([json.dumps(body).encode()]))


def handle(
    gateway: Gateway,
    profile_name: str,
    operation: str,
    headers: Mapping[str, str],
    raw: bytes,
    query: str = "",
) -> Answer:
    """One ``/v1/messages`` (``generate``) or ``/v1/messages/count_tokens`` request."""
    began = time.monotonic()
    try:
        profile = gateway.profile_for_messages(profile_name)
        backend = gateway.backend(profile)
        translator = gateway.translator(backend)
    except GatewayError as exc:
        return _from_gateway(exc)
    except ConfigError as exc:
        return _error(500, "api_error", f"gateway: {exc.message}")
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error(400, "invalid_request_error", "the body is not JSON")
    if not isinstance(body, dict):
        return _error(400, "invalid_request_error", "the body must be a JSON object")
    asked = str(body.get("model", ""))
    model = resolve_model(profile, asked)
    if model != asked:
        body["model"] = model
        raw = json.dumps(body, ensure_ascii=False).encode()
    stream = bool(body.get("stream")) and operation == "generate"
    row: dict[str, Any] = {
        "profile": profile.name,
        "backend": profile.backend,
        "model": model,
        "endpoint": "messages" if operation == "generate" else "count_tokens",
    }
    if model != asked:
        row["model_asked"] = asked
    over = False
    if operation == "generate":
        try:
            over = not gateway.ledger.admit(profile)
        except GatewayError as exc:
            return _from_gateway(exc)
    if over:
        row["over_budget"] = True
    if translator is None:
        exchange = Exchange(FRONTEND_FORMAT, operation, raw, forwardable(headers), stream, query)
        state: Any = None
    else:
        if operation == "count_tokens":
            return _error(404, "not_found_error", "this backend cannot count tokens")
        try:
            translated = translator.request(body, headers, model)
        except ValueError as exc:  # the port's way to refuse what the target cannot carry
            return _error(400, "invalid_request_error", str(exc))
        if translated.dropped:
            row["dropped"] = list(translated.dropped)
        exchange = Exchange(
            translator.target, operation, json.dumps(translated.body).encode(), {}, stream
        )
        state = translated.state
    try:
        reply = backend.send(exchange)
    except Unreachable as exc:
        _finish(gateway, profile, row, began, 503, {})
        return _error(503, "api_error", f"backend unreachable: {exc}")
    except UpstreamFailure as exc:
        _finish(gateway, profile, row, began, exc.status or 502, {})
        return _error(exc.status or 502, "api_error", str(exc))
    reply_headers = tuple((k, v) for k, v in reply.headers if k.lower() not in HOP_BY_HOP)
    if translator is None:
        return Answer(
            reply.status,
            reply_headers,
            _tapped(gateway, profile, row, began, reply, stream),
        )
    if reply.status >= 400:
        failed = reply.read()
        _finish(gateway, profile, row, began, reply.status, {})
        shaped = json.dumps(translator.error(reply.status, failed)).encode()
        return Answer(reply.status, (("content-type", "application/json"),), iter([shaped]))
    if not stream:
        try:
            answer = translator.response(json.loads(reply.read()), state)
        except (json.JSONDecodeError, UnicodeDecodeError):
            _finish(gateway, profile, row, began, 502, {})
            return _error(502, "api_error", "the backend answered with something not JSON")
        _finish(gateway, profile, row, began, 200, _usage(answer))
        return Answer(
            200, (("content-type", "application/json"),), iter([json.dumps(answer).encode()])
        )
    events = translator.stream(sse.parse(reply.chunks), state)
    return Answer(
        200,
        (("content-type", "text/event-stream"), ("cache-control", "no-cache")),
        sse.heartbeat(
            _translated(gateway, profile, row, began, reply, events),
            PING,
            gateway.ping_seconds,
            on_stop=reply.interrupt,  # a client gone while the upstream is quiet frees it now
        ),
    )


def _usage(message: Mapping[str, Any]) -> dict[str, int]:
    found = message.get("usage")
    if not isinstance(found, dict):
        return {}
    return {
        k: int(found[k]) for k in ("input_tokens", "output_tokens") if isinstance(found.get(k), int)
    }


def _finish(
    gateway: Gateway,
    profile: Profile,
    row: dict[str, Any],
    began: float,
    status: int,
    tokens: Mapping[str, int],
    failure: str = "",
) -> None:
    input_tokens = tokens.get("input_tokens", 0)
    output_tokens = tokens.get("output_tokens", 0)
    gateway.ledger.record(
        {
            **row,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_estimate": cost(profile.prices, input_tokens, output_tokens),
            "latency_ms": round((time.monotonic() - began) * 1000),
            "status": failure or ("ok" if status < 400 else str(status)),
        }
    )


class _Counter:
    """Reads usage out of messages-format events as they go by."""

    def __init__(self) -> None:
        self.tokens: dict[str, int] = {}
        self.failed = False

    def see(self, event: SseEvent) -> None:
        if event.event == "error":
            self.failed = True
            return
        if event.event not in ("message_start", "message_delta"):
            return
        try:
            data = json.loads(event.data)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return
        usage = data.get("usage") or (data.get("message") or {}).get("usage")
        if isinstance(usage, dict):
            self.tokens.update(_usage({"usage": usage}))


def _tapped(
    gateway: Gateway,
    profile: Profile,
    row: dict[str, Any],
    began: float,
    reply: Reply,
    stream: bool,
) -> Iterator[bytes]:
    """The reply's bytes unchanged, usage read on the side, logged when it ends."""
    counter = _Counter()
    seen: list[bytes] = []
    try:
        for chunk in reply.chunks:
            seen.append(chunk)
            yield chunk
    finally:
        reply.close()
        if stream:
            for event in sse.parse(seen):
                counter.see(event)
        elif reply.status < 400:
            try:
                found = json.loads(b"".join(seen))
                counter.tokens = _usage(found) if isinstance(found, dict) else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
        failure = "stream_error" if counter.failed else ""
        _finish(gateway, profile, row, began, reply.status, counter.tokens, failure)


def _translated(
    gateway: Gateway,
    profile: Profile,
    row: dict[str, Any],
    began: float,
    reply: Reply,
    events: Iterator[SseEvent],
) -> Iterator[bytes]:
    counter = _Counter()
    try:
        for event in events:
            counter.see(event)
            yield sse.encode(event)
    finally:
        reply.close()
        failure = "stream_error" if counter.failed else ""
        _finish(gateway, profile, row, began, 200, counter.tokens, failure)
