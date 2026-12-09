"""Ollama as a model-gateway backend.

* **Turns** go to the native ``/api/chat`` (NDJSON stream). A JSON Schema is forced with its
  ``format`` field, Ollama's structured output.
* **Exchanges** in the coding agent's format go to Ollama's own ``/v1/messages``, unchanged:
  Ollama serves that format itself, so no translator is involved.

Profile keys: ``base_url_env`` (required: the variable holding Ollama's address; there is no
default address), ``keep_alive`` (optional, passed to ``/api/chat``).

**Context window** (contract v1.2): ``context_length`` of the model's ``/api/ps`` entry, the
size the server loaded it with. Measured (Ollama 0.40.19, 2026-12-08): a 30B model whose
``/api/show`` says ``context_length`` 262144 runs at 131072, the server's
``OLLAMA_CONTEXT_LENGTH``; ``prompt_eval_count`` is the whole prompt even when the server
reused its cache (1440 for a 1440-token prompt sent twice), so a turn's input and output are
the context it filled.

**Stages of a turn** (contract v1.1, the ``status`` event). Measured against a real server
(2026-12-08, a 30B model, 15 GB on the GPU, not resident): while the model loads,
``GET /api/ps`` answers at once and lists **nothing** - for the whole 28 s load (polled every
100 ms) - and lists the model only from the moment the load ends (``load_duration`` 27.96 s,
the first listing 27.97 s after the request). ``/api/chat`` sends its response headers only
with its first chunk, i.e. the first token, 2.7 s after the model was listed. So:

* ``loading`` - the model is absent from ``/api/ps`` before the request; ``/api/ps`` is asked
  again on every tick (about once a second) until the model is listed. ``load_estimate_ms``
  is the ``load_duration`` the last such load of this model measured (kept in memory);
* ``prompt`` - listed, no chunk yet (prefill): ``messages`` and ``prompt_tokens`` estimated
  at four characters a token;
* ``generating`` - from the first chunk: ``tokens`` (one chunk is one token) and
  ``tokens_per_s``.

The request runs in a thread of its own so the stages can be said while it waits; the turn
cuts it when it is closed. A server whose ``/api/ps`` does not answer a list (an old
version) skips ``loading``. The final chunk's ``load_duration``, ``prompt_eval_duration``
and ``eval_duration`` become :class:`Timings`.
"""

from __future__ import annotations

