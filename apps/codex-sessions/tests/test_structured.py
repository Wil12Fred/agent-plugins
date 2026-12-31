"""Keyed (headless) Codex sessions: ``converse`` and ``switch`` over a fake ``codex`` on PATH.

The fake replays ``tests/fixtures/exec-*.jsonl``, one real run of codex-cli 0.174.0 (a first
turn and its resume, ids scrubbed) and its strict-schema refusal, and writes down the argv and
stdin it was given. One opt-in test (``CODEX_SESSIONS_LIVE=1``, marked ``integration``) runs the
real CLI.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from codex_sessions import runtime, structured, workerspec
from codex_sessions.runtime import RUNTIME

FIXTURES = Path(__file__).parent / "fixtures"
THREAD = "00000000-0000-7000-8000-000000000001"
SCHEMA_FILE = FIXTURES / "answer.schema.json"
SCHEMA = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
LIVE = os.environ.get("CODEX_SESSIONS_LIVE") == "1"
LIVE_HOME = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
"""Read at import: the autouse fixture hides this machine's HOME and CODEX_* from every test."""

FAKE = r"""#!{python}
import json, os, sys
from pathlib import Path
log = Path(os.environ["FAKE_CODEX_LOG"])
with log.open("a") as out:
    out.write(json.dumps({{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd(),
                          "thread_var": os.environ.get("CODEX_THREAD_ID")}}) + "\n")
fixtures = Path(os.environ["FAKE_CODEX_FIXTURES"])
scenario = os.environ.get("FAKE_CODEX_SCENARIO", "")
args = sys.argv[1:]
if args[:2] == ["login", "status"]:
    if scenario == "signed-out":
        print("Not logged in", file=sys.stderr); sys.exit(1)
    print("Logged in"); sys.exit(0)
if args[:2] == ["debug", "models"]:
    if scenario == "no-catalog":
        sys.exit(2)
    print(json.dumps({{"models": [
        {{"slug": "model-b", "display_name": "Model B", "visibility": "list", "priority": 2,
          "context_window": 272000, "effective_context_window_percent": 95}},
        {{"slug": "model-hidden", "display_name": "Hidden", "visibility": "hide", "priority": 3}},
        {{"slug": "model-a", "display_name": "Model A", "visibility": "list", "priority": 1}},
    ]}}))
    sys.exit(0)
if scenario == "unknown-thread":
    print("Error: thread/resume: thread/resume failed: no rollout found for thread id x",
          file=sys.stderr)
    sys.exit(1)
if scenario == "usage-limit":
    print(json.dumps({{"type": "thread.started", "thread_id": "{thread}"}}))
    message = "You've hit your usage limit. Try again later."
    print(json.dumps({{"type": "error", "message": message}}))
    print(json.dumps({{"type": "turn.failed", "error": {{"message": message}}}}))
    sys.exit(1)
if scenario == "rate-limit":
    print(json.dumps({{"type": "thread.started", "thread_id": "{thread}"}}))
    message = "exceeded retry limit, last status: 429 Too Many Requests"
    print(json.dumps({{"type": "turn.failed", "error": {{"message": message}}}}))
    sys.exit(1)
if scenario == "not-json":
    print(json.dumps({{"type": "thread.started", "thread_id": "{thread}"}}))
    print(json.dumps({{"type": "item.completed",
                      "item": {{"id": "item_0", "type": "agent_message", "text": "Red."}}}}))
    print(json.dumps({{"type": "turn.completed", "usage": {{}}}}))
    sys.exit(0)
name = {{"invalid-schema": "exec-invalid-schema"}}.get(scenario)
name = name or ("exec-resumed" if "resume" in args else "exec-first")
sys.stdout.write((fixtures / (name + ".jsonl")).read_text())
sys.exit(1 if scenario == "invalid-schema" else 0)
"""


