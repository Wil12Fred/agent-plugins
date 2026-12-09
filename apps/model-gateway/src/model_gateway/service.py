"""``/v1/chat`` and ``/v1/tasks``: contract version 1, independent of HTTP.

:func:`run` yields ``(event, data)`` pairs in the contract's order. Everything that can fail
before the backend has answered once fails **before** the first pair, as a
:class:`GatewayError`, so the server can still answer with an HTTP status; afterwards a
failure is the ``error`` pair.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from opscore.errors import ConfigError

from model_gateway import schema as schemas
from model_gateway import upstream
from model_gateway.errors import GatewayError
from model_gateway.gateway import Gateway
from model_gateway.ports import (
    Event,
    Message,
    Status,
    Stop,
    TextDelta,
    Timings,
    Turn,
    Unreachable,
    UpstreamFailure,
    Usage,
)
from model_gateway.usage import cost

VERSION = "1"
MAX_MESSAGES = 64
CHAT_KEYS = frozenset(
    {"profile", "system", "messages", "schema", "max_tokens", "stream", "metadata"}
)
TASK_KEYS = frozenset({"profile", "instructions", "input", "schema", "max_retries", "stream"})
STATUS_GAP = 0.9
"""Seconds between two ``status`` events of one stage (contract v1.1: about one a second).
Under a second, so a backend that reports every second is never thinned by jitter; a new
stage is always passed at once."""


@dataclass(frozen=True)
class Request:
    """A validated ``/v1/chat`` or ``/v1/tasks`` body."""

    endpoint: str
    profile: str
    system: str
    messages: tuple[Message, ...]
    schema: Mapping[str, Any] | None = field(default=None, hash=False)
    max_tokens: int | None = None
    stream: bool = False
    retries: int = 1
    metadata: Mapping[str, Any] = field(default_factory=dict, hash=False)


def _invalid(message: str) -> GatewayError:
    return GatewayError("invalid_request", message)


def _common(body: Any, allowed: frozenset[str]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise _invalid("the body must be a JSON object")
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise _invalid(f"unknown fields: {', '.join(unknown)}")
    if not isinstance(body.get("profile"), str) or not body["profile"]:
        raise _invalid("profile: required, a profile name")
    if "stream" in body and not isinstance(body["stream"], bool):
        raise _invalid("stream: expected true or false")
    if "schema" in body:
        problems = schemas.check(body["schema"])
        if problems:
            raise GatewayError("invalid_schema", "; ".join(problems[:8]))
    return body


def parse_chat(body: Any) -> Request:
    found = _common(body, CHAT_KEYS)
    system = found.get("system", "")
    if not isinstance(system, str):
        raise _invalid("system: expected a string")
    raw = found.get("messages")
    if not isinstance(raw, list) or not raw:
        raise _invalid("messages: required, a non-empty list")
    if len(raw) > MAX_MESSAGES:
        raise _invalid(f"messages: at most {MAX_MESSAGES}")
    messages = []
    for index, item in enumerate(raw):
        expected = "user" if index % 2 == 0 else "assistant"
        if not isinstance(item, dict) or set(item) != {"role", "content"}:
            raise _invalid(f"messages[{index}]: expected {{role, content}}")
        if item["role"] != expected:
            raise _invalid(f"messages[{index}].role: expected {expected} (turns alternate)")
        if not isinstance(item["content"], str):
            raise _invalid(f"messages[{index}].content: expected text")
        messages.append(Message(item["role"], item["content"]))
    if messages[-1].role != "user":
        raise _invalid("messages: the last one must be from the user")
    max_tokens = found.get("max_tokens")
    if max_tokens is not None and (
        not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1
    ):
        raise _invalid("max_tokens: expected a whole number above 0")
    metadata = found.get("metadata", {})
    if not isinstance(metadata, dict) or not all(isinstance(v, str) for v in metadata.values()):
        raise _invalid("metadata: expected an object of strings")
    return Request(
        "chat",
        found["profile"],
        system,
        tuple(messages),
        found.get("schema"),
        max_tokens,
        found.get("stream", False),
        1,
        metadata,
    )


def parse_task(body: Any) -> Request:
    found = _common(body, TASK_KEYS)
    if "schema" not in found:
        raise _invalid("schema: required for a task")
    instructions = found.get("instructions", "")
    if not isinstance(instructions, str) or not instructions.strip():
        raise _invalid("instructions: required, a string")
    retries = found.get("max_retries", 1)
    if not isinstance(retries, int) or isinstance(retries, bool) or not 0 <= retries <= 2:
        raise _invalid("max_retries: expected 0, 1 or 2")
    given = found.get("input")
    text = given if isinstance(given, str) else json.dumps(given, ensure_ascii=False, indent=1)
    prompt = text if isinstance(given, str) else f"Input (JSON):\n{text}"
    system = (
        f"{instructions}\n\nAnswer with one JSON object that matches this JSON Schema, "
        f"and nothing else:\n{json.dumps(found['schema'], ensure_ascii=False)}"
    )
    return Request(
        "tasks",
        found["profile"],
        system,
        (Message("user", prompt),),
        found["schema"],
        None,
        found.get("stream", False),
        retries,
    )


def _retry_prompt(problems: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems[:12])
    return (
        "Your answer did not match the JSON Schema:\n"
        f"{listed}\n"
        "Answer again with only a JSON object that matches it."
    )


def _start(events: Iterator[Event]) -> tuple[Event | None, Iterator[Event]]:
    """The first event, asked for now: a backend that is down fails here, before a stream."""
    try:
        return next(events), events
    except StopIteration:
        return None, events
    except Unreachable as exc:
        raise GatewayError("unreachable", str(exc)) from exc
    except UpstreamFailure as exc:
        raise GatewayError("upstream", str(exc), retryable=exc.retryable) from exc


def run(gateway: Gateway, request: Request) -> Iterator[tuple[str, dict[str, Any]]]:
    """The contract's events for one request. Raises before the first one; never after."""
    profile = gateway.profile(request.profile)
    try:
        backend = gateway.backend(profile)
    except ConfigError as exc:
        raise GatewayError("upstream", f"unconfigured: {exc.message}") from exc
    if request.schema is not None and not backend.structured:
        raise _invalid(f"profile {profile.name} cannot force a JSON Schema (structured: false)")
    over = not gateway.ledger.admit(profile)
    turn = Turn(
        profile.model,
        request.system,
        request.messages,
        request.max_tokens or profile.max_tokens,
        request.schema,
    )
    began = time.monotonic()
    try:
        first, events = _start(backend.turn(turn))
    except GatewayError as exc:
        gateway.ledger.record(
            {
                "profile": profile.name,
                "backend": profile.backend,
                "model": turn.model,
                "endpoint": request.endpoint,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_estimate": 0.0,
                "latency_ms": round((time.monotonic() - began) * 1000),
                "status": exc.code,
            }
        )
        raise
    return _stream(gateway, request, turn, first, events, began, over)


