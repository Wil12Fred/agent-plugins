"""The two calls this engine makes to a model gateway (its HTTP contract, version 1).

* ``POST /v1/chat`` with ``"stream": true`` - one turn; its events come back as they arrive;
* ``POST /v1/tasks`` with ``"stream": false`` - the summary of the messages a window drops.

A failure before a stream is the contract's error body; a transport failure is
``unreachable``. Nothing here retries: the gateway already retried a schema once, and a
caller that wants another turn sends one.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

import httpx
from opscore import sse

TIMEOUT = httpx.Timeout(connect=5.0, read=300.0, write=30.0, pool=5.0)
"""A local model may think for minutes; the gateway pings while it does."""
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}
SUMMARY_INSTRUCTIONS = (
    "You keep the running summary of a conversation between a user and an assistant. "
    "Given the summary so far and the messages that follow it, write the new summary: what "
    "the user asked, what was answered, what the user found hard, decisions and open points. "
    "Plain prose, at most 200 words, in the language of the conversation."
)


class Failure(Exception):
    """A contract error: its code, message and whether trying again may help."""

    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retryable = retryable


def _failure(response: httpx.Response) -> Failure:
    try:
        error = response.json().get("error", {})
        return Failure(
            str(error.get("code") or "upstream"),
            str(error.get("message") or f"HTTP {response.status_code}"),
            bool(error.get("retryable", False)),
        )
    except (ValueError, AttributeError):
        return Failure("upstream", f"HTTP {response.status_code}", response.status_code >= 500)


class Gateway:
    """One gateway: its base address and key. ``transport`` is a test's seam."""

    def __init__(self, url: str, key: str, *, transport: httpx.BaseTransport | None = None) -> None:
        self.url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=TIMEOUT, transport=self._transport)

    def chat(self, body: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
        """``(event, data)`` of one streamed turn; raises :class:`Failure` before the stream."""
        try:
            with (
                self._client() as client,
                client.stream(
                    "POST", f"{self.url}/v1/chat", headers=self._headers, json=dict(body)
                ) as response,
            ):
                if response.status_code != 200:
                    response.read()
                    raise _failure(response)
                for one in sse.parse(response.iter_bytes()):
                    try:
                        data = json.loads(one.data) if one.data else {}
                    except ValueError:
                        data = {"raw": one.data}
                    yield one.event, data
        except httpx.TransportError as exc:
            raise Failure("unreachable", f"the gateway at {self.url}: {exc}", True) from exc

    def health(self) -> Mapping[str, Any]:
        """``GET /v1/health``: whether it is up, and its profiles."""
        try:
            with self._client() as client:
                response = client.get(f"{self.url}/v1/health", headers=self._headers)
        except httpx.TransportError as exc:
            raise Failure("unreachable", f"the gateway at {self.url}: {exc}", True) from exc
        if response.status_code != 200:
            raise _failure(response)
        found = response.json()
        return found if isinstance(found, dict) else {}

    def task(self, body: Mapping[str, Any]) -> Any:
        """The ``output`` of one structured task, not streamed."""
        try:
            with self._client() as client:
                response = client.post(
                    f"{self.url}/v1/tasks", headers=self._headers, json=dict(body)
                )
        except httpx.TransportError as exc:
            raise Failure("unreachable", f"the gateway at {self.url}: {exc}", True) from exc
        if response.status_code != 200:
            raise _failure(response)
        return response.json().get("output")

    def summarise(self, profile: str, summary: str, messages: list[dict[str, str]]) -> str:
        """The running summary with ``messages`` folded in."""
        output = self.task(
            {
                "profile": profile,
                "instructions": SUMMARY_INSTRUCTIONS,
                "input": {"summary_so_far": summary, "messages": messages},
                "schema": SUMMARY_SCHEMA,
                "stream": False,
            }
        )
        if not isinstance(output, dict) or not isinstance(output.get("summary"), str):
            raise Failure("schema_mismatch", "the summary task answered without a summary", True)
        return str(output["summary"]).strip()
