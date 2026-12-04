# ruff: noqa: E501 - a table of scenarios reads better unwrapped
"""The scripted corpus: what happened to the bridge, told to both sides."""

from __future__ import annotations

import json
from typing import Any

CONTROL, ALERTS, QA, TEST, MAIL, OWNER = (
    "C0CONTROL", "C0ALERTS", "C0QUESTIONS", "C0TESTING", "C0MAIL", "C0OWNER",
)  # fmt: skip
HUMAN, STRANGER, BOT, REPORTER = "U0OPERATOR", "U0STRANGER", "U0BRIDGEBOT", "U0REPORTER"
LIVE = "0a1b2c3d-0000-4000-8000-000000000001"
CLOSED = "0c10ced0-0000-4000-8000-000000000002"
TWIN1 = "deadbeef-0000-4000-8000-000000000001"
TWIN2 = "deadbeef-0000-4000-8000-000000000002"
CODEX = "019ee964-1111-2222-3333-444455556666"
CTWIN1 = "01abcdef-1111-2222-3333-444455556666"
CTWIN2 = "01abcdef-9999-2222-3333-444455556666"
WORKER = "03043ee0-0000-4000-8000-000000000009"
NEW_SID = "0badcafe-0000-0000-0000-000000000001"
PARENT, REPLY = "1796290000.000100", "1796299000.000100"
TOP, TOP2, TOP3 = "1796298000.000100", "1796298001.000200", "1796298002.000300"
OLD = "1795700000.000100"
"""Older than the five days a thread is followed."""

ENV = {
    "SLACK_BOT_TOKEN": "xoxb-parity",
    "SLACK_APP_TOKEN": "xapp-parity",
    "SLACK_TOKEN": "xoxp-parity",
    "SLACK_CHANNEL_ID": CONTROL,
    "SLACK_ALLOWED_USER_IDS": HUMAN,
    "SLACK_PRIVATE_USER_ID": HUMAN,
    "SLACK_BOT_USER_ID": BOT,
    "SLACK_WORKSPACE_URL": "https://team.slack.com",
    "NEW_SESSION_CWD": "<W>/project",
    "SLACK_ALERTS_STATE": "<W>/home/state/alerts.json",
    "SLACKBRIDGE_ITEMS_FILE": "<W>/home/state/items.json",
}
ROUTES = "home/.config/slackbridge/routes.toml"


# --- files an installation has ----------------------------------------------------------
def claude_transcript(
    answer: str = "la respuesta anterior", prompt: str = "arregla el login"
) -> str:
    lines = [
        {"type": "message", "cwd": "<W>/project", "message": {"role": "user", "content": prompt}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}},
    ]
    return "\n".join(map(json.dumps, lines)) + "\n"


def codex_transcript(sid: str, answer: str = "respuesta de codex") -> str:
    lines = [
        {
            "type": "session_meta",
            "payload": {"id": sid, "cwd": "<W>/project", "timestamp": "2026-12-01T10:00:00Z"},
        },
        {"type": "event_msg", "payload": {"type": "user_message", "message": "revisa el build"}},
        {
            "type": "event_msg",
            "timestamp": "2026-12-01T10:00:05Z",
            "payload": {"type": "task_complete", "last_agent_message": answer},
        },
    ]
    return "\n".join(map(json.dumps, lines)) + "\n"


def claude_file(sid: str) -> str:
    return f"home/.claude/projects/-project/{sid}.jsonl"


def codex_file(sid: str) -> str:
    return f"home/.codex/sessions/rollout-{sid}.jsonl"


AGENT = {
    "pid": 900101, "sessionId": LIVE, "kind": "interactive", "status": "idle", "name": "panel",
    "cwd": "/somewhere/panel", "startedAt": 1796200000000,
}  # fmt: skip
STATE: dict[str, Any] = {
    "agents": [AGENT],
    "tmux": {
        "main": {
            "pid": 900101,
            "screen": "",
            "answers": "hecho en vivo",
            "transcript": claude_file(LIVE),
        }
    },
    "answer": "hecho al reanudar",
    "headless_sid": "0badbeef-0000-4000-8000-000000000003",
    "codex_sid": "01fedcba-1111-2222-3333-444455556666",
    "vscode": True,
}
FILES = {
    claude_file(LIVE): claude_transcript(),
    claude_file(CLOSED): claude_transcript("respuesta cerrada", "otra tarea"),
    claude_file(TWIN1): claude_transcript("gemela uno"),
    claude_file(TWIN2): claude_transcript("gemela dos"),
    codex_file(CODEX): codex_transcript(CODEX),
    codex_file(CTWIN1): codex_transcript(CTWIN1, "gemela uno"),
    codex_file(CTWIN2): codex_transcript(CTWIN2, "gemela dos"),
}


def worker_agent(**change: Any) -> dict[str, Any]:
    return {
        "pid": 900201, "sessionId": WORKER, "kind": "interactive", "status": "idle",
        "name": "support-worker", "cwd": "<W>/project", "startedAt": 1796200000000, **change,
    }  # fmt: skip


def with_worker(screen: str = "auto mode on", **change: Any) -> dict[str, Any]:
    """The state with the route's own worker up in its tmux session."""
    tmux = {**STATE["tmux"], "support-worker": {"pid": 900201, "screen": screen}}
    agents = [AGENT, worker_agent(**change)]
    return {**STATE, "agents": agents, "tmux": tmux}


def route(**keys: Any) -> str:
    base: dict[str, Any] = {
        "name": "support",
        "channels": [ALERTS, QA],
        "trigger": "TICKET CRITICO",
        "channel_triggers": {QA: "*"},
        "test_channels": [TEST],
        "ignore_users": [HUMAN],
        "session": "support-worker",
        "cwd": "<W>/project",
        "instructions": "Atiende la alerta.",
    }
    base.update(keys)
    lines = ["[[route]]"]
    for key, value in base.items():
        if isinstance(value, dict):
            lines.append(
                f"{key} = {{ "
                + ", ".join(f"{k} = {json.dumps(v)}" for k, v in value.items())
                + " }"
            )
        elif value is not None:
            lines.append(f"{key} = {json.dumps(value)}")
    return "\n".join(lines) + "\n"


URL = 'workspace_url = "https://routes.slack.com"\n'
OWNER_ROUTE = route(
    name="owner", channels=[OWNER], trigger="*", channel_triggers=None, test_channels=None,
    ignore_users=None, **{"from": [HUMAN]},
)  # fmt: skip
MAIL_ROUTE = route(
    name="mail", channels=[MAIL], trigger="rejected", channel_triggers=None, test_channels=None
)
ALL_ROUTES = URL + route() + OWNER_ROUTE + MAIL_ROUTE
RECORD = {"workers": {"support-worker": {"sid": WORKER, "tmux": "support-worker"}}}


# --- what Slack sends -------------------------------------------------------------------
def event(text: str = "", user: str = HUMAN, channel: str = CONTROL, ts: str = TOP, **more: Any) -> dict[str, Any]:  # fmt: skip
    body = {"type": "message", "channel": channel, "user": user, "text": text, "ts": ts, **more}
    return {"event": {k: v for k, v in body.items() if v is not None}}


def reply(text: str = "", ts: str = REPLY, thread: str = PARENT, **more: Any) -> dict[str, Any]:
    return event(text, ts=ts, thread_ts=thread, parent_user_id=more.pop("parent", BOT), **more)


def message(text: str, user: str, ts: str, **more: Any) -> dict[str, Any]:
    return {"type": "message", "text": text, "user": user, "ts": ts, **more}


def card(sid: str = LIVE) -> list[dict[str, Any]]:
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*`{sid[:8]}`*\nhola"}},
        {
            "type": "actions",
            "elements": [{"type": "button", "action_id": "sess_continue", "value": sid}],
        },
    ]


def thread(*replies: dict[str, Any], parent: dict[str, Any] | None = None) -> dict[str, Any]:
    first = parent or message(f"*Sesiones*\n`{LIVE[:8]}`", BOT, PARENT, bot_id="B0BRIDGE")
    return {"threads": {PARENT: [first, *replies]}}


def command(name: str, text: str = "", user: str = HUMAN, **more: Any) -> dict[str, Any]:
    body = {"command": name, "text": text, "user_id": user, "channel_id": CONTROL, **more}
    return {"command": {k: v for k, v in body.items() if v is not None}}


