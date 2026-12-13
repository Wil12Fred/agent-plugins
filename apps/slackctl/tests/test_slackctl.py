"""slackctl: any method by name, Slack's ok-field errors, its two ways of paging, the guard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from opscore import apigateway as gw
from opscore.errors import (
    ApiError,
    AuthenticationError,
    GuardError,
    NotFoundError,
    UpstreamTimeoutError,
)

from slackctl import cli, client, config, methods

DOC = {
    "swagger": "2.0",
    "paths": {
        "/chat.postMessage": {
            "post": {
                "description": "Sends a message to a channel.",
                "parameters": [
                    {"name": "token", "in": "header", "type": "string"},
                    {"name": "channel", "in": "formData", "type": "string", "required": True},
                    {"name": "text", "in": "formData", "type": "string"},
                ],
            }
        },
        "/conversations.history": {
            "get": {"parameters": [{"name": "channel", "in": "query", "required": True}]}
        },
    },
}


def table() -> methods.Table:
    return methods.Table(methods.methods(DOC))


def answer(body: Any, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers or {})


def test_rule_a_method_is_found_by_its_name_or_in_kebab_case_and_token_is_never_an_arg() -> None:
    found = table()
    assert found.get("chat-post-message") is found.get("chat.postMessage")
    assert [a.name for a in found.get("chat.postMessage").args] == ["channel", "text"]


def test_rule_an_undescribed_dotted_name_is_sent_and_a_typo_is_named() -> None:
    """Slack's document is old: a method it lacks must still work."""
    newer = table().get("canvases.create")
    assert not newer.known and newer.closest == ()
    assert table().get("chat.postMesage").closest == ("chat.postMessage",)
    with pytest.raises(NotFoundError, match="no Slack method"):
        table().get("post-mesage")


def test_rule_reads_are_named_for_reading_and_everything_else_writes() -> None:
    assert methods.Method("conversations.history").reads
    assert methods.Method("users.info").reads
    assert methods.Method("auth.test").reads
    assert not methods.Method("chat.postMessage").reads
    assert not methods.Method("chat.delete").reads