class _Stages:
    """The ``status`` events of one request: stamped with the model and the time since the
    request began, at most one per stage every :data:`STATUS_GAP` seconds."""

    def __init__(self, model: str, began: float) -> None:
        self.model, self.began = model, began
        self.stage, self.at = "", 0.0

    def due(self, stage: str) -> bool:
        """Whether a ``status`` of ``stage`` may go now: a new stage, or the gap passed."""
        return stage != self.stage or time.monotonic() - self.at >= STATUS_GAP

    def event(self, stage: str, detail: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        now = time.monotonic()
        self.stage, self.at = stage, now
        data = {
            "stage": stage,
            "elapsed_ms": round((now - self.began) * 1000),
            "detail": {"model": self.model, **detail},
        }
        return "status", data


def context_window(backend: Any, model: str) -> int | None:
    """Contract v1.2: the most tokens ``model`` holds at once as its backend runs it, when the
    backend can say (an optional ``context_window(model)``); ``None`` otherwise. Never raises."""
    asker = getattr(backend, "context_window", None)
    if not callable(asker):
        return None
    try:
        found = asker(model)
    except Exception:  # noqa: BLE001 - a size it cannot tell is no size, not a failed turn
        return None
    if isinstance(found, int) and not isinstance(found, bool) and found > 0:
        return found
    return None


def _part(shown: Any) -> str | None:
    """The top-level field being written: the last one of the partial object so far (JSON
    is written in order, so only the last can still grow)."""
    if isinstance(shown, dict) and shown:
        return str(list(shown)[-1])
    return None


def _stream(
    gateway: Gateway,
    request: Request,
    turn: Turn,
    first: Event | None,
    events: Iterator[Event],
    began: float,
    over: bool,
) -> Iterator[tuple[str, dict[str, Any]]]:
    profile = gateway.profile(request.profile)
    backend = gateway.backend(profile)
    ident = f"gw_{uuid.uuid4().hex}"
    input_tokens = output_tokens = 0
    context_tokens: int | None = None
    """Contract v1.2: what the model saw on the last attempt, its input and its answer (a
    schema retry re-sends the whole conversation, so its counts are the context, not a sum)."""
    timings: dict[str, int] = {}
    stages = _Stages(turn.model, began)
    attempts = 0
    status = "ok"
    final: tuple[str, dict[str, Any]]
    ended = False
    try:
        start = {"id": ident, "profile": profile.name, "model": turn.model, "version": VERSION}
        yield "start", start
        while True:
            attempts += 1
            text, stop, failure = "", "end", None
            shown: Any = None
            pending: Event | None = first
            try:
                while True:
                    if pending is None:
                        pending = next(events, None)
                        if pending is None:
                            break
                    event, pending = pending, None
                    if isinstance(event, TextDelta):
                        text += event.text
                        if request.schema is None:
                            yield "text.delta", {"text": event.text}
                        else:
                            found = schemas.partial(text)
                            if found is not None and found != shown:
                                shown = found
                                yield "json.delta", {"partial": found}
                    elif isinstance(event, Status):
                        detail = dict(event.detail)
                        part = _part(shown) if request.schema is not None else None
                        if event.stage == "generating" and part is not None:
                            detail["part"] = part
                        if stages.due(event.stage):
                            yield stages.event(event.stage, detail)
                    elif isinstance(event, Timings):
                        for key, value in vars(event).items():
                            timings[key] = timings.get(key, 0) + int(value)
                    elif isinstance(event, Usage):
                        input_tokens += event.input_tokens
                        output_tokens += event.output_tokens
                        context_tokens = event.input_tokens + event.output_tokens
                    elif isinstance(event, Stop):
                        stop = event.reason
            except Unreachable as exc:
                failure = GatewayError("unreachable", str(exc))
            except UpstreamFailure as exc:
                failure = GatewayError("upstream", str(exc), retryable=exc.retryable)
            if upstream.released():
                # The client left and its upstream was cut (cleanly or not): what came is
                # not an answer to judge, and nobody would read a retry.
                gone = GatewayError("upstream", "the client left before the answer ended")
                final, status = ("error", gone.data()), "client_closed"
                break
            if failure is not None:
                final = ("error", failure.data())
                status = failure.code
                break
            if stop == "refusal":
                final = ("error", GatewayError("refusal", text or "the model declined").data())
                status = "refusal"
                break
            if request.schema is None:
                final = ("done", {"output": None, "text": text, "stop_reason": stop})
                break
            value, why = schemas.parse_answer(text)
            problems = (
                [why]
                if why
                else ["$: expected an object"]
                if not isinstance(value, dict)
                else schemas.validate(value, request.schema)
            )
            if not problems:
                final = ("done", {"output": value, "text": text, "stop_reason": stop})
                break
            if attempts > request.retries:
                message = f"after {attempts} attempt(s): " + "; ".join(problems[:8])
                final = ("error", GatewayError("schema_mismatch", message).data())
                status = "schema_mismatch"
                break
            retry = Turn(
                turn.model,
                turn.system,
                (
                    *turn.messages,
                    Message("assistant", text),
                    Message("user", _retry_prompt(problems)),
                ),
                turn.max_tokens,
                turn.schema,
            )
            # The retry is a new prompt: the stage goes back to it, said at once.
            yield stages.event("prompt", {"messages": len(retry.messages)})
            try:
                first, events = _start(backend.turn(retry))
            except GatewayError as exc:
                # A retry cut because the client left fails like any refused connection:
                # it is the client that is gone, not the backend.
                final, status = ("error", exc.data()), exc.code
                if upstream.released():
                    gone = GatewayError("upstream", "the client left before the answer ended")
                    final, status = ("error", gone.data()), "client_closed"
                break
        ended = True
        if timings and final[0] == "done":
            final = ("done", {**final[1], "timings": dict(timings)})
        usage: dict[str, Any] = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_estimate": cost(profile.prices, input_tokens, output_tokens),
        }
        if context_tokens is not None:
            usage["context_tokens"] = context_tokens
        if (window := context_window(backend, turn.model)) is not None:
            usage["context_window"] = window
        yield "usage", usage
    except GeneratorExit:
        # The client left (the stream was closed at a yield): what was spent still counts.
        status = status if ended else "client_closed"
        raise
    except Exception:
        status = "error"
        raise
    finally:
        close = getattr(events, "close", None)
        if not ended and callable(close):
            close()
        _record(
            gateway,
            request,
            turn,
            began,
            over,
            status,
            attempts,
            input_tokens,
            output_tokens,
            timings,
        )
    yield final


