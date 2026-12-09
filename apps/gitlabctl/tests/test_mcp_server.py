"""The read-only MCP server: what it runs, what it refuses, and that a refusal sends nothing."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from conftest import HOST, FakeGitLab, Handler, json_answer

from gitlabctl import mcp_server

Install = Callable[[Handler], FakeGitLab]


def _call(name: str, values: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    payload, is_error = mcp_server.call(name, values)
    return json.loads(payload), is_error


def test_rule_an_operation_that_writes_is_refused_before_anything_is_sent(fake: Install) -> None:
    """There is no --allow-writes: a POST, by name or by operationId, never leaves.
    Control: a GET of the same project goes through."""
    gitlab = fake(lambda r: json_answer([{"iid": 1}]))
    for name in (
        "post-api-v4-projects-id-merge-requests-merge-request-iid-notes",
        "postApiV4ProjectsIdMergeRequestsMergeRequestIidNotes",
    ):
        envelope, is_error = _call(
            "gitlab_api_call", {"name": name, "params": {"id": "1", "merge_request_iid": 2}}
        )
        assert is_error and envelope["error"] == "GuardError", name
        assert "--confirm-prod-write" in envelope["detail"]
    assert gitlab.seen == []
    envelope, is_error = _call(
        "gitlab_api_call",
        {"name": "get-api-v4-projects-id-merge-requests", "params": {"id": "team/api"}},
    )
    assert not is_error and envelope["data"] == [{"iid": 1}]
    assert gitlab.seen[0].url == f"{HOST}/api/v4/projects/team%2Fapi/merge_requests"


def test_rule_a_raw_request_is_a_get_under_the_api_and_nothing_else(fake: Install) -> None:
    gitlab = fake(lambda r: json_answer({"id": 7}))
    for path in ("/../admin", "//evil.example.com/x", "user"):
        envelope, is_error = _call("gitlab_api_request", {"path": path})
        assert is_error and envelope["error"] == "ValidationError", path
    envelope, is_error = _call("gitlab_api_request", {"path": "/user", "method": "POST"})
    assert is_error  # no method argument exists to ask for a write
    assert gitlab.seen == []
    envelope, is_error = _call("gitlab_api_request", {"path": "/user"})
    assert not is_error and envelope["data"] == {"id": 7}
    assert [r.method for r in gitlab.seen] == ["GET"]


def test_rule_paginate_and_list_parameters_reach_gitlab(fake: Install) -> None:
    def pages(request: Any) -> Any:
        last = request.params.get("page") == "2"
        return json_answer([request.params.get("page", "1")], x_next_page="" if last else "2")

    gitlab = fake(pages)
    envelope, _ = _call(
        "gitlab_api_request",
        {"path": "/projects", "params": {"topic": ["a", "b"], "archived": False}, "paginate": True},
    )
    assert envelope["data"] == ["1", "2"]
    assert gitlab.seen[0].params["topic"] == ["a", "b"]
    assert gitlab.seen[0].params["archived"] == "false"


def test_rule_list_marks_reads_and_filters_writes() -> None:
    envelope, _ = _call("gitlab_api_list", {"text": "merge requests"})
    reads = {row["name"]: row["reads"] for row in envelope["data"]["operations"]}
    assert reads["get-api-v4-projects-id-merge-requests"] is True
    assert reads["post-api-v4-projects-id-merge-requests-merge-request-iid-notes"] is False
    envelope, _ = _call("gitlab_api_list", {"writes": True})
    assert all(not row["reads"] for row in envelope["data"]["operations"])
    envelope, _ = _call(
        "gitlab_api_describe", {"name": "head-api-v4-projects-id-repository-branches-branch"}
    )
    assert envelope["data"]["reads"] is True  # HEAD reads, whatever its name's first word


def test_rule_unknown_tools_and_arguments_are_errors_not_guesses() -> None:
    assert _call("gitlab_api_delete", {})[1]
    assert _call("gitlab_api_list", {"nope": 1})[1]
    assert _call("gitlab_reviews", {})[1]  # since is required
    envelope, is_error = _call("gitlab_repos", {})
    assert is_error and envelope["error"] == "ConfigError"  # no group, no default


def test_the_entry_point_serves_it_for_the_host() -> None:
    """Rule: mcp-hub finds the server as `gitlab` in `agent_plugins.mcp`, and it loads."""
    from importlib.metadata import entry_points

    [point] = [p for p in entry_points(group="agent_plugins.mcp") if p.name == "gitlab"]
    assert point.value == "gitlabctl.mcp_server:hosted"
    assert point.load()() is not None


def test_the_server_answers_over_stdio() -> None:
    """Rule: a client speaking the protocol sees every tool, each marked read-only."""
    server = subprocess.Popen(
        [sys.executable, "-m", "gitlabctl", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ},
    )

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
    tools = answer["result"]["tools"]
    assert {t["name"] for t in tools} == set(mcp_server.BY_NAME)
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
