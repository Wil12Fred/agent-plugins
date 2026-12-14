"""``slack-bridge replies`` and ``slack-bridge channel``: one-shot work in the control channel."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated, Any

import typer
from agent_sessions import access, threads
from agent_sessions.ports import Attachment, Message
from agent_sessions.sessions import Sessions
from opscore.errors import NotFoundError
from opscore.guard import Consequence
from opscore.output import get_output

from slackbridge import cli_common, purge
from slackbridge.api import SlackAPI
from slackbridge.channel import SlackChannel
from slackbridge.cli_common import AppOption, ChannelOption, ConfirmOption, DryRunOption, permitted

replies_app = typer.Typer(
    name="replies",
    help="Slack thread replies: read them, or dispatch them to a session.",
    no_args_is_help=True,
)
channel_app = typer.Typer(name="channel", help="Control-channel maintenance.", no_args_is_help=True)
TsOption = Annotated[
    str | None, typer.Option("--ts", help="Parent message ts (default: newest thread).")
]
LimitOption = Annotated[int, typer.Option("--limit", help="Max replies to fetch.")]


@dataclass(frozen=True)
class Batch:
    """The instructions of one thread, plus where to answer."""

    channel: str
    thread_ts: str | None = None
    thread: Message | None = None
    texts: tuple[str, ...] = ()
    files: tuple[Attachment, ...] = ()

    @property
    def parent(self) -> str:
        return self.thread.parent.text if self.thread and self.thread.parent else ""


@dataclass(frozen=True)
class Reader:
    """Reads a thread as the listener would, for the one-shot commands."""

    sessions: Sessions
    slack: SlackChannel

    @property
    def allowed(self) -> frozenset[str]:
        return self.sessions.settings.allowed(self.slack.key)

    def read(self, api: SlackAPI, channel: str, thread_ts: str | None, limit: int) -> Batch:
        """That thread; without one, the newest with instructions in it, falling back to the
        newest top-level instruction."""
        if thread_ts:
            return self._batch(channel, thread_ts, api.replies(channel, thread_ts, limit=limit))
        tops = api.history(channel, limit=max(limit, 10))
        for parent in tops:
            ts = parent.get("thread_ts") or parent.get("ts")
            if not ts or not (parent.get("reply_count") or parent.get("thread_ts")):
                continue
            messages = api.replies(channel, ts, limit=limit)
            if self._texts(channel, messages[1:], owned=False):
                return self._batch(channel, ts, messages)
        for parent in tops:
            found = self._texts(channel, [parent], owned=False)
            if found:
                return Batch(channel, parent.get("ts"), texts=tuple(found[:1]))
        return Batch(channel)

    def resolve(self, batch: Batch) -> threads.Instruction | None:
        hint = threads.hint(batch.thread, self.allowed) if batch.thread else ""
        return threads.resolve(
            batch.texts, hint, self.sessions.find_token, has_files=bool(batch.files)
        )

    def attach(self, found: threads.Instruction, batch: Batch) -> threads.Instruction:
        if not threads.wants_files(found, batch.texts, batch.files) or batch.thread is None:
            return found
        fetched = self.slack.fetch(replace(batch.thread, attachments=batch.files))
        texts = self.sessions.settings.texts
        return threads.attach(found, fetched.attachments, texts, self.slack.label)

    def _messages(self, channel: str, raw: list[dict[str, Any]]) -> list[Message]:
        # An email's file is never an instruction: only what the message itself says.
        return [replace(self.slack.message(r, channel), text=str(r.get("text") or "")) for r in raw]

    def _texts(self, channel: str, raw: list[dict[str, Any]], *, owned: bool) -> list[str]:
        found = self._messages(channel, raw)
        return access.instruction_texts(found, self.allowed, self.sessions.find_token, owned=owned)

    def _batch(self, channel: str, thread_ts: str, messages: list[dict[str, Any]]) -> Batch:
        thread = self.slack.with_thread(Message(channel, thread_ts, thread_ts, "", ""), messages)
        owned, find = bool(thread.thread_owned), self.sessions.find_token
        return Batch(
            channel,
            thread_ts,
            thread,
            tuple(self._texts(channel, messages[1:], owned=owned)),
            tuple(
                file
                for m in self._messages(channel, messages[1:])
                if access.is_instruction(m, self.allowed, find, owned=owned)
                for file in m.attachments
            ),
        )


def _reader(app: str | None) -> Reader:
    slack = cli_common.chosen(app)
    found = cli_common.sessions()
    return Reader(replace(found, settings=found.settings.with_channels([slack])), slack)


@replies_app.command("read")
def read_replies(
    channel: ChannelOption = None,
    ts: TsOption = None,
    limit: LimitOption = 50,
    app: AppOption = None,
) -> None:
    """Show the human replies in a Slack thread, and which session they resolve to.

    Read-only: nothing is dispatched and nothing is posted. Use it to see what
    ``replies process`` would do.
    """
    reader = _reader(app)
    target = cli_common.require_channel(reader.sessions.settings, channel, reader.slack)
    batch = reader.read(reader.slack.api, target, ts, limit)
    instruction = reader.resolve(batch)
    get_output().result(
        {
            "channel": batch.channel,
            "thread_ts": batch.thread_ts,
            "parent": _shown_parent(reader, batch)[:200],
            "replies": list(batch.texts),
            "resolved_session": instruction.sid if instruction else None,
            "resolved_instruction": instruction.text if instruction else None,
        }
    )


def _shown_parent(reader: Reader, batch: Batch) -> str:
    """The opening counts only when it may name the session
    (:func:`agent_sessions.threads.hint`)."""
    if batch.thread is None or not batch.parent:
        return ""
    return (
        batch.parent if threads.hint(batch.thread, reader.allowed).startswith(batch.parent) else ""
    )


@replies_app.command("process")
def process_replies(
    channel: ChannelOption = None,
    ts: TsOption = None,
    limit: LimitOption = 50,
    app: AppOption = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Dispatch a thread's replies to their session and post the answer back in the thread.

    This is the one-shot form of what ``serve`` does continuously. The session is taken
    from the parent message (the bridge writes the id at the start of everything it posts);
    failing that, from the first reply whose first token is a session id.
    """
    reader = _reader(app)
    sessions, api = reader.sessions, reader.slack.api
    target = cli_common.require_channel(sessions.settings, channel, reader.slack)
    batch = reader.read(api, target, ts, limit)
    instruction = reader.resolve(batch)
    if instruction is None or not batch.thread_ts:
        get_output().result({"channel": batch.channel, "dispatched": False, "reason": "no replies"})
        return
    if not dry_run:
        instruction = reader.attach(instruction, batch)
    if not permitted(
        Consequence.EXTERNAL,
        f"dispatch {len(batch.texts)} Slack reply(ies) and post the answer",
        f"session {instruction.sid} in {batch.channel}",
        {
            "channel": batch.channel,
            "thread_ts": batch.thread_ts,
            "session": instruction.sid,
            "instruction": instruction.text,
            "dry_run": True,
        },
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    if not sessions.owner(instruction.sid):
        message = sessions.texts("not_found", sid=instruction.sid)
        api.post(batch.channel, message, thread_ts=batch.thread_ts)
        raise NotFoundError(message)
    out = sessions.dispatch(f"{instruction.sid} {instruction.text}".strip(), audience="Slack")
    body = f"{instruction.sid[:8]} {cli_common.mention(sessions.settings, reader.slack)}{out}"
    posted = api.post(
        batch.channel,
        body[:2900],
        thread_ts=batch.thread_ts,
        blocks=reader.slack.rendered(instruction.sid, body)[1],
    )
    get_output().result(
        {
            "session": instruction.sid,
            "thread_ts": batch.thread_ts,
            "posted_ts": posted,
            "response": out,
        }
    )


@channel_app.command("clean")
def clean(
    channel: ChannelOption = None,
    app: AppOption = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Delete every message and thread reply in the control channel.

    DESTRUCTIVE and irreversible; only meant for the private test channel that fills up
    with bridge output. Thread replies are removed before their parents (a deleted parent
    orphans its replies), and each message is attempted with the bot identity and then the
    user identity, because Slack only lets an identity delete what it authored.
    """
    slack = cli_common.chosen(app)
    cfg = slack.config
    target = cli_common.require_channel(cli_common.settings(), channel, slack)
    api = SlackAPI.bot(cfg)
    timestamps = purge.collect_timestamps(api, target)
    if not permitted(
        Consequence.EXTERNAL,
        f"delete {len(timestamps)} Slack messages",
        target,
        {"channel": target, "messages": len(timestamps), "deleted": 0},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    clients = [api, *([SlackAPI.user(cfg)] if cfg.user_token else [])]
    result = purge.purge(target, timestamps, clients, pause=cfg["delete_pause"])
    get_output().result({"channel": target, **result})