def test_rule_ok_false_is_an_error_whatever_the_status_and_scopes_are_named() -> None:
    def scope(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        return answer({"ok": False, "error": "missing_scope", "needed": "a", "provided": "b"})

    with pytest.raises(AuthenticationError) as caught:
        client.Slack("xoxp-secret", transport=scope).call("x.list", {}, reads=True)
    assert '"needed": "a"' in str(caught.value.detail)

    def failed(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        return answer({"ok": False, "error": "channel_not_found"})

    with pytest.raises(ApiError, match="channel_not_found"):
        client.Slack("t", transport=failed).call("chat.postMessage", {}, reads=False)


def test_rule_a_rate_limit_is_waited_out_by_reads_and_writes() -> None:
    """Slack refused a 429 before doing anything, so repeating a write is safe."""
    calls: list[str] = []

    def limited(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        calls.append(url)
        if len(calls) == 1:
            return answer({"ok": False, "error": "ratelimited"}, 429, {"Retry-After": "2"})
        return answer({"ok": True})

    waits: list[float] = []
    slack = client.Slack("t", transport=limited, sleep=waits.append)
    assert slack.call("users.list", {}, reads=True) == {"ok": True}
    assert waits == [2.0]

    calls.clear()
    assert slack.call("chat.delete", {}, reads=False) == {"ok": True} and len(calls) == 2


def test_rule_a_wait_that_is_too_long_is_told_not_slept() -> None:
    waits: list[float] = []

    def limited(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        return answer({"ok": False, "error": "ratelimited"}, 429, {"Retry-After": "600"})

    with pytest.raises(ApiError, match="wait 600 s"):
        client.Slack("t", transport=limited, sleep=waits.append).call("a.b", {}, reads=True)
    assert waits == []


@pytest.mark.parametrize(
    ("error", "reads", "calls"),
    [
        (httpx.ReadTimeout("x"), False, 1),  # it may have happened
        (httpx.ReadTimeout("x"), True, 4),  # control
        (httpx.ConnectError("x"), False, 4),  # nothing was sent
    ],
)
def test_rule_a_write_is_repeated_only_when_it_was_never_sent(
    error: httpx.HTTPError, reads: bool, calls: int
) -> None:
    sent: list[str] = []

    def silent(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        sent.append(url)
        raise error

    with pytest.raises(UpstreamTimeoutError):
        client.Slack("t", transport=silent, sleep=lambda s: None).call("a.b", {}, reads=reads)
    assert len(sent) == calls


def test_rule_the_token_is_sent_as_a_bearer_and_never_shown() -> None:
    seen: dict[str, str] = {}

    def echo(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        seen.update(headers)
        return httpx.Response(500, text="boom xoxp-secret")

    with pytest.raises(ApiError) as caught:
        client.Slack("xoxp-secret", transport=echo).call("a.b", {}, reads=False)
    assert seen["Authorization"] == "Bearer xoxp-secret"
    assert "xoxp-secret" not in str(caught.value.detail)
    assert "boom" in str(caught.value.detail)  # control: the body is shown, the token is not


def test_rule_non_text_arguments_are_json_encoded() -> None:
    assert client.form({"blocks": [{"type": "x"}], "unfurl": False, "text": "hi", "n": None}) == {
        "blocks": '[{"type": "x"}]',
        "unfurl": "false",
        "text": "hi",
    }


def test_rule_cursor_pages_are_joined_and_search_pages_follow_the_page_number() -> None:
    pages = [
        {"ok": True, "members": [1, 2], "response_metadata": {"next_cursor": "c2"}},
        {"ok": True, "members": [3], "response_metadata": {"next_cursor": ""}},
    ]
    sent: list[dict[str, str]] = []

    def paged(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        sent.append(data)
        return answer(pages[len(sent) - 1])

    merged = client.every_page(client.Slack("t", transport=paged), "users.list", {"limit": "2"})
    assert merged["members"] == [1, 2, 3] and merged["pages"] == 2
    assert sent[1] == {"limit": "2", "cursor": "c2"}

    search = {"messages": {"matches": [1], "paging": {"page": 1, "pages": 2}}}
    assert client.next_args({}, search) == {"page": "2"}
    assert client.next_args({}, {"messages": {"paging": {"page": 2, "pages": 2}}}) is None


def test_rule_a_write_needs_confirmation_and_a_dry_run_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(methods, "table", table)
    monkeypatch.setenv("SLACK_TOKEN", "t")

    def never(*_: Any) -> httpx.Response:
        raise AssertionError("nothing may be sent")

    monkeypatch.setattr(client.Connection, "__call__", never)
    with pytest.raises(GuardError):
        cli.run("chat.postMessage", ["--channel", "C1", "--text", "hi"])
    cli.run("chat.postMessage", ["--channel", "C1", "--text", "hi", "--dry-run"])  # control
    with pytest.raises(AssertionError, match="nothing may be sent"):  # control: it would be
        cli.run("chat.postMessage", ["--channel", "C1", "--text", "hi", "--confirm-prod-write"])


def test_rule_fields_and_input_become_arguments(tmp_path: Path) -> None:
    blocks = tmp_path / "blocks.json"
    blocks.write_text('[{"type": "section"}]')
    args = gw.parse(["--channel", "C1", "-F", f"blocks=@{blocks}"])
    bag = cli.arguments(args)
    assert bag["channel"] == "C1" and json.loads(bag["blocks"]) == [{"type": "section"}]


def test_rule_tokens_have_no_default_and_name_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SLACK_TOKEN", "SLACK_BOT_TOKEN", "SLACK_KEYRING_SERVICE"):
        monkeypatch.delenv(name, raising=False)
    from opscore.errors import ConfigError

    with pytest.raises(ConfigError, match="SLACK_TOKEN"):
        config.token("user")
    with pytest.raises(ConfigError, match="SLACK_BOT_TOKEN"):
        config.token("bot")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1")
    assert config.token("bot") == "xoxb-1"  # control


def test_rule_an_unknown_first_word_is_a_method_and_ours_win() -> None:
    assert cli.route(["chat.postMessage", "--channel", "C"]) == [
        "api", "call", "chat.postMessage", "--channel", "C",
    ]  # fmt: skip
    assert cli.route(["upload", "f"]) == ["upload", "f"]
    assert cli.route(["--json", "auth.test"]) == ["--json", "api", "call", "auth.test"]


def test_rule_paging_a_write_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """--paginate repeated the call, and a timed-out post could go out four times."""
    from opscore.errors import ValidationError

    monkeypatch.setattr(methods, "table", table)
    with pytest.raises(ValidationError, match="--paginate is for reads"):
        cli.run("chat.postMessage", ["--channel", "C", "--paginate", "--confirm-prod-write"])


def test_rule_later_pages_are_read_where_the_first_kept_its_results() -> None:
    pages = [
        {"ok": True, "channels": [1, 2], "response_metadata": {"next_cursor": "c", "messages": []}},
        {"ok": True, "channels": [3], "response_metadata": {"messages": ["a", "b", "c"]}},
    ]
    sent: list[int] = []

    def paged(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        sent.append(1)
        return answer(pages[len(sent) - 1])

    merged = client.every_page(client.Slack("t", transport=paged), "conversations.list", {})
    assert merged["channels"] == [1, 2, 3]


def paged(*pages: dict[str, Any]) -> client.Slack:
    left = iter(pages)
    return client.Slack("t", transport=lambda *_: answer({"ok": True, **next(left)}))


def test_rule_a_listing_that_was_cut_says_so_and_where_it_goes_on() -> None:
    """It stopped at 100 pages and looked whole: the reader took a part for everything."""
    more = [{"members": [n], "response_metadata": {"next_cursor": f"c{n}"}} for n in range(1, 4)]
    cut = client.every_page(paged(*more), "users.list", {}, limit=3)
    assert cut["members"] == [1, 2, 3]
    assert cut["truncated"] is True and cut["next"] == {"cursor": "c3"}
    whole = client.every_page(paged(more[0], {"members": [2]}), "users.list", {}, limit=3)
    assert "truncated" not in whole and "next" not in whole  # control


def test_rule_an_empty_first_page_does_not_lose_the_next_ones() -> None:
    """The longest list of the first page was followed, so the messages after it were dropped."""
    first = {"messages": [], "pins": ["a", "b"], "response_metadata": {"next_cursor": "c"}}
    found = client.every_page(
        paged(first, {"messages": [{"ts": "9"}], "pins": ["a", "b"]}), "conversations.history", {}
    )
    assert found["messages"] == [{"ts": "9"}] and found["pins"] == ["a", "b"]


def test_rule_a_message_every_page_repeats_is_kept_once() -> None:
    first = {"messages": [{"ts": "1"}, {"ts": "2"}], "response_metadata": {"next_cursor": "c"}}
    found = client.every_page(
        paged(first, {"messages": [{"ts": "1"}, {"ts": "3"}]}), "conversations.replies", {}
    )
    assert [m["ts"] for m in found["messages"]] == ["1", "2", "3"]
    search = {"messages": {"matches": [{"ts": "1"}], "paging": {"page": 1, "pages": 2}}}
    last = {"messages": {"matches": [{"ts": "1", "c": 2}], "paging": {"page": 2, "pages": 2}}}
    found = client.every_page(paged(search, last), "search.messages", {})
    assert len(found["messages"]["matches"]) == 2  # control: two channels, one timestamp


def test_rule_a_cursor_that_comes_back_is_an_error_not_a_loop() -> None:
    same = {"members": [1, 2], "response_metadata": {"next_cursor": "c"}}
    with pytest.raises(ApiError, match="same next page twice"):
        client.every_page(paged(same, {**same, "members": [3]}, same), "users.list", {})


def test_rule_the_kept_connection_holds_no_cookie() -> None:
    """Rule: the token alone says who calls; a cookie of one answer may not go with the next."""
    cookies: list[str | None] = []

    def serve(request: httpx.Request) -> httpx.Response:
        cookies.append(request.headers.get("cookie"))
        return httpx.Response(200, json={"ok": True}, headers={"set-cookie": "d=1; Path=/"})

    connection = client.Connection()
    slack = client.Slack("t", transport=connection)
    slack.sleep = lambda s: None
    made = httpx.Client
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "Client", lambda **k: made(**k, transport=httpx.MockTransport(serve)))
        slack.call("a.b", {}, reads=True)
        slack.call("a.b", {}, reads=True)
    assert cookies == [None, None]


def test_rule_a_client_never_shows_its_token() -> None:
    assert "xoxb-secret" not in repr(client.Slack("xoxb-secret"))
