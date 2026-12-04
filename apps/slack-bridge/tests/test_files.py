"""A thread's files: fetched only from Slack, and always named."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.request import Request

import pytest
from agent_sessions import threads
from agent_sessions.texts import Texts
from agent_sessions.threads import Instruction
from conftest import PARENT_TS, make_config, reply

from slackbridge import files, inbound
from slackbridge.config import SlackConfig

SHOT = {"id": "F1", "name": "Screenshot 1.jpg", "url_private_download": "https://files.slack.com/x"}


def attach(
    raw: list[dict[str, Any]], config: SlackConfig, get: Any, text: str = "modal"
) -> Instruction:
    message = files.fetched(inbound.message(reply(text, files=raw), "U0BOT"), config, get)
    found = Instruction("0a1b2c3d", text)
    if not threads.wants_files(found, [text] if text else [], message.attachments):
        return found
    return threads.attach(found, message.attachments, Texts(), "Slack")


def never(*_: Any) -> bytes:
    raise AssertionError("the token left Slack")


@pytest.fixture
def config(tmp_path: Path) -> SlackConfig:
    return make_config(SLACK_ATTACHMENTS_DIR=str(tmp_path / "saved"))


class TestAttachFiles:
    def test_the_screenshot_is_saved_and_its_path_named(
        self, config: SlackConfig, tmp_path: Path
    ) -> None:
        fetched: list[tuple[str, str]] = []

        def get(url: str, token: str, limit: int) -> bytes:
            fetched.append((url, token))
            return b"\xff\xd8\xffJPEG"

        out = attach([SHOT], config, get)
        [saved] = tmp_path.rglob("F1-Screenshot_1.jpg")
        assert saved.read_bytes() == b"\xff\xd8\xffJPEG" and saved.parent.name.endswith(PARENT_TS)
        assert str(saved) in out.text and out.text.startswith("modal")
        assert "Adjuntos de Slack" in out.text
        assert fetched == [("https://files.slack.com/x", "xoxp-test-token")]
        attach([SHOT], config, never)  # already there: not fetched again

    def test_without_a_user_token_the_file_is_named_as_missing(self) -> None:
        out = attach([SHOT], make_config(SLACK_TOKEN=None), never)
        assert "Screenshot_1.jpg (no descargado: falta SLACK_TOKEN con files:read)" in out.text

    def test_a_login_page_is_not_saved_as_the_image(
        self, config: SlackConfig, tmp_path: Path
    ) -> None:
        out = attach([SHOT], config, lambda *_: b"<!DOCTYPE html><html>login")
        assert "página de login" in out.text and not list(tmp_path.rglob("*.jpg"))

    def test_a_failed_download_is_named_with_its_cause(self, config: SlackConfig) -> None:
        def get(*_: Any) -> bytes:
            raise OSError("HTTP Error 404")

        assert "(no descargado: HTTP Error 404)" in attach([SHOT], config, get).text

    def test_no_files_leaves_the_instruction_alone(self, config: SlackConfig) -> None:
        assert attach([], config, never) == Instruction("0a1b2c3d", "modal")

    def test_a_reply_that_is_only_a_file_reaches_the_session(self, config: SlackConfig) -> None:
        """Rule: a screenshot with no words is still a message."""
        assert attach([SHOT], config, lambda *_: b"x", text="").text.startswith("Revisa")


class TestTheTokenStaysOnSlack:
    """Rule: ``url_private`` of an external file is any URL its author chose, and urllib
    repeats ``Authorization`` across redirects; the operator's token went to both."""

    @pytest.mark.parametrize(
        "change",
        [
            {"mode": "external"},
            {"url_private_download": "https://evil.example/x"},
            {"url_private_download": "http://files.slack.com/x"},
            {"url_private_download": "https://evilslack.com/x"},
            {"url_private_download": "https://files.slack.com.evil.example/x"},
            {"url_private_download": "https://evil.example/@files.slack.com"},
        ],
    )
    def test_an_external_file_is_never_fetched(
        self, config: SlackConfig, change: dict[str, str]
    ) -> None:
        assert "enlace externo" in attach([{**SHOT, **change}], config, never).text

    def test_a_redirect_out_of_slack_is_refused(self) -> None:
        source = Request("https://files.slack.com/x", headers={"Authorization": "Bearer t"})
        follow = files.SlackOnlyRedirects().redirect_request
        with pytest.raises(ValueError, match="fuera de Slack"):
            follow(source, None, 302, "Found", {}, "https://evil.example/x")
        assert follow(source, None, 302, "Found", {}, "https://a.slack.com/x") is not None

    def test_a_file_above_the_limit_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import contextlib
        import io

        class Opener:
            def open(self, *_: Any, **__: Any) -> Any:
                return contextlib.closing(io.BytesIO(b"x" * 2_000_001))

        monkeypatch.setattr(files.urllib.request, "build_opener", lambda *_: Opener())
        with pytest.raises(ValueError, match="pesa más de 2 MB"):
            files.download("https://files.slack.com/x", "t", 2_000_000)
        assert len(files.download("https://files.slack.com/x", "t", 3_000_000)) == 2_000_001


def test_attachments_stay_where_they_were(tmp_path: Path) -> None:
    """Rule: the old place, and a relative XDG value is ignored, not a folder under the cwd."""
    cache = {"XDG_CACHE_HOME": str(tmp_path)}
    saved = make_config(**cache)["attachments_dir"]
    assert saved == tmp_path / "slackbridge/attachments"
    assert make_config(XDG_CACHE_HOME="x")["attachments_dir"].is_absolute()
