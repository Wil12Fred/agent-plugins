"""The ported test cases of the reference translator, replayed against this one.

Each fixture names the reference test it came from (``go_test``). The checks are the ones the
reference made, as data: a path and the value it must hold, events that must appear in order,
blocks that must open and close cleanly. ``(adapted: ...)`` marks a case whose expectation was
changed on purpose, with the reason; the README lists them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from model_gateway.ports import SseEvent

from openai_models import translator

FIXTURES = Path(__file__).parent / "fixtures"
_MISSING = object()


def load(name: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return cases


def get(value: Any, path: str) -> Any:
    """``a.0.b`` into nested data; ``#`` is a list's length; a missing step is ``_MISSING``."""
    for step in path.split("."):
        if step == "#" and isinstance(value, list):
            value = len(value)
        elif isinstance(value, dict) and step in value:
            value = value[step]
        elif isinstance(value, list) and step.isdigit() and int(step) < len(value):
            value = value[int(step)]
        else:
            return _MISSING
    return value


def holds(found: Any, expected: Any, root: Any) -> bool:
    """Whether ``found`` satisfies ``expected``: a value, or ``$absent``, ``$present``,
    ``$maxlen:N``, ``$not:V``, ``$same:<path>``; a dict is matched as a subset."""
    if isinstance(expected, str) and expected.startswith("$"):
        word, _, argument = expected[1:].partition(":")
        if word == "absent":
            return found is _MISSING
        if found is _MISSING:
            return False
        if word == "present":
            return True
        if word == "maxlen":
            return len(found) <= int(argument)
        if word == "not":
            return bool(found != argument)
        if word == "same":
            return bool(found == get(root, argument))
    if isinstance(expected, dict) and isinstance(found, dict):
        return all(holds(found.get(k, _MISSING), v, root) for k, v in expected.items())
    if isinstance(expected, bool) or isinstance(found, bool):
        return type(expected) is type(found) and expected == found
    return bool(found == expected)


def check_paths(output: Any, paths: dict[str, Any]) -> list[str]:
    return [
        f"{path}: {get(output, path.rstrip('@'))!r} does not satisfy {want!r}"
        for path, want in paths.items()
        if not holds(get(output, path.rstrip("@")), want, output)
    ]


# --- requests ----------------------------------------------------------------------------
@pytest.mark.parametrize("case", load("request.json"), ids=lambda c: c["name"])
def test_request(case: dict[str, Any]) -> None:
    """Rule: a messages request becomes the Responses request the reference produced, and
    whatever cannot be carried is listed in ``dropped``."""
    translated = translator.TRANSLATOR.request(
        case["request"], case.get("headers", {}), case["request"].get("model", "test-model")
    )
    assert check_paths(translated.body, case["paths"]) == [], json.dumps(translated.body)
    for item in case.get("dropped_contains", []):
        assert item in translated.dropped, translated.dropped
    for item in case.get("dropped_excludes", []):
        assert item not in translated.dropped, translated.dropped
    if case.get("dropped_excludes") == [] and case.get("dropped_contains") == []:
        assert translated.dropped == ()


@pytest.mark.parametrize("case", load("tool_names.json"), ids=lambda c: c["name"])
def test_tool_names(case: dict[str, Any]) -> None:
    """Rule: long tool names fit the target's limit, stay readable, stay distinct, and map
    back to the original."""
    mapping = translator.short_name_map(case["names"])
    assert [mapping[n] for n in case["names"]] == case["want"]
    assert all(len(v) <= translator.NAME_LIMIT for v in mapping.values())
    assert len(set(mapping.values())) == len(mapping)


# --- answers -----------------------------------------------------------------------------
def state_for(request: dict[str, Any]) -> translator.RequestState:
    return translator.TRANSLATOR.request(request, {}, "test-model").state  # type: ignore[no-any-return]


@pytest.mark.parametrize("case", load("response.json"), ids=lambda c: c["name"])
def test_response(case: dict[str, Any]) -> None:
    """Rule: a whole Responses answer becomes the messages answer the reference produced."""
    answer = translator.TRANSLATOR.response(case["response"], state_for(case["request"]))
    assert check_paths(answer, case["paths"]) == [], json.dumps(answer)


@pytest.mark.parametrize("case", load("usage.json"), ids=lambda c: c["name"])
def test_usage(case: dict[str, Any]) -> None:
    """Rule: input tokens are net of cache reads and writes, never negative; cache and
    reasoning counts appear only when they mean something."""
    assert check_paths(translator.usage_of(case["usage"]), case["paths"]) == []


