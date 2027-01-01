"""Keyed (headless) Codex sessions on a kept ``codex app-server`` (``transport = "app-server"``).

A fake ``codex`` on PATH speaks the app-server's JSON-RPC lines as codex-cli 0.180.0 did when
measured (see :mod:`codex_sessions.appserver`) and writes down its argv and every request.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from codex_sessions import appserver, workerspec
from codex_sessions.runtime import RUNTIME

FIXTURES = Path(__file__).parent / "fixtures"
THREAD = "00000000-0000-7000-8000-000000000001"
EARLIER = "00000000-0000-7000-8000-000000000002"
SCHEMA_FILE = FIXTURES / "answer.schema.json"
SCHEMA = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))

FAKE = r"""#!{python}
import json, os, sys
from pathlib import Path
log = Path(os.environ["FAKE_CODEX_LOG"])
scenario = os.environ.get("FAKE_CODEX_SCENARIO", "")
def note(entry):
    with log.open("a") as out:
        out.write(json.dumps(entry) + "\n")
def say(message):
    sys.stdout.write(json.dumps(message) + "\n"); sys.stdout.flush()
told = []
def mcp(sid):
    # As a cold server: told some time after the thread, ready (or failed) later still. The
    # servers are the process's: a later thread is told nothing.
    if not os.environ.get("FAKE_CODEX_MCP") or told:
        return
    told.append(sid)
    import time
    say({{"method": "mcpServer/startupStatus/updated", "params": {{"threadId": sid,
         "name": "study-tutor", "status": "starting"}}}})
    time.sleep(0.3)
    status = "failed" if scenario == "mcp-failed" else "ready"
    note({{"event": "mcp-" + status}})
    say({{"method": "mcpServer/startupStatus/updated", "params": {{"threadId": sid,
         "name": "study-tutor", "status": status}}}})
note({{"argv": sys.argv[1:], "thread_var": os.environ.get("CODEX_THREAD_ID")}})
if sys.argv[1:2] != ["app-server"]:
    sys.exit(2)
for line in sys.stdin:
    msg = json.loads(line)
    note({{"method": msg.get("method"), "params": msg.get("params")}})
    method, ident, params = msg.get("method"), msg.get("id"), msg.get("params") or {{}}
    if ident is None:
        continue
    if method == "initialize":
        say({{"id": ident, "result": {{"userAgent": "fake"}}}})
    elif method == "thread/start":
        say({{"id": ident, "result": {{"thread": {{"id": "{thread}"}}}}}})
        mcp("{thread}")
    elif method == "thread/resume":
        if scenario == "unknown-thread":
            said = "no rollout found for thread id x"
            say({{"id": ident, "error": {{"code": -32600, "message": said}}}})
        else:
            say({{"id": ident, "result": {{"thread": {{"id": params["threadId"]}}}}}})
            mcp(params["threadId"])
    elif method == "turn/interrupt":
        say({{"id": ident, "result": {{}}}})
        say({{"method": "turn/completed", "params": {{"threadId": params["threadId"],
             "turn": {{"id": params["turnId"], "status": "interrupted", "error": None}}}}}})
    elif method == "turn/start":
        sid = params["threadId"]
        say({{"id": ident, "result": {{"turn": {{"id": "turn-1", "status": "inProgress"}}}}}})
        if scenario == "crash":
            sys.exit(3)
        if scenario == "slow":
            continue  # answered only when interrupted
        # An approval the fake asks for: refused, never waited on.
        say({{"id": 900, "method": "item/commandExecution/requestApproval",
             "params": {{}}}})
        if scenario == "usage-limit":
            message = "You've hit your usage limit. Try again later."
            say({{"method": "error", "params": {{"threadId": sid, "turnId": "turn-1",
                 "willRetry": False, "error": {{"message": message}}}}}})
            say({{"method": "turn/completed", "params": {{"threadId": sid, "turn": {{"id": "turn-1",
                 "status": "failed", "error": {{"message": message}}}}}}}})
            continue
        say({{"method": "item/agentMessage/delta", "params": {{"threadId": sid, "itemId": "m0",
             "delta": "Let me think."}}}})
        for piece in ['{{"reply": "Re', 'd", "wor', 'ds": 1}}']:
            say({{"method": "item/agentMessage/delta", "params": {{"threadId": sid,
                 "itemId": "m1", "delta": piece}}}})
        say({{"method": "item/completed", "params": {{"threadId": sid,
             "item": {{"type": "agentMessage", "id": "m1",
             "text": '{{"reply": "Red", "words": 1}}'}}}}}})
        say({{"method": "thread/tokenUsage/updated", "params": {{"threadId": sid,
             "turnId": "turn-1", "tokenUsage": {{"total": {{"inputTokens": 100, "outputTokens": 9,
             "cachedInputTokens": 50}}, "last": {{}}, "modelContextWindow": 1000}}}}}})
        say({{"method": "turn/completed", "params": {{"threadId": sid, "turn": {{"id": "turn-1",
             "status": "completed", "error": None}}}}}})
