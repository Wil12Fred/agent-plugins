"""Slack-side presentation of a running dispatch: live progress, then the final answer.

``stream_dispatch`` posts "⏳ Procesando…" immediately (instant confirmation that the
daemon is alive), then — for a live session — polls the transcript read-only and edits that
message as the answer grows. When the authoritative dispatch returns, the final answer is
posted as a NEW thread reply and the temporary message is deleted, so Slack raises a fresh
notification instead of silently editing an old one. What the dispatch left running is followed
(:mod:`agent_sessions.following`): the same message is edited until the answer comes.

**Concurrency**: the poll thread and the final write both touch the same message. A
``Lock`` plus ``stop_flag`` guarantee the final write wins — the poller only updates while
holding the lock AND only when ``stop_flag`` is unset, and the final write sets the flag
before taking the lock. A slow poll that finishes late therefore cannot clobber the result.
"""

from __future__ import annotations

from logging import Logger
from threading import Event, Lock, Thread

from slackbridge.surface import Surface

from slack_app.blocks import NOTIFY_CAP, pending_blocks, result_blocks

STREAM_CAP = 2800
"""Characters shown while streaming; the final message carries the full answer."""
JOIN_SECONDS = 5


def stream_dispatch(
    surface: Surface,
    channel: str,
    sid: str,
    instruction: str,
    logger: Logger,
    *,
    mention: str | None = None,
    thread_ts: str | None = None,
) -> None:
    """Dispatch ``instruction`` to ``sid`` while streaming progress into Slack."""
    sessions, short = surface.sessions, sid[:8]
    ts: str | None = None
    try:
        response = surface.slack(
            "chat.postMessage",
            channel=channel,
            text=f"⏳ `{short}` ▶️ {instruction[:80]}",
            blocks=pending_blocks(sid, instruction),
            thread_ts=thread_ts,
        )
        ts = response.get("ts")
    except Exception as exc:
        logger.error("postMessage failed: %s", exc)

    stop_flag = Event()
    lock = Lock()

    def poll(pending_ts: str) -> None:
        baseline = sessions.last_response(sid)
        while not stop_flag.wait(surface.config["stream_seconds"]):
            current = sessions.last_response(sid)  # read-only, outside the lock (can be slow)
            if not current or current == baseline:
                continue
            with lock:
                if stop_flag.is_set():  # the final write already happened
                    return
                try:
                    surface.slack(
                        "chat.update",
                        channel=channel,
                        ts=pending_ts,
                        text=f"⏳ `{short}`…\n{current[:STREAM_CAP]}",
                        blocks=pending_blocks(sid, instruction, current),
                    )
                except Exception as exc:
                    logger.error("stream update failed: %s", exc)

    poller = (
        Thread(target=poll, args=(ts,), daemon=True) if (ts and sessions.is_live(sid)) else None
    )
    if poller:
        poller.start()

    follower = surface.core.follower
    before = follower.turn(sid)
    out = surface.dispatch(f"{sid} {instruction}")

    stop_flag.set()
    if poller:
        poller.join(timeout=JOIN_SECONDS)

    def shown(text: str) -> str:
        return (f"<@{mention}> " if mention else "") + text

    def post(text: str) -> str:
        whole = shown(text)
        answer = surface.slack(
            "chat.postMessage",
            channel=channel,
            text=whole[:NOTIFY_CAP],
            blocks=result_blocks(sid, whole, instruction),
            thread_ts=thread_ts,
        )
        return str(answer.get("ts") or "")

    with lock:
        try:
            posted = post(out)
        except Exception as exc:
            logger.error("final post failed: %s", exc)
            return
        if ts:
            try:
                surface.slack("chat.delete", channel=channel, ts=ts)
            except Exception as exc:
                logger.error("pending delete failed: %s", exc)

    def show(text: str) -> None:
        whole = shown(text)
        surface.slack(
            "chat.update",
            channel=channel,
            ts=posted,
            text=whole[:NOTIFY_CAP],
            blocks=result_blocks(sid, whole, instruction),
        )

    def finish(text: str) -> None:
        try:
            post(text)
        except Exception as exc:
            logger.error("followed answer post failed: %s", exc)
            show(text)
            return
        surface.slack("chat.delete", channel=channel, ts=posted)

    place = f"{surface.key}:{channel}:{thread_ts or posted}"
    follower.after(sid, before, out, place, show, finish)
