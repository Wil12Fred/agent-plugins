"""The auto-dispatch listener: every message in the control channel becomes an action.

* **thread reply** -> dispatch to the session that thread is about
  (:mod:`slackbridge.replies` resolves which one), then post the answer in the thread;
* **top-level message** -> open a NEW live Claude session with that message as the prompt
  and answer in its thread, so the conversation can continue from there.

Before any guard, a message from a channel an **alert route** claims (``routes.toml``, or
``SLACK_ALERTS_CHANNEL_ID``) is handed to :mod:`slackbridge.alerts` and goes no further.
Only an item for the route's worker, or a reply in an item's thread, is routed, and the
bridge never writes there. Everything else is dropped silently — **the control channel
included**: once a route claims it, the route owns it, and no message there opens a new
session (a route with ``from`` is how the operator's own requests reach the worker). Edits and
redeliveries are skipped; on that path only the bridge's own bot user is dropped, not every
``bot_id`` (see :func:`slackbridge.alerts.is_own_post`).

Guards, in the order they run — each one exists because of a real failure:

1. wrong channel -> ignore (the app receives every message in the workspace);
2. ``subtype`` set -> ignore edits/joins/system messages (``file_share`` and
   ``thread_broadcast`` are still a person writing and pass);
3. ``bot_id``/``app_id`` set -> ignore. **Config-independent on purpose**: it holds even
   when the allowlist env vars are empty in this process, where ``is_allowed`` fails open.
   Without it the bridge ingests its own completion notice and every answer spawns a new
   session (the reply loop);
4. not allowlisted -> ignore;
5. already-seen ``ts`` -> ignore. Slack redelivers events; the bounded ``OrderedDict``
   keeps the dedup set from growing without limit in a long-lived listener.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from logging import Logger
from typing import Any

from slack_bolt import App
from slack_sdk import WebClient

from slackbridge import alerts, sessions
from slackbridge.access import is_allowed, is_bridge_post, is_user_token_instruction
from slackbridge.api import SlackAPI
from slackbridge.blocks import NOTIFY_CAP, result_blocks
from slackbridge.config import SlackConfig
from slackbridge.replies import attach_files, read_thread, resolve_instruction
from slackbridge.ui import open_new_codex_session, open_new_session, wants_codex

DEDUP_MAX = 2000
WORKING_TAG = "🛠 Trabajando · "
"""Prepended to a parent message while its thread is being worked on."""

_processed: OrderedDict[str, None] = OrderedDict()
_lock = threading.Lock()


def _seen(ts: str) -> bool:
    """True when ``ts`` was already handled; otherwise records it (evicting the oldest)."""
    with _lock:
        if ts in _processed:
            return True
        _processed[ts] = None
        if len(_processed) > DEDUP_MAX:
            _processed.popitem(last=False)
        return False


def _session_thread(
    event: dict[str, Any], config: SlackConfig, client: WebClient | None = None
) -> bool:
    """True for replies to a SlackBridge-owned session listing/result thread.

    Alert routes may also claim the control channel. A reply to a bridge-authored
    session card must nevertheless go through the normal session dispatcher; otherwise
    it is swallowed by the alert worker before Codex/Claude resolution runs.
    """
    if not event.get("thread_ts") or not config.bot_user_id:
        return False
    if event.get("parent_user_id") == config.bot_user_id:
        return True
    # Slack's Socket Mode payloads are not consistent about including
    # parent_user_id. Resolve the parent before alert routing gets a chance to
    # swallow a reply to one of our session cards.
    if event.get("parent_user_id") is not None or client is None:
        return False
    try:
        response = client.conversations_replies(
            channel=event["channel"], ts=event["thread_ts"], limit=1
        )
        parent = (response.get("messages") or [None])[0]
        return bool(parent and parent.get("user") == config.bot_user_id)
    except Exception:
        return False


def _mark_working(
    client: WebClient, channel: str, parent_ts: str, logger: Logger, config: SlackConfig
) -> None:
    """Prefix the bridge's own parent message with 🛠, so the active thread is obvious."""
    try:
        replies = client.conversations_replies(channel=channel, ts=parent_ts, limit=1)
        parent = (replies.get("messages") or [None])[0]
        if not parent:
            return
        if config.bot_user_id and parent.get("user") != config.bot_user_id:
            return  # only ever edit our own messages
        blocks = parent.get("blocks") or []
        if not blocks:
            return
        head = blocks[0]
        node = head.get("text") if head.get("type") in ("header", "section") else None
        if not node or not isinstance(node.get("text"), str):
            return
        if "Trabajando" in node["text"]:
            return
        node["text"] = WORKING_TAG + node["text"]
        client.chat_update(channel=channel, ts=parent_ts, blocks=blocks, text="Trabajando")
    except Exception as exc:
        logger.error("mark working failed: %s", exc)