def action(name: str, value: str = LIVE, user: str = HUMAN, **more: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "user": {"id": user},
        "channel": {"id": CONTROL},
        "container": {"type": "message", "message_ts": PARENT, "channel_id": CONTROL},
        "message": {"ts": PARENT, "blocks": []},
        "actions": [{"type": "button", "block_id": "b", "action_id": name, "value": value}],
    }
    body.update(more)
    return {"action": body}


HOME = {"type": "view", "view_id": "V0"}


def menu(key: str, sid: str = LIVE) -> dict[str, Any]:
    chosen = {"selected_option": {"value": f"{key}|{sid}"}}
    return action(
        "sess_menu",
        actions=[{"type": "overflow", "block_id": "b", "action_id": "sess_menu", **chosen}],
    )


def view(callback: str, meta: dict[str, Any], values: dict[str, Any], user: str = HUMAN) -> dict[str, Any]:  # fmt: skip
    return {
        "view": {
            "user": {"id": user},
            "view": {
                "callback_id": callback,
                "private_metadata": json.dumps(meta),
                "state": {"values": values},
            },
        }
    }


def typed(block: str, text: str) -> dict[str, Any]:
    return {block: {"val": {"type": "plain_text_input", "value": text}}}


SHOT = {
    "id": "F1", "name": "captura 1.png", "mode": "hosted",
    "url_private_download": "https://files.slack.com/F1.png",
}  # fmt: skip
EXTERNAL = {
    "id": "F2", "name": "hoja", "mode": "external", "url_private": "https://evil.example.com/x",
}  # fmt: skip
ELSEWHERE = {"id": "F3", "name": "x.png", "mode": "hosted", "url_private": "http://files.slack.com"}
LOGIN = {"id": "F4", "name": "l.png", "url_private": "https://files.slack.com/login"}
GONE = {"id": "F5", "name": "g.png", "url_private": "https://files.slack.com/gone"}
EMAIL = {
    "id": "F6", "mode": "email", "filetype": "email", "title": "Your app was rejected",
    "plain_text": "Guideline 2.1\nTicket: ABC-77",
}  # fmt: skip
DOWNLOADS = {
    "https://files.slack.com/F1.png": "png bytes",
    "https://files.slack.com/login": "<!DOCTYPE html><html>login",
}
ALERT = "🚨 *Ticket crítico*\n*Ticket:* ABC-123\n*Motivo:* no carga\nhttps://x.example.com"


SCENARIOS: dict[str, dict[str, Any]] = {}


def add(name: str, *steps: dict[str, Any], **more: Any) -> None:
    assert name not in SCENARIOS, name
    state = more.pop("state", STATE)
    files = {**FILES, **more.pop("files", {})}
    routes = more.pop("routes", "")
    if routes:
        files[ROUTES] = routes
    if store := more.pop("store", None):
        files["home/state/alerts.json"] = json.dumps(store)
    if items := more.pop("items", None):
        files["home/state/items.json"] = json.dumps({"version": 1, "items": items})
    env = {**ENV, **more.pop("env", {})}
    SCENARIOS[name] = {
        "setup": {"state": state, "files": files},
        "env": {k: v for k, v in env.items() if v is not None},
        "steps": list(steps),
        **more,
    }


def item(key: str, status: str = "dispatched", kind: str = "alert", **more: Any) -> dict[str, Any]:
    channel, _, ts = key.partition(":")
    by = more.pop("by", "bridge")
    entry = {
        "channel": channel, "ts": ts, "kind": kind, "ticket": "ABC-1", "permalink": "",
        "status": status, "note": "", "handler": None, "first_dispatched_at": "x",
        "updated_at": "x", "history": [{"at": "x", "status": status, "by": by}], **more,
    }  # fmt: skip
    return {key: entry}


# === the control channel, top level =======================================================
add("top_claude", event("arregla el panel"), state={**STATE, "vscode": True},
    meanwhile={"2": {"files": {claude_file(NEW_SID): claude_transcript("primera parte")}},
               "4": {"files": {claude_file(NEW_SID): claude_transcript("respuesta final")}}})  # fmt: skip
add("top_claude_never_answers", event("arregla el panel"))
add("top_claude_long_answer", event("cuenta todo"),
    meanwhile={"1": {"files": {claude_file(NEW_SID): claude_transcript("x" * 5000)}}})  # fmt: skip
add("top_codex", event("codex revisa el build"))
add("top_codex_colon_and_case", event("Codex: revisa el build"))
add("top_codex_fails", event("codex revisa"), state={**STATE, "codex_exit": 3, "answer": "boom"})
add("top_codex_login", event("codex revisa"),
    state={**STATE, "codex_exit": 1, "answer": "codex: not authenticated, please login"})  # fmt: skip
add("top_codex_without_id", event("codex revisa"), state={**STATE, "codex_sid": None})
add("top_codex_missing_program", event("codex revisa"), programs=["claude", "tmux", "pgrep"])
add("top_bare_codex", event("codex"))
add("top_empty", event("   "))
add("top_file_only", event("", subtype="file_share", files=[SHOT]))
add("top_email_file", event("", subtype="file_share", files=[EMAIL]))
add("top_email_file_open_allowlist",
    event("", user="U0MAILER", subtype="file_share", files=[EMAIL]),
    env={"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None})  # fmt: skip
add("top_file_and_text", event("mira esto", subtype="file_share", files=[SHOT]))
add("top_stranger", event("hola", user=STRANGER))
add("top_open_allowlist", event("hola", user=STRANGER),
    env={"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None})  # fmt: skip
add("top_open_allowlist_app_post", event("hola", user=STRANGER, bot_id="B0X", app_id="A0X"),
    env={"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None})  # fmt: skip
add("top_own_bot", event("terminé", user=BOT, bot_id="B0BRIDGE"))
add("top_user_token", event(f"{LIVE[:8]} hola", bot_id="B0U", app_id="A0U"))
add("top_other_channel", event("hola", channel="C0OTHER"))
add("top_redelivered", event("hola"), event("hola"))
for subtype in (
    "message_changed",
    "message_deleted",
    "channel_join",
    "bot_message",
    "reminder_add",
):
    add(f"top_subtype_{subtype}", event("hola", subtype=subtype))
add("top_post_fails", event("codex revisa"), slack={"fail": {"chat.postMessage": [1]}})
add("top_answer_post_fails", event("codex revisa"), slack={"fail": {"chat.postMessage": [2]}})
add("top_update_fails", event("codex revisa"), slack={"fail": {"chat.update": [1]}})
add("top_delete_fails", event("codex revisa"), slack={"fail": {"chat.delete": [1]}})
add(
    "top_no_control_channel", event("codex revisa", channel="C0ANY"), env={"SLACK_CHANNEL_ID": None}
)

# === replies in the control channel =======================================================
LISTING = thread(message("pon un modal", HUMAN, REPLY, thread_ts=PARENT))
add("reply_listing", reply("pon un modal"), slack=LISTING)
add("reply_blocks_only", reply("sigue"),
    slack=thread(message("", BOT, "1796290001.1", bot_id="B0BRIDGE", blocks=card()),
                 message("sigue", HUMAN, REPLY, thread_ts=PARENT),
                 parent=message("*Sesiones*", BOT, PARENT)))  # fmt: skip
add("reply_result_block_parent", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY),
                 parent=message(LIVE[:8], BOT, PARENT, blocks=card())))  # fmt: skip
add("reply_closed_session", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)))  # fmt: skip
add("reply_codex_session", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CODEX[:8], BOT, PARENT)))  # fmt: skip
add("reply_human_parent", reply("sigue", parent=HUMAN),
    slack=thread(message(f"`{LIVE[:8]}` en Konsole", BOT, "1796290001.1"),
                 message("sigue", HUMAN, REPLY), parent=message("haz algo", HUMAN, PARENT)))  # fmt: skip