"""


@pytest.fixture
def fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A ``codex`` first on PATH; yields the log of what it was given. Every kept process is
    closed afterwards."""
    folder = tmp_path / "bin"
    folder.mkdir()
    binary = folder / "codex"
    binary.write_text(FAKE.format(python=sys.executable, thread=THREAD), encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.jsonl"
    log.touch()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CODEX_LOG", str(log))
    monkeypatch.setenv("CODEX_THREAD_ID", "a-session-this-test-runs-in")
    yield log
    appserver.POOL.close_all()


def logged(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def requests(log: Path, method: str) -> list[Any]:
    return [e["params"] for e in logged(log) if e.get("method") == method]


def worker(tmp_path: Path, **keys: Any) -> workerspec.CodexWorker:
    folder = tmp_path / "codex-cwd"
    folder.mkdir(exist_ok=True)
    instructions = tmp_path / "tutor.md"
    instructions.write_text("Answer briefly.\n", encoding="utf-8")
    raw = {
        "session": "tutor",
        "cwd": str(folder),
        "terminal": "headless",
        "transport": "app-server",
        "instructions_file": str(instructions),
        "model": "model-a",
        **keys,
    }
    spec, warnings = workerspec.parse(raw, "test")
    assert warnings == []
    return spec


class Exchange:
    def __init__(self, text: str, key: str = "k1", history: Any = None, stop: Any = None) -> None:
        self.key, self.text, self.context, self.history = key, text, None, history
        self.schema, self.schema_file = SCHEMA, SCHEMA_FILE
        self.stop = stop
        self.effort = ""


def converse(spec: Any, record: Any, text: str = "Name one.", **more: Any) -> tuple[Any, list]:
    events: list[tuple[str, Any]] = []
    answer = RUNTIME.converse(
        spec, record, Exchange(text, **more), lambda n, d: events.append((n, d))
    )
    return answer, events


# --- the declaration ---------------------------------------------------------
def test_transport_is_a_headless_key_with_two_values(tmp_path: Path) -> None:
    """Rule: ``exec`` by default; ``app-server`` kept; anything else, or on a tmux worker,
    refused rather than ignored."""
    folder = tmp_path / "cwd"
    folder.mkdir()
    base = {"session": "w", "cwd": str(folder), "terminal": "headless"}
    assert workerspec.parse(base, "t")[0].transport == "exec"
    spec = workerspec.parse({**base, "transport": "app-server"}, "t")[0]
    assert spec.transport == "app-server" and spec.summary()["transport"] == "app-server"
    assert not spec.same(workerspec.parse(base, "t")[0])
    with pytest.raises(Exception, match="transport"):
        workerspec.parse({**base, "transport": "socket"}, "t")
    with pytest.raises(Exception, match="headless"):
        workerspec.parse({"session": "w", "cwd": str(folder), "transport": "app-server"}, "t")


# --- converse ----------------------------------------------------------------
def test_a_first_message_starts_a_thread_and_the_answer_streams(
    tmp_path: Path, fake_codex: Path
) -> None:
    spec = worker(tmp_path)
    answer, events = converse(spec, {}, "Name one primary colour.")
    assert answer.error == "", answer.message
    assert answer.output == {"reply": "Red", "words": 1}
    assert answer.session_id == THREAD and answer.resumed is False
    assert answer.record == {"sid": THREAD, "transcripts": [THREAD]}
    names = [n for n, _ in events]
    assert names[:2] == ["start", "status"] and names[-1] == "usage"
    partials = [d["partial"] for n, d in events if n == "json.delta"]
    # The object as it grows, never the earlier message's prose, never the same twice.
    assert partials[0] == {"reply": "Re"} and partials[-1] == {"reply": "Red", "words": 1}
    assert len(partials) == len({json.dumps(p) for p in partials})
    usage = dict(events)["usage"]
    assert usage["input_tokens"] == 100 and usage["output_tokens"] == 9
    (start,) = requests(fake_codex, "thread/start")
    assert start["sandbox"] == "read-only" and start["approvalPolicy"] == "never"
    assert start["model"] == "model-a" and start["developerInstructions"] == "Answer briefly.\n"
    (turn,) = requests(fake_codex, "turn/start")
    assert turn["threadId"] == THREAD and turn["outputSchema"] == SCHEMA
    assert turn["input"][0]["text"] == "Name one primary colour."


def test_the_process_is_kept_and_started_with_the_headless_overrides(
    tmp_path: Path, fake_codex: Path
) -> None:
    """Rule: one process per key, reused; launched with every override a headless ``exec``
    has (it has no --ignore-user-config) and the user's memories off; not inheriting the
    session it was started from."""
    spec = worker(tmp_path, tools=[])
    first, _ = converse(spec, {})
    second, _ = converse(spec, first.record, "Another one.")
    assert second.error == "" and second.resumed is True
    launches = [e for e in logged(fake_codex) if "argv" in e]
    assert len(launches) == 1 and launches[0]["thread_var"] is None
    argv = launches[0]["argv"]
    overrides = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
    for wanted in (
        'sandbox_mode="read-only"',
        'approval_policy="never"',
        "mcp_servers={}",
        'web_search="disabled"',
        "features.shell_tool=false",
        "features.memories=false",
    ):
        assert wanted in overrides
    # The thread this process started is loaded: a second turn does not resume it again.
    assert requests(fake_codex, "thread/resume") == []
    assert len(requests(fake_codex, "turn/start")) == 2


def test_another_key_has_its_own_process(tmp_path: Path, fake_codex: Path) -> None:
    """Failure it prevents: one learner's turn on a process whose MCP server answers for
    another learner."""
    spec = worker(tmp_path)
    converse(spec, {}, key="k1")
    converse(spec, {}, key="k2")
    assert len([e for e in logged(fake_codex) if "argv" in e]) == 2


def test_a_recorded_thread_is_resumed_once(tmp_path: Path, fake_codex: Path) -> None:
    """Rule: a thread an earlier process (or ``codex exec``) had is loaded with
    ``thread/resume`` before its first turn here, and kept loaded."""
    spec = worker(tmp_path)
    record = {"sid": EARLIER, "transcripts": [EARLIER]}
    answer, _ = converse(spec, record, history=[{"role": "user", "text": "not again"}])
    assert answer.error == "" and answer.session_id == EARLIER and answer.resumed is True
    converse(spec, answer.record)
    (resume,) = requests(fake_codex, "thread/resume")
    assert resume["threadId"] == EARLIER and resume["sandbox"] == "read-only"
    assert resume["excludeTurns"] is True  # its history stays where it is
    # A resumed thread has its history: it is not sent again.
    assert "not again" not in requests(fake_codex, "turn/start")[0]["input"][0]["text"]


def test_an_unknown_thread_is_not_replaced_by_a_new_one(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "unknown-thread")
    answer, _ = converse(worker(tmp_path), {"sid": EARLIER, "transcripts": [EARLIER]})
    assert answer.error == "upstream" and answer.retryable is False
    assert "cannot be resumed" in answer.message
    assert requests(fake_codex, "thread/start") == []


def test_a_failed_turn_is_classified_like_exec(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "usage-limit")
    answer, _ = converse(worker(tmp_path), {})
    assert answer.error == "budget" and answer.retryable is False
    assert answer.session_id == THREAD


def test_a_process_that_dies_is_replaced_on_the_next_turn(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = worker(tmp_path)
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "crash")
    answer, _ = converse(spec, {})
    assert answer.error and answer.retryable is not None
    monkeypatch.delenv("FAKE_CODEX_SCENARIO")
    again, _ = converse(spec, answer.record)
    assert again.error == "", again.message
    assert len([e for e in logged(fake_codex) if "argv" in e]) == 2


def test_a_changed_launch_replaces_the_process(tmp_path: Path, fake_codex: Path) -> None:
    """Rule: the instructions are read on every turn; when they change, the next turn runs on
    a process started with them."""
    spec = worker(tmp_path)
    converse(spec, {})
    assert spec.instructions_file is not None
    spec.instructions_file.write_text("Answer in one word.\n", encoding="utf-8")
    converse(spec, {})
    launches = [e["argv"] for e in logged(fake_codex) if "argv" in e]
    assert len(launches) == 2
    assert any("one word" in arg for arg in launches[1])


def test_an_idle_process_is_closed(tmp_path: Path, fake_codex: Path) -> None:
    converse(worker(tmp_path), {})
    assert len(appserver.POOL.running) == 1
    (connection,) = appserver.POOL.running.values()
    appserver.POOL.sweep(now=connection.used + appserver.IDLE + 1)
    assert appserver.POOL.running == {} and not connection.alive()


# --- the thread's MCP servers -------------------------------------------------
def with_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> workerspec.CodexWorker:
    monkeypatch.setenv("FAKE_CODEX_MCP", "1")
    servers = {"mcpServers": {"study-tutor": {"command": "/bin/true", "args": [], "env": {}}}}
    path = tmp_path / "tutor.mcp.json"
    path.write_text(json.dumps(servers), encoding="utf-8")
    return worker(tmp_path, mcp_config=str(path))


def order(log: Path) -> list[str]:
    return [e.get("event") or e.get("method") or "launch" for e in logged(log)]


@pytest.mark.parametrize("record", [{}, {"sid": EARLIER, "transcripts": [EARLIER]}])
def test_a_thread_loaded_here_has_its_mcp_servers_ready_before_the_turn(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch, record: Any
) -> None:
    """Failure it prevents: the app-server sends a turn before its MCP servers are up, and the
    model answers without their tools ("I can't see your courses"), saying nothing of it.
    Rule: a new or resumed thread's turn waits for each server's ready (or failed); a thread
    already loaded does not wait again."""
    spec = with_mcp(tmp_path, monkeypatch)
    answer, _ = converse(spec, record)
    assert answer.error == "", answer.message
    seen = order(fake_codex)
    assert seen.index("mcp-ready") < seen.index("turn/start")
    converse(spec, answer.record)
    assert order(fake_codex).count("mcp-ready") == 1


def test_a_failed_mcp_server_does_not_stop_the_turn(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = with_mcp(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "mcp-failed")
    answer, _ = converse(spec, {})
    assert answer.error == "" and answer.output == {"reply": "Red", "words": 1}


def test_a_later_thread_of_the_process_does_not_wait_for_its_started_servers(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure it prevents: a new conversation on a process whose MCP servers already started
    waited for a notice that never comes, and its first answer never came (live, 2026-12-31).
    Rule: the servers are the process's; a later thread waits only for those not yet started."""
    spec = with_mcp(tmp_path, monkeypatch)
    first, _ = converse(spec, {})
    assert first.error == ""
    answer, _ = converse(spec, {"transcripts": [THREAD]})  # a new conversation: no current one
    assert answer.error == "", answer.message
    assert len(requests(fake_codex, "thread/start")) == 2
    assert order(fake_codex).count("mcp-ready") == 1


# --- a turn given up (2027-01-01) ----------------------------------------------
def test_a_running_turn_given_up_is_interrupted_and_answers_cancelled(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "slow")
    stop = threading.Event()
    done: list[Any] = []
    thread = threading.Thread(
        target=lambda: done.append(converse(worker(tmp_path), {}, stop=stop)[0])
    )
    thread.start()
    for _ in range(100):
        if requests(fake_codex, "turn/start"):
            break
        time.sleep(0.05)
    stop.set()
    thread.join(10)
    (answer,) = done
    assert (answer.error, answer.retryable) == ("cancelled", False)
    assert answer.session_id == THREAD
    (asked,) = requests(fake_codex, "turn/interrupt")
    assert asked == {"threadId": THREAD, "turnId": "turn-1"}


def test_a_turn_given_up_before_it_starts_is_never_started(
    tmp_path: Path, fake_codex: Path
) -> None:
    stop = threading.Event()
    stop.set()
    answer, _ = converse(worker(tmp_path), {}, stop=stop)
    assert answer.error == "cancelled"
    assert requests(fake_codex, "turn/start") == []


def test_a_turn_given_up_in_the_mcp_wait_leaves_the_next_one_its_tools(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review, 2027-01-01: given up while the MCP servers start, the thread is not taken as
    loaded, and the servers' late "ready" is kept for the process: the next turn on the thread
    neither runs without them nor waits for a notice that never comes again."""
    spec = with_mcp(tmp_path, monkeypatch)
    stop = threading.Event()
    threading.Timer(0.1, stop.set).start()
    answer, _ = converse(spec, {}, stop=stop)
    assert answer.error == "cancelled"
    assert requests(fake_codex, "turn/start") == []
    time.sleep(0.5)  # the fake says "ready" 0.3 s after the thread
    began = time.monotonic()
    again, _ = converse(spec, answer.record)
    assert again.error == "", again.message
    assert time.monotonic() - began < 5
    assert len(requests(fake_codex, "thread/resume")) == 1


def test_a_turns_effort_is_told_to_the_app_server(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2027-01-01: the exchange's effort goes in ``turn/start``; none on a thread never told one,
    no ``effort``; none after one, the model's own (the thread keeps what it was told)."""
    from codex_sessions import runtime

    monkeypatch.setattr(runtime, "default_effort", lambda model: "low")
    spec = worker(tmp_path)
    plain, _ = converse(spec, {})
    exchange = Exchange("Name one.")
    exchange.effort = "high"
    told = RUNTIME.converse(spec, plain.record, exchange, lambda n, d: None)
    converse(spec, told.record)
    converse(spec, told.record)
    first, second, third, fourth = requests(fake_codex, "turn/start")
    assert "effort" not in first and second["effort"] == "high"
    assert third["effort"] == "low" and "effort" not in fourth
