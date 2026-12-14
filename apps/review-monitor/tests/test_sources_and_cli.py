"""Configuration, the GitLab and Slack reads, and the command's refusals. No network: GitLab
and Slack answer through injected transports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from opscore.errors import ConfigError, ValidationError
from opscore.rest import Request, Response, Rest
from slackctl import client
from typer.testing import CliRunner

from review_monitor import cli, sources

HOST = "gitlab.example.com"
PERMALINK = "https://example.slack.com/archives/D0A1/p1712345678000100"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No .env and no inherited GitLab settings: each test sets what it needs."""
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "absent.env"))
    for name in ("GITLAB_HOST", "GITLAB_TOKEN", "SLACK_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)


# --- configuration: refuse rather than guess ------------------------------------
def test_rule_no_gitlab_host_refuses_naming_the_variable() -> None:
    """Refuse rather than guess: there is no default host, and the error names the fix."""
    with pytest.raises(ConfigError, match="GITLAB_HOST"):
        sources.gitlab_config()


def test_rule_no_gitlab_token_refuses_naming_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITLAB_HOST", HOST)
    with pytest.raises(ConfigError, match="GITLAB_TOKEN"):
        sources.gitlab_config()


@pytest.mark.parametrize(
    "value", [HOST, f"https://{HOST}", f"https://{HOST}/", "GitLab.Example.com:443"]
)
def test_rule_a_host_with_or_without_scheme_is_accepted(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: the host alone or with https:// both configure the same base URL."""
    monkeypatch.setenv("GITLAB_HOST", value)
    monkeypatch.setenv("GITLAB_TOKEN", "tok")
    found = sources.gitlab_config()
    assert (found.base_url, found.host) == (f"https://{HOST}", HOST)


def test_rule_a_host_with_a_path_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A URL with a path is not a host; joining /api/v4 onto it would call the wrong place."""
    monkeypatch.setenv("GITLAB_HOST", f"https://{HOST}/team/widget")
    monkeypatch.setenv("GITLAB_TOKEN", "tok")
    with pytest.raises(ConfigError, match="not a host"):
        sources.gitlab_config()


# --- the GitLab reads ------------------------------------------------------------
class FakeGitLab:
    """Records each request and answers from a table keyed by path."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.seen: list[Request] = []

    def __call__(self, request: Request) -> Response:
        self.seen.append(request)
        path = request.url.removeprefix(f"https://{HOST}/api/v4")
        body = self.answers[path]
        if callable(body):
            body = body(request)
        return Response(200, json.dumps(body).encode())


def _gitlab(answers: dict[str, Any]) -> tuple[sources.GitLab, FakeGitLab]:
    fake = FakeGitLab(answers)
    settings = sources.GitLabConfig(base_url=f"https://{HOST}", token="secret-token")
    rest = Rest(
        base_url=f"{settings.base_url}/api/v4",
        headers={"PRIVATE-TOKEN": settings.token},
        secrets=(settings.token,),
        transport=fake,
    )
    return sources.GitLab(settings, rest), fake


def test_rule_gitlab_reads_are_gets_with_the_project_path_encoded() -> None:
    """Read-only: every call is a GET, the token goes in PRIVATE-TOKEN, and ``group/repo`` is
    one URL-encoded segment (a raw slash would address another resource)."""
    gitlab, fake = _gitlab(
        {
            "/user": {"username": "reviewer"},
            "/projects/team%2Fwidget/merge_requests/351": {"state": "opened"},
            "/projects/team%2Fwidget/merge_requests/351/approvals": {"approved_by": []},
        }
    )
    assert gitlab.me() == "reviewer"
    assert gitlab.merge_request("team/widget", 351) == {"state": "opened"}
    assert gitlab.approvals("team/widget", 351) == {"approved_by": []}
    assert {r.method for r in fake.seen} == {"GET"}
    assert all(r.headers["PRIVATE-TOKEN"] == "secret-token" for r in fake.seen)


def test_rule_notes_follow_pages_until_a_short_one() -> None:
    """Notes are paged at 100: a full page asks for the next; a short page ends it."""

    def page(request: Request) -> list[dict[str, Any]]:
        number = int(str(request.params["page"]))
        size = sources.PER_PAGE if number == 1 else 3
        return [{"id": number * 1000 + i} for i in range(size)]

    gitlab, fake = _gitlab({"/projects/team%2Fwidget/merge_requests/351/notes": page})
    notes = gitlab.notes("team/widget", 351)
    assert len(notes) == sources.PER_PAGE + 3
    assert [r.params["page"] for r in fake.seen] == ["1", "2"]
    assert fake.seen[0].params["sort"] == "asc"


# --- the Slack reads, through slackctl -------------------------------------------
def test_rule_the_thread_is_read_with_conversations_replies_through_slackctl() -> None:
    """Slack is read through slackctl's client: conversations.replies and auth.test only."""
    calls: list[tuple[str, dict[str, str]]] = []

    def transport(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        method = url.rsplit("/", 1)[-1]
        calls.append((method, data))
        if method == "auth.test":
            return httpx.Response(200, json={"ok": True, "user_id": "U_ME", "bot_id": "B_ME"})
        return httpx.Response(
            200, json={"ok": True, "messages": [{"ts": "1.1", "text": "review pls"}]}
        )

    thread = sources.SlackThread(client.Slack(token="xoxp-test", transport=transport))
    assert thread.thread("D0A1", "1.1") == [{"ts": "1.1", "text": "review pls"}]
    assert thread.identities() == {"U_ME", "B_ME"}
    assert [c[0] for c in calls] == ["conversations.replies", "auth.test"]
    assert calls[0][1]["channel"] == "D0A1" and calls[0][1]["ts"] == "1.1"


# --- the command's refusals ------------------------------------------------------
class Thread:
    """A fake SlackThread with canned messages."""

    messages: list[dict[str, Any]] = []

    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]:
        return list(self.messages)

    def history(self, channel: str, since: str) -> list[dict[str, Any]]:
        return [{"ts": "1712345900.000200", "user": "U_A", "text": "lunch?"}]

    def identities(self) -> set[str]:
        return {"U_ME"}


def _invoke(*args: str) -> Any:
    return CliRunner().invoke(cli.app, ["watch", *args])


def test_rule_cli_refuses_without_a_permalink() -> None:
    """Rule 1, end to end: no permalink is refused before any configuration or network."""
    result = _invoke(f"https://{HOST}/team/widget/-/merge_requests/351")
    assert isinstance(result.exception, ValidationError)


def test_rule_cli_refuses_without_gitlab_host() -> None:
    """Refuse rather than guess, end to end: GITLAB_HOST unset is a ConfigError naming it."""
    result = _invoke(PERMALINK)
    assert isinstance(result.exception, ConfigError)
    assert "GITLAB_HOST" in result.exception.message


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> type[Thread]:
    monkeypatch.setenv("GITLAB_HOST", HOST)
    monkeypatch.setenv("GITLAB_TOKEN", "tok")
    monkeypatch.setattr(sources, "SlackThread", Thread)
    return Thread


def test_rule_cli_refuses_an_empty_thread(configured: type[Thread]) -> None:
    """Rule 1: a permalink whose thread is empty or unreachable is still no anchor."""
    configured.messages = []
    result = _invoke(PERMALINK)
    assert isinstance(result.exception, ValidationError)
    assert "nothing to anchor to" in result.exception.message


def test_rule_cli_refuses_when_the_thread_names_no_mr(configured: type[Thread]) -> None:
    """Rule 2: a thread with no resolvable MR refuses and asks for --mr."""
    configured.messages = [{"ts": "1712345678.000100", "text": "widget !351 please"}]
    result = _invoke(PERMALINK)
    assert isinstance(result.exception, ValidationError)
    assert "--mr" in result.exception.message


def test_rule_cli_resolves_with_a_project_and_reaches_gitlab(
    configured: type[Thread], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control for the refusal above: with --project the same thread resolves, and the command
    goes on to ask GitLab who it is (stopped there by a fake)."""
    configured.messages = [{"ts": "1712345678.000100", "text": "widget !351 please"}]
    asked: list[str] = []

    def me(self: sources.GitLab) -> str:
        asked.append("me")
        raise ConfigError("stop here")

    monkeypatch.setattr(sources.GitLab, "me", me)
    result = _invoke(PERMALINK, "--project", "team/widget")
    assert asked == ["me"]
    assert isinstance(result.exception, ConfigError)


def test_rule_a_rejected_bot_token_is_warned_about_not_fatal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bot token is optional, only to recognise the app's posts: a stale one must not
    stop the monitor from starting. One warning, and the user's ids alone."""
    real = client.Slack

    def rejected(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": "invalid_auth"})

    monkeypatch.setattr(
        sources.client, "Slack", lambda token: real(token=token, transport=rejected)
    )
    warned: list[str] = []
    user = Thread()
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-stale")
    assert sources.our_identities(user, warned.append) == {"U_ME"}  # type: ignore[arg-type]
    assert len(warned) == 1 and "SLACK_BOT_TOKEN" in warned[0]

    # control: an accepted bot token adds the app's ids, without a warning
    def accepted(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "user_id": "U_BOT", "bot_id": "B_BOT"})

    monkeypatch.setattr(
        sources.client, "Slack", lambda token: real(token=token, transport=accepted)
    )
    assert sources.our_identities(user, warned.append) == {"U_ME", "U_BOT", "B_BOT"}  # type: ignore[arg-type]
    assert len(warned) == 1


def test_rule_the_conversation_is_read_whole_or_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """It asks Slack for what came since the request, every page of it. More than can be read is
    refused: half of it would be silence about the rest."""
    asked: list[dict[str, str]] = []

    def transport(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        assert url.endswith("/conversations.history")
        asked.append(data)
        last = data.get("cursor") == "two"
        body: dict[str, Any] = {"ok": True, "messages": [{"ts": "3.1" if not last else "2.1"}]}
        if not last:
            body["response_metadata"] = {"next_cursor": "two"}
        return httpx.Response(200, json=body)

    slack = sources.SlackThread(client.Slack(token="xoxp-test", transport=transport))
    assert [m["ts"] for m in slack.history("D0A1", "1.1")] == ["3.1", "2.1"]
    assert (asked[0]["channel"], asked[0]["oldest"]) == ("D0A1", "1.1")

    cut = {"messages": [], "truncated": True}
    monkeypatch.setattr(sources.client, "every_page", lambda *_: cut)
    with pytest.raises(ValidationError) as caught:
        slack.history("D0A1", "1.1")
    assert "--only-thread" in str(caught.value.detail)


def test_rule_with_json_each_event_is_a_line_its_reader_can_judge(
    configured: type[Thread], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One object per event, with who, where and a link, then the end, then the envelope."""
    path = "/projects/team%2Fwidget/merge_requests/351"
    web = f"https://{HOST}/team/widget/-/merge_requests/351"
    mr = {"state": "opened", "sha": "a" * 40, "web_url": web, "author": {"username": "me"}}
    states = iter(["opened", "merged"])
    fake = FakeGitLab(
        {
            "/user": {"username": "me"},
            path: lambda _: {**mr, "state": next(states)},
            f"{path}/approvals": {"approved_by": [{"user": {"username": "ana"}}]},
        }
    )

    def answer(request: Request) -> Response:
        if "/notes" in request.url:
            return Response(200, b"[]")
        return fake(request)

    real = sources.Rest
    monkeypatch.setattr(sources, "Rest", lambda **k: real(**k, transport=answer))
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(sources, "our_identities", lambda *_: {"U_ME"})
    configured.messages = [{"ts": "1712345678.000100", "user": "U_ME", "text": f"review {web}"}]
    result = CliRunner().invoke(cli.app, ["--json", "watch", PERMALINK, "--interval", "1"])
    assert result.exit_code == 0, result.exception
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    events = [x for x in lines if "event" in x]
    assert [(x["event"], x.get("turn")) for x in events] == [
        ("gitlab_approved", "yours"),
        ("slack_message", "judge"),
        ("merged", None),
    ]
    assert events[1]["link"] == "https://example.slack.com/archives/D0A1/p1712345900000200"
    assert lines[-1]["data"]["terminal"] == "merged"