@pytest.fixture
def fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A ``codex`` first on PATH; returns the log of its calls."""
    folder = tmp_path / "bin"
    folder.mkdir()
    binary = folder / "codex"
    binary.write_text(FAKE.format(python=sys.executable, thread=THREAD), encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CODEX_LOG", str(log))
    monkeypatch.setenv("FAKE_CODEX_FIXTURES", str(FIXTURES))
    monkeypatch.setenv("CODEX_THREAD_ID", "a-session-this-test-runs-in")
    return log


def calls(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def headless(tmp_path: Path, **keys: Any) -> workerspec.CodexWorker:
    folder = tmp_path / "codex-cwd"
    folder.mkdir(exist_ok=True)
    instructions = tmp_path / "tutor.md"
    instructions.write_text("Answer briefly.\n", encoding="utf-8")
    raw = {
        "session": "tutor-k1",
        "cwd": str(folder),
        "terminal": "headless",
        "instructions_file": str(instructions),
        **keys,
    }
    spec, warnings = workerspec.parse(raw, "test")
    assert warnings == []
    return spec


class Exchange:
    def __init__(
        self, text: str, schema: Any = None, context: Any = None, history: Any = None
    ) -> None:
        self.key, self.text, self.context, self.history = "k1", text, context, history
        self.schema = SCHEMA if schema is None else schema
        self.schema_file = SCHEMA_FILE


def converse(spec: Any, record: Any, text: str = "Name one.", **more: Any) -> tuple[Any, list]:
    events: list[tuple[str, Any]] = []
    answer = RUNTIME.converse(
        spec, record, Exchange(text, **more), lambda n, d: events.append((n, d))
    )
    return answer, events


# --- the declaration ---------------------------------------------------------
def test_headless_spec_is_read_only_never_asks_and_needs_no_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workerspec.shutil, "which", lambda name: None)
    spec = headless(tmp_path, model="model-a")
    assert spec.headless and spec.sandbox == "read-only" and spec.approval == "never"
    assert spec.summary()["terminal"] == "headless"
    assert RUNTIME.restartable(spec) is False
    assert RUNTIME.deliver(spec, {}, "x", recent=False).action == "error"
    assert RUNTIME.ensure(spec, {}, recent=False).action == "idle"
    assert RUNTIME.inspect(spec, {}).action == "idle"


@pytest.mark.parametrize(
    ("keys", "fragment"),
    [
        ({"sandbox": "workspace-write"}, "runs read-only"),
        ({"sandbox": "danger-full-access"}, "runs read-only"),
        ({"approval": "on-request"}, "never asks"),
        ({"config": ["model=x"]}, "'config' does not apply"),
        ({"profile": "p"}, "'profile' does not apply"),
        ({"mcp_servers": {}}, "'mcp_servers' does not apply"),
        ({"terminal": "konsole"}, "key 'terminal'"),
    ],
)
def test_headless_spec_refuses_anything_wider(tmp_path: Path, keys: dict, fragment: str) -> None:
    with pytest.raises(ConfigError, match=fragment):
        headless(tmp_path, **keys)


def test_headless_cwd_must_be_empty_and_outside_a_repository(tmp_path: Path) -> None:
    (tmp_path / "codex-cwd").mkdir()
    (tmp_path / "codex-cwd" / "notes.txt").write_text("x")
    with pytest.raises(ConfigError, match="is not empty"):
        headless(tmp_path)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "cwd").mkdir()
    with pytest.raises(ConfigError, match="inside the git repository"):
        workerspec.parse({"session": "s", "cwd": str(repo / "cwd"), "terminal": "headless"}, "test")


def test_instructions_file_belongs_to_a_headless_worker(tmp_path: Path) -> None:
    (tmp_path / "i.md").write_text("x")
    with pytest.raises(ConfigError, match="applies to a headless worker"):
        workerspec.parse(
            {"session": "s", "cwd": str(tmp_path), "instructions_file": str(tmp_path / "i.md")},
            "test",
        )


# --- the command -------------------------------------------------------------
def test_first_and_resumed_commands(tmp_path: Path) -> None:
    spec = headless(tmp_path, model="model-a")
    first = structured.command("codex", spec, "-hi", SCHEMA_FILE)
    assert first[:4] == ["codex", "exec", "--sandbox", "read-only"]
    assert first[-2:] == ["--", "-hi"]
    for flag in ("--json", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"):
        assert flag in first
    assert first[first.index("--output-schema") + 1] == str(SCHEMA_FILE)
    assert first[first.index("--model") + 1] == "model-a"
    overrides = [first[i + 1] for i, a in enumerate(first) if a == "-c"]
    assert 'sandbox_mode="read-only"' in overrides
    assert 'approval_policy="never"' in overrides
    assert "mcp_servers={}" in overrides
    assert 'developer_instructions="Answer briefly.\\n"' in overrides
    again = structured.command("codex", spec, "more", SCHEMA_FILE, resume=THREAD)
    assert again[:3] == ["codex", "exec", "resume"]
    assert "--sandbox" not in again  # `codex exec resume` does not take it
    assert again[-3:] == ["--", THREAD, "more"]


def test_rule_tools_empty_turns_off_every_built_in_tool(tmp_path: Path) -> None:
    """Rule: a learner's tutor must reach nothing outside its turn. Under the read-only
    sandbox Codex's shell, code mode and image viewer still READ any file the user can; ``tools
    = []`` turns each feature that gives a tool off, and web search with them, on a new thread
    and on a resumed one. Control: unset, the command is today's, with none of them."""
    spec = headless(tmp_path, tools=[])
    assert spec.tools == ()
    for argv in (
        structured.command("codex", spec, "hi", SCHEMA_FILE),
        structured.command("codex", spec, "hi", SCHEMA_FILE, resume=THREAD),
    ):
        overrides = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
        for name in ("shell_tool", "unified_exec", "code_mode_host", "view_image", "multi_agent"):
            assert f"features.{name}=false" in overrides
        assert 'web_search="disabled"' in overrides
        assert argv[-1] == "hi"
    plain = structured.command("codex", headless(tmp_path), "hi", SCHEMA_FILE)
    assert not [a for a in plain if a.startswith(("features.", "web_search"))]
    assert headless(tmp_path).tools is None


