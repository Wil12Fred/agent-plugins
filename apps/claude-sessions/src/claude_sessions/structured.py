"""A structured headless turn: ``claude -p --json-schema`` read as it streams.

What the client does with ``--json-schema``, measured with Claude Code 2.1.340 (2026-12-08,
``tests/fixtures/stream-json-schema-turn.jsonl`` is that run, trimmed):

* the schema becomes a synthetic tool, ``StructuredOutput``; when the model answers in text
  first, the client adds a user turn telling it to call the tool, and it does;
* with ``--output-format stream-json --include-partial-messages --verbose``, the tool's input
  arrives as ``input_json_delta`` pieces of a ``tool_use`` block named ``StructuredOutput``;
* the last line is ``{"type": "result", ...}`` with ``structured_output`` (the object) and
  ``session_id``; the first is ``{"type": "system", "subtype": "init", "session_id"}``.

How full the context is and how big, measured on the same client (2026-12-09, ``haiku``,
``tests/fixtures/stream-json-resumed-turn.jsonl`` is a resumed turn, scrubbed): the result's
``usage`` sums every model call of the run (a structured turn makes two: text, then the tool)
and its ``modelUsage`` sums the whole session's, so neither is the context. Each call ends with a
``message_delta`` whose ``usage`` is that call's ``input_tokens``, ``cache_read_input_tokens``,
``cache_creation_input_tokens`` and final ``output_tokens``; the result's ``usage.iterations``
repeats the last one. The window is the result's ``modelUsage[<model>].contextWindow``
(``<model>`` the init line's ``model``, e.g. ``claude-haiku-5-5``: 1000000); the client has no
command that says it before a turn.

The object is enforced by the vendor's models; with a model behind another backend it depends
on that model's tool use (measured with a local one: a valid object in 1 run of 2). So an answer
without ``structured_output`` is ``schema_mismatch``, and the caller validates the object
again either way.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from opscore.jsonschema import partial

TOOL = "StructuredOutput"
Emit = Callable[[str, Mapping[str, Any]], None]


def relay(
    lines: Iterable[Mapping[str, Any]], emit: Emit, *, resumed: bool, session_id: str = ""
) -> tuple[str, Mapping[str, Any]]:
    """Read one turn's lines: ``start`` once the session is known, then one ``status``
    ``prompt`` (contract v1.1: "thinking" - the client says nothing of the model's stages),
    a ``json.delta`` each time the object grows, ``usage`` at the end (with :func:`context`'s
    keys). Between them, ``activity`` each time the model moves on: ``{"kind": "thinking"}``
    at a thinking block, ``{"kind": "tool", "tool": <name>}`` at a call of one of its tools,
    ``{"kind": "writing"}`` when it starts the answer; one per change, never two alike in a
    row. Returns ``(session id, the result line)``; the result is ``{}`` when the stream had
    none."""
    started = False
    model = ""
    last_call: Mapping[str, Any] = {}
    began = time.monotonic()
    blocks: dict[int, str] = {}
    """The partial input of each ``StructuredOutput`` block, by its index."""
    shown: Any = None
    result: Mapping[str, Any] = {}
    doing: Mapping[str, Any] = {}

    def start(sid: str) -> None:
        nonlocal started, session_id
        session_id = sid or session_id
        if not started and session_id:
            started = True
            emit("start", {"session_id": session_id, "resumed": resumed})
            elapsed = round((time.monotonic() - began) * 1000)
            emit("status", {"stage": "prompt", "elapsed_ms": elapsed})

    def activity(sid: str, data: Mapping[str, Any]) -> None:
        nonlocal doing
        start(sid)
        if started and data != doing:
            doing = data
            emit("activity", data)

    for line in lines:
        kind = line.get("type")
        if kind == "system" and line.get("subtype") == "init":
            model = str(line.get("model") or "")
            start(str(line.get("session_id") or ""))
        elif kind == "stream_event":
            event = line.get("event")
            if not isinstance(event, Mapping):
                continue
            index = event.get("index")
            if event.get("type") == "content_block_start" and isinstance(index, int):
                block = event.get("content_block") or {}
                sid = str(line.get("session_id") or "")
                if block.get("type") == "tool_use" and block.get("name") == TOOL:
                    blocks[index] = ""
                    activity(sid, {"kind": "writing"})
                elif block.get("type") == "tool_use" and block.get("name"):
                    activity(sid, {"kind": "tool", "tool": str(block["name"])})
                elif block.get("type") in ("thinking", "redacted_thinking"):
                    activity(sid, {"kind": "thinking"})
            elif event.get("type") == "content_block_delta" and index in blocks:
                delta = event.get("delta") or {}
                if delta.get("type") == "input_json_delta":
                    assert isinstance(index, int)
                    blocks[index] += str(delta.get("partial_json") or "")
                    found = partial(blocks[index])
                    if found is not None and found != shown:
                        start(str(line.get("session_id") or ""))
                        shown = found
                        emit("json.delta", {"partial": found})
            elif event.get("type") == "message_start":
                blocks.clear()
            elif event.get("type") == "message_delta" and isinstance(event.get("usage"), Mapping):
                last_call = event["usage"]
        elif kind == "result":
            start(str(line.get("session_id") or ""))
            usage = line.get("usage") or {}
            result = line
            emit(
                "usage",
                {
                    "input_tokens": int(usage.get("input_tokens") or 0),
                    "output_tokens": int(usage.get("output_tokens") or 0),
                    "cost_estimate": float(line.get("total_cost_usd") or 0.0),
                    **context(line, last_call, model),
                },
            )
    return session_id, result


CALL_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def context(result: Mapping[str, Any], last_call: Mapping[str, Any], model: str) -> dict[str, int]:
    """How full the context is after this turn, as the client counted it.

    ``context_tokens``: the last model call's input, cache read and cache creation, plus its
    output - from ``last_call`` (its final ``message_delta`` ``usage``), else the result's
    ``usage.iterations[-1]``; left out when neither has all four counts. ``context_window``:
    ``modelUsage[model].contextWindow`` (the only entry when ``model`` is not one of them);
    left out when absent."""
    out: dict[str, int] = {}
    usage = result.get("usage")
    calls = usage.get("iterations") if isinstance(usage, Mapping) else None
    for call in (last_call, calls[-1] if isinstance(calls, list) and calls else None):
        if not isinstance(call, Mapping):
            continue
        counts = [call.get(k) for k in (*CALL_KEYS, "output_tokens")]
        if all(_count(c) for c in counts):
            out["context_tokens"] = sum(int(c) for c in counts if c is not None)
            break
    used = result.get("modelUsage")
    if isinstance(used, Mapping):
        entry = used.get(model) if model in used else None
        if entry is None and len(used) == 1:
            entry = next(iter(used.values()))
        window = entry.get("contextWindow") if isinstance(entry, Mapping) else None
        if _count(window) and window:
            out["context_window"] = window
    return out


def _count(value: Any) -> bool:
    """Whether ``value`` is a token count: a whole number, not negative."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
