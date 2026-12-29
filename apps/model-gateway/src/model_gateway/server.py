"""The HTTP surface, on the standard library's threading server.

Routes:

* ``GET /v1/health``, ``POST /v1/chat``, ``POST /v1/tasks`` - contract version 1;
* ``POST /v1/messages[/count_tokens]``, ``GET /v1/models`` - the coding agent's frontend, for
  the active profile; the same under ``/profiles/<name>/`` for any profile;
* ``GET /profiles/<name>`` - what a launcher needs to point a client at a profile.

Every route needs the gateway key, as ``Authorization: Bearer`` or ``x-api-key``, compared in
constant time.
"""

from __future__ import annotations

import hmac
import json
import re
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging import getLogger
from typing import Any
from urllib.parse import urlsplit

from opscore.errors import ConfigError

from model_gateway import frontend, service, sse, upstream
from model_gateway.errors import GatewayError
from model_gateway.gateway import Gateway

_log = getLogger(__name__)
MAX_BODY = 32 * 1024 * 1024
PREFIX = re.compile(r"^/profiles/([A-Za-z0-9_.-]+)(/.*)?$")
COMMENT_PING = b": ping\n\n"


def health(gateway: Gateway) -> dict[str, Any]:
    profiles = []
    for name, profile in sorted(gateway.profiles.items()):
        row: dict[str, Any] = {"name": name, "backend": profile.backend, "model": profile.model}
        try:
            opened = gateway.backend(profile)
            row.update(structured=opened.structured, streaming=opened.streaming)
            # Contract v1.2: the model's context window as its backend runs it, or null.
            row["context_window"] = service.context_window(opened, profile.model)
        except ConfigError:
            row.update(structured=False, streaming=False, context_window=None)
        profiles.append(row)
    return {"ok": True, "version": service.VERSION, "profiles": profiles}


