"""A headless keyed turn: ``--json-schema`` + stream-json, create and resume, read as it streams.

The fixture is a real run (Claude Code 2.1.340), trimmed: see :mod:`claude_sessions.structured`.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from claude_sessions import delivery, structured, workerspec
from claude_sessions import runtime as runtime_module
from claude_sessions.runtime import RUNTIME
from claude_sessions.workerspec import ClaudeWorker

FIXTURE = Path(__file__).parent / "fixtures" / "stream-json-schema-turn.jsonl"
SID = "00000000-0000-4000-8000-000000000001"
SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}, "n": {"type": "integer"}},
    "required": ["reply", "n"],
}


def lines() -> list[dict[str, Any]]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()]


@dataclass(frozen=True)
class Exchange:
    key: str
    text: str
    schema: dict[str, Any]
    schema_file: Path
    context: Any = None
    history: Any = None
    effort: str = ""


def headless(tmp_path: Path, **keys: Any) -> ClaudeWorker:
    raw = {"session": "tutor-u1", "cwd": str(tmp_path), "terminal": "headless", **keys}
    return workerspec.parse(raw, "here")[0]


def run(
    monkeypatch: pytest.MonkeyPatch,
    spec: ClaudeWorker,
    record: dict[str, Any],
    stream: list[dict[str, Any]],
    context: Any = None,
    history: Any = None,
    effort: str = "",
) -> tuple[Any, list[tuple[str, Any]], list[str]]:
    commands: list[list[str]] = []

    def fake(command: list[str], cwd: Path, **_: Any) -> Iterator[dict[str, Any]]:
        commands.append(command)
        return iter(stream)

    monkeypatch.setattr(delivery, "stream_headless", fake)
    events: list[tuple[str, Any]] = []
    exchange = Exchange("u1", "Greet me", SCHEMA, spec.cwd / "s.json", context, history, effort)
    answer = RUNTIME.converse(spec, record, exchange, lambda n, d: events.append((n, d)))
    return answer, events, commands[0]


def test_the_stream_becomes_start_json_deltas_and_usage() -> None:
    """Rule: ``start`` comes first with the session id, then one ``status`` ``prompt``
    (contract v1.1); each growth of the StructuredOutput input is one ``json.delta`` whose
    partial replaces the last; text before the tool call is not relayed; ``usage`` closes."""
    events: list[tuple[str, Any]] = []
    sid, result = structured.relay(lines(), lambda n, d: events.append((n, d)), resumed=False)
    assert sid == SID and result["structured_output"] == {"reply": "Hello! 3", "n": 3}
    names = [n for n, _ in events]
    assert names[:2] == ["start", "status"] and names[-1] == "usage"
    assert events[1][1]["stage"] == "prompt" and names.count("status") == 1
    assert set(names[2:-1]) == {"json.delta", "activity"}
    assert [d for n, d in events if n == "activity"] == [{"kind": "writing"}]
    assert events[0][1] == {"session_id": SID, "resumed": False}
    assert events[-2][1] == {"partial": {"reply": "Hello! 3", "n": 3}}
    assert all(d.get("text") != "Hello! 3" for _, d in events)


def _block(index: int, block: dict[str, Any]) -> dict[str, Any]:
    event = {"type": "content_block_start", "index": index, "content_block": block}
    return {"type": "stream_event", "session_id": SID, "event": event}


def test_the_model_moving_on_is_one_activity_per_change() -> None:
    """Rule: a thinking block is ``thinking``, a call of one of the model's tools is ``tool``
    with its name, the StructuredOutput call is ``writing``; two alike in a row are one.
    Control: the same tool after a thinking block is said again. The lines follow the API's
    stream shape; the recorded turns have no tool calls or thinking."""
    init, *rest = lines()
    search = {"type": "tool_use", "id": "t1", "name": "mcp__kb__knowledge_search", "input": {}}
    moves = [
        _block(0, {"type": "thinking", "thinking": ""}),
        _block(1, search),
        _block(2, {**search, "id": "t2"}),
        _block(0, {"type": "thinking", "thinking": ""}),
        _block(1, {**search, "id": "t3"}),
    ]
    events: list[tuple[str, Any]] = []
    structured.relay([init, *moves, *rest], lambda n, d: events.append((n, d)), resumed=False)
    tool = {"kind": "tool", "tool": "mcp__kb__knowledge_search"}
    thinking = {"kind": "thinking"}
    assert [d for n, d in events if n == "activity"] == [
        thinking, tool, thinking, tool, {"kind": "writing"}
    ]
    names = [n for n, _ in events]
    assert names.index("start") < names.index("activity") < names.index("json.delta")


def test_a_first_message_creates_a_session_with_the_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: no record -> a new session, its id chosen up front (``--session-id``), with
    ``--json-schema`` and stream-json; the answer is ``structured_output``; the record keeps
    the id the stream reported."""
    answer, events, command = run(monkeypatch, headless(tmp_path), {}, lines())
    assert "--resume" not in command and "--session-id" in command
    at = command.index("--json-schema")
    assert json.loads(command[at + 1]) == SCHEMA
    assert command[command.index("--output-format") + 1] == "stream-json"
    assert "--include-partial-messages" in command and "--verbose" in command
    assert "--name" not in command
    assert answer.error == "" and answer.output == {"reply": "Hello! 3", "n": 3}
    assert answer.record == {"sid": SID, "transcripts": [SID]} and answer.resumed is False
    assert events[0][0] == "start"