add("reply_explicit_id", reply(f"{CLOSED[:8]} haz esto", parent=HUMAN),
    slack=thread(message(f"{CLOSED[:8]} haz esto", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_explicit_id_in_backticks", reply(f"`{CLOSED[:8]}` haz esto", parent=HUMAN),
    slack=thread(message(f"`{CLOSED[:8]}` haz esto", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_id_later_in_text", reply(f"haz esto en {CLOSED[:8]} ya", parent=HUMAN),
    slack=thread(message(f"haz esto en {CLOSED[:8]} ya", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_bare_id", reply(LIVE[:8]), slack=thread(message(LIVE[:8], HUMAN, REPLY)))
add("reply_bare_id_with_file", reply(LIVE[:8], subtype="file_share", files=[SHOT]),
    slack=thread(message(LIVE[:8], HUMAN, REPLY, files=[SHOT])), downloads=DOWNLOADS)  # fmt: skip
add("reply_other_id", reply(f"{CLOSED[:8]} haz esto"),
    slack=thread(message(f"{CLOSED[:8]} haz esto", HUMAN, REPLY)))  # fmt: skip
add("reply_same_id_typed", reply(f"{LIVE[:8]} haz esto"),
    slack=thread(message(f"{LIVE[:8]} haz esto", HUMAN, REPLY)))  # fmt: skip
add("reply_full_id", reply(f"{LIVE} haz esto"), slack=thread(message(f"{LIVE} haz esto", HUMAN, REPLY)))  # fmt: skip
add("reply_unknown_id", reply("ffffffff haz esto", parent=HUMAN),
    slack=thread(message("ffffffff haz esto", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_ambiguous_claude", reply("deadbeef haz esto", parent=HUMAN),
    slack=thread(message("deadbeef haz esto", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_ambiguous_codex", reply("01abcdef haz esto", parent=HUMAN),
    slack=thread(message("01abcdef haz esto", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
add("reply_prose", reply("Si te fijas, de cafe", parent=HUMAN),
    slack=thread(message("Si te fijas, de cafe", HUMAN, REPLY),
                 parent=message("hola", HUMAN, PARENT)))  # fmt: skip
for word in ("stop", "Detener", "cerrar", "compact", "limpiar", "cancel", "kill"):
    add(f"reply_word_{word}", reply(word), slack=thread(message(word, HUMAN, REPLY)))
    add(f"reply_word_{word}_closed", reply(word),
        slack=thread(message(word, HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)))  # fmt: skip
add("reply_stop_no_route", reply("stop"), slack=thread(message("stop", HUMAN, REPLY)),
    state={**STATE, "tmux": {}})  # fmt: skip
add("reply_no_injection_route", reply("pon un modal"), slack=LISTING,
    state={**STATE, "tmux": {}})  # fmt: skip
add("reply_dead_login", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    state={**STATE, "answer": "Please run /login"})  # fmt: skip
add("reply_limit", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    state={**STATE, "answer": "You've hit your session limit · resets 9pm"})  # fmt: skip
add("reply_limit_without_time", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    state={**STATE, "answer": "hit your session limit"})  # fmt: skip
add("reply_no_conversation", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    state={**STATE, "answer": "No conversation found with session ID"})  # fmt: skip
add("reply_no_output", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    state={**STATE, "answer": ""})  # fmt: skip
add("reply_claude_missing", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CLOSED[:8], BOT, PARENT)),
    programs=["codex", "tmux", "pgrep"])  # fmt: skip
add("reply_codex_login", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(CODEX[:8], BOT, PARENT)),
    state={**STATE, "codex_exit": 1, "answer": "not authenticated"})  # fmt: skip
add("reply_codex_bare_id", reply(CODEX[:8]),
    slack=thread(message(CODEX[:8], HUMAN, REPLY), parent=message(CODEX[:8], BOT, PARENT)))  # fmt: skip
add("reply_file_only", reply("", subtype="file_share", files=[SHOT]),
    slack=thread(message("", HUMAN, REPLY, files=[SHOT], subtype="file_share")),
    downloads=DOWNLOADS)  # fmt: skip
add("reply_file_and_text", reply("mira", subtype="file_share", files=[SHOT]),
    slack=thread(message("mira", HUMAN, REPLY, files=[SHOT], subtype="file_share")),
    downloads=DOWNLOADS)  # fmt: skip
add("reply_every_kind_of_file",
    reply("mira", subtype="file_share", files=[SHOT, EXTERNAL, ELSEWHERE, LOGIN, GONE, {"id": "F9"}]),
    slack=thread(message("mira", HUMAN, REPLY, subtype="file_share",
                         files=[SHOT, EXTERNAL, ELSEWHERE, LOGIN, GONE, {"id": "F9"}])),
    downloads=DOWNLOADS)  # fmt: skip
add("reply_file_without_user_token", reply("mira", subtype="file_share", files=[SHOT]),
    slack=thread(message("mira", HUMAN, REPLY, files=[SHOT])), env={"SLACK_TOKEN": None})  # fmt: skip
add("reply_file_already_saved", reply("mira", subtype="file_share", files=[SHOT]),
    slack=thread(message("mira", HUMAN, REPLY, files=[SHOT])),
    files={f"home/.cache/slackbridge/attachments/{CONTROL}-{PARENT}/F1-captura_1.png": "ya"})  # fmt: skip
add("reply_email_file", reply("", subtype="file_share", files=[EMAIL]),
    slack=thread(message("", HUMAN, REPLY, files=[EMAIL], subtype="file_share")))  # fmt: skip
TOOL = {"bot_id": "B0U", "app_id": "A0U"}
add("reply_user_token_with_id", reply(f"{LIVE[:8]} responde", **TOOL),
    slack=thread(message(f"{LIVE[:8]} responde", HUMAN, REPLY, **TOOL)))  # fmt: skip
add("reply_user_token_without_id", reply("Listo, ya quedó.", **TOOL),
    slack=thread(message("Listo, ya quedó.", HUMAN, REPLY, **TOOL)))  # fmt: skip
add("reply_user_token_human_thread", reply(f"{LIVE[:8]} responde", parent=HUMAN, **TOOL),
    slack=thread(message(f"{LIVE[:8]} x", HUMAN, REPLY, **TOOL), parent=message("x", HUMAN, PARENT)))  # fmt: skip
add("reply_user_token_parent_unknown", reply(f"{LIVE[:8]} responde", parent=None, **TOOL),
    slack=thread(message(f"{LIVE[:8]} responde", HUMAN, REPLY, **TOOL)))  # fmt: skip
add("reply_user_token_file", reply(f"{LIVE[:8]} mira", subtype="file_share", files=[SHOT], **TOOL),
    slack=thread(message(f"{LIVE[:8]} mira", HUMAN, REPLY, subtype="file_share", **TOOL)))  # fmt: skip
add("reply_user_token_stranger", reply(f"{LIVE[:8]} x", user=STRANGER, **TOOL), slack=LISTING)
add("reply_user_token_open_allowlist", reply(f"{LIVE[:8]} x", **TOOL), slack=LISTING,
    env={"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None})  # fmt: skip
add("reply_own_answer", reply(f"{LIVE[:8]} listo", user=BOT, bot_id="B0BRIDGE"), slack=LISTING)
add("reply_outsiders_hint", reply("sigue", parent=STRANGER),
    slack=thread(message(f"{LIVE[:8]} x", STRANGER, "1796290001.1"),
                 message("sigue", HUMAN, REPLY), parent=message(LIVE[:8], STRANGER, PARENT)))  # fmt: skip
add("reply_stranger", reply("sigue", user=STRANGER), slack=LISTING)
for subtype in ("message_changed", "message_deleted", "channel_join"):
    add(f"reply_subtype_{subtype}", reply("sigue", subtype=subtype), slack=LISTING)
add("reply_broadcast", reply("sigue", subtype="thread_broadcast"),
    slack=thread(message("sigue", HUMAN, REPLY, subtype="thread_broadcast")))  # fmt: skip
add("reply_redelivered", reply("pon un modal"), reply("pon un modal"), slack=LISTING)
add("reply_only_the_trigger", reply("pon un modal"),
    slack=thread(message("pedido viejo", HUMAN, "1796290002.1"),
                 message("pon un modal", HUMAN, REPLY)))  # fmt: skip
add("reply_long_thread", reply("pon un modal"),
    slack=thread(*[message(f"viejo {i}", HUMAN, f"17962901{i:02d}.1") for i in range(60)],
                 message("pon un modal", HUMAN, REPLY)))  # fmt: skip
add("reply_empty_text", reply(""), slack=thread(message("", HUMAN, REPLY)))
add("reply_thread_unreadable", reply("sigue"), slack={"fail": {"conversations.replies": [1, 2, 3]}})  # fmt: skip
add("reply_note_fails", reply("pon un modal"), slack={**LISTING, "fail": {"chat.postMessage": [1]}})
add(
    "reply_answer_fails",
    reply("pon un modal"),
    slack={**LISTING, "fail": {"chat.postMessage": [2]}},
)
add("reply_mark_working", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(LIVE[:8], BOT, PARENT, blocks=card())))  # fmt: skip
add("reply_mark_working_header", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(
        LIVE[:8], BOT, PARENT,
        blocks=[{"type": "header", "text": {"type": "plain_text", "text": "Sesiones"}}])))  # fmt: skip
add("reply_already_marked", reply("sigue"),
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(
        LIVE[:8], BOT, PARENT,
        blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": "🛠 Trabajando · x"}}])))  # fmt: skip
add("reply_no_bot_user_id", reply("pon un modal"), slack=LISTING, env={"SLACK_BOT_USER_ID": None})
add("reply_no_mention", reply("pon un modal"), slack=LISTING, env={"SLACK_PRIVATE_USER_ID": None})

# === alert routes =========================================================================
W = {"routes": ALL_ROUTES, "store": RECORD, "state": with_worker()}


def alert(text: str = ALERT, channel: str = ALERTS, user: str = REPORTER, ts: str = TOP, **more: Any) -> dict[str, Any]:  # fmt: skip
    return event(text, user=user, channel=channel, ts=ts, **more)


def answer(text: str, channel: str = ALERTS, user: str = REPORTER, ts: str = REPLY, thread: str = TOP, **more: Any) -> dict[str, Any]:  # fmt: skip
    more.setdefault("parent_user_id", REPORTER)
    return event(text, user=user, channel=channel, ts=ts, thread_ts=thread, **more)


add("alert_trigger_accents", alert(), **W)
add("alert_no_fields", alert("ticket   CRÍTICO ya"), **W)
add("alert_not_one", alert("hola equipo"), **W)
add("alert_by_the_ignored_user", alert(user=HUMAN), **W)
add("alert_question", alert("¿cómo se hace?", channel=QA), **W)
add("alert_question_with_key", alert("¿qué pasó con XYZ-9?", channel=QA), **W)
add("alert_question_ignored_user", alert("nota mía", channel=QA, user=HUMAN), **W)
add("alert_question_long", alert("palabra " * 400, channel=QA), **W)
add("alert_question_file_only", alert("", channel=QA, subtype="file_share", files=[SHOT]), **W)
add("alert_question_with_file", alert("mira", channel=QA, subtype="file_share", files=[SHOT]), **W)
add("alert_test_channel", alert(channel=TEST), **W)
add("alert_email_file", alert("", channel=MAIL, user="USLACKBOT", subtype="file_share", files=[EMAIL]), **W)  # fmt: skip
add("alert_email_with_text", alert("fwd rejected", channel=MAIL, files=[EMAIL]), **W)
add("alert_owner_request", alert("despliega dev", channel=OWNER, user=HUMAN), **W)
add("alert_owner_stranger", alert("despliega dev", channel=OWNER, user=STRANGER), **W)
add("alert_owner_by_tool", alert("despliega", channel=OWNER, user=HUMAN, **TOOL), **W)
add("alert_owner_command", alert("/sessions live", channel=OWNER, user=HUMAN), **W)
add("alert_command_in_qa", alert("/Process x", channel=QA), **W)
add("alert_other_slash_in_qa", alert("/otra cosa", channel=QA), **W)
add("alert_by_user_token", alert(**TOOL), **W)
add("alert_own_post", alert(user=BOT, bot_id="B0BRIDGE"), **W)
add("alert_no_user", event(ALERT, user=None, channel=ALERTS), **W)  # type: ignore[arg-type]
for subtype in ("message_changed", "bot_message", "channel_join"):
    add(f"alert_subtype_{subtype}", alert(subtype=subtype), **W)
add("alert_redelivered", alert(), alert(), **W)
add("alert_known_after_restart", alert(), {"restart": None}, alert(), **W)
add("alert_reply", alert(), answer("ya carga"), **W)
add("alert_reply_ignored_user", alert(), answer("ok", user=HUMAN), **W)
add("alert_reply_by_tool", alert(), answer("ok", **TOOL), **W)
add("alert_reply_long", alert(), answer("palabra " * 200), **W)
add("alert_reply_file_only", alert(), answer("", subtype="file_share", files=[SHOT]), **W)
add("alert_reply_broadcast", alert(), answer("sigue", subtype="thread_broadcast"), **W)
add("alert_reply_unknown_thread", answer("hola"), **W)
add("alert_reply_question", alert("¿cómo?", channel=QA), answer("gracias", channel=QA), **W)
add("alert_reply_owner", alert("haz", channel=OWNER, user=HUMAN),
    answer("y esto", channel=OWNER, user=HUMAN), **W)  # fmt: skip
add("alert_reply_redelivered", alert(), answer("ya"), answer("ya"), **W)
add("alert_reply_open_item", answer("ya"), **{**W, "items": item(f"{ALERTS}:{TOP}", "in-progress")})
add("alert_reply_closed_item", answer("ya"), **{**W, "items": item(f"{ALERTS}:{TOP}", "done")})
add("alert_reply_custom_closed", answer("ya"),
    **{**W, "items": item(f"{ALERTS}:{TOP}", "Resuelto")},
    env={"SLACKBRIDGE_TERMINAL_STATUSES": "Resuelto, Listo"})  # fmt: skip
add("alert_reply_handler", answer("ya"),
    **{**W, "items": item(f"{ALERTS}:{TOP}", "in-progress", handler="agent-7")})  # fmt: skip
add("alert_reply_expired", answer("ya", thread=OLD),
    **{**W, "store": {**RECORD, "alerts": {OLD: {"ticket": "ABC-1", "follow": 432000}}}})  # fmt: skip
add("alert_reply_expired_but_open", answer("ya", thread=OLD),
    **{**W, "items": item(f"{ALERTS}:{OLD}", "in-progress"),
       "store": {**RECORD, "alerts": {OLD: {"ticket": "ABC-1", "follow": 432000}}}})  # fmt: skip
add("alert_reply_follow_days", answer("ya", thread=OLD),
    **{**W, "routes": route(follow_thread_days=30),
       "store": {**RECORD, "alerts": {OLD: {"ticket": "ABC-1"}}}})  # fmt: skip
add("alert_reply_seed", answer("ya"),
    **{**W, "routes": route(seed_state="<W>/seed.json")},
    files={"seed.json": json.dumps({"alerts": {TOP: {"ticket": "SEED-1"}}})})  # fmt: skip
add("alert_seeded_top_level", alert(),
    **{**W, "routes": route(seed_state="<W>/seed.json")},
    files={"seed.json": json.dumps({"alerts": {TOP: {"ticket": "SEED-1"}}})})  # fmt: skip
add("alert_thread_tool_post_in_our_thread",
    answer(f"{LIVE[:8]} x", user=HUMAN, parent_user_id=BOT, thread=PARENT, **TOOL),
    **W, slack=LISTING)  # fmt: skip
add(
    "alert_channel_reply_in_our_thread",
    answer("sigue", user=HUMAN, parent_user_id=BOT, thread=PARENT),  # fmt: skip
    **W,
    slack=LISTING,
)
add("claimed_control_top", event("hola"), **{**W, "routes": route(channels=[CONTROL], channel_triggers=None)})  # fmt: skip
CLAIMED = {**W, "routes": route(channels=[CONTROL], channel_triggers=None)}
add("claimed_control_our_thread", reply("pon un modal"), **CLAIMED, slack=LISTING)
add("claimed_control_our_thread_unknown_parent", reply("pon un modal", parent=None), **CLAIMED, slack=LISTING)  # fmt: skip
add(
    "claimed_control_other_thread_unknown_parent",
    reply("hola", parent=None, user=REPORTER),
    **CLAIMED,  # fmt: skip
    slack=thread(parent=message("x", HUMAN, PARENT)),
)
add("claimed_control_thread_unreadable", reply("hola", parent=None), **CLAIMED,
    slack={"fail": {"conversations.replies": [1]}})  # fmt: skip
add("two_routes_one_worker", alert(), alert("¿y esto?", channel="C0SECOND", ts=TOP2),
    **{**W, "routes": route() + route(name="b", channels=["C0SECOND"], trigger="*", channel_triggers=None, test_channels=None)})  # fmt: skip
OLD_ENV = {
    "SLACK_ALERTS_CHANNEL_ID": f"{ALERTS},{QA}", "SLACK_ALERTS_TRIGGER": "TICKET CRITICO",
    "SLACK_ALERTS_CHANNEL_TRIGGERS": f"{QA}=*", "SLACK_ALERTS_SESSION_NAME": "support-worker",
    "SLACK_ALERTS_SESSION_CWD": "<W>/project", "SLACK_ALERTS_INSTRUCTIONS": "Haz X.",
}  # fmt: skip
add("env_route_alert", alert(), answer("ya"), store=RECORD, state=with_worker(), env=OLD_ENV)
add(
    "env_route_question",
    alert("¿cómo?", channel=QA),
    store=RECORD,
    state=with_worker(),
    env=OLD_ENV,
)
add("env_route_ignored_by_default", alert("x", channel=QA, user=HUMAN), store=RECORD,
    state=with_worker(), env=OLD_ENV)  # fmt: skip
add("env_route_default_instructions", alert(), store=RECORD, state=with_worker(),
    env={**OLD_ENV, "SLACK_ALERTS_INSTRUCTIONS": None})  # fmt: skip
add("env_route_background", alert(), env={**OLD_ENV, "SLACK_ALERTS_TERMINAL": "background"})
add("bridge_bin", alert(), **W, env={"SLACKBRIDGE_BIN": "/opt/bin/slackbridge"})
add("no_workspace_url", alert(), **{**W, "routes": route()}, env={"SLACK_WORKSPACE_URL": None})
add("env_workspace_url", alert(), **{**W, "routes": route()})

# === delivery =============================================================================
R = {"routes": route()}
add("deliver_inject", alert(), **R, store=RECORD, state=with_worker())
add("deliver_inject_mid_turn", alert(), **R, store=RECORD, state=with_worker(status="busy"))
add("deliver_launch_fresh", alert(), **R)
add("deliver_launch_resumes", alert(), **R, store=RECORD,
    files={claude_file(WORKER): claude_transcript()})  # fmt: skip
add("deliver_launch_no_transcript", alert(), **R, store=RECORD)
add("deliver_launch_other_id", alert(), **R, store=RECORD,
    state={**STATE, "launched_sid": "0feedfee-0000-4000-8000-000000000007"})  # fmt: skip
add("deliver_launch_then_grace", alert(), alert("TICKET CRITICO dos", ts=TOP2),
    {"change": {"state": {"agents": [AGENT], "tmux": STATE["tmux"]}}},
    alert("TICKET CRITICO tres", ts=TOP3), {"drain": None}, {"wait": 30}, {"drain": None}, **R)  # fmt: skip
add("deliver_launch_fails", alert(), **R, state={**STATE, "launch_exit": 1})
add("deliver_relaunch_mode", alert(), **R, store=RECORD, state=with_worker("accept edits on"),
    files={claude_file(WORKER): claude_transcript()})  # fmt: skip
add("deliver_relaunch_mid_turn", alert(), {"drain": None}, **R, store=RECORD,
    state=with_worker("plan mode on", status="busy"))  # fmt: skip
add("deliver_conflict_no_record", alert(), **R, state=with_worker())
add(
    "deliver_conflict_other_session",
    alert(),
    **R,
    state=with_worker(sessionId=CLOSED),
    store=RECORD,
)
add("deliver_conflict_no_claude", alert(), **R, store=RECORD,
    state={**STATE, "tmux": {**STATE["tmux"], "support-worker": {"pid": 900201, "screen": "$"}}})  # fmt: skip
RULE = "─" * 40
PHRASE = "describe a task for a new session"
VIEW = (
    "  Your session moved to the background · enter opens it\n  Working\n  · other\n"
    f"{RULE}\n❯ {PHRASE}\n{RULE}\n  ⏵⏵ auto mode · enter to return · space to reply"
)
CHAT = f"● alguien escribió: {PHRASE}\n{RULE}\n❯ {PHRASE}\n{RULE}\n  ⏵⏵ auto mode on (shift+tab to cycle)"
add("deliver_agents_view", alert(), {"drain": None}, **R, store=RECORD, state=with_worker(VIEW))
add("deliver_agents_view_then_closed", alert(), alert("TICKET CRITICO dos", ts=TOP2),
    {"change": {"state": with_worker(CHAT)}}, {"drain": None},
    **R, store=RECORD, state=with_worker(VIEW))  # fmt: skip
add("deliver_phrase_on_screen", alert(), **R, store=RECORD, state=with_worker(CHAT))
add("deliver_phrase_on_screen_wrong_mode", alert(), **R, store=RECORD,
    state=with_worker(CHAT.replace("auto mode on", "plan mode on")),
    files={claude_file(WORKER): claude_transcript()})  # fmt: skip
PARKED = {
    "pid": 900201, "procStart": "1", "name": "support-worker", "cwd": "<W>/project",
    "parkedJobId": "03043ee0",
}  # fmt: skip
add("deliver_parked_pane", alert(), **R, store=RECORD,
    state={**with_worker(), "agents": [AGENT]},
    files={"home/.claude/sessions/900201.json": json.dumps(PARKED)})  # fmt: skip
add("deliver_waiting_dialog", alert(), {"drain": None}, {"wait": 400}, {"drain": None},
    {"change": {"state": with_worker()}}, {"drain": None},
    **R, store=RECORD, state=with_worker(status="waiting", waitingFor="permission prompt"))  # fmt: skip
add("deliver_continued_in", alert(), **R, store=RECORD,
    state={**with_worker(), "agents": [AGENT, worker_agent(sessionId=CLOSED, pid=900300, kind="background", id="0c10ced0")]},  # fmt: skip
    files={claude_file(WORKER): json.dumps({"type": "continued-in", "continuedInSessionId": CLOSED})})  # fmt: skip
add("deliver_typing_refused", alert(), **R, store=RECORD, state={**with_worker(), "typing_exit": 1})
add("deliver_namesake", alert(), **R, store=RECORD,
    state={**with_worker(), "agents": [AGENT, worker_agent(), worker_agent(pid=900777, sessionId=CLOSED)]})  # fmt: skip
add("deliver_backend_down", alert(), **R, store=RECORD, state=with_worker(),
    env={"AGENT_BACKEND": "ollama", "AGENT_MODEL": "m", "AGENT_OLLAMA_BASE_URL": "http://127.0.0.1:9"})  # fmt: skip
add("deliver_notice_cooldown", alert(), alert("TICKET CRITICO dos", ts=TOP2), {"wait": 301},
    alert("TICKET CRITICO tres", ts=TOP3), **R, state=with_worker())  # fmt: skip
add("deliver_notice_fails_then_next", alert(), alert("TICKET CRITICO dos", ts=TOP2), **R,
    state=with_worker(), slack={"fail": {"chat.postMessage": [1]}})  # fmt: skip
add("deliver_conflict_other_command", alert(), **R, state=with_worker(),
    env={"SLACKBRIDGE_BIN": "/opt/bin/slackbridge"})  # fmt: skip
add("deliver_failed_reply", alert(), answer("ya"), **R, state=with_worker())
add("deliver_queue_survives_restart", alert(), alert("TICKET CRITICO dos", ts=TOP2),
    {"restart": None}, {"change": {"state": with_worker()}}, {"drain": None}, **R, store=RECORD,
    state=with_worker("plan mode on", status="busy"))  # fmt: skip
add("deliver_drain_seven", {"drain": None}, **R, state=with_worker(),
    store={**RECORD, "pending": {"support-worker": [
        {"key": f"{ALERTS}:{i}.1", "kind": "THREAD_REPLY", "ticket": None, "channel": ALERTS, "ts": f"{i}.1",
         "thread_ts": f"{i}.1", "permalink": "", "prompt": f"p{i}", "queued_at": 1.0} for i in range(7)]}})  # fmt: skip
add("deliver_drain_fails", {"drain": None}, **R, state=with_worker(),
    store={"pending": {"support-worker": [
        {"key": f"{ALERTS}:{i}.1", "kind": "ALERT", "ticket": None, "channel": ALERTS, "ts": f"{i}.1",
         "thread_ts": f"{i}.1", "permalink": "https://x/p1", "prompt": f"p{i}", "queued_at": 1.0}
        for i in range(7)]}})  # fmt: skip
add("deliver_drain_unrouted", {"drain": None}, **R, store={"pending": {"gone": [{"key": "a", "prompt": "x"}]}})  # fmt: skip
add("deliver_old_record_shape", alert(), **R, store={"workers": {"support-worker": WORKER}}, state=with_worker())  # fmt: skip
B = {"routes": route(terminal="background", permission_mode="dontAsk")}
BG = {"kind": "background", "id": "03043ee0", "state": "done"}
MODE = json.dumps({"type": "x", "permissionMode": "dontAsk"})
add("background_new", alert(), **B)
add("background_new_resumes", alert(), **B, store={"workers": {"support-worker": {"sid": WORKER}}})
add("background_wake", alert(), **B, state={**STATE, "agents": [worker_agent(pid=None, **BG)]},
    files={claude_file(WORKER): MODE})  # fmt: skip
add("background_wake_idle", alert(), **B, state={**STATE, "agents": [worker_agent(**BG)]},
    files={claude_file(WORKER): MODE})  # fmt: skip
add("background_wrong_mode", alert(), **B, state={**STATE, "agents": [worker_agent(**BG)]},
    files={claude_file(WORKER): MODE.replace("dontAsk", "auto")})  # fmt: skip
add("background_busy", alert(), {"drain": None}, **B,
    state={**STATE, "agents": [worker_agent(status="busy", **BG)]})  # fmt: skip
add("background_fails", alert(), **B, state={**STATE, "bg_exit": 3})
add("background_grace", alert(), alert("TICKET CRITICO dos", ts=TOP2), {"wait": 30}, {"drain": None}, **B)  # fmt: skip
add("background_missing_program", alert(), **B, programs=["codex", "tmux", "pgrep"])
add("route_options", alert(),
    routes=route(permission_mode="dontAsk", setting_sources="project", settings="<W>/s.json",
                 remote_control=True, bare=True, mcp_config="<W>/m.json"),
    files={"s.json": "{}", "m.json": "{}"})  # fmt: skip


# === start-up ==============================================================================
def old_message(text: str = ALERT, ts: str = TOP, **more: Any) -> dict[str, Any]:
    return message(text, REPORTER, ts, **more)


add("start_ensure_launches", {"start_up": None}, **R, store=RECORD)
add("start_ensure_running", {"start_up": None}, **R, store=RECORD, state=with_worker())
add("start_ensure_wrong_mode", {"start_up": None}, **R, store=RECORD, state=with_worker("plan mode on"))  # fmt: skip
add("start_ensure_conflict", {"start_up": None}, **R, state=with_worker())
add("start_ensure_launch_fails", {"start_up": None}, **R, state={**STATE, "launch_exit": 1})
add("start_ensure_background", {"start_up": None}, **B)
add("start_no_routes", {"start_up": None})
PAGES = {
    "history": {
        ALERTS: [[old_message(ts=TOP2), old_message("charla", "1796297000.1")], [old_message()]],
        QA: [[message("¿cómo?", REPORTER, TOP3)]],
    }
}
add("start_catch_up", {"start_up": None}, **R, store=RECORD, state=with_worker(), slack=PAGES)
add("start_catch_up_answered", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message(reply_count=2, thread_ts=TOP)]]}})  # fmt: skip
add("start_catch_up_broadcast", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message(thread_ts=PARENT, subtype="thread_broadcast")]]}})  # fmt: skip
add("start_catch_up_untouched", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message()]]}}, items=item(f"{ALERTS}:{TOP}"))  # fmt: skip
add("start_catch_up_dispatch_error", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message()]]}}, items=item(f"{ALERTS}:{TOP}", "dispatch-error"))  # fmt: skip
add("start_catch_up_touched", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message()]]}}, items=item(f"{ALERTS}:{TOP}", "in-progress"))  # fmt: skip
add("start_catch_up_noted", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={"history": {ALERTS: [[old_message()]]}}, items=item(f"{ALERTS}:{TOP}", by="somebody"))  # fmt: skip
add("start_catch_up_unreadable", {"start_up": None}, **R, store=RECORD, state=with_worker(),
    slack={**PAGES, "unreadable": [ALERTS]})  # fmt: skip