def mcp_file(tmp_path: Path, servers: dict) -> Path:
    path = tmp_path.parent / f"{tmp_path.name}-mcp.json"
    path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return path


def test_rule_mcp_config_gives_the_turn_its_own_server_and_no_other(tmp_path: Path) -> None:
    """Rule (StudyTutor STUDY-0230): a learner's tutor gets the study-tutor server, started for
    that learner, and nothing else. ``{key}`` is the turn's key; ``mcp_servers={}`` comes first,
    so these servers are the only ones. Codex calls an MCP tool through the code-mode host, so
    that one feature stays on when there is a server; every other tool stays off."""
    config = mcp_file(
        tmp_path,
        {
            "study-tutor": {
                "command": "/opt/st/bin/study-tutor",
                "args": ["mcp", "--learner", "{key}"],
                "env": {"STUDY_TUTOR_PROGRESS_DIR": "/srv/progress"},
            }
        },
    )
    spec = headless(tmp_path, tools=[], mcp_config=str(config))
    for argv in (
        structured.command("codex", spec, "hi", SCHEMA_FILE, key="learner_7"),
        structured.command("codex", spec, "hi", SCHEMA_FILE, resume=THREAD, key="learner_7"),
    ):
        overrides = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
        servers = [o for o in overrides if o.startswith("mcp_servers")]
        assert servers == [
            "mcp_servers={}",
            'mcp_servers.study-tutor.command="/opt/st/bin/study-tutor"',
            'mcp_servers.study-tutor.args=["mcp", "--learner", "learner_7"]',
            'mcp_servers.study-tutor.env={"STUDY_TUTOR_PROGRESS_DIR" = "/srv/progress"}',
            'mcp_servers.study-tutor.default_tools_approval_mode="approve"',
        ]
        assert "features.code_mode_host=false" not in overrides
        for name in structured.NO_TOOLS_FEATURES:
            if name != "code_mode_host":
                assert f"features.{name}=false" in overrides
        assert 'web_search="disabled"' in overrides
    # No key, no server: one started for "{key}" would answer nobody.
    with pytest.raises(ConfigError, match="the turn has no key"):
        structured.command("codex", spec, "hi", SCHEMA_FILE)
    # A file with no server: every tool off, as with no file.
    empty = headless(tmp_path, tools=[], mcp_config=str(mcp_file(tmp_path, {})))
    argv = structured.command("codex", empty, "hi", SCHEMA_FILE, key="learner_7")
    assert "features.code_mode_host=false" in argv
    assert [a for a in argv if a.startswith("mcp_servers")] == ["mcp_servers={}"]