def run_stream(case: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    events = [SseEvent(e.get("type", "message"), json.dumps(e)) for e in case["events"]]
    out = translator.TRANSLATOR.stream(events, state_for(case["request"]))
    return [(e.event, json.loads(e.data)) for e in out]


def matches(event: tuple[str, dict[str, Any]], pattern: dict[str, Any]) -> bool:
    return event[0] == pattern["event"] and holds(event[1], pattern["data"], event[1])


def blocks_of(events: list[tuple[str, dict[str, Any]]], lifecycle: bool) -> list[dict[str, Any]]:
    """The content blocks, asserting the lifecycle a client relies on: one open at a time,
    each index once, everything closed before ``message_delta``."""
    open_: dict[int, dict[str, Any]] = {}
    started: set[int] = set()
    found: list[dict[str, Any]] = []
    for name, data in events:
        index = data.get("index", -1)
        if name == "content_block_start":
            if lifecycle:
                assert not open_, f"block {index} opened while {list(open_)} open"
            assert index not in started, f"index {index} reused"
            block = data["content_block"]
            entry = {
                "index": index,
                "type": block["type"],
                "id": block.get("id", ""),
                "name": block.get("name", ""),
                "text": "",
                "arguments": "",
            }
            open_[index] = entry
            started.add(index)
            found.append(entry)
        elif name == "content_block_delta":
            assert index in open_, f"delta for closed block {index}"
            delta = data["delta"]
            if delta["type"] == "input_json_delta":
                open_[index]["arguments"] += delta["partial_json"]
            elif delta["type"] == "text_delta":
                open_[index]["text"] += delta["text"]
        elif name == "content_block_stop":
            assert index in open_, f"stop for closed block {index}"
            del open_[index]
        elif name == "message_delta":
            assert not open_, "message_delta with a block open"
    return found


@pytest.mark.parametrize("case", load("stream.json"), ids=lambda c: c["name"])
def test_stream(case: dict[str, Any]) -> None:
    """Rule: a Responses stream becomes the messages events the reference produced, in order,
    with nothing of the source format left."""
    events = run_stream(case)
    position = 0
    for pattern in case.get("ordered", []):
        while position < len(events) and not matches(events[position], pattern):
            position += 1
        assert position < len(events), f"missing in order: {pattern}\n{events}"
        position += 1
    for pattern in case.get("absent", []):
        assert not any(matches(e, pattern) for e in events), pattern
    for pattern, number in case.get("count", []):
        assert sum(matches(e, pattern) for e in events) == number, (pattern, events)
    if "stop_reason" in case:
        deltas = [d for n, d in events if n == "message_delta"]
        assert deltas and deltas[0]["delta"]["stop_reason"] == case["stop_reason"]
    raw = "".join(json.dumps(d, ensure_ascii=False) for _, d in events)
    for text in case.get("text_absent", []):
        assert text not in raw
    for text, number in case.get("text_count", []):
        assert raw.count(text) == number, raw
    if "thinking" in case:
        assert (
            "".join(d["delta"].get("thinking", "") for n, d in events if n == "content_block_delta")
            == case["thinking"]
        )
    if "blocks" in case:
        found = blocks_of(events, case.get("lifecycle", True))
        assert len(found) == len(case["blocks"]), found
        for block, want in zip(found, case["blocks"], strict=True):
            assert holds(block, want, block), (block, want)
    assert all(not n.startswith("response.") for n, _ in events)


# --- controls ----------------------------------------------------------------------------
def test_the_checks_can_fail() -> None:
    """Control: the fixture checks reject a wrong value, a present value said absent, an
    out-of-order event and an unclosed block, so a passing fixture is not vacuous."""
    assert check_paths({"a": 1}, {"a": 2})
    assert check_paths({"a": 1}, {"a": "$absent"})
    assert check_paths({"a": "x" * 65}, {"a": "$maxlen:64"})
    assert not check_paths({"a": [1, 2]}, {"a.#": 2, "b": "$absent"})
    with pytest.raises(AssertionError):
        test_stream(
            {
                "request": {},
                "events": [{"type": "response.created", "response": {}}],
                "ordered": [{"event": "message_stop", "data": {}}],
            }
        )
    with pytest.raises(AssertionError):
        blocks_of(
            [
                ("content_block_start", {"index": 0, "content_block": {"type": "text"}}),
                ("message_delta", {}),
            ],
            True,
        )