add("start_catch_up_off", {"start_up": None}, routes=route(backfill_hours=0), store=RECORD,
    state=with_worker(), slack=PAGES)  # fmt: skip
add("start_catch_up_hours", {"start_up": None}, routes=route(backfill_hours=2.5), store=RECORD,
    state=with_worker(), slack=PAGES)  # fmt: skip
add("start_catch_up_worker_down", {"start_up": None}, **R, state=with_worker(), slack=PAGES)
add("start_queue_is_drained", {"start_up": None}, {"drain": None}, **R, store={
    **RECORD, "pending": {"support-worker": [{"key": "C:1", "kind": "ALERT", "prompt": "p", "ticket": "T-1"}]}},
    state=with_worker())  # fmt: skip
add("watchdog_up_down_up", {"watch": 4},
    meanwhile={"1": {"state": {"agents_fail": True}}, "3": {"state": {"agents_fail": False}}})  # fmt: skip
add("watchdog_starts_down", {"watch": 2}, state={**STATE, "agents_fail": True})
add("watchdog_claude_missing", {"watch": 1}, programs=["codex", "tmux", "pgrep"])
add("watchdog_post_fails", {"watch": 2}, slack={"fail": {"chat.postMessage": [1]}})

# === slash commands =========================================================================
for text in (
    "",
    "live",
    "all",
    "todos login",
    "live nada",
    "noexiste",
    "help",
    "health",
    "salud",
    "login",
):
    add(f"sessions_{text.replace(' ', '_') or 'plain'}", command("/sessions", text))
