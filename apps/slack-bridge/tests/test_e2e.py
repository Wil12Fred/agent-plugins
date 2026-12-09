"""End-to-end: does this actually work on the machine it is installed on?

Everything here is **read-only**: nothing posts to Slack, nothing dispatches to a session,
nothing writes. Run with ``pytest -m integration``: a missing token or binary **skips with a
reason**, because a failure that only means "not configured here" trains people to ignore red.

A full round trip (post to the channel, let the listener dispatch it, read the reply) is not
here on purpose: it posts to a real channel, costs tokens, and needs a workspace nobody uses.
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

BINARY = "slack-bridge"


def run(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """The installed entry point, the way an operator or systemd would run it: the ``.env``
    loading and the error handler are part of what "does it work" means."""
    here = Path(__file__).resolve().parents[1] / ".venv/bin" / BINARY
    binary = str(here) if here.exists() else shutil.which(BINARY)
    if not binary:
        pytest.skip(f"{BINARY} is not installed in this environment")
    return subprocess.run(
        [binary, *args], capture_output=True, text=True, timeout=timeout, check=False
    )


def envelope(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"stdout was not one JSON envelope:\n{result.stdout[:2000]}{result.stderr}")
    return data


def test_the_entry_point_exists_and_answers() -> None:
    result = run("--help")
    assert result.returncode == 0 and "Slack" in result.stdout


def test_health_reports_the_machine_it_is_actually_on() -> None:
    data = envelope(run("--json", "health"))["data"]
    assert {"claude_ok", "codex_ok", "live", "requirements", "can_start"} <= set(data)
    assert isinstance(data["live"], int)


def test_health_agrees_with_the_machine_about_every_requirement() -> None:
    """Rule: the check must agree with ``PATH``, from outside."""
    rows = envelope(run("--json", "health"))["data"]["requirements"]
    found = {r["requirement"]: r["satisfied"] for r in rows}
    for program in ("tmux",):
        assert found[program] is bool(shutil.which(program))


def test_can_start_is_false_exactly_when_something_required_is_missing() -> None:
    """Rule: one engine with everything it requires is enough."""
    data = envelope(run("--json", "health"))["data"]
    required = {
        r["requirement"]: r["satisfied"] for r in data["requirements"] if r["level"] == "required"
    }  # noqa: E501
    usable = (required["claude"] and required["tmux"]) or required["codex"]
    assert data["can_start"] is usable


def test_check_builds_the_app_without_touching_slack() -> None:
    """Rule: ``check`` proves the wiring offline: you cannot debug a token by needing it."""
    if not os.environ.get("SLACK_BOT_TOKEN"):
        pytest.skip("SLACK_BOT_TOKEN is not set, so there is no app to build")
    result = run("--json", "check")
    assert envelope(result)["ok"] is True and result.returncode == 0


def test_no_token_ever_reaches_stdout() -> None:
    """Rule: a token in a transcript outlives the session that printed it."""
    for token_var in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_TOKEN"):
        secret = os.environ.get(token_var)
        if not secret or len(secret) < 12:
            continue
        for command in (["--json", "health"], ["--json", "config", "show"], ["--help"]):
            result = run(*command)
            assert secret not in result.stdout + result.stderr, f"{token_var} leaked: {command}"


def test_the_service_unit_resolves_paths_on_this_machine() -> None:
    """Rule: the unit is generated, not shipped, because paths differ per machine."""
    result = run("service-unit")
    assert result.returncode == 0
    exec_line = next(x for x in result.stdout.splitlines() if x.startswith("ExecStart="))
    binary = exec_line.removeprefix("ExecStart=").split()[0]
    assert Path(binary).is_absolute(), "a relative ExecStart does not survive systemd"
    assert Path(binary).name == "slack-bridge", "the unit runs the new name, not the alias"
    for program in ("claude", "codex"):
        where = shutil.which(program)
        if where:
            folder = str(Path(where).parent).replace(str(Path.home()), "%h")
            path = next(x for x in result.stdout.splitlines() if x.startswith("Environment=PATH="))
            assert folder in path or str(Path(where).parent) in path


def test_listing_sessions_reads_the_real_agent_state() -> None:
    """Rule: it reads another program's on-disk state, so a fixture proves only the parser."""
    if not shutil.which(os.environ.get("CLAUDE_BIN", "claude")):
        pytest.skip("no Claude CLI installed")
    data = envelope(run("--json", "sessions", "list"))
    assert data["ok"] is True and isinstance(data["data"], list)
