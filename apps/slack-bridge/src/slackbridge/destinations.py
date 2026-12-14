"""Where an app's events go when it is not the session manager.

An **address** of the apps file receives each event as JSON over HTTP, signed as Slack signs its
own requests, so a receiver can use the check it already has: ``v0=`` and the HMAC-SHA256, with
the shared secret, of ``v0:<timestamp>:<body>``. The same event may arrive twice (Slack repeats
one it thinks was lost, and so does this after a failure): ``event_id`` is the same both times.

It may answer ``{"text": "…"}`` to a message, and the app that received it posts that in its
thread. Anything else installed under ``slack_bridge.destinations`` is a destination too.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from importlib.metadata import EntryPoint, entry_points
from logging import Logger, getLogger
from typing import Any, Protocol

import httpx
from opscore.errors import ApiError, ConfigError
from slackctl.config import secret

from slackbridge.running import Address, Running

GROUP = "slack_bridge.destinations"
WAITS = (1.0, 5.0)
"""Seconds before each new attempt."""
PENDING_MAX = 1000
"""Events waiting for a slow destination before the next is dropped, and said to be."""
Points = Callable[[], Iterable[EntryPoint]]


@dataclass(frozen=True)
class Delivery:
    """One event of one app."""

    app: str
    type: str
    event_id: str
    event: dict[str, Any]
    """As Slack sent it."""


class Destination(Protocol):
    """What receives events."""

    def deliver(self, delivery: Delivery) -> str:
        """Take one event. Returns what to answer a message with, ``""`` for nothing; raises
        when it could not take it."""
        ...


@dataclass
class Http:
    """An application at an address."""

    address: Address
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time

    def deliver(self, delivery: Delivery) -> str:
        key = secret(self.address.secret)
        if not key:
            raise ConfigError(f"destination {self.address.name!r}: its secret is empty or missing")
        body = json.dumps(asdict(delivery), ensure_ascii=False).encode()
        problem = ""
        with httpx.Client(timeout=15, follow_redirects=False, transport=self.transport) as client:
            for wait in (*WAITS, None):
                try:
                    answer = client.post(
                        self.address.url, content=body, headers=self._sign(key, body)
                    )
                    if answer.is_success:
                        return _reply(answer)
                    problem = f"HTTP {answer.status_code}"
                    if answer.status_code < 500 and answer.status_code != 429:
                        break  # it was understood and refused: the same again would be too
                except httpx.HTTPError as exc:
                    problem = type(exc).__name__
                if wait is not None:
                    self.sleep(wait)
        raise ApiError(f"destination {self.address.name!r}: {problem}")

    def _sign(self, key: str, body: bytes) -> dict[str, str]:
        at = str(int(self.clock()))
        signed = hmac.new(key.encode(), f"v0:{at}:".encode() + body, hashlib.sha256).hexdigest()
        return {
            "Content-Type": "application/json; charset=utf-8",
            "X-Slack-Bridge-Timestamp": at,
            "X-Slack-Bridge-Signature": f"v0={signed}",
        }


def _reply(answer: httpx.Response) -> str:
    """The ``text`` of a JSON object; any other answer is only a receipt."""
    try:
        found = answer.json()
    except ValueError:
        return ""
    text = found.get("text") if isinstance(found, dict) else ""
    return text.strip() if isinstance(text, str) else ""


def installed() -> Iterable[EntryPoint]:
    return entry_points(group=GROUP)


def find(name: str, addresses: Mapping[str, Address], points: Points = installed) -> Destination:
    """The destination called ``name``.

    Raises:
        ConfigError: there is none, it does not load, or an address and a plugin share the name.
    """
    plugin = next((p for p in points() if p.name == name), None)
    if name in addresses:
        if plugin is not None:
            raise ConfigError(f"destination {name!r} is both an address and an installed plugin")
        return Http(addresses[name])
    if plugin is None:
        raise ConfigError(
            f"no destination {name!r}",
            detail=f"add [destinations.{name}] with its url and secret, or install it",
        )
    try:
        found: Destination = plugin.load()
    except Exception as exc:
        raise ConfigError(f"destination {name!r} does not load: {exc}") from exc
    if not callable(getattr(found, "deliver", None)):
        raise ConfigError(f"destination {name!r} has no `deliver`")
    return found


@dataclass
class Sender:
    """Delivers in the background, so that a slow destination never delays the connection."""

    running: Running
    points: Points = installed
    logger: Logger = field(default_factory=lambda: getLogger("slackbridge.destinations"))
    _found: dict[str, Destination] = field(default_factory=dict)
    _pending: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="slack-destination")

    def destination(self, name: str) -> Destination:
        if name not in self._found:
            self._found[name] = find(name, self.running.addresses, self.points)
        return self._found[name]

    def send(self, name: str, delivery: Delivery, reply: Callable[[str], object]) -> None:
        what = f"{delivery.app} {delivery.type} {delivery.event_id}"
        with self._lock:
            if self._pending >= PENDING_MAX:
                self.logger.error("%s dropped: %d wait for %r", what, self._pending, name)
                return
            self._pending += 1
        self._pool.submit(self._deliver, name, delivery, reply, what)

    def _deliver(
        self, name: str, delivery: Delivery, reply: Callable[[str], object], what: str
    ) -> None:
        try:
            text = self.destination(name).deliver(delivery)
            if text:
                reply(text)
        except Exception as exc:  # noqa: BLE001 - one lost event must not stop the next
            self.logger.error("%s not delivered to %r: %s", what, name, exc)
        finally:
            with self._lock:
                self._pending -= 1
