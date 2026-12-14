"""Slack and the session manager alone in a clean environment, and everything together.

Integration: it creates real virtual environments and installs real packages into them. Nothing
connects to Slack.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

APPS = Path(__file__).resolve().parents[2]
REAL = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH")}
ALONE = ("opscore", "agent-sessions", "slackctl", "slack-bridge", "slack-app")
TOGETHER = (*ALONE, "terminals", "claude-sessions", "codex-sessions")


def build(target: Path, packages: tuple[str, ...]) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    made = [uv, "venv", "-q", "--python", sys.executable, str(target)]
    subprocess.run(made, check=True, env=REAL)
    paths = [str(APPS / p) for p in packages]
    install = [uv, "pip", "install", "-q", "--python", str(target / "bin/python"), *paths]
    subprocess.run(install, check=True, env=REAL)
    return target / "bin"


@pytest.fixture(scope="module")
def alone(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("alone") / "v", ALONE)


@pytest.fixture(scope="module")
def together(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("together") / "v", TOGETHER)


def run(bin_: Path, home: Path, *argv: str, **env: str) -> tuple[int, dict[str, Any]]:
    done = subprocess.run(
        [str(bin_ / argv[0]), "--json", *argv[1:]],
        capture_output=True,
        text=True,
        cwd=home,
        check=False,
        timeout=120,
        env={
            "HOME": str(home),
            "PATH": f"{bin_}:/usr/bin:/bin",
            "OPSCORE_ENV_FILE": str(home / "none.env"),
            "SLACK_BOT_TOKEN": "xoxb-standalone-token",
            "SLACK_CHANNEL_ID": "C0CONTROL",
            **env,
        },
    )
    lines = done.stdout.strip().splitlines()
    assert len(lines) == 1, done.stdout + done.stderr
    return done.returncode, json.loads(lines[0])


def test_alone_there_is_no_engine_worker_or_terminal(alone: Path) -> None:
    """Control: the environment really holds nothing else of ours."""
    code = "import importlib.util as u; print([m for m in ('terminals', 'claude_sessions', 'codex_sessions', 'agent_sessions', 'slackbridge') if u.find_spec(m)])"  # noqa: E501
    done = subprocess.run(
        [str(alone / "python"), "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "['agent_sessions', 'slackbridge']"


def test_alone_it_checks_itself_and_shows_its_configuration(alone: Path, tmp_path: Path) -> None:
    code, out = run(alone, tmp_path, "slackbridge", "check")
    assert code == 0 and out["data"]["listeners_registered"] == 18
    code, out = run(alone, tmp_path, "slackbridge", "config", "show")
    sources = {(r["product"], r["key"]): r["source"] for r in out["data"]}
    assert code == 0 and sources[("slack-channel", "bot_token")] == "env SLACK_BOT_TOKEN"
    assert run(alone, tmp_path, "slackbridge", "config", "example")[0] == 0
    assert run(alone, tmp_path, "slackbridge", "sessions", "list")[1]["data"] == []


def test_alone_serve_says_what_is_missing(alone: Path, tmp_path: Path) -> None:
    code, out = run(alone, tmp_path, "slackbridge", "serve", "--confirm-prod-write")
    assert (
        code == 2
        and "agent_sessions.engines" in out["message"]
        and "agent_sessions.workers" in out["message"]
    )
    assert "`agent-sessions plugins`" in out["detail"]


def test_alone_a_route_says_what_would_receive_it(alone: Path, tmp_path: Path) -> None:
    routes = tmp_path / "routes.toml"
    routes.write_text(
        f'[[route]]\nname = "a"\nchannels = ["C1"]\ntrigger = "x"\nsession = "w"\n'
        f'cwd = "{tmp_path}"\ninstructions = "i"\n'
    )
    argv = ("slackbridge", "routes", "check")
    code, out = run(alone, tmp_path, *argv, SLACKBRIDGE_ROUTES_FILE=str(routes))
    assert code == 2 and "no worker runtime is installed" in out["message"]


def test_the_gateway_finds_slack_as_its_channel(alone: Path, tmp_path: Path) -> None:
    code, out = run(alone, tmp_path, "agent-sessions", "plugins")
    assert code == 0
    assert [(r["group"], r["name"], r["status"]) for r in out["data"]] == [
        ("agent_sessions.channels", "slack", "loaded")
    ]


def test_together_every_plugin_loads(together: Path, tmp_path: Path) -> None:
    _, out = run(together, tmp_path, "agent-sessions", "plugins")
    assert sorted((r["group"], r["name"], r["status"]) for r in out["data"]) == [
        ("agent_sessions.channels", "slack", "loaded"),
        ("agent_sessions.engines", "claude", "loaded"),
        ("agent_sessions.engines", "codex", "loaded"),
        ("agent_sessions.workers", "claude", "loaded"),
        ("agent_sessions.workers", "codex", "loaded"),
    ]


def test_together_the_contracts_hold(together: Path, tmp_path: Path) -> None:
    """Rule: the port's own checks, against the real plugins and with nothing running."""
    code = f"""
from agent_sessions.registry import Registry
from agent_sessions.testing import check_channel, check_engine, check_worker
found = Registry()
for engine in found.engines(): check_engine(engine)
for channel in found.channels(): check_channel(channel)
runtimes = found.workers()
base = {{"session": "w", "cwd": {str(tmp_path)!r}, "terminal": "background"}}
check_worker(runtimes["claude"], base, other={{**base, "permission_mode": "plan"}},
             invalid={{**base, "permission_mode": "nope"}})
plain = {{"session": "w", "cwd": {str(tmp_path)!r}}}
check_worker(runtimes["codex"], plain, other={{**plain, "sandbox": "read-only"}},
             invalid={{**plain, "sandbox": "nope"}})
print([e.key for e in found.engines()], sorted(runtimes))
"""
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "SLACK_BOT_TOKEN": "xoxb-x"}
    done = subprocess.run(
        [str(together / "python"), "-c", code],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert done.stdout.strip() == "['claude', 'codex'] ['claude', 'codex']", done.stderr


def test_together_both_commands_check(together: Path, tmp_path: Path) -> None:
    assert run(together, tmp_path, "slackbridge", "check")[0] == 0
    _, out = run(together, tmp_path, "slackbridge", "health")
    assert set(out["data"]) >= {"claude_ok", "codex_ok", "live", "requirements", "can_start"}


def test_together_serve_refuses_naming_every_missing_program(
    together: Path, tmp_path: Path
) -> None:
    """Rule: every one, not the first; and the marker is not swallowed as markup."""
    done = subprocess.run(
        [str(together / "slackbridge"), "serve", "--confirm-prod-write"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
        env={
            "HOME": str(tmp_path),
            "PATH": str(together),
            "OPSCORE_ENV_FILE": str(tmp_path / "none.env"),
            "COLUMNS": "300",
        },
    )
    assert done.returncode == 2
    for part in ("claude, codex, tmux not installed", "REQUIRED: tmux", "install:"):
        assert part in done.stderr


def test_new_code_in_an_environment_that_was_not_synced_says_so(tmp_path: Path) -> None:
    """Rule: the update procedure's forgotten step, for real: this package and not the one it
    needs. Control: `test_alone_…` is the same environment with it."""
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path / "v"
    python = str(target / "bin/python")
    subprocess.run(
        [uv, "venv", "-q", "--python", sys.executable, str(target)], check=True, env=REAL
    )
    pip = [uv, "pip", "install", "-q", "--python", python]
    subprocess.run([*pip, str(APPS / "opscore"), "typer"], check=True, env=REAL)
    subprocess.run([*pip, "--no-deps", str(APPS / "slack-bridge")], check=True, env=REAL)
    code, out = run(target / "bin", tmp_path, "slackbridge", "serve")
    assert code == 2 and out["message"] == "agent_sessions is not installed in this environment"
    assert "uv sync --all-packages" in out["detail"]
