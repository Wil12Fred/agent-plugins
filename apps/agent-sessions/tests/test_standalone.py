"""The session manager alone: a clean environment with this package and nothing else of ours.

Integration: it creates real virtual environments and installs real packages into them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

APPS = Path(__file__).resolve().parents[2]
REAL = dict(os.environ)
"""Taken before any test has its own home: uv finds its cache and its interpreters there."""

CHANNEL_PYPROJECT = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "echo-channel"
version = "0.1.0"
dependencies = ["agent-sessions"]

[project.entry-points."agent_sessions.channels"]
echo = "echo_channel:CHANNEL"

[project.entry-points."agent_sessions.engines"]
parrot = "echo_channel:ENGINE"

[tool.hatch.build.targets.wheel]
only-include = ["echo_channel.py"]
"""

CHANNEL = '''
"""A channel and an engine outside the session manager: one message in, the answer out."""
import os
import sys
import time
from pathlib import Path

from agent_sessions.ports import Message
from agent_sessions.testing import FakeChannel, FakeEngine


class Echo(FakeChannel):
    def serve(self, handler):
        handler(Message("C1", "1700000000.000100", "", "U1", "hola"))
        for _ in range(200):
            if any("eco: hola" in p["text"] for p in self.posts):
                break
            time.sleep(0.05)
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in ("slack_sdk", "slack_bolt"))
        Path(os.environ["OUT"]).write_text(repr([p["text"] for p in self.posts] + loaded))


CHANNEL = Echo("echo", "Echo")
ENGINE = FakeEngine("parrot", sid="0a1b2c3d-x", answer="eco: hola")
'''


def install(python: Path, *packages: Path | str) -> None:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    done = subprocess.run(
        [uv, "pip", "install", "--quiet", "--python", str(python), *map(str, packages)],
        capture_output=True,
        text=True,
        check=False,
        env=REAL,
    )
    assert done.returncode == 0, done.stderr


@pytest.fixture(scope="module")
def alone(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bin directory of an environment holding only this package."""
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    base = tmp_path_factory.mktemp("alone")
    subprocess.run(["uv", "venv", "--quiet", str(base / "venv")], check=True, env=REAL)
    python = base / "venv" / "bin" / "python"
    install(python, APPS / "opscore", APPS / "agent-sessions")
    return python.parent


def run(bin_: Path, home: Path, *argv: str, **env: str) -> subprocess.CompletedProcess[str]:
    clean = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(home), **env}
    return subprocess.run(
        [str(bin_ / "agent-sessions"), *argv],
        capture_output=True,
        text=True,
        cwd=home,
        env=clean,
        timeout=120,
        check=False,
    )


def envelope(done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(done.stdout)
    return found


def importable(bin_: Path, module: str) -> bool:
    code = f"import importlib.util as u, sys; sys.exit(u.find_spec({module!r}) is None)"
    return subprocess.run([str(bin_ / "python"), "-c", code], check=False).returncode == 0


SIBLINGS = ("slackbridge", "slack_sdk", "claude_sessions", "codex_sessions", "terminals")


def test_it_starts_alone_and_lists_no_plugins(alone: Path, tmp_path: Path) -> None:
    """Rule: the session manager runs with none of the packages it can discover."""
    assert not [m for m in SIBLINGS if importable(alone, m)]
    assert importable(alone, "agent_sessions")  # control
    done = run(alone, tmp_path, "--json", "plugins")
    assert done.returncode == 0, done.stderr
    assert envelope(done) == {"ok": True, "command": "plugins", "data": []}


def test_alone_it_refuses_to_serve_and_names_what_is_missing(alone: Path, tmp_path: Path) -> None:
    done = run(alone, tmp_path, "--json", "serve", "--confirm-prod-write")
    assert done.returncode == 2
    for group in ("agent_sessions.channels", "agent_sessions.engines", "agent_sessions.workers"):
        assert group in envelope(done)["message"]


def test_an_outside_channel_gets_its_answer_without_any_chat_library(
    alone: Path, tmp_path: Path
) -> None:
    """Rule: the whole conversation works over a channel and an engine found by entry point."""
    package = tmp_path / "echo"
    package.mkdir()
    (package / "pyproject.toml").write_text(CHANNEL_PYPROJECT)
    (package / "echo_channel.py").write_text(CHANNEL)
    venv = tmp_path / "venv"
    subprocess.run(["uv", "venv", "--quiet", str(venv)], check=True, env=REAL)
    install(venv / "bin" / "python", APPS / "opscore", APPS / "agent-sessions")
    # Its one dependency is already there.
    install(venv / "bin" / "python", "--no-deps", package)
    out = tmp_path / "out"
    env = {
        "OUT": str(out),
        "AGENT_SESSIONS_CONTROL_CHANNELS": "C1",
        "AGENT_SESSIONS_ALLOWED_USERS": "U1",
    }
    assert not importable(venv / "bin", "slack_sdk")
    done = run(venv / "bin", tmp_path, "serve", "--confirm-prod-write", **env)
    assert done.returncode == 0, done.stderr
    said = out.read_text()
    assert "<@U1> eco: hola" in said and "slack_" not in said