@pytest.mark.parametrize(
    "server",
    [
        {"type": "http", "url": "http://127.0.0.1:1/mcp"},
        {"url": "http://127.0.0.1:1/mcp"},
        {"command": "x", "headers": {"a": "b"}},
        {"command": "", "args": []},
        {"command": "x", "args": "mcp"},
    ],
)
def test_an_mcp_server_that_is_not_a_local_command_is_refused(tmp_path: Path, server: dict) -> None:
    with pytest.raises(ConfigError, match="test: key 'mcp_config'"):
        headless(tmp_path, mcp_config=str(mcp_file(tmp_path, {"one": server})))


def test_mcp_config_must_name_a_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not an absolute path to a file"):
        headless(tmp_path, mcp_config=str(tmp_path.parent / "absent.json"))


def test_a_turn_with_a_keyed_server_and_no_key_is_unconfigured(
    tmp_path: Path, fake_codex: Path
) -> None:
    config = mcp_file(tmp_path, {"s": {"command": "x", "args": ["{key}"]}})
    exchange = Exchange("Name one.")
    exchange.key = ""
    answer = RUNTIME.converse(
        headless(tmp_path, mcp_config=str(config)), {}, exchange, lambda n, d: None
    )
    assert answer.error == "unconfigured"
    assert "no key" in answer.message


@pytest.mark.parametrize("value", [["shell"], "none", "", {}, None, False])
def test_a_codex_tools_key_other_than_empty_is_refused(tmp_path: Path, value: Any) -> None:
    with pytest.raises(ConfigError, match="test: key 'tools'"):
        headless(tmp_path, tools=value)


def test_tools_belongs_to_a_headless_codex_worker(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="'tools' applies to a headless worker"):
        workerspec.parse({"session": "s", "cwd": str(tmp_path), "tools": []}, "test")


# --- converse ----------------------------------------------------------------
def test_first_message_starts_a_thread_and_records_it(tmp_path: Path, fake_codex: Path) -> None:
    spec = headless(tmp_path)
    answer, events = converse(spec, {}, "Name one primary colour.", context={"level": 1})
    assert answer.error == ""
    assert answer.output == {"reply": "Red", "words": 1}
    assert answer.session_id == THREAD and answer.resumed is False
    assert answer.record == {"sid": THREAD, "transcripts": [THREAD]}
    assert [n for n, _ in events] == ["start", "status", "json.delta", "usage"]
    assert events[0][1] == {"session_id": THREAD, "resumed": False}
    assert events[1][1]["stage"] == "prompt"  # contract v1.1: one "thinking", after start
    assert isinstance(events[1][1]["elapsed_ms"], int)
    assert events[2][1] == {"partial": {"reply": "Red", "words": 1}}
    assert events[3][1]["input_tokens"] == 16743 and events[3][1]["output_tokens"] == 19
    (call,) = calls(fake_codex)
    assert call["stdin"] == "" and call["cwd"] == str(spec.cwd)
    assert call["thread_var"] is None  # not inherited from a session this runs in
    assert call["argv"][-1].startswith("Name one primary colour.\n\nContext (JSON")


def rollout(home: Path, lines: int | None = None) -> Path:
    """The thread's transcript under ``home`` as Codex writes it: the recorded run's
    ``token_count`` events (the first ``lines`` of the file)."""
    folder = home / "sessions" / "2026" / "12" / "08"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rollout-2026-12-08T21-19-41-{THREAD}.jsonl"
    text = (FIXTURES / "rollout-token-counts.jsonl").read_text(encoding="utf-8")
    path.write_text("".join(text.splitlines(keepends=True)[:lines]), encoding="utf-8")
    return path