import contextvars
import json
import math
import queue
import threading
import time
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
    Status,
    Stop,
    TextDelta,
    Timings,
    Turn,
    Unreachable,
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
CHARS_PER_TOKEN = 4
"""The estimate of ``prompt_tokens`` before the server has counted them."""
_END = object()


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
    interval: float = 1.0
    """Seconds between two reports of a stage while the turn waits."""
    _http: httpx.Client | None = field(default=None, repr=False)
    _loads: dict[str, int] = field(default_factory=dict, repr=False)
    """The last measured load of each model, in milliseconds."""
    _windows: dict[str, int] = field(default_factory=dict, repr=False)
    """The context length each model last ran with, as ``/api/ps`` listed it."""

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

    def resident(self, model: str, *, quiet: bool = False) -> bool | None:
        """Whether ``/api/ps`` lists ``model`` (loaded and ready); ``None`` when it does not
        answer a list. A server that refuses the connection is :class:`Unreachable`, unless
        ``quiet``."""
        try:
            response = self.http.get(f"{self.base_url}/api/ps", timeout=5)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if quiet:
                return None
            raise Unreachable(f"{self.base_url}: {exc}") from exc
        except httpx.HTTPError:
            return None
        try:
            found = response.json() if response.status_code == 200 else None
        except ValueError:
            return None
        listed = found.get("models") if isinstance(found, dict) else None
        if not isinstance(listed, list):
            return None
        names = {
            _tagged(str(m.get(k) or ""))
            for m in listed
            if isinstance(m, dict)
            for k in ("name", "model")
        }
        return _tagged(model) in names

    def context_window(self, model: str) -> int | None:
        """The context length ``model`` runs with: ``context_length`` of its ``/api/ps`` entry
        while it is resident (the server's ``num_ctx``, which may be well under what the model
        was trained for, the ``/api/show`` figure); the last one seen when it is not; ``None``
        before it has been seen resident (the server's default cannot be asked for)."""
        try:
            response = self.http.get(f"{self.base_url}/api/ps", timeout=5)
            found = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            found = None
        listed = found.get("models") if isinstance(found, dict) else None
        for entry in listed if isinstance(listed, list) else []:
            if not isinstance(entry, dict):
                continue
            names = {_tagged(str(entry.get(k) or "")) for k in ("name", "model")}
            length = entry.get("context_length")
            if _tagged(model) in names and isinstance(length, int) and length > 0:
                self._windows[_tagged(model)] = length
        return self._windows.get(_tagged(model))

    def turn(self, turn: Turn) -> Iterator[Event]:
        began = time.monotonic()
        loading = self.resident(turn.model) is False
        cut = upstream.Releaser()
        box: queue.Queue[Any] = queue.Queue()
        context = contextvars.copy_context()  # the served request's releaser cuts it too
        pump = threading.Thread(
            target=context.run, args=(self._pump, self.body(turn), cut, box), daemon=True
        )
        pump.start()
        stage = "loading" if loading else "prompt"
        said = began
        tokens, first = 0, 0.0

        def report() -> Status:
            nonlocal said
            said = time.monotonic()
            if stage == "loading":
                known = self._loads.get(turn.model)
                return Status(stage, {} if known is None else {"load_estimate_ms": known})
            if stage == "prompt":
                return Status(
                    stage, {"messages": len(turn.messages), "prompt_tokens": _estimate(turn)}
                )
            detail: dict[str, Any] = {"tokens": tokens}
            if said > first and tokens > 1:
                detail["tokens_per_s"] = round((tokens - 1) / (said - first), 1)
            return Status(stage, detail)

        try:
            while True:
                try:
                    item = box.get(timeout=max(0.0, said + self.interval - time.monotonic()))
                except queue.Empty:
                    if stage == "loading" and self.resident(turn.model, quiet=True):
                        stage = "prompt"
                    yield report()
                    continue
                if item is _END:
                    return
                if isinstance(item, BaseException):
                    raise item
                for event in _events(item):
                    if isinstance(event, TextDelta):
                        tokens += 1
                        if stage != "generating":
                            stage, first = "generating", time.monotonic()
                            yield report()
                    if isinstance(event, Timings) and loading:
                        self._loads[turn.model] = event.load_ms
                    yield event
                if time.monotonic() - said >= self.interval:
                    yield report()
        finally:
            cut.release()

    def _pump(self, body: dict[str, Any], cut: upstream.Releaser, box: queue.Queue[Any]) -> None:
        """The request, in its own thread: each chunk, then the end or the failure, to ``box``."""
        try:
            with upstream.opened(self.http, f"{self.base_url}/api/chat", body, {}, cut) as response:
                try:
                    for line in response.iter_lines():
                        if line.strip():
                            box.put(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise UpstreamFailure(f"not NDJSON: {exc}") from exc
                except httpx.HTTPError as exc:
                    raise UpstreamFailure(f"the stream broke: {exc}", retryable=True) from exc
            box.put(_END)
        except BaseException as exc:  # noqa: BLE001 - handed to the turn, which raises it
            box.put(exc)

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
        spent = [chunk.get(k) for k in ("load_duration", "prompt_eval_duration", "eval_duration")]
        if any(isinstance(n, int | float) for n in spent):
            yield Timings(*(round(n / 1e6) if isinstance(n, int | float) else 0 for n in spent))
        yield Stop("max_tokens" if chunk.get("done_reason") == "length" else "end")


def _tagged(name: str) -> str:
    """A model name with its tag: Ollama lists ``x`` as ``x:latest``."""
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


def _estimate(turn: Turn) -> int:
    chars = len(turn.system) + sum(len(m.content) for m in turn.messages)
    return math.ceil(chars / CHARS_PER_TOKEN)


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
