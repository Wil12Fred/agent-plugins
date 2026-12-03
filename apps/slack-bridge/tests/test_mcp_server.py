from __future__ import annotations

import pytest

from slackbridge.mcp_server import _editable_reply, _thread_parent


class FakeSlack:
    def __init__(self, messages: list[dict[str, str]]) -> None:
        self.messages = messages

    def replies(self, _channel: str, _ts: str, *, limit: int) -> list[dict[str, str]]:
        return self.messages[:limit]


def test_reply_requires_a_top_level_parent() -> None:
    with pytest.raises(ValueError, match="top-level thread parent"):
        _thread_parent(FakeSlack([{"ts": "1.2", "thread_ts": "1.1"}]), "C1", "1.2")  # type: ignore[arg-type]


def test_edit_rejects_the_parent_message() -> None:
    with pytest.raises(ValueError, match="only thread replies"):
        _editable_reply(FakeSlack([{"ts": "1.1", "user": "U1"}]), "C1", "1.1", "U1")  # type: ignore[arg-type]


def test_edit_rejects_someone_elses_reply() -> None:
    with pytest.raises(ValueError, match="not posted by this account"):
        _editable_reply(
            FakeSlack([{"ts": "1.2", "thread_ts": "1.1", "user": "U2"}]),
            "C1",
            "1.2",
            "U1",
        )  # type: ignore[arg-type]
