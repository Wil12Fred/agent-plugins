"""A fake gateway: the contract's own recorded fixtures, replayed over real HTTP.

Each request is recorded; each answer is the next one scripted, as the fixture wrote it (the
SSE text byte for byte, or its status and JSON body). No test reaches a real model.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "contract-v1"
KEY = "test-gateway-key"
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"enum": ["correct", "incorrect"]},
        "explanation": {"type": "string"},
    },
    "required": ["verdict", "explanation"],
    "additionalProperties": False,
}


def fixture(name: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return found


def streamed(name: str) -> tuple[int, str, bytes]:
    """The fixture's streaming answer: status, content type, body."""
    stream = fixture(name)["stream"]
    if "sse" in stream:
        return stream["status"], stream["content_type"], stream["sse"].encode("utf-8")
    return stream["status"], stream["content_type"], json.dumps(stream["body"]).encode("utf-8")


def task_answer(output: Any) -> tuple[int, str, bytes]:
    body = {"id": "gw_1", "profile": "local", "model": "fake-model", "output": output}
    return 200, "application/json", json.dumps(body).encode("utf-8")


@dataclass
class FakeGateway:
    url: str = ""
    requests: list[tuple[str, dict[str, Any], str]] = field(default_factory=list)
    """``(path, body, authorization header)`` of each request, in order."""
    answers: dict[str, list[tuple[int, str, bytes]]] = field(default_factory=dict)
    """By path: what to answer next."""

    def script(self, path: str, *answers: tuple[int, str, bytes]) -> None:
        self.answers.setdefault(path, []).extend(answers)

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [body for at, body, _ in self.requests if at == path]


@pytest.fixture
def gateway() -> Iterator[FakeGateway]:
    fake = FakeGateway()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            self.do_POST()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            fake.requests.append((self.path, body, self.headers.get("authorization", "")))
            queue = fake.answers.get(self.path) or []
            status, kind, payload = queue.pop(0) if queue else (404, "application/json", b"{}")
            self.send_response(status)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
