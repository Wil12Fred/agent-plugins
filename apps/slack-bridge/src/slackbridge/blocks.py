"""Block Kit rendering for session listings and answers.

Every message the bridge posts carries the same action row, so any answer is as actionable
as a listing card. The ``action_id`` values are a contract with
:mod:`slackbridge.listeners.actions` — renaming one here silently breaks the button.

Cards omit ✗ Cerrar / ⏹ Stop for sessions with no ``pid``: there is no process to
terminate or interrupt, and offering the button would only produce a confusing error.
"""

from __future__ import annotations

import json
from typing import Any

MAX_CARDS = 15
NOTIFY_CAP = 150
"""Slack's notification preview length — the `text` fallback is truncated to it."""
BODY_CAP = 3400


def action_row(
    sid: str,
    short: str,
    *,
    include_last: bool = True,
    include_stop: bool = False,
    include_close: bool = True,
) -> dict[str, Any]:
    """The button row. Buttons carry the FULL session id in ``value``."""
    elements: list[dict[str, Any]] = [
        {
            "type": "button",
            "action_id": "sess_continue",
            "value": sid,
            "style": "primary",
            "text": {"type": "plain_text", "text": "▶️ Continuar…", "emoji": True},
        }
    ]
    if include_close:
        elements.append(
            {
                "type": "button",
                "action_id": "sess_close",
                "value": sid,
                "style": "danger",
                "text": {"type": "plain_text", "text": "🗙 Cerrar", "emoji": True},
                "confirm": {
                    "title": {"type": "plain_text", "text": "¿Cerrar sesión?"},
                    "text": {"type": "mrkdwn", "text": f"Se terminará el proceso de `{short}`."},
                    "confirm": {"type": "plain_text", "text": "Cerrar"},
                    "deny": {"type": "plain_text", "text": "Cancelar"},
                },
            }
        )
    elements.append(
        {
            "type": "button",
            "action_id": "sess_compact",
            "value": sid,
            "text": {"type": "plain_text", "text": "🗜 Compact", "emoji": True},
        }
    )
    if include_last:
        elements.append(
            {
                "type": "button",
                "action_id": "sess_last",
                "value": sid,
                "text": {"type": "plain_text", "text": "💬 Última", "emoji": True},
            }
        )
    if include_stop:
        elements.append(
            {
                "type": "button",
                "action_id": "sess_stop",
                "value": sid,
                "text": {"type": "plain_text", "text": "⏹ Stop", "emoji": True},
            }
        )
    return {"type": "actions", "block_id": f"sess::{short}", "elements": elements}


MENU_ACTION = "sess_menu"
"""The ⋯ overflow on a listing card. Each option's value is ``<action>|<full session id>``;
:mod:`slackbridge.listeners.actions` routes it to the same handler the old button used."""


def session_menu(sid: str, *, live: bool, busy: bool) -> dict[str, Any]:
    """One ⋯ menu instead of a row of five buttons (Slack allows at most 5 options).

    ✗ Cerrar is only offered for a live session, ⏹ Stop only while it is busy, and 🧹 Clear
    only while it is live and idle. Cerrar does not close from the menu: an overflow option
    cannot carry its own confirm dialog, so the handler answers with a confirm button.
    """
    options = [("continue", "▶️ Continuar…"), ("last", "💬 Última"), ("compact", "🗜 Compact")]
    if live and not busy:
        options.append(("clear", "🧹 Clear"))
    if live and busy:
        options.append(("stop", "⏹ Stop"))
    if live:
        options.append(("close", "🗙 Cerrar…"))
    else:
        options.append(("archive", "📦 Archivar"))
    return {
        "type": "overflow",
        "action_id": MENU_ACTION,
        "options": [
            {"text": {"type": "plain_text", "text": label, "emoji": True}, "value": f"{key}|{sid}"}
            for key, label in options
        ],
    }


