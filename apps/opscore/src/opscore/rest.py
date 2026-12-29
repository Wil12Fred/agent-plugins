"""Calls to somebody else's REST API, described before they are made.

A product builds a :class:`Call` (pure, validated, printable) and a :class:`Rest` performs it.
That is what makes a dry run exact: it prints the same object that would be sent. The rules:

* the **transport is injected**, so no test needs a network or a vendor;
* every request has a timeout, and **only a GET is ever repeated**;
* redirects are not followed: the credential in a header must not reach another host;
* error messages carry what was attempted, never a URL, and bodies with secrets removed;
* numbers are ``int`` or ``Decimal``. A ``float`` in a body is refused, not rounded.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import httpx

from opscore import config
from opscore.errors import ApiError, AuthenticationError, NotFoundError, UpstreamTimeoutError
from opscore.guard import check_production

HIDDEN = "<redacted>"
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
RETRIED = frozenset({429, 502, 503, 504})
MAX_RETRIES = 5
BODY_LIMIT = 500
_LOG = logging.getLogger(__name__)


def _safe_transport_error(exc: Exception) -> str:
    """A transport cause without credentials or a complete URL."""
    message = str(exc)
    parts = urlsplit(message)
    if parts.scheme and parts.netloc:
        message = f"{parts.scheme}://{parts.netloc}{parts.path}"
    return message.replace("\n", " ")[:300]


# --- settings ---------------------------------------------------------------
def seconds(value: Any) -> float:
    """A timeout: a finite number above zero, because "no timeout" is not an option."""
    found = config.number(value)
    if not math.isfinite(found) or found <= 0:
        raise ValueError("expected more than 0 seconds")
    return found


def retries(value: Any) -> int:
    found = config.integer(value)
    if not 0 <= found <= MAX_RETRIES:
        raise ValueError(f"expected 0 to {MAX_RETRIES}")
    return found


def secret(value: Any) -> str:
    """A header-safe secret. Never says what it was given."""
    found = config.text(value).strip()
    if not found or not found.isascii() or not found.isprintable() or " " in found:
        raise ValueError("expected one line of text without spaces")
    return found


def endpoint(value: Any, hosts: Iterable[str]) -> str:
    """The base URL of a documented host over https, or of this machine (a stub in a test)."""
    found = config.text(value).strip().rstrip("/")
    parts = urlsplit(found)
    if parts.username or parts.password or parts.path or parts.query or parts.fragment:
        raise ValueError("expected scheme and host only")
    if parts.hostname in LOOPBACK and parts.scheme in {"http", "https"}:
        return found
    known = sorted(hosts)
    if parts.scheme != "https" or parts.port or parts.hostname not in known:
        raise ValueError(f"expected https:// and one of: {', '.join(known)} (or this machine)")
    return found


# --- JSON without floats ----------------------------------------------------
def dumps(value: Any) -> str:
    """JSON with ``Decimal`` written exactly. A float is a programming error and raises."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise TypeError("not a finite number")
        return format(value, "f")
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{json.dumps(str(k))}: {dumps(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(dumps(v) for v in value) + "]"
    if value is None or isinstance(value, str | bool | int):
        return json.dumps(value)
    raise TypeError(f"{type(value).__name__} cannot be sent; use int or Decimal for a number")


def loads(text: str) -> Any:
    return json.loads(text, parse_float=Decimal)


# --- hiding -----------------------------------------------------------------
def scrub(text: str, secrets: Iterable[str]) -> str:
    plain = {s for s in secrets if s}
    plain |= {json.dumps(s)[1:-1] for s in plain}  # as they appear inside JSON
    for value in sorted(plain, key=len, reverse=True):
        text = text.replace(value, HIDDEN)
    return text


def mask(value: Any, keys: frozenset[str]) -> Any:
    """``value`` with the contents of every key in ``keys`` (lower case) hidden, at any depth."""
    if isinstance(value, Mapping):
        return {
            k: HIDDEN if str(k).lower() in keys and v is not None else mask(v, keys)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [mask(v, keys) for v in value]
    return value


# --- one call ---------------------------------------------------------------
RETRY_AFTER_LIMIT = 30.0
"""The longest a ``Retry-After`` is waited: a read that must wait longer fails instead."""


def retry_after(answer: Response) -> float:
    """The seconds a 429 or 503 asks for in ``Retry-After``, bounded; 0 when it asks none.

    Only the seconds form is read: a date would need this machine's clock to agree.
    """
    value = answer.headers.get("retry-after", "").strip()
    # ASCII digits only: str.isdigit() takes "²", which float() then refuses.
    return min(float(value), RETRY_AFTER_LIMIT) if re.fullmatch(r"[0-9]+", value) else 0.0

@dataclass(frozen=True)
class Call:
    """A request, validated and not yet made."""

    method: str
    path: str
    what: str
    """What it does, for messages: "cancel slot 1"."""
    body: Any = None
    params: Mapping[str, str | list[str]] = field(default_factory=dict)
    """A list repeats the parameter: ``id=1&id=2``."""
    headers: Mapping[str, str] = field(default_factory=dict)
    secrets: tuple[str, ...] = ()
    """Values in the path or body that messages must not show."""

    @property
    def reads(self) -> bool:
        return self.method == "GET"

    def view(self) -> dict[str, Any]:
        """What a dry run prints: the same request, secrets hidden."""
        shown: dict[str, Any] = {"method": self.method, "path": self.path}
        if self.params:
            shown["params"] = dict(self.params)
        if self.headers:
            shown["headers"] = dict(self.headers)
        if self.body is not None:
            shown["body"] = self.body
        return dict(json.loads(scrub(json.dumps(shown, default=str), self.secrets)))


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: Mapping[str, str]
    params: Mapping[str, str | list[str]]
    content: bytes | None
    timeout: float


@dataclass(frozen=True)
class Response:
    status: int
    content: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)
    """Lower-case names. Where an API puts its next page (``x-next-page``, ``link``)."""


class NoAnswer(Exception):
    """The request may have arrived: it timed out or broke off."""


class NotSent(Exception):
    """The connection was never made."""


Transport = Callable[[Request], Response]


def network(request: Request) -> Response:
    """The real transport. The only place in here that touches a network."""
    try:
        answer = httpx.request(
            request.method,
            request.url,
            headers=dict(request.headers),
            params=dict(request.params) or None,
            content=request.content,
            timeout=request.timeout,
            follow_redirects=False,
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        target = urlsplit(request.url)
        _LOG.warning(
            "REST connection failed method=%s host=%s path=%s error=%s cause=%s "
            "proxy_http=%s proxy_https=%s",
            request.method,
            target.netloc,
            target.path,
            type(exc).__name__,
            _safe_transport_error(exc),
            bool(os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")),
            bool(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")),
        )
        raise NotSent(type(exc).__name__) from None
    except httpx.HTTPError as exc:
        raise NoAnswer(type(exc).__name__) from None
    return Response(
        answer.status_code,
        answer.content,
        {name.lower(): value for name, value in answer.headers.items()},
    )


@dataclass
class Rest:
    """Performs calls against one base URL."""

    base_url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    secrets: tuple[str, ...] = ()
    timeout: float = 30.0
    retries: int = 2
    production: bool = False
    production_confirmed: bool = False
    transport: Transport = network
    sleep: Callable[[float], None] = time.sleep

    def perform(self, call: Call, headers: Mapping[str, str] | None = None) -> Any:
        """Make the call and return its decoded JSON (``{}`` when there is none).

        Raises:
            GuardError: production, unconfirmed. Checked before anything is sent.
            AuthenticationError, NotFoundError, ApiError, UpstreamTimeoutError.
        """
        request, hidden = self._request(call, headers)
        answer = self._send(call, request)
        self._check(call, answer, hidden)
        return self._decode(call, answer)

    def exchange(self, call: Call, headers: Mapping[str, str] | None = None) -> Response:
        """Make the call and return the response itself, its status already checked.

        For an API that pages in its headers, or answers something that is not JSON. The
        content is as received: a caller that shows it removes its own secrets first.

        Raises:
            the same as :meth:`perform`, except for an answer that does not decode.
        """
        request, hidden = self._request(call, headers)
        answer = self._send(call, request)
        self._check(call, answer, hidden)
        return answer

    def _request(
        self, call: Call, headers: Mapping[str, str] | None
    ) -> tuple[Request, tuple[str, ...]]:
        if self.production:
            host = urlsplit(self.base_url).hostname or ""
            check_production(host, confirmed=self.production_confirmed)
        seconds(self.timeout)
        extra = dict(headers or {})
        content = None if call.body is None else dumps(call.body).encode()
        request = Request(
            call.method,
            self.base_url + call.path,
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
                **self.headers,
                **call.headers,
                **extra,
            },
            call.params,
            content,
            self.timeout,
        )
        hidden = (*self.secrets, *call.secrets, *extra.values(), *self.headers.values())
        return request, hidden

    def _send(self, call: Call, request: Request) -> Response:
        """Only a read is repeated: a write that got no answer may have happened."""
        attempts = 1 + (self.retries if call.reads else 0)
        for attempt in range(1, attempts + 1):
            last = attempt == attempts
            wait = 0.5 * 2 ** (attempt - 1)
            try:
                answer = self.transport(request)
                if last or answer.status not in RETRIED:
                    return answer
                wait = max(wait, retry_after(answer))
            except NotSent as exc:
                if last:
                    raise ApiError(f"could not {call.what}: no connection ({exc})") from None
            except NoAnswer as exc:
                if last:
                    raise UpstreamTimeoutError(
                        f"could not {call.what}: no answer ({exc})",
                        body=None if call.reads else "it may have happened: look before repeating",
                    ) from None
            self.sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _check(call: Call, answer: Response, hidden: Iterable[str]) -> None:
        """Raise the error a status that is not 2xx means, its body without secrets."""
        if 200 <= answer.status < 300:
            return
        text = answer.content.decode("utf-8", "replace")
        shown = scrub(text, [v for h in hidden for v in (h, h.removeprefix("Bearer "))])
        detail = shown[:BODY_LIMIT] or None
        failed = f"could not {call.what}: HTTP {answer.status}"
        if answer.status in (401, 403):
            raise AuthenticationError(failed, detail=detail, status_code=answer.status)
        if answer.status == 404:
            raise NotFoundError(failed, detail=detail)
        raise ApiError(failed, status_code=answer.status, body=detail)

    @staticmethod
    def _decode(call: Call, answer: Response) -> Any:
        text = answer.content.decode("utf-8", "replace")
        if not text.strip():
            return {}
        try:
            return loads(text)
        except ValueError:
            # Not shown: a good answer is where a service puts the secret it just issued.
            failed = f"could not read the answer to: {call.what}"
            raise ApiError(failed, status_code=answer.status) from None
