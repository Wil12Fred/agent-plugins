"""slackctl: any method by name, Slack's ok-field errors, its two ways of paging, the guard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from opscore import apigateway as gw
from opscore.errors import ApiError, AuthenticationError, GuardError, NotFoundError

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


def test_rule_a_read_waits_out_a_rate_limit_and_a_write_is_never_repeated() -> None:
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
    with pytest.raises(ApiError):
        client.Slack("t", transport=limited, sleep=waits.append).call(
            "chat.postMessage", {}, reads=False
        )
    assert len(calls) == 1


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

    monkeypatch.setattr(client, "_post", never)
    with pytest.raises(GuardError):
        cli.run("chat.postMessage", ["--channel", "C1", "--text", "hi"])
    cli.run("chat.postMessage", ["--channel", "C1", "--text", "hi", "--dry-run"])  # control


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
