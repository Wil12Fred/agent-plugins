"""The MCP surface: what is listed, what a call runs, and that nothing writes by accident."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
from typing import Any

import pytest
import typer

from jiractl import mcp_server
from jiractl.cli import app
from jiractl.mcp_server import CONFIRM, TOOLS, arguments, call, listed

BY_NAME = {tool.name: tool for tool in TOOLS}


def _commands() -> dict[str, Any]:
    group = typer.main.get_command(app)
    return dict(group.commands)  # type: ignore[attr-defined]


def test_the_read_only_surface_holds_no_command_that_can_write() -> None:
    """Rule: read-only is measured from the CLI — a command with the confirm flag is a write."""
    for tool in TOOLS:
        flags = {o for p in _commands()[tool.command].params for o in getattr(p, "opts", [])}
        assert tool.write == (CONFIRM in flags), tool.name
    assert {t.name for t in listed(allow_writes=False)} & {"jira_comment", "jira_create"} == set()
    assert "jira_comment" in {t.name for t in listed(allow_writes=True)}


def test_every_argument_exists_in_the_command() -> None:
    """Rule: a tool cannot offer what the CLI lacks. A bridge once derived `--show-body`
    from a parameter whose flag is `--body`, and every call with it failed."""
    for tool in TOOLS:
        params = _commands()[tool.command].params
        flags = {o for p in params for o in getattr(p, "opts", [])}
        names = {p.name for p in params}
        for name in tool.properties:
            known = name in names if name in tool.positional else f"--{name}" in flags
            assert known, f"{tool.name}.{name}"


def test_a_write_rehearses_unless_confirm_is_exactly_true() -> None:
    values = {"key": "PROJ-1", "to": "3"}
    tool = BY_NAME["jira_transition"]
    assert "--dry-run" in arguments(tool, values)
    for almost in ("true", 1, None, False):
        assert CONFIRM not in arguments(tool, {**values, "confirm": almost})
    assert CONFIRM in arguments(tool, {**values, "confirm": True})


def test_a_value_is_never_read_as_a_flag() -> None:
    """Rule: text an agent relays may start with a dash; it must stay text."""
    argv = arguments(BY_NAME["jira_get"], {"key": CONFIRM})
    assert argv[argv.index("--") + 1 :] == [CONFIRM]
    argv = arguments(
        BY_NAME["jira_comment"], {"key": "PROJ-1", "body": CONFIRM, "mention": ["--help"]}
    )
    assert f"--body={CONFIRM}" in argv and "--mention=--help" in argv
    assert CONFIRM not in argv


@pytest.mark.parametrize("values", [{}, {"key": ""}, {"key": "PROJ-1", "confirm": True}])
def test_a_wrong_call_is_an_error_not_a_run(
    values: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a read tool has no `confirm`, and a missing key never reaches the CLI."""
    monkeypatch.setattr(mcp_server.subprocess, "run", lambda *a, **k: pytest.fail("it ran"))
    payload, is_error = call("jira_get", values, allow_writes=False)
    assert is_error and json.loads(payload)["error"] == "ValidationError"


def test_a_write_tool_cannot_be_called_on_a_read_only_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: not listing a tool is not the guard; calling it by name must fail too."""
    monkeypatch.setattr(mcp_server.subprocess, "run", lambda *a, **k: pytest.fail("it ran"))
    values = {"key": "PROJ-1", "to": "3", "confirm": True}
    payload, is_error = call("jira_transition", values, allow_writes=False)
    assert is_error and json.loads(payload)["error"] == "UnknownTool"


def test_a_crash_does_not_return_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a traceback can carry an Authorization header."""
    done = subprocess.CompletedProcess([], 1, stdout="", stderr="Basic c2VjcmV0")
    monkeypatch.setattr(mcp_server.subprocess, "run", lambda *a, **k: done)
    payload, is_error = call("jira_get", {"key": "PROJ-1"}, allow_writes=False)
    assert is_error and "c2VjcmV0" not in payload


def test_a_rehearsed_transition_runs_the_real_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole path, offline: a dry run returns before any network call."""
    for name in ("JIRA_SITE", "JIRA_EMAIL", "JIRA_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    payload, is_error = call("jira_transition", {"key": "PROJ-1", "to": "3"}, allow_writes=True)
    assert not is_error, payload
    assert json.loads(payload)["data"] == {"issue": "PROJ-1", "transition": "3", "applied": False}


def test_an_unconfirmed_cli_write_is_refused() -> None:
    """Control: without the rehearsal flag the CLI itself refuses."""
    done = subprocess.run(
        [sys.executable, "-m", "jiractl", "--json", "assign", "--assignee=x", "--", "PROJ-1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0 and json.loads(done.stdout)["error"] == "GuardError"


def test_the_server_answers_over_stdio() -> None:
    """Rule: the tools are listed by a client speaking the protocol, not by our own tuple."""
    server = subprocess.Popen(
        [sys.executable, "-m", "jiractl", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ},
    )
    assert server.stdin and server.stdout

    def ask(message: dict[str, Any]) -> dict[str, Any]:
        assert server.stdin and server.stdout
        server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        server.stdin.flush()
        if "id" not in message:
            return {}
        ready, _, _ = select.select([server.stdout], [], [], 20)
        assert ready, "the server did not answer"
        return dict(json.loads(server.stdout.readline()))

    try:
        ask(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "0"},
                },
            }
        )
        ask({"method": "notifications/initialized"})
        answer = ask({"id": 2, "method": "tools/list", "params": {}})
    finally:
        server.kill()
        server.wait()
    names = {tool["name"] for tool in answer["result"]["tools"]}
    assert names == {tool.name for tool in listed(allow_writes=False)}


def test_the_command_tree_is_not_empty() -> None:
    """Control: an empty command tree would make the two measured rules above vacuous."""
    assert {tool.command for tool in TOOLS} <= set(_commands())


def test_a_hosted_server_offers_reads_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: shared by every session, it never writes; the command line does."""
    from jiractl import mcp_server as hosting

    asked: list[bool] = []
    monkeypatch.setattr(hosting, "build_server", lambda *, allow_writes: asked.append(allow_writes))
    hosting.hosted()
    assert asked == [False]