def test_the_context_is_the_last_call_not_the_thread_s_total(tmp_path: Path) -> None:
    """Failure it prevents: ``turn.completed``'s ``input_tokens`` is the thread's running
    total (33513 after the resume of the recorded run), which would double the context each
    turn. Rule: the last ``token_count``'s ``last_token_usage`` (input + output) and
    ``model_context_window``."""
    home = tmp_path / "codex-home"
    rollout(home, lines=2)
    assert structured.rollout_context(home, THREAD) == {
        "context_tokens": 16762,
        "context_window": 475000,
    }
    rollout(home)
    assert structured.rollout_context(home, THREAD) == {
        "context_tokens": 16789,
        "context_window": 475000,
    }


@pytest.mark.parametrize(
    "thread", ["", "../../etc", "x" * 65, "00000000-0000-7000-8000-00000000000f"]
)
def test_no_transcript_is_no_context(tmp_path: Path, thread: str) -> None:
    """Control: an unknown or unsafe thread id, or no transcript, says nothing."""
    rollout(tmp_path)
    assert structured.rollout_context(tmp_path, thread) == {}


def test_usage_carries_the_context_once_the_turn_ended(
    tmp_path: Path, fake_codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule (app-channel, the context of a turn): a resumed turn's ``usage`` keeps the CLI's
    totals and adds ``context_tokens`` and ``context_window`` from the transcript."""
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    rollout(home)
    spec = headless(tmp_path)
    answer, events = converse(spec, {"sid": THREAD, "transcripts": [THREAD]}, "Another one.")
    usage = dict(events)["usage"]
    assert answer.error == "" and usage["input_tokens"] == 33513
    assert usage["context_tokens"] == 16789 and usage["context_window"] == 475000


def test_later_message_resumes_the_recorded_thread(tmp_path: Path, fake_codex: Path) -> None:
    spec = headless(tmp_path)
    first, _ = converse(spec, {})
    answer, events = converse(spec, first.record, "Another one.")
    assert answer.output == {"reply": "Blue", "words": 1}
    assert answer.resumed is True and answer.session_id == THREAD
    assert events[0] == ("start", {"session_id": THREAD, "resumed": True})
    assert calls(fake_codex)[1]["argv"][:3] == ["exec", "resume", "--json"]
    assert calls(fake_codex)[1]["argv"][-2] == THREAD


@pytest.mark.parametrize(
    ("scenario", "code", "retryable"),
    [
        ("usage-limit", "budget", False),
        ("rate-limit", "upstream", True),
        ("invalid-schema", "invalid_schema", False),
        ("unknown-thread", "upstream", False),
        ("not-json", "schema_mismatch", True),
    ],
)
def test_failures_map_to_contract_codes(
    tmp_path: Path,
    fake_codex: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    code: str,
    retryable: bool,
) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", scenario)
    record = {"sid": THREAD, "transcripts": [THREAD]} if scenario == "unknown-thread" else {}
    answer, _ = converse(headless(tmp_path), record)
    assert (answer.error, answer.retryable) == (code, retryable)
    assert answer.message
    if scenario == "invalid-schema":
        assert "additionalProperties" in answer.message
        assert "HTTP 400" in answer.message


def test_a_loose_schema_is_refused_before_a_process_is_spent(
    tmp_path: Path, fake_codex: Path
) -> None:
    loose = {"type": "object", "properties": {"reply": {"type": "string"}}}
    answer, events = converse(headless(tmp_path), {}, schema=loose)
    assert answer.error == "invalid_schema"
    assert "additionalProperties must be false" in answer.message
    assert "every property must be required" in answer.message
    assert events == [] and not fake_codex.exists()


def test_a_tmux_worker_does_not_converse(tmp_path: Path) -> None:
    spec = workerspec.CodexWorker(session="s", cwd=tmp_path)
    assert converse(spec, {})[0].error == "invalid_request"


def test_codex_that_will_not_start_is_an_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_BIN", str(tmp_path / "missing-codex"))
    runtime.config.use(runtime.config.load)
    answer, _ = converse(headless(tmp_path), {})
    assert answer.error == "upstream" and "did not start" in answer.message


HISTORY = ({"role": "user", "content": "hola"}, {"role": "assistant", "content": "buenas"})


def test_a_new_thread_is_told_what_was_said_before_and_its_own_is_not(
    fake_codex: Path, tmp_path: Path
) -> None:
    """Rule: the thread remembers by itself. One started in the middle of a conversation (its
    thread was lost) does not know it, and used to answer as if nothing had been said."""
    converse(headless(tmp_path), {}, "And now?", history=HISTORY)
    converse(headless(tmp_path), {"sid": "t1"}, "And now?", history=HISTORY)
    new, resumed = [c["argv"][-1] for c in calls(fake_codex)]
    assert "buenas" in new and new.endswith("And now?")
    assert resumed == "And now?"


# --- switch ------------------------------------------------------------------
def test_switch_makes_an_earlier_thread_current_or_none(tmp_path: Path) -> None:
    spec = headless(tmp_path)
    record = {"sid": "t2", "transcripts": ["t1", "t2"]}
    assert RUNTIME.switch(spec, record, "t1") == {"sid": "t1", "transcripts": ["t1", "t2"]}
    assert RUNTIME.switch(spec, record, "") == {"transcripts": ["t1", "t2"]}
    assert RUNTIME.switch(spec, record, "someone-elses") is None
    assert RUNTIME.session_of(spec, {"transcripts": ["t1"]}) is None
    assert RUNTIME.session_of(spec, record) == "t2"


# --- models ------------------------------------------------------------------
def test_models_are_the_catalog_the_cli_lists(fake_codex: Path) -> None:
    rows = RUNTIME.models({})
    assert [r["id"] for r in rows] == ["model-a", "model-b"]  # by priority, hidden left out
    assert rows[0] == {
        "id": "model-a",
        "label": "Model A",
        "available": True,
        "reason": "",
        "context_window": None,  # the catalog gives it no window
        "efforts": [],  # nor says how hard it can think
        "category": "GPT",
    }
    assert rows[1]["context_window"] == 258400  # 272000 at 95 %, as codex runs it


@pytest.mark.parametrize(
    ("entry", "window"),
    [
        ({"context_window": 500000, "effective_context_window_percent": 95}, 475000),
        ({"context_window": 272000}, 272000),
        ({"context_window": 272000, "effective_context_window_percent": 0}, 272000),
        ({"context_window": 0}, None),
        ({"context_window": "big"}, None),
        ({}, None),
    ],
)
def test_the_effective_window_is_the_catalog_s_share(entry: dict[str, Any], window: Any) -> None:
    """Rule: what Codex runs a model with (its transcripts' ``model_context_window``)."""
    assert runtime.effective_window(entry) == window


def test_models_say_why_when_signed_out(fake_codex: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "signed-out")
    rows = RUNTIME.models({})
    assert rows and not rows[0]["available"]
    assert "not signed in" in rows[0]["reason"]


def test_no_catalog_is_no_models(fake_codex: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CODEX_SCENARIO", "no-catalog")
    assert RUNTIME.models({}) == []


# --- the real CLI ------------------------------------------------------------
@pytest.mark.integration
@pytest.mark.skipif(not LIVE, reason="set CODEX_SESSIONS_LIVE=1 to run the real codex")
def test_live_first_turn_and_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The signed-in CLI, a tiny neutral prompt, a first turn and its resume."""
    monkeypatch.setenv("CODEX_HOME", LIVE_HOME)  # where its sign-in is
    spec = headless(tmp_path)
    first, events = converse(spec, {}, "Name one primary colour.")
    assert first.error == "", first.message
    assert set(first.output) == {"reply", "words"}
    assert events[0][0] == "start"
    again, _ = converse(spec, first.record, "Name another one, different from before.")
    assert again.error == "", again.message
    assert again.resumed and again.session_id == first.session_id


def test_a_line_of_another_shape_is_skipped_not_fatal(tmp_path: Path) -> None:
    """Failure it prevents: a ``payload`` that is not an object (``"token_count"`` as a
    string) raised AttributeError, failing a turn that had already answered."""
    path = rollout(tmp_path)
    expected = structured.rollout_context(tmp_path, THREAD)
    with path.open("a", encoding="utf-8") as out:
        out.write('{"type":"x","payload":"token_count"}\n')
    assert structured.rollout_context(tmp_path, THREAD) == expected
