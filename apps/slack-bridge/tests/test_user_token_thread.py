"""The operator's own user-token posts in a bridge-started thread are dispatched.

Slack stamps a post made with the human's ``xoxp-`` token with the app's bot_id, so the
bridge-post guard dropped it and a session thread could not be driven from a script
(2026-12-02: the PING_TEST replies in a session thread were never sent). These
tests pin the exception and, above all, its limits.
"""

from __future__ import annotations

from typing import Any

import pytest
from conftest import BOT_USER, HUMAN, FakeEngine, install, make_config

from slackbridge.listeners import messages
from slackbridge.replies import read_thread

LOG = __import__("logging").getLogger("test")
PARENT_TS = "1796197110.755779"


def user_token_post(**change: object) -> dict[str, Any]:
    event: dict[str, Any] = {
        "channel": "C_TARGET",
        "ts": "1796199999.000001",
        "thread_ts": PARENT_TS,
        "user": HUMAN,
        "bot_id": "B0USERTOKEN",
        "app_id": "A0APP",
        "text": "0a1b2c3d responde OK",
    }
    event.update(change)
    return event


@pytest.fixture(autouse=True)
def _one_session(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, FakeEngine("codex", sid="0a1b2c3d-x"))


@pytest.fixture
def dispatched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    class Inline:
        def __init__(self, target: Any, args: tuple[Any, ...] = (), **_: Any) -> None:
            self.run = lambda: target(*args)

        def start(self) -> None:
            self.run()

    monkeypatch.setattr(messages.threading, "Thread", Inline)
    monkeypatch.setattr(messages, "_mark_working", lambda *a, **k: None)
    monkeypatch.setattr(messages, "_dispatch_thread", lambda *a, **k: seen.append(a[3]))
    monkeypatch.setattr(messages, "open_new_session", lambda *a, **k: seen.append("NEW"))
    monkeypatch.setattr(messages, "_seen", lambda _ts: False)
    return seen


def deliver(event: dict[str, Any]) -> None:
    messages.callback(event, None, LOG, make_config())  # type: ignore[arg-type]


def test_user_token_reply_in_a_bridge_thread_is_dispatched(dispatched: list[str]) -> None:
    deliver(user_token_post(parent_user_id=BOT_USER))
    assert dispatched == [PARENT_TS]


@pytest.mark.parametrize(
    "change",
    [
        {"parent_user_id": HUMAN},  # a thread a human started, not the bridge
        {"parent_user_id": BOT_USER, "user": BOT_USER},  # the bridge's own answer
        {"parent_user_id": BOT_USER, "text": "Listo, ya puse el modal."},  # an agent reply
        {"parent_user_id": BOT_USER, "user": "U_STRANGER"},
    ],
)
def test_every_other_app_stamped_post_stays_dropped(
    dispatched: list[str], change: dict[str, object]
) -> None:
    deliver(user_token_post(**change))
    assert dispatched == []


def test_a_top_level_user_token_post_never_opens_a_session(dispatched: list[str]) -> None:
    event = user_token_post(parent_user_id=None)
    event.pop("thread_ts")
    deliver(event)
    assert dispatched == []


class FakeAPI:
    def __init__(self, thread: list[dict[str, Any]]) -> None:
        self.thread = thread

    def replies(self, channel: str, ts: str, limit: int = 50) -> list[dict[str, Any]]:
        return self.thread


def test_reading_a_bridge_thread_keeps_the_user_token_instruction() -> None:
    parent = {"user": BOT_USER, "bot_id": "B0BRIDGE", "text": "7 sesiones"}
    batch = read_thread(
        FakeAPI([parent, user_token_post()]),  # type: ignore[arg-type]
        make_config(),
        channel="C_TARGET",
        thread_ts=PARENT_TS,
    )
    assert batch.texts == ["0a1b2c3d responde OK"]


def test_reading_a_human_thread_ignores_the_user_token_post() -> None:
    parent = {"user": HUMAN, "text": "una alerta"}
    batch = read_thread(
        FakeAPI([parent, user_token_post()]),  # type: ignore[arg-type]
        make_config(),
        channel="C_TARGET",
        thread_ts=PARENT_TS,
    )
    assert batch.texts == []