def test_the_next_message_resumes_the_same_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a record -> ``--resume <sid>`` (no new id), ``resumed`` true; the context is
    appended to the message as JSON."""
    answer, events, command = run(
        monkeypatch, headless(tmp_path), {"sid": SID}, lines(), context={"lesson": 3}
    )
    assert command[command.index("--resume") + 1] == SID and "--session-id" not in command
    assert answer.resumed and answer.record == {"sid": SID, "transcripts": [SID]}
    assert events[0][1]["resumed"] is True
    assert '"lesson": 3' in command[command.index("-p") + 1]


def test_an_answer_without_structured_output_is_a_schema_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the result carries no object -> ``schema_mismatch`` (retryable); the session is
    still recorded, so the next message resumes it. Control: the full fixture answers."""
    stream = lines()
    stream[-1] = {k: v for k, v in stream[-1].items() if k != "structured_output"}
    answer, _, _ = run(monkeypatch, headless(tmp_path), {}, stream)
    assert (answer.error, answer.retryable) == ("schema_mismatch", True)
    assert answer.record == {"sid": SID, "transcripts": [SID]}


def test_an_error_result_is_upstream_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: ``is_error`` -> ``upstream`` with the client's own words."""
    stream = [lines()[0], {"type": "result", "is_error": True, "result": "Please run /login"}]
    answer, _, _ = run(monkeypatch, headless(tmp_path), {}, stream)
    assert answer.error == "upstream" and "/login" in answer.message


def test_only_a_headless_worker_converses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a background worker is not a keyed session; a headless one is never handed a
    route's prompt (control for each other)."""
    background = workerspec.parse(
        {"session": "w", "cwd": str(tmp_path), "terminal": "background"}, "here"
    )[0]
    answer = RUNTIME.converse(
        background, {}, Exchange("u", "x", SCHEMA, tmp_path), lambda n, d: None
    )
    assert answer.error == "invalid_request"
    assert RUNTIME.deliver(headless(tmp_path), {}, "x", recent=False).action == "error"
    assert RUNTIME.ensure(headless(tmp_path), {}, recent=False).action == "idle"


def test_backend_is_for_a_headless_worker_and_names_a_known_one(tmp_path: Path) -> None:
    """Rule: ``backend`` sets one child's environment, so only a headless worker takes it; a
    gateway backend drops the configured ``--model``. Control: claude-code is accepted."""
    assert headless(tmp_path, backend="gateway:local").backend == "gateway:local"
    assert headless(tmp_path, backend="claude-code").backend == "claude-code"
    assert "--model" not in headless(tmp_path, backend="gateway:local").headless_flags()
    with pytest.raises(ConfigError, match="headless"):
        workerspec.parse(
            {"session": "w", "cwd": str(tmp_path), "terminal": "background", "backend": "x"}, "h"
        )
    for wrong in ("ollama-ish", "gateway:"):
        with pytest.raises(ConfigError, match="backend"):
            headless(tmp_path, backend=wrong)


