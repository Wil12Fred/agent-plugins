"""Emptying the control channel: the order, and what is reported."""

from __future__ import annotations

from typing import Any

from slackbridge import purge


class FakeAPI:
    """Minimal stand-in for :class:`slackbridge.api.SlackAPI`."""

    def __init__(self, messages: list[dict[str, Any]], replies: dict[str, list[dict[str, Any]]]):
        self._messages = messages
        self._replies = replies
        self.deleted: list[str] = []

    def iter_history(self, channel: str) -> list[dict[str, Any]]:
        return self._messages

    def replies(self, channel: str, ts: str, limit: int = 200) -> list[dict[str, Any]]:
        return self._replies.get(ts, [])

    def delete(self, channel: str, ts: str) -> bool:
        self.deleted.append(ts)
        return True


class TestChannelPurge:
    def test_thread_replies_are_collected_before_their_parent(self) -> None:
        api = FakeAPI(
            messages=[{"ts": "100.0", "reply_count": 2}, {"ts": "90.0"}],
            replies={"100.0": [{"ts": "100.0"}, {"ts": "101.0"}, {"ts": "102.0"}]},
        )
        order = purge.collect_timestamps(api, "C1")  # type: ignore[arg-type]
        assert order == ["101.0", "102.0", "100.0", "90.0"]

    def test_purge_reports_what_it_deleted(self) -> None:
        api = FakeAPI(messages=[], replies={})
        result = purge.purge("C1", ["1", "2"], [api], pause=0)  # type: ignore[list-item]
        assert result == {"total": 2, "deleted": 2, "failed": []}
        assert api.deleted == ["1", "2"]