def human_reply(**change: object) -> dict[str, Any]:
    event: dict[str, Any] = {
        "channel": "C_TARGET",
        "ts": "1796201585.675929",
        "thread_ts": PARENT_TS,
        "parent_user_id": BOT_USER,
        "user": HUMAN,
        "text": "pon los ejercicios en un modal",
    }
    event.update(change)
    return event


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast"])
def test_a_reply_with_a_screenshot_is_still_dispatched(dispatched: list[str], subtype: str) -> None:
    """Rule: a reply carrying a screenshot arrives as `file_share` and was dropped with the
    system subtypes, so the request never reached Codex (2026-12-02)."""
    deliver(human_reply(subtype=subtype, files=[{"id": "F1", "name": "shot.jpg"}]))
    assert dispatched == [PARENT_TS]


@pytest.mark.parametrize("subtype", ["message_changed", "message_deleted", "channel_join"])
def test_system_subtypes_stay_ignored(dispatched: list[str], subtype: str) -> None:
    deliver(human_reply(subtype=subtype))
    assert dispatched == []


class TestAttachFiles:
    SHOT = {
        "id": "F1",
        "name": "Screenshot 1.jpg",
        "url_private_download": "https://files.slack.com/x",
    }

    def batch(self, files: tuple[dict[str, Any], ...]) -> Any:
        from slackbridge.replies import ThreadBatch

        return ThreadBatch("C_TARGET", PARENT_TS, "p", ["modal"], "", files=files)

    def test_the_screenshot_is_saved_and_its_path_named(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from slackbridge.replies import Instruction, attach_files

        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
        fetched: list[tuple[str, str]] = []

        def fake_download(url: str, token: str) -> bytes:
            fetched.append((url, token))
            return b"\xff\xd8\xffJPEG"

        out = attach_files(
            Instruction("0a1b2c3d", "modal"),
            self.batch((self.SHOT,)),
            make_config(user_token="xoxp-test"),
            download=fake_download,
        )
        saved = list(tmp_path.rglob("F1-Screenshot_1.jpg"))
        assert len(saved) == 1 and saved[0].read_bytes() == b"\xff\xd8\xffJPEG"
        assert str(saved[0]) in out.text and out.text.startswith("modal")
        assert fetched == [("https://files.slack.com/x", "xoxp-test")]

    def test_without_a_user_token_the_file_is_named_as_missing(self) -> None:
        from slackbridge.replies import Instruction, attach_files

        out = attach_files(
            Instruction("0a1b2c3d", "modal"),
            self.batch((self.SHOT,)),
            make_config(user_token=None),
            download=lambda *a: pytest.fail("no token, no download"),
        )
        assert "no descargado" in out.text

    def test_a_login_page_is_not_saved_as_the_image(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from slackbridge.replies import Instruction, attach_files

        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
        out = attach_files(
            Instruction("0a1b2c3d", "modal"),
            self.batch((self.SHOT,)),
            make_config(user_token="xoxp-test"),
            download=lambda *a: b"<!DOCTYPE html><html>login",
        )
        assert "página de login" in out.text
        assert not list(tmp_path.rglob("*.jpg"))

    def test_no_files_leaves_the_instruction_alone(self) -> None:
        from slackbridge.replies import Instruction, attach_files

        original = Instruction("0a1b2c3d", "modal")
        assert attach_files(original, self.batch(()), make_config()) is original


def test_reading_a_thread_collects_only_the_humans_files() -> None:
    parent = {"user": BOT_USER, "bot_id": "B0BRIDGE", "text": "7 sesiones"}
    mine = {"user": HUMAN, "text": "modal", "files": [{"id": "F1"}]}
    bots = {"user": BOT_USER, "bot_id": "B0BRIDGE", "text": "x", "files": [{"id": "F9"}]}
    batch = read_thread(
        FakeAPI([parent, mine, bots]),  # type: ignore[arg-type]
        make_config(),
        channel="C_TARGET",
        thread_ts=PARENT_TS,
    )
    assert [f["id"] for f in batch.files] == ["F1"]


def test_only_the_triggering_reply_is_sent() -> None:
    """Rule: the listener sent every human message of the thread each time, so a new
    request went out glued to old ones and to test pings (2026-12-02)."""
    parent = {"user": BOT_USER, "bot_id": "B0BRIDGE", "text": "7 sesiones"}
    old = {"ts": "1.1", "user": HUMAN, "text": "pedido viejo", "files": [{"id": "OLD"}]}
    ping = user_token_post(ts="1.2", text="0a1b2c3d PING_TEST responde OK")
    new = {"ts": "1.3", "user": HUMAN, "text": "pon un modal", "files": [{"id": "NEW"}]}
    batch = read_thread(
        FakeAPI([parent, old, ping, new]),  # type: ignore[arg-type]
        make_config(),
        channel="C_TARGET",
        thread_ts=PARENT_TS,
        only_ts="1.3",
    )
    assert batch.texts == ["pon un modal"]
    assert [f["id"] for f in batch.files] == ["NEW"]


def test_the_listener_passes_the_triggering_ts(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Any, ...]] = []

    class Inline:
        def __init__(self, target: Any, args: tuple[Any, ...] = (), **_: Any) -> None:
            self.run = lambda: target(*args)

        def start(self) -> None:
            self.run()

    monkeypatch.setattr(messages.threading, "Thread", Inline)
    monkeypatch.setattr(messages, "_mark_working", lambda *a, **k: None)
    monkeypatch.setattr(messages, "_dispatch_thread", lambda *a, **k: seen.append(a))
    monkeypatch.setattr(messages, "_seen", lambda _ts: False)
    deliver(human_reply())
    assert seen and seen[0][3:] == (PARENT_TS, LOG, "1796201585.675929")


class TestTheTokenStaysOnSlack:
    """Rule: ``url_private`` of an external file is any URL its author chose, and urllib
    repeats ``Authorization`` across redirects; the operator's token went to both."""

    @pytest.mark.parametrize(
        "change",
        [
            {"mode": "external"},
            {"url_private_download": "https://evil.example/x"},
            {"url_private_download": "http://files.slack.com/x"},
            {"url_private_download": "https://files.slack.com.evil.example/x"},
            {"url_private_download": "https://evil.example/@files.slack.com"},
        ],
    )
    def test_an_external_file_is_never_fetched(self, change: dict[str, str]) -> None:
        from slackbridge.replies import Instruction, attach_files

        shot = {**TestAttachFiles.SHOT, **change}
        out = attach_files(
            Instruction("0a1b2c3d", "modal"),
            TestAttachFiles().batch((shot,)),
            make_config(user_token="xoxp-test"),
            download=lambda *a: pytest.fail("the token left Slack"),
        )
        assert "enlace externo" in out.text

    def test_a_redirect_out_of_slack_is_refused(self) -> None:
        from urllib.request import Request

        from slackbridge.replies import _SlackOnlyRedirects

        source = Request("https://files.slack.com/x", headers={"Authorization": "Bearer t"})
        follow = _SlackOnlyRedirects().redirect_request
        with pytest.raises(ValueError, match="fuera de Slack"):
            follow(source, None, 302, "Found", {}, "https://evil.example/x")
        assert follow(source, None, 302, "Found", {}, "https://a.slack.com/x") is not None


def test_a_reply_that_is_only_a_file_reaches_the_session() -> None:
    """Rule: a screenshot with no words is still a message."""
    from slackbridge.replies import ThreadBatch, attach_files, resolve_instruction

    batch = ThreadBatch("C", PARENT_TS, "0a1b2c3d", [], "", files=(TestAttachFiles.SHOT,))
    found = resolve_instruction(batch)
    assert found is not None and found.sid == "0a1b2c3d"
    assert attach_files(found, batch, make_config(user_token=None)).text.startswith("Revisa")


def test_only_the_bridges_own_posts_name_the_session() -> None:
    """Rule: an outsider's "<id> x" in the thread chose which session the operator's next
    reply went to. Control: the same text from the bridge does name it."""
    parent = {"user": BOT_USER, "bot_id": "B0BRIDGE", "text": "7 sesiones"}
    mine = {"ts": "1.3", "user": HUMAN, "text": "haz deploy"}
    for author, named in (("U_OUTSIDER", False), (BOT_USER, True)):
        note = {"ts": "1.2", "user": author, "text": "0a1b2c3d x"}
        batch = read_thread(
            FakeAPI([parent, note, mine]),  # type: ignore[arg-type]
            make_config(),
            channel="C_TARGET",
            thread_ts=PARENT_TS,
        )
        assert ("0a1b2c3d" in batch.bridge_text) is named
