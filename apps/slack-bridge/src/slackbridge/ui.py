"""Slack-side presentation of a running dispatch: live progress, then the final answer.

``stream_dispatch`` posts "⏳ Procesando…" immediately (instant confirmation that the
daemon is alive), then — for a live session — polls the transcript read-only and edits that
message as the answer grows. When the authoritative dispatch returns, the final answer is
posted as a NEW thread reply and the temporary message is deleted, so Slack raises a fresh
notification instead of silently editing an old one.

**Concurrency**: the poll thread and the final write both touch the same message. A
``Lock`` plus ``stop_flag`` guarantee the final write wins — the poller only updates while
holding the lock AND only when ``stop_flag`` is unset, and the final write sets the flag
before taking the lock. A slow poll that finishes late therefore cannot clobber the result.
"""

from __future__ import annotations

import time
from logging import Logger
from pathlib import Path
from threading import Event, Lock, Thread

from slack_sdk import WebClient

from slackbridge import sessions
from slackbridge.blocks import NOTIFY_CAP, pending_blocks, result_blocks
from slackbridge.engines import Engine

POLL_SECONDS = 3
STREAM_CAP = 2800
"""Characters shown while streaming; the final message carries the full answer."""
JOIN_SECONDS = 5
NEW_SESSION_WAIT = 240
STABLE_POLLS = 2
"""Consecutive unchanged polls before a new session's first answer counts as complete."""


def stream_dispatch(
    client: WebClient,
    channel: str,
    sid: str,
    instruction: str,
    logger: Logger,
    *,
    mention: str | None = None,
    thread_ts: str | None = None,
) -> None:
    """Dispatch ``instruction`` to ``sid`` while streaming progress into Slack."""
    short = sid[:8]
    ts: str | None = None
    try:
        response = client.chat_postMessage(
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
        while not stop_flag.wait(POLL_SECONDS):
            current = sessions.last_response(sid)  # read-only, outside the lock (can be slow)
            if not current or current == baseline:
                continue
            with lock:
                if stop_flag.is_set():  # the final write already happened
                    return
                try:
                    client.chat_update(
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

    out = sessions.dispatch(f"{sid} {instruction}")

    stop_flag.set()
    if poller:
        poller.join(timeout=JOIN_SECONDS)

    final_text = (f"<@{mention}> " if mention else "") + out
    with lock:
        try:
            client.chat_postMessage(
                channel=channel,
                text=final_text[:NOTIFY_CAP],
                blocks=result_blocks(sid, final_text, instruction),
                thread_ts=thread_ts,
            )
        except Exception as exc:
            logger.error("final post failed: %s", exc)
            return
        if ts:
            try:
                client.chat_delete(channel=channel, ts=ts)
            except Exception as exc:
                logger.error("pending delete failed: %s", exc)


def open_new_session(
    client: WebClient,
    channel: str,
    parent_ts: str,
    prompt: str,
    user: str,
    logger: Logger,
    *,
    engine: Engine,
    cwd: str,
    model: str = "",
    terminal: str = "auto",
) -> None:
    """Start a session with ``engine`` and post its first answer in the thread.

    An engine that answers at once hands the answer back; one that opens a live terminal
    does not, and its transcript is polled until the answer stops growing.
    """
    ts = _post_pending(client, channel, parent_ts, f"🆕 {engine.key} · ⏳ procesando…", logger)
    sid, where, answer = engine.start(
        prompt, Path(cwd), model=model, terminal=terminal, suffix=sessions.REPLY_DIRECTIVE
    )
    if sid and ts:
        # The id in the thread is what makes a follow-up sent meanwhile reach this session.
        try:
            client.chat_update(channel=channel, ts=ts, text=f"🆕 `{sid[:8]}` en {where} · ⏳")
        except Exception as exc:
            logger.error("new-session id post failed: %s", exc)
    if answer is None:
        answer = _first_answer(sid) if sid else where
    head = f"🆕 *Sesión nueva* `{sid[:8]}` en {where}" if sid else ""
    try:
        client.chat_postMessage(
            channel=channel,
            thread_ts=parent_ts,
            text=answer[:NOTIFY_CAP],
            blocks=result_blocks(sid, f"{head}\n<@{user}> {answer}") if sid else None,
        )
    except Exception as exc:
        logger.error("new-session final post failed: %s", exc)
        return
    if ts:
        try:
            client.chat_delete(channel=channel, ts=ts)
        except Exception as exc:
            logger.error("pending delete failed: %s", exc)


def _post_pending(
    client: WebClient, channel: str, thread_ts: str, text: str, logger: Logger
) -> str | None:
    try:
        response = client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=text)
    except Exception as exc:
        logger.error("new-session post failed: %s", exc)
        return None
    return str(response.get("ts") or "") or None


def _first_answer(sid: str) -> str:
    """Poll a new session's transcript until its answer is stable or the wait runs out."""
    answer, stable, deadline = "", 0, time.time() + NEW_SESSION_WAIT
    while time.time() < deadline:
        time.sleep(POLL_SECONDS)
        current = sessions.last_response(sid)
        if current and current != answer:
            answer, stable = current, 0
        elif current:
            stable += 1
            if stable >= STABLE_POLLS:
                break
    return answer or "(sesión abierta; aún sin respuesta — usa 💬 Última o mira la terminal)"