add("sessions_busy", command("/sessions"), state={**STATE, "agents": [{**AGENT, "status": "busy"}]})
add("sessions_named_as_title", command("/sessions"),
    state={**STATE, "agents": [{**AGENT, "name": "arregla el login"}]})  # fmt: skip
add("sessions_none", command("/sessions"), state={**STATE, "agents": []})
add("sessions_stranger", command("/sessions", user=STRANGER))
add("sessions_no_channel", command("/sessions", channel_id=None))
add("sessions_post_fails", command("/sessions"), slack={"fail": {"chat.postMessage": [1]}})
add("sessions_listed_twice", command("/sessions"),
    state={**STATE, "agents": [AGENT, {**AGENT, "pid": 900102, "status": "busy"}]})  # fmt: skip
for text in ("", LIVE[:8], f"{LIVE[:8]} haz esto", f"{CLOSED[:8]} haz esto", f"{CODEX[:8]} haz esto",
             f"{LIVE[:8]} stop", f"{LIVE[:8]} close", f"{LIVE[:8]} compact", f"{CLOSED[:8]} stop",
             f"{CODEX[:8]} stop", "ffffffff hola", "deadbeef hola", "01abcdef hola", "01abcdef", CODEX[:8]):  # fmt: skip
    add(f"process_{text.replace(' ', '_') or 'empty'}", command("/process", text))
