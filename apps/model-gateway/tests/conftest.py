"""A scripted backend, and a gateway around it, so no test reaches a real model."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from model_gateway.gateway import Gateway
from model_gateway.ports import (
    Event,
    Exchange,
    Profile,
    Reply,
    Requirement,
    Status,
    Stop,
    TextDelta,
    Timings,
    Turn,
    Unreachable,
    UpstreamFailure,
    Usage,
)
from model_gateway.usage import Ledger

KEY = "test-gateway-key"


def script(attempt: list[dict[str, Any]]) -> Iterator[Event]:
    """One attempt: ``{"text"}``, ``{"usage": [in, out]}``, ``{"stop"}``, ``{"unreachable"}``,
    ``{"upstream"}``, ``{"status": [stage, detail]}``, ``{"timings": [load, prompt,
    generate]}``, ``{"sleep": seconds}``."""
    for step in attempt:
        if "sleep" in step:
            time.sleep(step["sleep"])
        if "status" in step:
            yield Status(step["status"][0], step["status"][1])
        if "timings" in step:
            yield Timings(*step["timings"])
        if "unreachable" in step:
            raise Unreachable(step["unreachable"])
        if "upstream" in step:
            raise UpstreamFailure(step["upstream"], status=500, retryable=True)
        if "text" in step:
            yield TextDelta(step["text"])
        if "usage" in step:
            yield Usage(*step["usage"])
        if "stop" in step:
            yield Stop(step["stop"])


@dataclass
class FakeBackend:
    attempts: list[list[dict[str, Any]]]
    key: str = "fake"
    formats: frozenset[str] = frozenset({"messages"})
    structured: bool = True
    streaming: bool = True
    full_fidelity: bool = False
    losses: tuple[str, ...] = ("nothing real",)
    turns: list[Turn] = field(default_factory=list)
    exchanges: list[Exchange] = field(default_factory=list)
    reply: Reply | None = None
    window: int | None = None
    """What :meth:`context_window` says (contract v1.2); ``None``: it cannot tell."""

    def models(self) -> list[str]:
        return ["fake-model"]

    def context_window(self, model: str) -> int | None:
        return self.window

    def turn(self, turn: Turn) -> Iterator[Event]:
        self.turns.append(turn)
        attempt = self.attempts.pop(0) if self.attempts else [{"stop": "end"}]
        return script(attempt)

    def send(self, exchange: Exchange) -> Reply:
        self.exchanges.append(exchange)
        if self.reply is not None:
            return self.reply
        return Reply(404, (("content-type", "application/json"),), [b"{}"])

    def requirements(self) -> list[Requirement]:
        return [Requirement("FAKE", True, "nothing")]

    def healthy(self) -> bool:
        return True


@dataclass
class FakeKind:
    backend: FakeBackend
    key: str = "fake"

    def open(self, profile: Profile, environ: Mapping[str, str]) -> FakeBackend:
        return self.backend


def make_gateway(
    tmp_path: Path,
    backend: FakeBackend,
    *,
    profiles: dict[str, Profile] | None = None,
    translators: list[Any] | None = None,
    active: str = "",
) -> Gateway:
    found = profiles or {"local": Profile("local", "fake", "fake-model")}
    return Gateway(
        profiles=found,
        kinds={"fake": FakeKind(backend)},
        translators=translators or [],
        ledger=Ledger(tmp_path / "usage.jsonl"),
        key=KEY,
        active=active,
        environ={},
        ping_seconds=30.0,
    )


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MODEL_GATEWAY_PORT",
        "MODEL_GATEWAY_KEY",
        "MODEL_GATEWAY_HOST",
        "MODEL_GATEWAY_CONFIG",
        "MODEL_GATEWAY_PROFILE",
        "MODEL_GATEWAY_ALLOW_REMOTE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))


@pytest.fixture()
def serve() -> Iterator[Any]:
    """Start a real server on a free loopback port for a gateway; yields its base URL."""
    from model_gateway.server import GatewayServer

    started: list[GatewayServer] = []

    def start(gateway: Gateway) -> str:
        server = GatewayServer(("127.0.0.1", 0), gateway)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        started.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in started:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def stalling() -> Iterator[Any]:
    """A real upstream, keep-alive. Any path: one SSE event, then nothing until the test
    ends (a model thinking). ``/full``: two events and the end. ``/slow``: an event, a
    pause, another, the end. Yields its base URL."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    finish = threading.Event()

    class Stall(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_: Any) -> None:
            return None

        def do_POST(self) -> None:  # noqa: N802 - the base's name
            self.rfile.read(int(self.headers.get("content-length", "0")))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            first = b'event: message\ndata: {"text": "hel"}\n\n'
            self._chunk(first)
            if self.path == "/full":
                self._chunk(b'event: message\ndata: {"text": "lo"}\n\n')
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return
            if self.path == "/slow":
                time.sleep(0.3)
                self._chunk(b'event: message\ndata: {"text": "lo"}\n\n')
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return
            finish.wait(30)

        def _chunk(self, data: bytes) -> None:
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stall)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    finish.set()
    server.shutdown()
    server.server_close()
