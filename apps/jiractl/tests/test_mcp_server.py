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
from jiractl.mcp_server import API_BY_NAME, CONFIRM, TOOLS, arguments, call, listed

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
    assert names == {tool.name for tool in listed(allow_writes=False)} | set(API_BY_NAME)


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


# --- the operations of the published documents --------------------------------
DOC: dict[str, Any] = {
    "openapi": "3.0.1",
    "paths": {
        "/rest/api/3/issue/{issueIdOrKey}": {
            "get": {
                "operationId": "getIssue",
                "summary": "Get issue",
                "parameters": [
                    {"name": "issueIdOrKey", "in": "path", "required": True},
                    {"name": "fields", "in": "query", "schema": {"type": "array"}},
                ],
            },
            "delete": {
                "operationId": "deleteIssue",
                "summary": "Delete issue",
                "parameters": [{"name": "issueIdOrKey", "in": "path", "required": True}],
            },
        },
        "/rest/api/3/search/jql": {
            "post": {
                "operationId": "searchAndReconsileIssuesUsingJqlPost",
                "summary": "Search issues by JQL",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "properties": {
                                    "jql": {"type": "string"},
                                    "nextPageToken": {"type": "string"},
                                }
                            }
                        }
                    }
                },
            }
        },
    },
}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """A fake JIRA: the catalog is DOC, every request is recorded and answered, nothing leaves."""
    from opscore import apigateway as gw
    from opscore.rest import Response, Rest

    from jiractl import gateway

    requests: list[Any] = []

    def transport(request: Any) -> Response:
        requests.append(request)
        if request.url.endswith("/search/jql"):
            body = json.loads(request.content)
            more = {} if body.get("nextPageToken") else {"nextPageToken": "t2"}
            return Response(200, json.dumps({"issues": [len(requests)], **more}).encode())
        return Response(200, b'{"key": "PROJ-1"}')

    # The document is replaced below `gateway.catalog`, so choosing one is still checked.
    monkeypatch.setattr(gw, "load", lambda *a, **k: gw.Catalog.of("test", DOC))
    monkeypatch.setattr(
        gateway, "_client", lambda: Rest("https://example.invalid", transport=transport)
    )
    monkeypatch.setenv("JIRA_SITE", "example.invalid")
    monkeypatch.setenv("JIRA_EMAIL", "someone@example.invalid")
    monkeypatch.setenv("JIRA_TOKEN", "t")
    return requests


def _api(name: str, values: dict[str, Any], *, allow_writes: bool) -> tuple[dict[str, Any], bool]:
    payload, is_error = call(name, values, allow_writes=allow_writes)
    return json.loads(payload), is_error


def test_api_call_refuses_a_write_on_a_read_only_server(sent: list[Any]) -> None:
    """Rule: jira_api_call only runs operations whose `reads` is true unless writes are
    allowed; `confirm` cannot lift that. Control: a read of the same issue goes through."""
    for values in ({"name": "delete-issue"}, {"name": "deleteIssue", "confirm": True}):
        envelope, is_error = _api(
            "jira_api_call",
            {**values, "params": {"issueIdOrKey": "PROJ-1"}},
            allow_writes=False,
        )
        assert is_error and envelope["error"] in {"GuardError", "ValidationError"}, envelope
    assert sent == []
    envelope, is_error = _api(
        "jira_api_call",
        {"name": "get-issue", "params": {"issueIdOrKey": "PROJ-1"}},
        allow_writes=False,
    )
    assert not is_error and envelope["data"] == {"key": "PROJ-1"}
    assert [r.method for r in sent] == ["GET"]


def test_api_call_write_rehearses_unless_confirm_when_writes_are_allowed(
    sent: list[Any],
) -> None:
    """Rule: with --allow-writes a write is the same gate as the write tools: it rehearses
    unless `confirm` is exactly true, and only then is it sent."""
    values = {"name": "delete-issue", "params": {"issueIdOrKey": "PROJ-1"}}
    for almost in ({}, {"confirm": "true"}, {"confirm": False}):
        envelope, is_error = _api("jira_api_call", {**values, **almost}, allow_writes=True)
        assert not is_error and envelope["data"]["dry_run"] is True, almost
    assert sent == []
    envelope, is_error = _api("jira_api_call", {**values, "confirm": True}, allow_writes=True)
    assert not is_error and [r.method for r in sent] == ["DELETE"]


def test_api_call_a_read_sends_params_and_follows_pages_in_the_body(sent: list[Any]) -> None:
    """Rule: a POST that reads (a search) runs read-only, and `paginate` places the next page
    token where the operation declares it, here the body. Control: without paginate, one."""
    values = {"name": "searchAndReconsileIssuesUsingJqlPost", "body": {"jql": "x"}}
    envelope, _ = _api("jira_api_call", values, allow_writes=False)
    assert envelope["data"]["issues"] == [1] and len(sent) == 1
    sent.clear()
    envelope, _ = _api("jira_api_call", {**values, "paginate": True}, allow_writes=False)
    assert envelope["data"]["issues"] == [1, 2] and envelope["data"]["pages"] == 2
    assert json.loads(sent[1].content) == {"jql": "x", "nextPageToken": "t2"}