add("process_stranger", command("/process", f"{LIVE[:8]} x", user=STRANGER))
for text in ("", "haz algo", "opus haz algo", "opus", "Sonnet haz", "codex haz"):
    add(f"new_{text.replace(' ', '_') or 'empty'}", command("/new", text))
add("new_stranger", command("/new", "x", user=STRANGER))
add("new_terminal_konsole", command("/new", "x"), env={"NEW_SESSION_TERMINAL": "konsole"})
add("new_terminal_tmux", command("/new", "x"), env={"NEW_SESSION_TERMINAL": "nada"})

# === buttons, modals, home ==================================================================
for name in ("last", "stop", "compact", "clear", "close", "continue", "new"):
    add(f"button_{name}", action(f"sess_{name}"))
    add(f"button_{name}_stranger", action(f"sess_{name}", user=STRANGER))
for name in ("last", "stop", "compact", "clear", "close", "archive"):
    add(f"button_{name}_closed", action(f"sess_{name}", CLOSED))
add("button_last_codex", action("sess_last", CODEX))
add("button_stop_codex", action("sess_stop", CODEX))
add("button_archive_live", action("sess_archive"))
add("button_archive_codex", action("sess_archive", CODEX))
add("button_archive_unknown", action("sess_archive", "ffffffff"))
add("button_archive_worker", action("sess_archive", WORKER), **R, store=RECORD,
    files={claude_file(WORKER): claude_transcript()})  # fmt: skip
