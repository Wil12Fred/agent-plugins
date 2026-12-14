"""How the bridge finds the package that draws its Slack app, and what it does without one."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import CONTROL, SID, Bridge, FakeSlack
from opscore.errors import ConfigError

from slackbridge import apps
from slackbridge.bolt_app import build_app


def point(name: str, app: Any = None) -> Any:
    def load() -> Any:
        if isinstance(app, Exception):
            raise app
        return app

    return SimpleNamespace(name=name, load=load)


GOOD = SimpleNamespace(
    key="one", commands={}, home=False, register=lambda *_: None, answer=lambda *_: []
)


def test_the_only_one_installed_is_used_and_a_choice_is_never_made_for_the_operator() -> None:
    """Rule: a bridge that started without its buttons would look like a broken app."""
    assert apps.find("", lambda: [point("one", GOOD)]) is GOOD
    with pytest.raises(ConfigError, match="no Slack app is installed") as caught:
        apps.find("", lambda: [])
    assert "SLACK_SURFACE" in str(caught.value.detail)
    both = [point("one", GOOD), point("two", GOOD)]
    with pytest.raises(ConfigError, match="several") as caught:
        apps.find("", lambda: both)
    assert "one, two" in str(caught.value.detail)
    assert apps.find("two", lambda: both) is GOOD  # control: named


@pytest.mark.parametrize(
    ("app", "said"),
    [(ImportError("no module"), "does not load: no module"), (SimpleNamespace(key="x"), "lacks")],
)
def test_one_that_cannot_be_used_is_an_error_that_says_why(app: Any, said: str) -> None:
    with pytest.raises(ConfigError, match=said):
        apps.find("", lambda: [point("bad", app)])
    with pytest.raises(ConfigError, match="'typo' is not installed"):
        apps.find("typo", lambda: [point("one", GOOD)])


def test_an_app_with_no_face_takes_messages_and_answers_in_text(
    tmp_path: Path, slack: FakeSlack
) -> None:
    """Rule: the answer still opens with its session's id, which is how a reply finds it."""
    bridge = Bridge(tmp_path, slack, env={"SLACK_SURFACE": apps.NONE})
    assert len(build_app(bridge.channel, lambda message: None)._listeners) == 1
    bridge.channel.post(CONTROL, "x" * 400, session=SID, preview="corto")
    [sent] = slack.posts
    assert "blocks" not in sent and sent["text"] == f"`{SID[:8]}` " + "x" * 400
    bridge.channel.edit(CONTROL, "1.1", "otra", session=SID)
    assert slack.of("chat.update")[0]["text"] == f"`{SID[:8]}` otra"
