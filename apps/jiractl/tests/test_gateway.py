"""The JIRA gateway: any operation by name, JIRA's two ways of paging, and the write guard."""

from __future__ import annotations

import pytest
from opscore.errors import GuardError, ValidationError
from opscore.rest import Call

from jiractl import cli, gateway


def test_rule_an_unknown_first_word_is_an_operation_and_ours_always_win() -> None:
    """`jiractl comment` stays the markdown command; `jiractl add-comment` is the API's."""
    assert cli.route(["add-comment", "--issueIdOrKey", "A-1"]) == [
        "api", "call", "add-comment", "--issueIdOrKey", "A-1",
    ]  # fmt: skip
    assert cli.route(["--json", "get-current-user"]) == [
        "--json",
        "api",
        "call",
        "get-current-user",
    ]
    assert cli.route(["comment", "A-1"]) == ["comment", "A-1"]
    assert cli.route(["api", "list"]) == ["api", "list"]
    assert cli.route(["--help"]) == ["--help"]
    assert cli.route([]) == []


def test_rule_the_api_and_version_choose_the_document() -> None:
    assert gateway.source(None, None).key == "platform-v3"
    assert gateway.source("platform", "v2").key == "platform-v2"
    assert gateway.source("software", None).key == "software"
    with pytest.raises(ValidationError):
        gateway.source("platform", "4")
    with pytest.raises(ValidationError):
        gateway.source("confluence", None)


BASE = Call("GET", "/rest/api/3/x", "x")


def test_rule_a_next_page_token_wins() -> None:
    nxt = gateway.next_page(BASE, {"issues": [1], "nextPageToken": "t2"})
    assert nxt is not None and nxt.params == {"nextPageToken": "t2"}


def test_rule_offset_paging_stops_at_the_total_or_the_last_page() -> None:
    nxt = gateway.next_page(BASE, {"startAt": 0, "total": 3, "values": [1, 2]})
    assert nxt is not None and nxt.params == {"startAt": "2"}
    assert gateway.next_page(BASE, {"startAt": 2, "total": 3, "values": [3]}) is None
    assert gateway.next_page(BASE, {"startAt": 0, "isLast": True, "values": [1]}) is None
    assert gateway.next_page(BASE, {"startAt": 0, "values": []}) is None
    assert gateway.next_page(BASE, {"values": [1]}) is None  # not a paged answer


def test_rule_a_write_is_refused_unconfirmed_and_a_dry_run_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opscore import apigateway as gw

    monkeypatch.setenv("JIRA_SITE", "example.invalid")
    monkeypatch.setenv("JIRA_EMAIL", "someone@example.invalid")
    monkeypatch.setenv("JIRA_TOKEN", "t")

    def no_network() -> None:
        raise AssertionError("nothing may be sent")

    monkeypatch.setattr(gateway, "_client", no_network)
    write = Call("POST", "/rest/api/3/issue/A-1/comment", "add-comment", body={})
    with pytest.raises(GuardError):
        gateway.perform(write, gw.parse([]), reads=False)
    gateway.perform(write, gw.parse(["--dry-run"]), reads=False)  # control: no error, no send


def test_rule_a_body_paged_operation_gets_its_offset_and_token_in_the_body() -> None:
    post = Call("POST", "/rest/api/3/search/jql", "s", body={"jql": "x"})
    nxt = gateway.next_page(post, {"issues": [1], "nextPageToken": "12345"}, in_body=True)
    assert nxt is not None and nxt.body == {"jql": "x", "nextPageToken": "12345"}  # stays text
    off = gateway.next_page(post, {"startAt": 0, "total": 3, "values": [1]}, in_body=True)
    assert off is not None and off.body == {"jql": "x", "startAt": 1} and off.params == {}
    query = gateway.next_page(post, {"startAt": 0, "total": 3, "values": [1]})
    assert query is not None and query.params == {"startAt": "1"}  # control: POST paged by query


def test_rule_a_raw_post_is_not_paged_because_nothing_says_where_its_pages_go() -> None:
    with pytest.raises(ValidationError, match="raw request is for GET"):
        gateway.run_request("POST", "/rest/api/3/search", ["-f", "jql=x", "--paginate"])