def test_the_stream_reader_reads_a_real_process_and_bounds_it(tmp_path: Path) -> None:
    """Rule: lines are read as the process writes them, non-JSON skipped; a process that
    never answers is killed at the limit and the last line says it timed out."""
    script = tmp_path / "fake.py"
    script.write_text(
        "import json, sys, time\n"
        "print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': 's'}))\n"
        "print('not json')\n"
        "sys.stdout.flush()\n"
        "if sys.argv[1] == 'hang':\n    time.sleep(30)\n"
        "print(json.dumps({'type': 'result', 'structured_output': {'a': 1}}))\n",
        encoding="utf-8",
    )
    done = list(delivery.stream_headless([sys.executable, str(script), "ok"], tmp_path))
    assert [d["type"] for d in done] == ["system", "result"]
    hung = list(
        delivery.stream_headless([sys.executable, str(script), "hang"], tmp_path, timeout=0.5)
    )
    assert hung[-1]["is_error"] and "timed out" in hung[-1]["result"]


def test_a_new_session_is_told_what_was_said_before_and_its_own_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the session remembers by itself; one started in the middle of a conversation does
    not know it."""
    said = ({"role": "user", "content": "hola"}, {"role": "assistant", "content": "buenas"})
    _, _, new = run(monkeypatch, headless(tmp_path), {}, lines(), history=said)
    _, _, resumed = run(monkeypatch, headless(tmp_path), {"sid": SID}, lines(), history=said)
    assert any("buenas" in a and "Greet me" in a for a in new)
    assert not any("buenas" in a for a in resumed)


def test_a_key_switches_to_an_earlier_session_of_its_own_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: ``switch`` makes an earlier session of the key current, so the next turn resumes
    it, and keeps the other in the list. Control: a session the key never had is refused."""
    spec = headless(tmp_path)
    record = {"sid": "s-new", "transcripts": [SID, "s-new"]}
    switched = RUNTIME.switch(spec, record, SID)
    assert switched == {"sid": SID, "transcripts": [SID, "s-new"]}
    _, _, command = run(monkeypatch, spec, dict(switched), lines())
    assert command[command.index("--resume") + 1] == SID
    assert RUNTIME.switch(spec, record, "someone-elses") is None