def session_card(row: dict[str, Any]) -> list[dict[str, Any]]:
    """One session's section, with its actions in a ⋯ menu on the right."""
    sid, short = row.get("sid", ""), row.get("short", "?")
    internal_status = row.get("status")
    if row.get("engine") == "codex":
        display_status = (
            "working" if internal_status == "busy" else "live" if row.get("pid") else "inactive"
        )
    else:
        display_status = str(internal_status or "")
    emoji = "🟠" if display_status in {"working", "busy"} else "🟢"
    badge = "🟣 Codex" if row.get("engine") == "codex" else "🔵 Claude"
    project = (row.get("project") or "").rstrip("/").split("/")[-1] or "—"
    title = (row.get("title") or "(untitled)")[:140]
    name = (row.get("name") or "").strip()[:60]
    # The name says WHICH session (``support`` vs ``support-worker``); the title, what it
    # is doing. Show both, but not twice when Claude's auto name is the title itself.
    heading = f"*{name}*  ·  {title}" if name and name != title else f"*{title}*"
    live = bool(row.get("pid"))
    busy = row.get("status") == "busy"
    return [
        {
            "type": "section",
            # The section carries the card's unique block id (Slack rejects a repeated one).
            "block_id": f"sess::{short}",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"{emoji} {heading}\n{badge}  ·  `{short}`  ·  {display_status or '?'}  ·  "
                    f"{row.get('started', '?')}  ·  _{project}_"
                ),
            },
            "accessory": session_menu(sid, live=live, busy=busy),
        }
    ]


def unique_sessions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per session id, keeping the live one (busy before idle) when it repeats.

    A session can be listed twice — a resumed session and its own earlier process — and
    each card's action row carries ``block_id = sess::<short id>``: Slack refuses the whole
    message when a block_id repeats (``invalid_blocks``), so ``/sessions`` answered nothing.
    """

    def rank(row: dict[str, Any]) -> int:
        return (2 if row.get("pid") else 0) + (1 if row.get("status") == "busy" else 0)

    best: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for i, row in enumerate(rows):
        key = row.get("sid") or f"#{i}"
        if key not in best:
            order.append(key)
            best[key] = row
        elif rank(row) > rank(best[key]):
            best[key] = row
    return [best[k] for k in order]


def _unique_block_ids(blocks: list[dict[str, Any]]) -> None:
    """Suffix any repeated ``block_id`` in place. Two sessions may share their 8-char short id,
    and a row without one renders as ``sess::?``; Slack rejects the message on either."""
    seen: dict[str, int] = {}
    for block in blocks:
        bid = block.get("block_id")
        if not bid:
            continue
        count = seen.get(bid, 0)
        seen[bid] = count + 1
        if count:
            block["block_id"] = f"{bid}::{count}"


def sessions_blocks(
    rows: list[dict[str, Any]], filt: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Session cards grouped Working (busy) / Live (idle, terminal open) / Otros (closed).

    ``filt`` (``{all, live, query}``) is echoed in the header and carried by the 🔄
    Refrescar button, so refreshing reproduces exactly the same view.
    """
    filt = filt or {}
    rows = unique_sessions(rows)
    tags = "".join(
        [
            " · live" if filt.get("live") else "",
            " · all" if filt.get("all") else "",
            f" · “{filt['query']}”" if filt.get("query") else "",
        ]
    )
    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"🗂  Sesiones ({len(rows)}){tags}",
                "emoji": True,
            },
        }
    ]
    working = [r for r in rows if r.get("pid") and r.get("status") == "busy"]
    live = [r for r in rows if r.get("pid") and r.get("status") != "busy"]
    others = [r for r in rows if not r.get("pid")]
    shown = 0

    def activity(row: dict[str, Any]) -> float:
        """Return last transcript activity; rows without it retain stable input order."""
        try:
            return float(row.get("updated_at") or row.get("last_message_at") or 0)
        except (TypeError, ValueError):
            return 0.0

    for label, group in (("🛠 Working", working), ("🟢 Live", live), ("💤 Otros", others)):
        if not group:
            continue
        blocks.append(
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*{label} ({len(group)})*"}}
        )
        for row in sorted(group, key=activity, reverse=True):
            if shown >= MAX_CARDS:
                break
            blocks.extend(session_card(row))
            shown += 1
    _unique_block_ids(blocks)
    if len(rows) > shown:
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": f"…y {len(rows) - shown} más"}],
            }
        )
    blocks.append({"type": "divider"})
    blocks.append(
        {
            "type": "actions",
            "block_id": "sess_footer",
            "elements": [
                {
                    "type": "button",
                    "action_id": "sess_new",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "➕ Nueva sesión", "emoji": True},  # noqa: RUF001
                },
                {
                    "type": "button",
                    "action_id": "sess_refresh",
                    "value": json.dumps(
                        {
                            "all": bool(filt.get("all")),
                            "live": bool(filt.get("live")),
                            "query": filt.get("query", ""),
                        },
                        ensure_ascii=False,
                    ),
                    "text": {"type": "plain_text", "text": "🔄 Refrescar", "emoji": True},
                },
            ],
        }
    )
    blocks.append(
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": "🟠 busy (procesando) · 🟢 idle (lista)"}],
        }
    )
    return blocks


