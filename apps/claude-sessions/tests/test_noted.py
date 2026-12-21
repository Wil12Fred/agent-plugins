"""A conversation held elsewhere, kept as a Claude Code session."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ValidationError

from claude_sessions import archive, backend, cleanenv, delivery, noted, transcripts
from claude_sessions import sessions as claude

CLAUDE = shutil.which("claude")
"""Before the suite hides it."""
ASKED = {"role": "user", "content": "el color es azul"}
SAID = {"role": "assistant", "content": "entendido"}


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(claude, "agents", list)
    return noted.note(f"conv_{uuid.uuid4().hex}", tmp_path / "a.b", "qwen:30b", [ASKED, SAID])


def test_a_conversation_is_listed_read_and_goes_on(kept: str, tmp_path: Path) -> None:
    """Rule: each message names the one before, across calls; the rest of this package needs no
    other code for it. The folder is the one Claude Code looks in (``.`` is ``-`` too)."""
    noted.note(kept, tmp_path / "a.b", "qwen:30b", [{"role": "user", "content": "y ahora?"}])
    path = transcripts.find_session(kept)
    assert path is not None and path.parent.name.endswith("-a-b")
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["parentUuid"] for r in rows] == [None, rows[0]["uuid"], rows[1]["uuid"]]
    assert claude.last_response(kept) == "entendido"
    [row] = claude.list_sessions(all_projects=True)
    assert (row["sid"], row["title"], row["model"]) == (kept, "el color es azul", "qwen:30b")
    # A closed session says its folder too: what can be done in one depends on it.
    assert row["project"] == str(tmp_path / "a.b")
    assert row["opening"] == "el color es azul"  # the first message, not the newest


def test_the_tokens_are_the_ones_the_model_counted(tmp_path: Path) -> None:
    """Rule: the context in use and its limit are those of the answer, where Claude Code looks for
    them too. Left at zero, the session looked empty however long the conversation was."""
    usage = {"input_tokens": 9000, "output_tokens": 300}
    usage |= {"context_tokens": 2348, "context_window": 65536}
    sid = noted.note(
        str(uuid.uuid4()), tmp_path, "q:1", [ASKED, SAID], usage | {"context_window": 65536}
    )
    path = transcripts.find_session(sid)
    assert path is not None and noted.held(path) == noted.Held("q:1", 2348, 65536)
    last = json.loads(path.read_text().splitlines()[-1])["message"]["usage"]
    assert last == {"input_tokens": 2048, "output_tokens": 300}
    noted.note(sid, tmp_path, "q:1", [ASKED, SAID])  # control: nobody said
    assert noted.held(path) == noted.Held("q:1", None, None)


def test_a_session_says_its_last_call(kept: str) -> None:
    """Rule: a subagent's calls are another conversation, and a notice Claude Code signs itself is
    nobody's answer."""
    path = transcripts.find_session(kept)
    assert path is not None

    def line(text: str, model: str = "claude-opus-9", **more: Any) -> str:
        usage = {"input_tokens": 2, "cache_read_input_tokens": 100, "output_tokens": 5}
        content = [{"type": "tool_use"}, {"type": "text", "text": text}]
        message = {"role": "assistant", "model": model, "content": content, "usage": usage}
        return (
            json.dumps({"type": "assistant", "message": message, "timestamp": "t", **more}) + "\n"
        )

    with path.open("a") as out:
        out.write(line("hecho") + line("aparte", "claude-haiku-9", isSidechain=True))
        out.write(line("aviso", "<synthetic>"))
        note = {"role": "user", "content": "<system-reminder>x</system-reminder>"}
        out.write(json.dumps({"type": "user", "message": note}) + "\n")
    assert noted.held(path) == noted.Held("claude-opus-9", 107, None)


def test_an_id_that_is_no_uuid_is_refused() -> None:
    """Rule: Claude Code resumes a UUID only; any other would be a file nobody can open."""
    with pytest.raises(ValidationError):
        noted.session_id("chat-of-today")
    same = str(uuid.uuid4())
    assert noted.session_id(same) == same  # control


def test_it_is_opened_as_a_copy_on_its_own_model(
    kept: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: whoever holds the conversation goes on adding to it, so what is typed in the terminal
    goes to a copy. A local model is served by Ollama and gets no tools to read."""
    ran: list[tuple[list[str], dict[str, str]]] = []

    class Fake:
        def __init__(self, env: dict[str, str]) -> None:
            self.env = env

        def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
            ran.append((argv, self.env))
            return True, ""

    monkeypatch.setattr(cleanenv, "worker_tmux", lambda extra_environment: Fake(extra_environment))
    monkeypatch.setattr(backend, "_running_context_length", lambda model, url: "65536")
    opened, where = delivery.reopen(kept, "tmux")
    argv, env = ran[0]
    assert opened and opened != kept and where.startswith("tmux attach -t ")
    assert argv[1:3] == ["--resume", kept] and "--fork-session" in argv
    assert argv[argv.index("--tools") + 1] == "" and argv[-2:] == ["--model", "qwen:30b"]
    assert "11434" in env["ANTHROPIC_BASE_URL"] and "65536" in env.values()

    path = transcripts.find_session(kept)
    assert path is not None
    path.write_text(path.read_text().replace(noted.MARK, "x").replace("qwen:30b", "claude-opus-9"))
    assert delivery.reopen(kept, "tmux")[0] == kept  # control: a session of its own is itself
    argv, env = ran[1]
    assert argv[1:] == ["--resume", kept] and "ANTHROPIC_BASE_URL" not in env

    monkeypatch.setattr(archive, "running", lambda sid: True)
    assert delivery.reopen(kept, "tmux")[0] is None and len(ran) == 2


@pytest.mark.integration
def test_the_installed_claude_code_goes_on_with_it(tmp_path: Path) -> None:
    """The real program, in a home of its own, against a server that only writes down what it is
    sent: the format is Claude Code's, so only it can say that it still reads it."""
    if CLAUDE is None:
        pytest.skip("claude is not installed")
    seen: list[str] = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            seen.append(self.rfile.read(int(self.headers["content-length"])).decode())
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"type":"error","error":{"type":"invalid_request_error"}}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    work = tmp_path / "work"
    work.mkdir()
    os.environ["CLAUDE_SESSIONS_CLAUDE_HOME"] = str(tmp_path / "cfg")
    try:
        sid = noted.note(str(uuid.uuid4()), work, "qwen:30b", [ASKED, SAID])
    finally:
        del os.environ["CLAUDE_SESSIONS_CLAUDE_HOME"]
    env = cleanenv.clean_environ(os.environ) | {
        "CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_address[1]}",
        "ANTHROPIC_AUTH_TOKEN": "x",
        "ANTHROPIC_API_KEY": "",
    }
    argv = [CLAUDE, "-p", "que color?", "--resume", sid, "--model", "qwen:30b", "--tools", ""]
    subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=90, check=False)
    server.shutdown()
    server.server_close()
    sent = next(s for s in seen if "que color?" in s)
    assert "el color es azul" in sent and "entendido" in sent
