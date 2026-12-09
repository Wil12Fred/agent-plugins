"""A structured headless turn: ``claude -p --json-schema`` read as it streams.

What the client does with ``--json-schema``, measured with Claude Code 2.1.340 (2026-12-08,
``tests/fixtures/stream-json-schema-turn.jsonl`` is that run, trimmed):

* the schema becomes a synthetic tool, ``StructuredOutput``; when the model answers in text
  first, the client adds a user turn telling it to call the tool, and it does;
* with ``--output-format stream-json --include-partial-messages --verbose``, the tool's input
  arrives as ``input_json_delta`` pieces of a ``tool_use`` block named ``StructuredOutput``;
* the last line is ``{"type": "result", ...}`` with ``structured_output`` (the object) and
  ``session_id``; the first is ``{"type": "system", "subtype": "init", "session_id"}``.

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
    a ``json.delta`` each time the object grows, ``usage`` at the end. Returns ``(session
    id, the result line)``; the result is ``{}`` when the stream had none."""
    started = False
    began = time.monotonic()
    blocks: dict[int, str] = {}
    """The partial input of each ``StructuredOutput`` block, by its index."""
    shown: Any = None
    result: Mapping[str, Any] = {}

    def start(sid: str) -> None:
        nonlocal started, session_id
        session_id = sid or session_id
        if not started and session_id:
            started = True
            emit("start", {"session_id": session_id, "resumed": resumed})
            elapsed = round((time.monotonic() - began) * 1000)
            emit("status", {"stage": "prompt", "elapsed_ms": elapsed})

    for line in lines:
        kind = line.get("type")
        if kind == "system" and line.get("subtype") == "init":
            start(str(line.get("session_id") or ""))
        elif kind == "stream_event":
            event = line.get("event")
            if not isinstance(event, Mapping):
                continue
            index = event.get("index")
            if event.get("type") == "content_block_start" and isinstance(index, int):
                block = event.get("content_block") or {}
                if block.get("type") == "tool_use" and block.get("name") == TOOL:
                    blocks[index] = ""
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
        elif kind == "result":
            result = line
            start(str(line.get("session_id") or ""))
            usage = line.get("usage") or {}
            emit(
                "usage",
                {
                    "input_tokens": int(usage.get("input_tokens") or 0),
                    "output_tokens": int(usage.get("output_tokens") or 0),
                    "cost_estimate": float(line.get("total_cost_usd") or 0.0),
                },
            )
    return session_id, result