def _dispatch_thread(
    client: WebClient,
    config: SlackConfig,
    channel: str,
    thread_ts: str,
    logger: Logger,
    reply_ts: str | None = None,
) -> None:
    """Send the reply that arrived (only it) to the thread's session; answer in the thread."""
    api = SlackAPI(config.require_bot_token())
    try:
        batch = read_thread(api, config, channel=channel, thread_ts=thread_ts, only_ts=reply_ts)
        instruction = resolve_instruction(batch)
    except Exception as exc:
        logger.error("thread read failed: %s", exc)
        return
    if instruction is None:
        return
    instruction = attach_files(instruction, batch, config)

    if instruction.text:
        api.post(channel, f"{instruction.sid}\n\nEnviado; procesando...", thread_ts=thread_ts)
    out = sessions.dispatch(f"{instruction.sid} {instruction.text}".strip())
    body = f"{instruction.sid[:8]} {config.mention()}{out}"
    try:
        api.post(
            channel,
            body[:NOTIFY_CAP],
            thread_ts=thread_ts,
            blocks=result_blocks(instruction.sid, body),
        )
    except Exception as exc:
        logger.error("thread answer post failed: %s", exc)


def callback(event: dict[str, Any], client: WebClient, logger: Logger, config: SlackConfig) -> None:
    """Handle one ``message`` event. See the module docstring for the guard order."""
    if event.get("channel") in config.watched_channels() and not _session_thread(
        event, config, client
    ):
        # A channel a route claims belongs to that route, the control channel included:
        # what is not an item for its worker is chatter, and never opens a session here.
        alerts.handle(event, config, logger, client=client, seen=_seen)
        return
    if config.channel_id and event.get("channel") != config.channel_id:
        return
    if event.get("subtype") not in (None, "", *alerts.PERSON_SUBTYPES):
        # A reply with a screenshot arrives as `file_share`: still a person writing. Dropping
        # every subtype silently lost it (2026-12-02); the alerts path
        # had already learned this on 2026-11-27.
        return
    if is_bridge_post(event) and not (
        # The human's own user-token post, in a thread this bridge started (testable from
        # a script). Everything else carrying bot_id/app_id stays dropped.
        is_user_token_instruction(config, event) and _session_thread(event, config, client)
    ):
        return
    if not is_allowed(config, event.get("user")):
        return
    ts = event.get("ts", "")
    if not ts or _seen(ts):
        return

    channel = event.get("channel", "")
    thread_ts = event.get("thread_ts", "")
    user = event.get("user", "")

    if thread_ts:
        logger.info("thread reply in %s thread=%s -> dispatching", channel, thread_ts)
        threading.Thread(
            target=_mark_working, args=(client, channel, thread_ts, logger, config), daemon=True
        ).start()
        threading.Thread(
            target=_dispatch_thread,
            args=(client, config, channel, thread_ts, logger, ts),
            daemon=True,
        ).start()
        return

    prompt = (event.get("text") or "").strip()
    if not prompt:
        return
    codex_prompt = wants_codex(prompt)
    if codex_prompt is not None:
        logger.info("top-level message in %s ts=%s -> new Codex session", channel, ts)
        threading.Thread(
            target=open_new_codex_session,
            args=(client, channel, ts, codex_prompt, user, logger),
            kwargs={"cwd": str(config.new_session_cwd)},
            daemon=True,
        ).start()
        return

    logger.info("top-level message in %s ts=%s -> new Claude session", channel, ts)
    threading.Thread(
        target=open_new_session,
        args=(client, channel, ts, prompt, user, logger),
        kwargs={"cwd": str(config.new_session_cwd), "terminal": config.new_session_terminal},
        daemon=True,
    ).start()


def register(app: App, config: SlackConfig) -> None:
    """Subscribe to ``message`` events; the callback scopes itself to the control channel."""

    def handler(event: dict[str, Any], client: WebClient, logger: Logger) -> None:
        callback(event, client, logger, config)

    app.event("message")(handler)