add(
    "button_archive_home",
    action("sess_archive", CLOSED, container=HOME, channel=None, message=None),
)
FOOTER = {
    "block_id": "sess_footer",
    "elements": [
        {"action_id": "sess_refresh", "value": json.dumps({"all": True, "query": "login"})}
    ],
}
FILTERED = {"message": {"ts": PARENT, "blocks": [FOOTER]}}
add("button_archive_filtered", action("sess_archive", CLOSED, **FILTERED))
add("button_close_in_listing", action("sess_close", **FILTERED))
add("button_close_home", action("sess_close", container=HOME, channel=None, message=None))
add("button_close_ephemeral", action("sess_close", container={"type": "message", "is_ephemeral": True, "message_ts": PARENT, "channel_id": CONTROL}))  # fmt: skip
add("button_last_ephemeral", action("sess_last", container={"type": "message", "is_ephemeral": True, "message_ts": PARENT, "channel_id": CONTROL}))  # fmt: skip
add("button_last_in_thread", action("sess_last", message={"ts": REPLY, "thread_ts": PARENT, "blocks": []}))  # fmt: skip
add("button_last_home", action("sess_last", container=HOME, channel=None, message=None))
add("button_last_post_fails", action("sess_last"), slack={"fail": {"chat.postMessage": [1]}})
add("button_last_update_fails", action("sess_last"), slack={"fail": {"chat.update": [1]}})
for key in ("last", "stop", "compact", "clear", "close", "archive", "continue", "nada"):
    add(f"menu_{key}", menu(key))
add("menu_empty", menu("last", ""))
for value in ("{}", json.dumps({"live": True}), json.dumps({"query": "login"}), json.dumps({"query": "zzz"}), "{mal"):  # fmt: skip
    add(f"refresh_{len([s for s in SCENARIOS if s.startswith('refresh_')])}", action("sess_refresh", value))  # fmt: skip
add("refresh_home", action("sess_refresh", "{}", container=HOME, channel=None, message=None))
add("refresh_stranger", action("sess_refresh", "{}", user=STRANGER))
RUNNING = json.dumps({"sid": LIVE, "instr": "haz"})
add("refresh_continue_idle", action("sess_refresh_continue", RUNNING))
add("refresh_continue_busy", action("sess_refresh_continue", RUNNING),
    state={**STATE, "agents": [{**AGENT, "status": "busy"}]})  # fmt: skip
add("refresh_continue_broken", action("sess_refresh_continue", "{mal"))
META = {"sid": CLOSED, "channel": CONTROL, "thread_ts": PARENT}
add("modal_continue", view("continue_modal", META, typed("instr", "haz esto")))
add(
    "modal_continue_live", view("continue_modal", {**META, "sid": LIVE}, typed("instr", "haz esto"))
)
add("modal_continue_empty", view("continue_modal", META, typed("instr", " ")))
add("modal_continue_stranger", view("continue_modal", META, typed("instr", "x"), user=STRANGER))
add("modal_continue_bad_meta", view("continue_modal", {}, typed("instr", "x")))
add("modal_continue_post_fails", view("continue_modal", META, typed("instr", "x")), slack={"fail": {"chat.postMessage": [1]}})  # fmt: skip
add("modal_continue_final_fails", view("continue_modal", META, typed("instr", "x")), slack={"fail": {"chat.postMessage": [2]}})  # fmt: skip
CHOICE = {"model": {"val": {"type": "static_select", "selected_option": {"value": "opus"}}}}
add("modal_new", view("new_modal", META, typed("prompt", "haz esto")))
add("modal_new_model", view("new_modal", META, {**typed("prompt", "haz"), **CHOICE}))
add("modal_new_empty", view("new_modal", META, typed("prompt", "")))
add("modal_new_no_id", view("new_modal", META, typed("prompt", "x")), state={**STATE, "headless_sid": None})  # fmt: skip
add("modal_new_post_fails", view("new_modal", META, typed("prompt", "x")), slack={"fail": {"chat.postMessage": [1]}})  # fmt: skip
add("modal_new_missing_program", view("new_modal", META, typed("prompt", "x")), programs=["tmux", "pgrep"])  # fmt: skip
for who in (HUMAN, STRANGER):
    add(f"home_{who}", {"event": {"type": "app_home_opened", "tab": "home", "user": who}})
add("home_messages_tab", {"event": {"type": "app_home_opened", "tab": "messages", "user": HUMAN}})
add("home_empty", {"event": {"type": "app_home_opened", "tab": "home", "user": HUMAN}},
    state={**STATE, "agents": []})  # fmt: skip

# === mcp ======================================================================================
add("mcp_tools", {"mcp_tools": None}, **R)
add("mcp_read", {"mcp": ["slack_read_thread", {"channel": ALERTS, "thread_ts": PARENT, "limit": 5}]}, **R, slack=LISTING)  # fmt: skip
add("mcp_reply", {"mcp": ["slack_reply", {"channel": ALERTS, "thread_ts": PARENT, "text": "hola", "kind": "ask"}]}, **R, slack=LISTING)  # fmt: skip
add("mcp_reply_not_parent", {"mcp": ["slack_reply", {"channel": ALERTS, "thread_ts": "9.9", "text": "x", "kind": "ask"}]}, **R)  # fmt: skip
EDITABLE = {"threads": {REPLY: [message("a", HUMAN, PARENT), message("b", HUMAN, REPLY, thread_ts=PARENT)]}}  # fmt: skip
add("mcp_edit", {"mcp": ["slack_edit", {"channel": ALERTS, "message_ts": REPLY, "text": "x", "kind": "ask"}]}, **R, slack=EDITABLE)  # fmt: skip
add("mcp_edit_parent", {"mcp": ["slack_edit", {"channel": ALERTS, "message_ts": PARENT, "text": "x", "kind": "ask"}]}, **R, slack=LISTING)  # fmt: skip
for channel in (CONTROL, "D0PRIVATE", ""):
    add(f"mcp_unwatched_{channel or 'empty'}", {"mcp": ["slack_reply", {"channel": channel, "thread_ts": PARENT, "text": "x", "kind": "ask"}]}, **R, slack=LISTING)  # fmt: skip
add("mcp_unknown", {"mcp": ["slack_other", {"channel": ALERTS}]}, **R)

# === the command ==============================================================================


def cli(name: str, *runs: str, **more: Any) -> None:
    add(f"cli_{name}", *[{"cli": ["--json", *r.split("|")]} for r in runs], no_service=True, **more)


cli("sessions_list", "sessions|list", "sessions|list|--live", "sessions|list|--engine|codex",
    "sessions|list|--engine|nope", "sessions|list|--query|login", "sessions|list|--this-project|--limit|1")  # fmt: skip
cli("sessions_last", f"sessions|last|{LIVE[:8]}", f"sessions|last|{CODEX[:8]}", "sessions|last|ffffffff",
    "sessions|last|deadbeef")  # fmt: skip
cli("sessions_send", f"sessions|send|{CLOSED[:8]}|haz|esto", f"sessions|send|{CLOSED[:8]}|haz|--dry-run",
    f"sessions|send|{CLOSED[:8]}|haz|esto|--confirm-prod-write", f"sessions|send|{CLOSED[:8]}| |--confirm-prod-write",
    f"sessions|send|{CLOSED[:8]}|haz|--fork|--confirm-prod-write", f"sessions|send|{LIVE[:8]}|haz|--wait|5|--confirm-prod-write",
    f"sessions|send|{CODEX[:8]}|haz|--confirm-prod-write")  # fmt: skip
for word in ("stop", "close"):
    cli(f"sessions_{word}", f"sessions|{word}|{LIVE[:8]}", f"sessions|{word}|{LIVE[:8]}|--dry-run",
        f"sessions|{word}|{CLOSED[:8]}|--confirm-prod-write", f"sessions|{word}|ffffffff|--confirm-prod-write")  # fmt: skip
