"""This package as the bridge finds it."""

from __future__ import annotations

from conftest import CONTROL, SID, Bridge
from slackbridge import apps

from slack_app.app import APP


def test_the_bridge_finds_it_by_its_entry_point_and_draws_its_answers_with_it(
    bridge: Bridge,
) -> None:
    """Rule: the bridge names no app; being installed is what puts the buttons there."""
    assert apps.find("slack-app") is APP
    bridge.channel.post(CONTROL, "listo", session=SID)
    [sent] = bridge.slack.posts
    buttons = [e["action_id"] for e in sent["blocks"][-1]["elements"]]
    assert buttons == ["sess_continue", "sess_close", "sess_compact"]