def home_view(rows: list[dict[str, Any]], filt: dict[str, Any] | None = None) -> dict[str, Any]:
    """App Home dashboard: the same cards, always available without a slash command."""
    blocks = (
        sessions_blocks(rows, filt)
        if rows
        else [
            {"type": "section", "text": {"type": "mrkdwn", "text": "*No hay sesiones activas.*"}},
            {
                "type": "actions",
                "block_id": "sess_footer",
                "elements": [
                    {
                        "type": "button",
                        "action_id": "sess_new",
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "➕ Nueva sesión", "emoji": True},  # noqa: RUF001
                    },
                    {
                        "type": "button",
                        "action_id": "sess_refresh",
                        "value": json.dumps(filt or {}, ensure_ascii=False),
                        "text": {"type": "plain_text", "text": "🔄 Refrescar", "emoji": True},
                    },
                ],
            },
        ]
    )
    return {"type": "home", "blocks": blocks}


def result_blocks(sid: str, text: str, instr: str | None = None) -> list[dict[str, Any]]:
    """A session's answer, rendered with the action row so every reply stays actionable."""
    short = (sid or "?")[:8]
    head = f"*`{short}`*" + (f"  ▶️ _{instr[:80]}_" if instr else "")
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"{head}\n{(text or '(sin salida)')[:BODY_CAP]}"},
        },
        action_row(sid, short, include_last=False),
    ]


def pending_blocks(
    sid: str, instr: str, preview: str | None = None, *, busy: bool = True
) -> list[dict[str, Any]]:
    """The temporary message shown while an instruction is running."""
    short = (sid or "?")[:8]
    body = preview or "Procesando..."
    elements: list[dict[str, Any]] = []
    if busy:
        elements.append(
            {
                "type": "button",
                "action_id": "sess_stop",
                "value": sid,
                "style": "danger",
                "text": {"type": "plain_text", "text": "⏹ Stop", "emoji": True},
            }
        )
    else:
        elements.append(
            {
                "type": "button",
                "action_id": "sess_last",
                "value": sid,
                "text": {"type": "plain_text", "text": "💬 Última", "emoji": True},
            }
        )
    elements.append(
        {
            "type": "button",
            "action_id": "sess_refresh_continue",
            "value": json.dumps({"sid": sid, "instr": instr[:500]}, ensure_ascii=False),
            "text": {"type": "plain_text", "text": "🔄 Refrescar", "emoji": True},
        }
    )
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*`{short}`*  ▶️ _{instr[:80]}_\n{body[:2800]}"},
        },
        {"type": "actions", "block_id": f"sess-pending::{short}", "elements": elements},
    ]