def test_a_headless_worker_gets_the_configured_backend_and_no_session_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure: with no ``via`` the headless child got this process's environment as it was,
    so a keyed worker under ``backend = ollama`` talked to the vendor instead. Rule: the
    backend's worker variables reach the child, the launching session's variables do not,
    and nothing is written into the caller's environment."""
    import json as jsonlib
    import os

    from claude_sessions import backend as backend_mod

    def offline(*_args: object, **_kwargs: object) -> object:
        raise OSError("no ollama in unit tests")

    monkeypatch.setattr(backend_mod, "urlopen", offline)
    monkeypatch.setenv("CLAUDE_SESSIONS_BACKEND", "ollama")
    monkeypatch.setenv("CLAUDE_SESSIONS_WORKER_MODEL", "qwen3-coder:30b")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "32768")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "the-launching-session")
    before = dict(os.environ)
    script = tmp_path / "env.py"
    script.write_text(
        "import json, os\nprint(json.dumps({'type': 'result', 'env': dict(os.environ)}))\n",
        encoding="utf-8",
    )
    [line] = list(delivery.stream_headless([sys.executable, str(script)], tmp_path))
    child = line["env"]
    assert child["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:11434"
    assert child["ANTHROPIC_AUTH_TOKEN"] == "ollama" and child["ANTHROPIC_API_KEY"] == ""
    assert child["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "32768"
    assert child["CLAUDE_CODE_DISABLE_ARTIFACT"] == "1"
    assert "CLAUDECODE" not in child and "CLAUDE_CODE_SESSION_ID" not in child
    assert dict(os.environ) == before, jsonlib.dumps(sorted(set(os.environ) ^ set(before)))


def test_a_backend_that_cannot_configure_ends_the_stream_with_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure: under ``backend = ollama`` with the server down and no context length, the
    backend's ConfigError escaped the generator before launch. Rule: the stream ends in the
    documented ``{"type": "result", "is_error": true}`` line that says why, and nothing
    is started."""
    from claude_sessions import backend as backend_mod

    def offline(*_args: object, **_kwargs: object) -> object:
        raise OSError("no ollama in unit tests")

    monkeypatch.setattr(backend_mod, "urlopen", offline)
    monkeypatch.setenv("CLAUDE_SESSIONS_BACKEND", "ollama")
    monkeypatch.setenv("CLAUDE_SESSIONS_WORKER_MODEL", "qwen3-coder:30b")
    marker = tmp_path / "started"
    script = tmp_path / "touch.py"
    script.write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    [line] = list(delivery.stream_headless([sys.executable, str(script)], tmp_path))
    assert line["type"] == "result" and line["is_error"] is True
    assert "context length" in line["result"]
    assert not marker.exists()


RESUMED = Path(__file__).parent / "fixtures" / "stream-json-resumed-turn.jsonl"
"""A real resumed turn (Claude Code 2.1.340, ``--model haiku``, 2026-12-09), scrubbed: its two
model calls end with ``message_delta`` usages of 2 + 22140 + 132 + 36 and 4 + 22247 + 100 + 85
(input, cache read, cache creation, output); the result's ``usage`` sums the run (6, 44387, 232,
121) and its ``modelUsage`` the whole session (12 input tokens over two turns)."""


def resumed() -> list[dict[str, Any]]:
    return [json.loads(line) for line in RESUMED.read_text(encoding="utf-8").splitlines()]


def test_usage_says_the_last_call_s_context_and_the_model_s_window() -> None:
    """Rule (app-channel Amendment 3): ``context_tokens`` is the last model call's input,
    cache read, cache creation and output - not the result's run-wide sum, nor the session's
    ``modelUsage``; ``context_window`` is ``modelUsage[<init model>].contextWindow``. The v1
    counts stay the result's."""
    events: list[tuple[str, Any]] = []
    structured.relay(resumed(), lambda n, d: events.append((n, d)), resumed=True)
    usage = events[-1][1]
    assert events[-1][0] == "usage"
    assert usage["context_tokens"] == 4 + 22247 + 100 + 85 == 22436
    assert usage["context_window"] == 1000000
    assert (usage["input_tokens"], usage["output_tokens"]) == (6, 121)


def test_without_partial_messages_the_result_s_last_iteration_counts() -> None:
    """Rule: no ``message_delta`` -> the result's ``usage.iterations[-1]`` (the same call).
    Control: a stream with neither, nor ``modelUsage`` (the trimmed fixture) leaves both
    keys out, never 0."""
    stream = [
        line for line in resumed() if (line.get("event") or {}).get("type") != "message_delta"
    ]
    events: list[tuple[str, Any]] = []
    structured.relay(stream, lambda n, d: events.append((n, d)), resumed=True)
    assert events[-1][1]["context_tokens"] == 22436
    events.clear()
    structured.relay(lines(), lambda n, d: events.append((n, d)), resumed=False)
    assert "context_tokens" not in events[-1][1] and "context_window" not in events[-1][1]


def test_the_window_is_the_init_model_s_or_the_only_one() -> None:
    """Rule: several models in ``modelUsage`` -> the init line's; one -> that one; a model
    not listed among several, or a window that is not a positive count -> no key."""
    used = {"claude-haiku-5-5": {"contextWindow": 1000000}, "other": {"contextWindow": 200000}}
    result = {"modelUsage": used}
    assert structured.context(result, {}, "other") == {"context_window": 200000}
    assert structured.context(result, {}, "unknown") == {}
    assert structured.context({"modelUsage": {"x": {"contextWindow": 7}}}, {}, "") == {
        "context_window": 7
    }
    assert structured.context({"modelUsage": {"x": {"contextWindow": True}}}, {}, "x") == {}
    assert structured.context({"modelUsage": {"x": {"contextWindow": 0}}}, {}, "x") == {}


@pytest.mark.parametrize(
    ("configured", "asked", "said"),
    [
        ("claude-code", "", {"Claude"}),
        ("ollama", "", {"Ollama (Local GPU)"}),
        ("ollama", "claude-code", {"Claude"}),
        ("claude-code", "gateway:local", set()),
    ],
)
def test_a_model_s_category_is_who_answers_it(
    monkeypatch: pytest.MonkeyPatch, configured: str, asked: str, said: set[str]
) -> None:
    """Rule: the alias ``sonnet`` on a local backend is not the vendor's model, so the group
    follows the backend; a gateway serves several, so it has none."""
    from claude_sessions.backend import BACKEND_ENV
    from claude_sessions.runtime import ClaudeRuntime

    monkeypatch.setenv(BACKEND_ENV, configured)
    monkeypatch.setenv("AGENT_MODEL", "some-model")  # ollama is refused without one
    rows = ClaudeRuntime().models({"backend": asked} if asked else {})
    assert {r["category"] for r in rows if "category" in r} == said


def test_a_model_s_window_is_remembered_from_its_last_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: ``models()`` says ``context_window`` null for an alias until a turn on it reports
    one, then that one (the client has no command that says it). Control: a turn on another
    backend, or with no ``model``, teaches nothing."""
    from claude_sessions import runtime as runtime_module

    fresh = runtime_module.ClaudeRuntime()

    def windows() -> dict[str, Any]:
        return {r["id"]: r["context_window"] for r in fresh.models({})}

    assert windows() == {"sonnet": None, "opus": None, "haiku": None}

    def turn(spec: ClaudeWorker) -> list[tuple[str, Any]]:
        monkeypatch.setattr(delivery, "stream_headless", lambda *a, **k: iter(resumed()))
        events: list[tuple[str, Any]] = []
        exchange = Exchange("u1", "Greet me", SCHEMA, spec.cwd / "s.json")
        fresh.converse(spec, {"sid": SID}, exchange, lambda n, d: events.append((n, d)))
        return events

    from claude_sessions.backend import BACKEND_ENV

    monkeypatch.setenv(BACKEND_ENV, "claude-code")
    turn(headless(tmp_path))
    turn(headless(tmp_path, model="sonnet", backend="gateway:local"))
    assert windows() == {"sonnet": None, "opus": None, "haiku": None}
    # "" is the CONFIGURED backend: on ollama the window is that setup's, not sonnet's.
    monkeypatch.setenv(BACKEND_ENV, "ollama")
    monkeypatch.setenv("AGENT_MODEL", "qwen3-coder:30b")
    turn(headless(tmp_path, model="sonnet"))
    assert windows() == {"sonnet": None, "opus": None, "haiku": None}
    # An explicit vendor backend teaches, whatever the global one is.
    turn(headless(tmp_path, model="opus", backend="claude-code"))
    assert windows()["opus"] == 1000000
    monkeypatch.setenv(BACKEND_ENV, "claude-code")
    monkeypatch.delenv("AGENT_MODEL")
    events = turn(headless(tmp_path, model="haiku"))
    assert events[-1][1]["context_window"] == 1000000
    assert windows() == {"sonnet": None, "opus": 1000000, "haiku": 1000000}


def test_rule_a_keyed_mcp_config_starts_its_server_for_the_turns_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a keyed profile's ``mcp_config`` that names ``{key}`` (``study-tutor mcp
    --learner {key}``) is passed as a private copy with the turn's key in it, removed after the
    turn; the server started for the literal ``{key}`` answered nothing and closed, so every
    tutor turn ran without its tools. Control: a file without the placeholder is passed as is."""
    mcp = tmp_path / "tutor.mcp.json"
    mcp.write_text(
        json.dumps({"mcpServers": {"s": {"command": "x", "args": ["--learner", "{key}"]}}})
    )
    seen: dict[str, Any] = {}

    def fake(command: list[str], cwd: Path, **_: Any) -> Iterator[dict[str, Any]]:
        path = Path(command[command.index("--mcp-config") + 1])
        seen["path"], seen["text"] = path, path.read_text(encoding="utf-8")
        seen["mode"] = path.stat().st_mode & 0o777
        return iter(lines())

    monkeypatch.setattr(delivery, "stream_headless", fake)
    spec = headless(tmp_path, mcp_config=str(mcp))
    answer = RUNTIME.converse(
        spec, {}, Exchange("u1", "hi", SCHEMA, tmp_path / "s.json"), lambda n, d: None
    )
    assert answer.error == ""
    assert seen["path"] != mcp and not seen["path"].exists()
    assert json.loads(seen["text"])["mcpServers"]["s"]["args"] == ["--learner", "u1"]
    assert seen["mode"] == 0o600
    assert "{key}" in mcp.read_text(encoding="utf-8")  # the profile's file is untouched

    plain = tmp_path / "plain.mcp.json"
    plain.write_text(json.dumps({"mcpServers": {}}))
    _, _, command = run(monkeypatch, headless(tmp_path, mcp_config=str(plain)), {}, lines())
    assert command[command.index("--mcp-config") + 1] == str(plain)


@pytest.mark.parametrize("key", ['u1", "x', "u1\\\\x", "", "-u1", "u 1"])
def test_a_key_that_could_break_out_of_the_config_is_refused_before_a_file_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Rule: the key is put into JSON text, so only a key of the channel's shape is (no quote,
    no backslash); anything else refuses before a copy exists or a process starts."""
    mcp = tmp_path / "tutor.mcp.json"
    mcp.write_text('{"mcpServers": {"s": {"command": "x", "args": ["--learner", "{key}"]}}}')
    copies = tmp_path / "copies"
    copies.mkdir()
    monkeypatch.setattr(runtime_module.tempfile, "tempdir", str(copies))
    monkeypatch.setattr(delivery, "stream_headless", lambda *a, **k: pytest.fail("started"))
    spec = headless(tmp_path, mcp_config=str(mcp))
    with pytest.raises(ConfigError, match="no key"):
        RUNTIME.converse(
            spec, {}, Exchange(key, "hi", SCHEMA, tmp_path / "s.json"), lambda n, d: None
        )
    assert list(copies.iterdir()) == []


def test_the_keyed_copy_is_removed_when_the_turn_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mcp = tmp_path / "tutor.mcp.json"
    mcp.write_text('{"mcpServers": {"s": {"command": "x", "args": ["--learner", "{key}"]}}}')
    copies = tmp_path / "copies"
    copies.mkdir()
    monkeypatch.setattr(runtime_module.tempfile, "tempdir", str(copies))
    seen: list[Path] = []

    def broken(command: list[str], cwd: Path, **_: Any) -> Iterator[dict[str, Any]]:
        seen.append(Path(command[command.index("--mcp-config") + 1]))
        assert seen[0].exists()
        raise KeyboardInterrupt  # not caught by converse: the context still cleans up

    monkeypatch.setattr(delivery, "stream_headless", broken)
    spec = headless(tmp_path, mcp_config=str(mcp))
    with pytest.raises(KeyboardInterrupt):
        RUNTIME.converse(
            spec, {}, Exchange("u1", "hi", SCHEMA, tmp_path / "s.json"), lambda n, d: None
        )
    assert seen and not seen[0].exists() and list(copies.iterdir()) == []


def test_a_turns_effort_is_told_to_the_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2027-01-01: the exchange's effort is ``--effort`` on this turn; none, no flag."""
    _, _, told = run(monkeypatch, headless(tmp_path), {}, lines(), effort="high")
    assert told[told.index("--effort") + 1] == "high"
    _, _, plain = run(monkeypatch, headless(tmp_path), {}, lines())
    assert "--effort" not in plain
