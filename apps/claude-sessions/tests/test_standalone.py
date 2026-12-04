"""This package alone, in a clean venv, does its job: no manager, no channel, no other engine.

Builds a venv and runs the installed CLI in it against a *fake* ``claude`` script and an empty
home. It never reaches a real session, tmux or Claude.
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
FAKE = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "$1" in agents) echo '[]';; esac
"""


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path_factory.mktemp("standalone") / "venv"
    python = str(target / "bin" / "python")
    subprocess.run([uv, "venv", "--quiet", str(target)], check=True)
    ours = [str(APPS / name) for name in ("opscore", "terminals", "claude-sessions")]
    done = subprocess.run(
        [uv, "pip", "install", "--quiet", "--python", python, "--no-sources", *ours],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0 and "error sending request" in done.stderr:
        pytest.skip(f"no package index and nothing cached: {done.stderr[:200]}")
    assert done.returncode == 0, done.stderr
    return target


class Box:
    def __init__(self, venv: Path, home: Path) -> None:
        self.venv, self.home = venv, home
        self.bin = home / "bin"
        self.bin.mkdir(parents=True)
        (self.bin / "claude").write_text(FAKE)
        (self.bin / "claude").chmod(0o755)
        self.env = {
            "HOME": str(home),
            "PATH": f"{self.bin}:/nonexistent",
            "FAKE_LOG": str(home / "log"),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
        }

    def run(self, *argv: str) -> tuple[int, dict[str, Any]]:
        done = subprocess.run(
            [str(self.venv / "bin" / "claude-sessions"), "--json", *argv],
            env=self.env,
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.stdout.count("\n") == 1, done.stdout + done.stderr
        return done.returncode, json.loads(done.stdout)

    def log(self) -> list[str]:
        path = self.home / "log"
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def box(venv: Path, tmp_path: Path) -> Box:
    return Box(venv, tmp_path / "home")


def test_only_this_package_is_installed(venv: Path) -> None:
    """Control for everything below: its siblings really are absent."""
    code = (
        "import importlib.util as u, claude_sessions.runtime, claude_sessions.engine;"
        "names = ('slackbridge', 'codex_sessions', 'agent_sessions', 'slack_sdk');"
        "print([n for n in names if u.find_spec(n)])"
    )
    done = subprocess.run(
        [str(venv / "bin" / "python"), "-I", "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


def test_sessions_are_listed_and_read(box: Box) -> None:
    project = box.home / ".claude" / "projects" / "-p"
    project.mkdir(parents=True)
    sid = "abc12345-1111-2222-3333-444455556666"
    answer = {"type": "assistant", "message": {"content": "hecho"}}
    (project / f"{sid}.jsonl").write_text(json.dumps(answer))
    code, found = box.run("list")
    assert code == 0 and [r["sid"] for r in found["data"]] == [sid]
    assert box.run("last", "abc12345")[1]["data"]["response"] == "hecho"
    assert box.run("health")[1]["data"]["claude_ok"] is True
    assert box.run("archive", sid)[0] == 5  # guarded


def test_configuration_is_shown_and_exemplified(box: Box) -> None:
    assert box.run("config", "show")[0] == 0
    assert "[[worker]]" in box.run("config", "example")[1]["data"]["example"]


def test_a_worker_is_supervised_with_no_gateway(box: Box) -> None:
    """Rule: from its own config file alone, a prompt reaches the worker's `claude`."""
    assert box.run("worker", "status")[0] == 2  # control: none configured
    folder = box.home / ".config" / "claude-sessions"
    folder.mkdir(parents=True)
    (folder / "config.toml").write_text(
        f'[[worker]]\nsession = "w"\ncwd = "{box.home}"\nterminal = "background"\n'
        'permission_mode = "dontAsk"\n'
    )
    code, found = box.run("worker", "status")
    assert code == 0 and found["data"]["workers"][0]["action"] == "new"
    assert box.run("worker", "send", "hola")[0] == 5 and not any("--bg" in x for x in box.log())
    code, found = box.run("worker", "send", "hola", "--confirm-prod-write")
    assert code == 0 and found["data"]["delivered"] is True
    [launch] = [line for line in box.log() if "--bg" in line]
    assert launch == "--bg --name w --permission-mode dontAsk --permission-prompts none hola"
    code, found = box.run("worker", "send", "otra", "--confirm-prod-write")
    assert code == 1 and found["data"]["action"] == "busy"  # within the launch grace
    assert box.run("worker", "doctor")[0] == 0


def test_a_tmux_worker_without_tmux_is_refused_with_the_fix(box: Box) -> None:
    folder = box.home / ".config" / "claude-sessions"
    folder.mkdir(parents=True)
    (folder / "config.toml").write_text(f'[[worker]]\nsession = "w"\ncwd = "{box.home}"\n')
    code, found = box.run("worker", "status")
    assert code == 2 and "tmux is not installed" in found["message"]