def describe(gateway: Gateway, name: str) -> dict[str, Any]:
    profile = gateway.profile(name)
    window = None
    try:
        opened = gateway.backend(profile)
        translated = gateway.translator(opened) is not None
        full = opened.full_fidelity
        window = service.context_window(opened, profile.model)
        problem = ""
    except ConfigError as exc:
        translated, full, problem = False, False, exc.message
    return {
        "name": profile.name,
        "backend": profile.backend,
        "model": profile.model,
        "tiers": dict(profile.tiers),
        "models": list(profile.known_models),
        "translated": translated,
        "full_fidelity": full,
        "problem": problem,
        **({"context_window": window} if window is not None else {}),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: GatewayServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
        _log.debug("%s " + format, self.address_string(), *args)

    # --- plumbing ------------------------------------------------------------------
    @property
    def gateway(self) -> Gateway:
        return self.server.gateway

    def _authorised(self) -> bool:
        given = self.headers.get("x-api-key", "")
        bearer = self.headers.get("authorization", "")
        if bearer.lower().startswith("bearer "):
            given = bearer[7:].strip() or given
        return bool(given) and hmac.compare_digest(
            given.encode("utf-8"), self.gateway.key.encode("utf-8")
        )

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("content-length", "0"))
        except ValueError:
            return None
        if length < 0 or length > MAX_BODY:
            return None
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, headers: Any, chunks: Iterator[bytes], *, stream: bool) -> None:
        self.send_response(status)
        names = set()
        for key, value in headers:
            names.add(key.lower())
            self.send_header(key, value)
        if not stream:
            payload = b"".join(chunks)
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.send_header("transfer-encoding", "chunked")
        if "cache-control" not in names:
            self.send_header("cache-control", "no-cache")
        self.end_headers()
        try:
            for chunk in chunks:
                if chunk:
                    self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                    self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            close = getattr(chunks, "close", None)
            if close is not None:
                close()

    def _json(self, status: int, body: Any) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self._send(status, [("content-type", "application/json")], iter([payload]), stream=False)

    def _contract_error(self, exc: GatewayError) -> None:
        self._json(exc.status, exc.body())

    # --- routes --------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - the base's name
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802 - the base's name
        self._route("POST")

    def _route(self, method: str) -> None:
        parts = urlsplit(self.path)
        path, query = parts.path.rstrip("/") or "/", parts.query
        profile = ""
        prefixed = PREFIX.match(path)
        if prefixed:
            profile, path = prefixed.group(1), prefixed.group(2) or ""
        raw = self._body() if method == "POST" else b""
        if raw is None:
            self._json(413, GatewayError("invalid_request", "body too large or unreadable").body())
            return
        frontend_route = path in ("/v1/messages", "/v1/messages/count_tokens", "/v1/models")
        if not self._authorised():
            if frontend_route:
                body = frontend.error_body("authentication_error", "missing or wrong gateway key")
                self._send(401, [("content-type", "application/json")], iter([body]), stream=False)
            else:
                self._contract_error(GatewayError("unauthorized", "missing or wrong gateway key"))
            return
        if prefixed and path == "" and method == "GET":
            try:
                self._json(200, describe(self.gateway, profile))
            except GatewayError as exc:
                self._contract_error(exc)
            return
        if frontend_route:
            self._frontend(method, path, profile, raw, query)
            return
        if prefixed:
            self._json(404, GatewayError("invalid_request", f"no route {path}").body())
            return
        if (method, path) == ("GET", "/v1/health"):
            self._json(200, health(self.gateway))
        elif (method, path) == ("POST", "/v1/chat"):
            self._contract(service.parse_chat, raw)
        elif (method, path) == ("POST", "/v1/tasks"):
            self._contract(service.parse_task, raw)
        else:
            self._json(404, GatewayError("invalid_request", f"no route {method} {path}").body())

    def _frontend(self, method: str, path: str, profile: str, raw: bytes, query: str) -> None:
        if path == "/v1/models" and method == "GET":
            answer = frontend.models(self.gateway, profile)
        elif path != "/v1/models" and method == "POST":
            operation = "generate" if path == "/v1/messages" else "count_tokens"
            headers = {k.lower(): v for k, v in self.headers.items()}
            answer = frontend.handle(self.gateway, profile, operation, headers, raw, query)
        else:
            body = frontend.error_body("not_found_error", f"no route {method} {path}")
            self._send(404, [("content-type", "application/json")], iter([body]), stream=False)
            return
        streaming = any(
            k.lower() == "content-type" and v.startswith("text/event-stream")
            for k, v in answer.headers
        )
        self._send(answer.status, answer.headers, answer.chunks, stream=streaming)

    def _contract(self, parse: Any, raw: bytes) -> None:
        try:
            body = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._contract_error(GatewayError("invalid_request", "the body is not JSON"))
            return
        try:
            request = parse(body)
        except GatewayError as exc:
            self._contract_error(exc)
            return
        # Only a stream can lose its client midway, so only a stream's upstream gets a
        # releaser - and with it a connection of its own (upstream.opened); an answer read
        # whole goes through the backend's pool.
        releaser = upstream.Releaser() if request.stream else None
        token = upstream.RELEASER.set(releaser)
        try:
            try:
                events = service.run(self.gateway, request)
            except GatewayError as exc:
                self._contract_error(exc)
                return
            if releaser is None:
                status, answer = service.collect(events)
                self._json(status, answer)
                return
            # A client gone while the model is quiet: the upstream is cut now (on_stop), and
            # closing the chunks closes service's stream, and with it the backend's.
            self._send(
                200,
                [("content-type", "text/event-stream")],
                sse.heartbeat(
                    _framed(events),
                    COMMENT_PING,
                    self.gateway.ping_seconds,
                    on_stop=releaser.release,
                ),
                stream=True,
            )
        finally:
            upstream.RELEASER.reset(token)


def _framed(events: Iterator[tuple[str, dict[str, Any]]]) -> Iterator[bytes]:
    """The contract's events as SSE bytes; closing this closes ``events`` too."""
    try:
        for name, data in events:
            yield sse.event(name, data)
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()


class GatewayServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], gateway: Gateway) -> None:
        self.gateway = gateway
        super().__init__(address, Handler)