def test_api_call_a_list_param_repeats_and_a_number_is_text(sent: list[Any]) -> None:
    """Rule: params arrive as JSON values; the request carries them as the API's query."""
    _api(
        "jira_api_call",
        {"name": "get-issue", "params": {"issueIdOrKey": 10001, "fields": ["summary", "status"]}},
        allow_writes=False,
    )
    assert sent[0].url.endswith("/issue/10001")
    assert sent[0].params == {"fields": ["summary", "status"]}


def test_api_call_binary_requires_a_destination(sent: list[Any]) -> None:
    """Rule: binary API responses must be persisted explicitly, never returned as text."""
    envelope, is_error = _api(
        "jira_api_call",
        {
            "name": "get-issue",
            "params": {"issueIdOrKey": "PROJ-1"},
            "output_mode": "binary",
        },
        allow_writes=False,
    )
    assert is_error and envelope["error"] == "ValidationError"
    assert "output_path" in envelope["message"]
    assert sent == []


def test_api_call_output_options_are_part_of_the_tool_schema() -> None:
    """Rule: clients can discover the response format and destination without guessing."""
    properties = API_BY_NAME["jira_api_call"].properties
    assert properties["output_mode"]["enum"] == ["json", "binary"]
    assert properties["output_path"]["type"] == "string"


@pytest.mark.parametrize(
    ("name", "values", "error"),
    [
        ("jira_api_call", {"name": "get-isue"}, "NotFoundError"),
        ("jira_api_describe", {"name": "no-such-thing"}, "NotFoundError"),
        ("jira_api_call", {"name": "get-issue", "params": {"nope": "1"}}, "ValidationError"),
        ("jira_api_call", {"name": "get-issue"}, "ValidationError"),
        ("jira_api_call", {"name": "get-issue", "confirm": True}, "ValidationError"),
        ("jira_api_list", {"text": "x", "api": "nowhere"}, "ValidationError"),
    ],
)
def test_api_an_unknown_name_is_an_error_not_a_call(
    sent: list[Any], name: str, values: dict[str, Any], error: str
) -> None:
    """Rule: an unknown operation, parameter, document or argument is answered with what
    is wrong, and nothing is sent (a missing path parameter, `confirm` on a read-only
    server). The read in the first test is the control."""
    envelope, is_error = _api(name, values, allow_writes=False)
    assert is_error and envelope["error"] == error, envelope
    assert sent == []


def test_api_list_and_describe_say_what_reads(sent: list[Any]) -> None:
    """Rule: listing shows `reads` on each row and `writes` keeps only writes; describing
    gives the operation's own view. Control: the unfiltered list holds both kinds."""
    everything, _ = _api("jira_api_list", {"text": "issue"}, allow_writes=False)
    assert {row["reads"] for row in everything["data"]["operations"]} == {True, False}
    writes, _ = _api("jira_api_list", {"text": "issue", "writes": True}, allow_writes=False)
    assert [row["name"] for row in writes["data"]["operations"]] == ["delete-issue"]
    shown, _ = _api("jira_api_describe", {"name": "getIssue"}, allow_writes=False)
    assert shown["data"]["method"] == "GET" and shown["data"]["reads"] is True
    assert sent == []


def test_api_call_offers_confirm_only_on_a_server_that_writes() -> None:
    """Rule: the read-only schema has no `confirm`, so an agent is not invited to try."""
    tool = API_BY_NAME["jira_api_call"]
    assert "confirm" not in tool.schema(allow_writes=False)["properties"]
    assert "confirm" in tool.schema(allow_writes=True)["properties"]


def test_api_call_paginate_is_refused_on_a_write(sent: list[Any]) -> None:
    """Rule: paging repeats a call, and a write must be sent once: `paginate` on an operation
    that writes is refused before anything is sent, confirmed or not, here and on the command
    line (both go through `gateway.execute`). Control: paginate on a read runs (above)."""
    values = {"name": "delete-issue", "params": {"issueIdOrKey": "PROJ-1"}, "paginate": True}
    for extra in ({}, {"confirm": True}):
        envelope, is_error = _api("jira_api_call", {**values, **extra}, allow_writes=True)
        assert is_error and "paginate is for reads" in envelope["message"], envelope
    assert sent == []


def test_cli_paginate_is_refused_on_a_write(sent: list[Any]) -> None:
    """Rule: the CLI's `run_operation` path refuses `--paginate` on a write the same way."""
    from opscore.errors import ValidationError

    from jiractl import gateway

    with pytest.raises(ValidationError, match="paginate is for reads"):
        gateway.run_operation(
            "delete-issue",
            ["--issueIdOrKey", "PROJ-1", "--paginate", "--confirm-prod-write"],
        )
    assert sent == []
