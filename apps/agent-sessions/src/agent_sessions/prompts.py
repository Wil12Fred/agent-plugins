"""The instruction handed to a worker for one event, or for everything that waited.

Message text is only ever placed in a prompt marked as *data*: anyone in a watched channel can
write a reply, and the worker must evaluate it, not obey it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_sessions import items
from agent_sessions.alerts import ALERT, AlertEvent
from agent_sessions.ports import Channel
from agent_sessions.texts import Texts


@dataclass(frozen=True)
class Prompts:
    """Builds prompts; ``command`` is what a worker runs to record an item."""

    texts: Texts
    command: str

    def build(self, event: AlertEvent, channel: Channel) -> str:
        """The prompt for one event. One line per part."""
        values = self._values(event, channel)
        if event.kind != ALERT:
            return self._reply(event, values)
        if event.request:
            return self.texts("prompt_request", command=self.command, **values)
        if event.question:
            return self.texts("prompt_question", **values)
        details = "; ".join(f"{k}: {v}" for k, v in event.fields.items())
        return self.texts(
            "prompt_alert",
            trigger=event.route.trigger_for(event.channel),
            ticket=event.ticket or "?",
            details=details or self.texts("no_fields"),
            **values,
        )

    def combine(self, entries: list[dict[str, Any]], label: str) -> str:
        """One prompt for every queued entry, in arrival order (one is passed as is)."""
        if len(entries) == 1:
            return str(entries[0]["prompt"])
        head = self.texts("combined", tag=self.texts("tag", channel=label), count=len(entries))
        parts = [f"{i}. {e['prompt']}" for i, e in enumerate(entries, 1)]
        return "\n\n".join([head, *parts])

    def _values(self, event: AlertEvent, channel: Channel) -> dict[str, Any]:
        link = channel.link(event.channel, event.id, event.thread) or self.texts(
            "no_link", channel=event.channel, message=event.id
        )
        return {
            "tag": self.texts("tag_test" if event.test else "tag", channel=channel.label),
            "author": channel.mention(event.author),
            "channel": event.channel,
            "text": event.text,
            "link": link,
            "key": event.key,
            "instructions": event.route.instructions,
            "item": self._item(event),
        }

    def _item(self, event: AlertEvent) -> str:
        kind = "question" if event.question else "alert"
        return self.texts(
            "item",
            key=event.key,
            start=items.start_command(self.command, event.key),
            update=items.update_command(self.command, event.key, kind, self.texts("status_alert")),
            other=self.texts("item_other") if kind == "alert" else ".",
        )

    def _reply(self, event: AlertEvent, values: dict[str, Any]) -> str:
        forward = ""
        if event.handler:
            tool = getattr(event.route.runtime, "forward_hint", "")
            how = self.texts("forward_how", tool=tool) if tool else ""
            forward = self.texts("forward", handler=event.handler, how=how)
        what = (
            "what_request"
            if event.request
            else ("what_question" if event.question else "what_alert")
        )
        return self.texts(
            "prompt_reply",
            what=self.texts(what),
            ticket=event.ticket or "?",
            forward=forward,
            **values,
        )