def _record(
    gateway: Gateway,
    request: Request,
    turn: Turn,
    began: float,
    over: bool,
    status: str,
    attempts: int,
    input_tokens: int,
    output_tokens: int,
    timings: Mapping[str, int] | None = None,
) -> None:
    profile = gateway.profile(request.profile)
    row: dict[str, Any] = {
        "profile": profile.name,
        "backend": profile.backend,
        "model": turn.model,
        "endpoint": request.endpoint,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_estimate": cost(profile.prices, input_tokens, output_tokens),
        "latency_ms": round((time.monotonic() - began) * 1000),
        "status": status,
        "attempts": attempts,
    }
    if timings:
        row["timings"] = dict(timings)
    if request.metadata:
        row["metadata"] = dict(request.metadata)
    if over:
        row["over_budget"] = True
    gateway.ledger.record(row)


def collect(events: Iterator[tuple[str, dict[str, Any]]]) -> tuple[int, dict[str, Any]]:
    """The non-streaming answer: the ``done`` data plus ``usage``, or the error's status/body."""
    body: dict[str, Any] = {}
    usage: dict[str, Any] = {}
    for name, data in events:
        if name == "start":
            body = {"id": data["id"], "profile": data["profile"], "model": data["model"]}
        elif name == "usage":
            usage = data
        elif name == "done":
            return 200, {**body, **data, "usage": usage}
        elif name == "error":
            if data["code"] == "refusal":
                answer = {"output": None, "text": data["message"], "stop_reason": "refusal"}
                return 200, {**body, **answer, "usage": usage}
            failure = GatewayError(data["code"], data["message"], retryable=data["retryable"])
            return failure.status, failure.body()
    raise RuntimeError("the event stream ended without done or error")