cli("sessions_stop_live", f"sessions|stop|{LIVE[:8]}|--confirm-prod-write")
cli("sessions_new", "sessions|new|haz|algo", "sessions|new|haz|--dry-run", "sessions|new|haz|algo|--confirm-prod-write",
    "sessions|new|haz|--model|opus|--confirm-prod-write", "sessions|new| |--confirm-prod-write")  # fmt: skip
cli("sessions_new_headless", "sessions|new|haz|--headless", "sessions|new|haz|--headless|--dry-run",
    "sessions|new|haz|--headless|--confirm-prod-write", "sessions|new|haz|--headless|--model|opus|--confirm-prod-write")  # fmt: skip
cli(
    "sessions_new_headless_fails",
    "sessions|new|haz|--headless|--confirm-prod-write",
    programs=["tmux"],
)
cli("sessions_notify", "sessions|notify", "sessions|notify|--dry-run", "sessions|notify|--confirm-prod-write",
    "sessions|notify|--live|--channel|C0X|--confirm-prod-write")  # fmt: skip
cli("sessions_notify_no_channel", "sessions|notify|--dry-run", env={"SLACK_CHANNEL_ID": None})
BUSY_THREAD = {**thread(message("pon un modal", HUMAN, REPLY), message("ignórame", STRANGER, "1796299001.1")),
               "history": {CONTROL: [[message("x", BOT, PARENT, reply_count=2)]]}}  # fmt: skip
cli(
    "replies_read",
    f"replies|read|--ts|{PARENT}",
    "replies|read",
    "replies|read|--limit|5",
    slack=BUSY_THREAD,
)
cli("replies_read_top", "replies|read", slack={"history": {CONTROL: [[message(f"{CLOSED[:8]} haz", HUMAN, TOP)]]}})  # fmt: skip
cli("replies_read_none", "replies|read", "replies|process", slack={"history": {CONTROL: [[]]}})
cli("replies_process", f"replies|process|--ts|{PARENT}", f"replies|process|--ts|{PARENT}|--dry-run",
    f"replies|process|--ts|{PARENT}|--confirm-prod-write", slack=BUSY_THREAD)  # fmt: skip
cli("replies_process_files", f"replies|process|--ts|{PARENT}|--confirm-prod-write", downloads=DOWNLOADS,
    slack=thread(message("mira", HUMAN, REPLY, files=[SHOT])))  # fmt: skip
cli("replies_process_outsider_parent", f"replies|read|--ts|{PARENT}",
    slack=thread(message("sigue", HUMAN, REPLY), parent=message(f"{LIVE[:8]}", STRANGER, PARENT)))  # fmt: skip
cli("channel_clean", "channel|clean", "channel|clean|--dry-run", "channel|clean|--confirm-prod-write",
    slack={"history": {CONTROL: [[message("a", BOT, PARENT, reply_count=1)], [message("b", BOT, TOP)]]},
           **thread(message("r", HUMAN, REPLY))})  # fmt: skip
LEDGER = {**item(f"{ALERTS}:{TOP}"), **item(f"{QA}:{TOP2}", "done", "question", by="x")}
LINK = f"https://team.slack.com/archives/{ALERTS}/p{TOP.replace('.', '')}"
cli("items_list", "items|list", "items|list|--status|done", "items|list|--kind|alert", "items|list|--kind|nope",
    "items|list|--json", items=LEDGER)  # fmt: skip
cli("items_get", f"items|get|{ALERTS}:{TOP}", f"items|get|{LINK}", f"items|get|{LINK}?thread_ts={TOP}&cid={ALERTS}",
    "items|get|C0X:1.1", "items|get|nada", items=LEDGER)  # fmt: skip
cli("items_set", f"items|set|{ALERTS}:{TOP}|--status|in-progress", f"items|set|{ALERTS}:{TOP}|--handler|h1|--note|n|--by|me",
    f"items|set|{QA}:{TOP2}|--status|nope", f"items|set|{QA}:{TOP2}|--status|skipped", f"items|set|{ALERTS}:{TOP}",
    f"items|set|{ALERTS}:{TOP}|--handler| ", f"items|set|{LINK}|--status|Resuelto|--json", "items|set|C0X:1.1|--status|done", items=LEDGER)  # fmt: skip
cli("items_corrupt", "items|list", files={"home/state/items.json": "{mal"})
cli("routes_check", "routes|check", "routes|check|--json", routes=ALL_ROUTES)
cli(
    "routes_check_workers",
    "routes|check|--workers",
    routes=ALL_ROUTES,
    store=RECORD,
    state=with_worker(),
)
cli("routes_check_background", "routes|check|--workers", routes=B["routes"])
cli("routes_check_file", "routes|check|--file|<F>", routes=ALL_ROUTES)
cli("routes_check_none", "routes|check")
cli("routes_check_env", "routes|check", env=OLD_ENV)
cli("routes_check_both", "routes|check", routes=route(), env=OLD_ENV)
for name, bad in {
    "mode": route(permission_mode="x"), "missing": route(session=None), "cwd": route(cwd="/no/such"),
    "unknown": route(colour="red"), "dup": route() + route(), "toml": "[[route", "empty": "x = 1",
    "stray": route(channel_triggers={"C0OTHER": "*"}), "settings": route(settings="/no/such"),
    "tmuxname": route(session="a.b"), "from": route(**{"from": [HUMAN]}), "bool": route(bare="x"),
}.items():  # fmt: skip
    cli(f"routes_bad_{name}", "routes|check", routes=bad)
cli("routes_bad_env", "routes|check", env={**OLD_ENV, "SLACK_ALERTS_SESSION_NAME": None})
cli("remote", "remote-control|check|--session|nobody", "remote-control|check|--all", "remote-control|check",
    "remote-control|check|--session|a|--session|a|--json")  # fmt: skip
cli("remote_routes", "remote-control|check", routes=route())
cli("worker_restart", "worker|restart", "worker|restart|--dry-run", "worker|restart|--session|nope",
    "worker|restart|--session|support-worker", routes=route(), store=RECORD, state=with_worker())  # fmt: skip
cli("worker_restart_for_real", "worker|restart|--confirm-prod-write", routes=route(), store=RECORD,
    state=with_worker(), files={claude_file(WORKER): claude_transcript()})  # fmt: skip
cli("worker_restart_busy", "worker|restart|--confirm-prod-write", routes=route(), store=RECORD,
    state=with_worker(status="busy"))  # fmt: skip
cli("worker_restart_no_record", "worker|restart", routes=route())
cli("worker_restart_no_routes", "worker|restart")
cli("worker_restart_background", "worker|restart|--session|support-worker", routes=B["routes"])
cli("worker_doctor", "worker|doctor", "worker|doctor|--json", routes=route(), store=RECORD, state=with_worker())  # fmt: skip
cli("worker_doctor_tainted", "worker|doctor", routes=route(), store=RECORD,
    state={**with_worker(), "agents": [worker_agent(), worker_agent(pid=900777)], "tmux_env": ["CLAUDECODE=1"]})  # fmt: skip
cli("health", "health")
cli("health_nothing", "health", programs=["pgrep"])
cli("check", "check")
cli("check_routes", "check", routes=ALL_ROUTES)
cli("check_no_token", "check", env={"SLACK_BOT_TOKEN": None})
cli("check_bad_routes", "check", routes=route(session=None))
cli("serve_dry", "serve", "serve|--dry-run")
cli("serve_no_channel", "serve|--dry-run", env={"SLACK_CHANNEL_ID": None})
cli("serve_no_programs", "serve|--dry-run", "serve|--confirm-prod-write", programs=["pgrep"])
cli("serve_no_tmux", "serve|--dry-run", programs=["claude", "pgrep"])
cli("service_unit", "service-unit|--binary|/opt/slackbridge", "service-unit|--binary|/x|--env-file|/y|--unit-name|z.service")  # fmt: skip
add("cli_surface", {"surface": None}, no_service=True)
cli("usage", "nope", "sessions|nope", "items|set", "sessions|list|--nope")


for scenario in SCENARIOS.values():
    for one in scenario["steps"]:
        if one.get("cli"):
            one["cli"] = [
                a.replace("<F>", "../home/.config/slackbridge/routes.toml") for a in one["cli"]
            ]
