"""`jira whoami` — the account every write is attributed to.

Before it existed, an agent asked "which JIRA account are you?" searched for an
issue assigned to `currentUser()` and resolved that issue's assignee by display
name: no answer when nothing is assigned, and a wrong one when two people share
the name. The token's owner is one API call away, so it is asked for directly.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from click.testing import Result
from opscore.errors import ApiError, NotFoundError
from typer.testing import CliRunner

from jiractl import cli
from jiractl.client import JiraClient


class _FakeClient:
    def __init__(self, me: dict[str, Any]) -> None:
        self._me = me

    def myself(self) -> dict[str, Any]:
        return self._me

    def __enter__(self) -> _FakeClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


def _invoke(monkeypatch: pytest.MonkeyPatch, me: dict[str, Any]) -> Result:
    monkeypatch.setattr(cli, "JiraClient", lambda: _FakeClient(me))
    return CliRunner().invoke(cli.app, ["--json", "whoami"])


def test_whoami_reports_the_token_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the answer comes from the authenticated account, not from a name search."""
    result = _invoke(
        monkeypatch,
        {
            "accountId": "acc-1",
            "displayName": "Example Person",
            "emailAddress": "person@example.org",
            "active": True,
        },
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"] == {
        "account_id": "acc-1",
        "display_name": "Example Person",
        "email": "person@example.org",
        "active": True,
    }


def test_whoami_refuses_an_answer_without_an_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: an empty reply is an error, never an identity of ``""``."""
    result = _invoke(monkeypatch, {})
    assert result.exit_code != 0
    # The console entry point (opscore.cli.run) renders it as the JSON envelope.
    assert isinstance(result.exception, NotFoundError)


def test_a_null_display_name_is_empty_not_the_word_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: `displayName: null` must not print as a person called "None"."""
    result = _invoke(monkeypatch, {"accountId": "acc-1", "displayName": None})
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"]["display_name"] == ""


class _FakeHttp:
    def __init__(self, reply: object) -> None:
        self._reply = reply

    def get(self, *_args: object, **_kwargs: object) -> object:
        return self._reply


@pytest.mark.parametrize("reply", ["<html>login</html>", [], None])
def test_myself_refuses_a_reply_that_is_not_an_account(reply: object) -> None:
    """Rule: a proxy or login page answering 200 is an API error, not "no account found"."""
    client = JiraClient.__new__(JiraClient)
    client._http = _FakeHttp(reply)  # type: ignore[assignment]
    with pytest.raises(ApiError):
        client.myself()


def test_myself_passes_an_account_through() -> None:
    """Control: a JSON object is returned as is."""
    client = JiraClient.__new__(JiraClient)
    client._http = _FakeHttp({"accountId": "acc-1"})  # type: ignore[assignment]
    assert client.myself() == {"accountId": "acc-1"}
