"""The everyday commands: the right thread, the right person, the right file, only our messages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from opscore.errors import ApiError, GuardError, NotFoundError, ValidationError
from typer.testing import CliRunner

from slackctl import cli, client, files, work

LINK = "https://example.slack.com/archives/C1/p1712345678000100"
Call = tuple[str, dict[str, str]]


class Fake:
    """Slack as a table of answers by method; a callable answers from the arguments."""

    def __init__(self, **answers: Any) -> None:
        self.answers, self.calls = answers, []  # type: ignore[var-annotated]

    def __call__(self, url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        method = url.rsplit("/", 1)[-1]
        self.calls.append((method, data))
        found = self.answers[method.replace(".", "_")]
        body = found(data) if callable(found) else found
        return httpx.Response(200, json={"ok": "error" not in body, **body})

    @property
    def slack(self) -> client.Slack:
        return client.Slack("xoxb-t", transport=self)

    def named(self, method: str) -> list[dict[str, str]]:
        return [data for name, data in self.calls if name == method]


def member(key: str, name: str, **more: Any) -> dict[str, Any]:
    profile = {"real_name": name, "display_name": more.pop("display", "")}
    return {"id": key, "name": name.split()[0].lower(), "profile": profile, **more}


PEOPLE = {
    "members": [
        member("U0000001", "José Pérez"),
        member("U0000002", "Josefa Perez Luna"),
        member("U0000003", "Ana Ruiz", display="ana"),
        member("U0000004", "Ana Torres", deleted=True),
    ]
}


# --- links and threads ----------------------------------------------------------------
def test_rule_a_link_gives_the_channel_the_message_and_its_thread() -> None:
    assert work.place(LINK) == work.Place("C1", "1712345678.000100")
    reply = f"<{LINK}?thread_ts=1712345000.000200&cid=C1|see>"
    assert work.place(reply).thread == "1712345000.000200"


@pytest.mark.parametrize(
    "link",
    [
        "",
        "C1",
        "https://example.com/archives/C1/p1712345678000100",
        LINK[:-3],
        "https://x.slack.com/",
    ],
)
def test_rule_what_is_not_a_message_link_is_refused(link: str) -> None:
    with pytest.raises(ValidationError, match="is not a link"):
        work.place(link)


def test_rule_a_replys_link_gives_the_whole_thread() -> None:
    """Rule: whichever message is pointed at, the thread is read from its first one."""

    def replies(data: dict[str, str]) -> dict[str, Any]:
        if data["ts"] == "1.0":
            return {
                "messages": [{"ts": "1.0", "thread_ts": "1.0"}, {"ts": "2.0", "thread_ts": "1.0"}]
            }
        return {"messages": [{"ts": "2.0", "thread_ts": "1.0"}]}

    for where in (work.Place("C1", "2.0"), work.Place("C1", "2.0", "1.0"), work.Place("C1", "1.0")):
        fake = Fake(conversations_replies=replies)
        assert [m["ts"] for m in work.thread(fake.slack, where)] == ["1.0", "2.0"]


# --- people ---------------------------------------------------------------------------
def test_rule_names_are_found_whatever_the_accents_exact_first_and_not_the_departed() -> None:
    fake = Fake(users_list=PEOPLE)
    found = work.find_user(fake.slack, "jose perez")
    assert [u["id"] for u in found["users"]] == ["U0000001", "U0000002"]
    assert work.find_user(fake.slack, "ana torres")["count"] == 0
    assert work.find_user(fake.slack, "ana torres", deleted=True)["count"] == 1  # control


def test_rule_an_email_is_looked_up_and_an_unknown_one_is_nobody() -> None:
    fake = Fake(users_lookupByEmail={"error": "users_not_found"})
    assert work.find_user(fake.slack, "a@example.com") == {"count": 0, "users": []}
    with pytest.raises(ApiError, match="ratelimited"):  # control: other errors are errors
        work.find_user(Fake(users_lookupByEmail={"error": "ratelimited"}).slack, "a@example.com")


def test_rule_a_message_goes_to_one_person_or_to_nobody() -> None:
    slack = Fake(users_list=PEOPLE).slack
    with pytest.raises(ValidationError, match="is 2 people") as caught:
        work.recipient(slack, "jos")
    assert "U0000001" in str(caught.value.detail)
    with pytest.raises(NotFoundError):
        work.recipient(slack, "zoe")
    assert work.recipient(slack, "José Pérez")["id"] == "U0000001"  # control: an exact name


def test_rule_a_channel_is_found_by_part_of_its_name() -> None:
    channels = {"channels": [{"id": "C2", "name": "support-old"}, {"id": "C1", "name": "support"}]}
    found = work.find_channel(Fake(conversations_list=channels).slack, "#support")
    assert [c["id"] for c in found["channels"]] == ["C1", "C2"]


# --- files ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("url", "ours"),
    [
        ("https://files.slack.com/a", True),
        ("http://files.slack.com/a", False),
        ("https://files.slack.com.example.com/a", False),
        ("https://notslack.com/a", False),
    ],
)
def test_rule_the_token_goes_to_slack_only(url: str, ours: bool) -> None:
    assert files.is_slack_url(url) is ours


def test_rule_a_redirect_out_of_slack_is_not_followed() -> None:
    """The address was checked once and the redirect was not: the token went with it."""
    seen: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.path == "/out":
            return httpx.Response(302, headers={"location": "https://example.com/x"})
        if request.url.path == "/in":
            return httpx.Response(302, headers={"location": "/end"})
        return httpx.Response(200, content=b"data")

    transport = httpx.MockTransport(serve)
    with pytest.raises(ValidationError, match="outside Slack"):
        files.fetch("https://files.slack.com/out", "t", 100, transport=transport)
    assert seen == ["files.slack.com"]
    assert files.fetch("https://files.slack.com/in", "t", 100, transport=transport) == b"data"
    with pytest.raises(ValidationError, match="larger than"):
        files.fetch("https://files.slack.com/end", "t", 3, transport=transport)


def test_rule_every_file_is_saved_or_says_why_not(tmp_path: Path) -> None:
    url = "https://files.slack.com/a"
    wanted = [
        {"id": "F1", "name": "../a b.txt", "url_private": url, "size": 4},
        {"id": "F2", "name": "drive", "url_private": "https://example.com/x", "mode": "external"},
        {"id": "F3", "name": "gone", "mode": "tombstone"},
        {"id": "F4", "name": "shot.png", "url_private": f"{url}/login", "mimetype": "image/png"},
    ]
    fetched: list[str] = []

    def get(address: str, token: str, limit: int) -> bytes:
        fetched.append(address)
        return b"<!DOCTYPE html><html>" if address.endswith("login") else b"data"

    rows = files.save(wanted, tmp_path, "t", limit=100, get=get)
    assert rows[0]["path"] == str(tmp_path / "F1-.._a_b.txt")
    assert [p.name for p in tmp_path.iterdir()] == ["F1-.._a_b.txt"]
    problems = [r.get("problem", "") for r in rows]
    assert "outside Slack" in problems[1] and "no address" in problems[2]
    assert "files:read" in problems[3]
    fetched.clear()
    files.save(wanted[:1], tmp_path, "t", limit=100, get=get)
    assert fetched == []  # already there


# --- emptying a channel ---------------------------------------------------------------
def channel() -> Fake:
    return Fake(
        auth_test={"user_id": "UBOT", "bot_id": "B1"},
        conversations_history={
            "messages": [
                {"ts": "5", "user": "UOTHER"},
                {"ts": "1", "user": "UBOT", "reply_count": 2},
            ]
        },
        conversations_replies={
            "messages": [
                {"ts": "1", "user": "UBOT", "thread_ts": "1"},
                {"ts": "2", "bot_id": "B1", "thread_ts": "1"},
                {"ts": "3", "user": "UOTHER", "thread_ts": "1"},
            ]
        },
        chat_delete=lambda d: {"error": "message_not_found"} if d["ts"] == "2" else {},
    )


def test_rule_only_our_messages_go_and_replies_before_their_thread() -> None:
    """An administrator's token may delete anybody's: it must not be asked to."""
    fake = channel()
    found = work.written(fake.slack, "C1", [work.Author.of(fake.slack)])
    assert [ts for ts, _ in found["mine"]] == ["2", "1"] and found["others"] == 2
    assert work.purge("C1", found, 2) == {"deleted": 2, "failed": {}, "left": 2}
    assert [d["ts"] for d in fake.named("chat.delete")] == ["2", "1"]


@pytest.mark.parametrize("expect", [None, 1, 3])
def test_rule_a_purge_needs_the_number_the_rehearsal_gave(expect: int | None) -> None:
    fake = channel()
    found = work.written(fake.slack, "C1", [work.Author.of(fake.slack)])
    with pytest.raises(GuardError, match="refusing to delete 2"):
        work.purge("C1", found, expect)
    assert fake.named("chat.delete") == []


# --- the commands -----------------------------------------------------------------------
def test_rule_dm_names_who_it_would_write_to_and_sends_only_when_confirmed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = Fake(
        users_list=PEOPLE,
        conversations_open={"channel": {"id": "D1"}},
        chat_postMessage={"ts": "9"},
    )
    monkeypatch.setenv("SLACK_TOKEN", "xoxp-t")
    monkeypatch.setattr(client.Connection, "__call__", lambda self, *a: fake(*a))

    def run(*argv: str) -> Any:
        return CliRunner().invoke(cli.app, ["--json", "dm", *argv])

    assert isinstance(run("ana", "hi").exception, GuardError)
    assert '"U0000003"' in run("ana", "hi", "--dry-run").output
    assert fake.named("chat.postMessage") == [] and fake.named("conversations.open") == []
    assert run("ana", "hi", "--confirm-prod-write").exit_code == 0
    assert fake.named("chat.postMessage") == [{"channel": "D1", "text": "hi"}]
