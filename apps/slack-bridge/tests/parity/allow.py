# ruff: noqa: E501 - the expected sentences are quoted whole
"""Every difference from the reference there may be, and why.

Each rule says exactly what it accepts, and :mod:`test_parity` fails on a difference no rule
accepts and on a rule nothing needs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from runner import Difference


@dataclass(frozen=True)
class Rule:
    name: str
    reason: str
    stream: str
    scenario: str
    """A pattern of the scenarios it is about."""
    accepts: Callable[[list[Any], list[Any]], bool]

    def covers(self, found: Difference) -> bool:
        return (
            found.stream == self.stream
            and re.fullmatch(self.scenario, found.scenario) is not None
            and self.accepts(found.old, found.new)
        )


def text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def replaced(*pairs: tuple[str, str]) -> Callable[[list[Any], list[Any]], bool]:
    """The same once each pattern of ``pairs`` is replaced in the old, and every one is there."""

    def accepts(old: list[Any], new: list[Any]) -> bool:
        before = text(old)
        for pattern, with_ in pairs:
            if not re.search(pattern, before):
                return False
            before = re.sub(pattern, lambda _, text=with_: text, before)
        return before == text(new)

    return accepts


def only_new(*patterns: str) -> Callable[[list[Any], list[Any]], bool]:
    """Nothing before; now exactly these, in order."""

    def accepts(old: list[Any], new: list[Any]) -> bool:
        return (
            not old
            and len(new) == len(patterns)
            and all(re.search(p, text(n)) for p, n in zip(patterns, new, strict=True))
        )

    return accepts


def only_old(*patterns: str) -> Callable[[list[Any], list[Any]], bool]:
    return lambda old, new: only_new(*patterns)(new, old)


def without(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        return {k: without(v, key) for k, v in value.items() if k != key}
    return [without(v, key) for v in value] if isinstance(value, list) else value


def tools_grew(old: list[Any], new: list[Any]) -> bool:
    """The same tools, each keeping its old properties, plus the ones named here."""
    if not (old and new and old[0][0] == new[0][0] == "mcp tools"):
        return False
    before = {t["name"]: t for t in old[0][1]}
    after = {t["name"]: t for t in new[0][1]}
    if set(after) - set(before) != {"slack_read_channel"} or set(before) - set(after):
        return False
    return all(
        set(t["schema"]["properties"]) <= set(after[n]["schema"]["properties"])
        and t["schema"]["required"] == after[n]["schema"]["required"]
        for n, t in before.items()
    )


def answer_adds_kind(old: list[Any], new: list[Any]) -> bool:
    """The same answer, with the reply's `kind` reported as one of the three."""
    payloads = [part for entry in new for part in entry if isinstance(part, dict)]
    return (
        bool(payloads)
        and all(p.get("kind") in ("answer", "ask", "escalate") for p in payloads)
        and without(new, "kind") == old
    )


RENAMED = r"(?<![\w./-])slack-bridge(?= )"
"""The command a person or a worker is told to type is ``slack-bridge`` now; ``slackbridge`` is
its old name and still runs it. That one word is in every hand-over, hint and notice, so it is
read back as the old name in everything the new side did before the two are compared, rather
than said again by a rule per scenario. Only the command followed by its arguments: a path, a
unit name or ``plugin_slack-bridge_…`` is not the command, and is compared as it is.

It is applied to each string, not to the JSON text: there a command at the start of a line
follows an escaped ``\\n``, whose ``n`` the lookbehind takes for part of a word."""


def _renamed(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(RENAMED, "slackbridge", value)
    if isinstance(value, dict):
        return {_renamed(k): _renamed(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_renamed(v) for v in value]
    return value


def renamed(side: dict[str, Any]) -> dict[str, Any]:
    """The new side, with the command written by its old name."""
    found: dict[str, Any] = _renamed(side)
    return found


ALERTS, LEDGER = "home/state/alerts.json", "home/state/items.json"


def launch_remembered(old: list[Any], new: list[Any]) -> bool:
    """Everything the same, except a ``launched`` time per worker in the state file."""
    [one], [two] = json.loads(json.dumps([old, new]))
    state = two.get(ALERTS, {})
    times = state.pop("launched", None)
    # Writing it writes the file whole: empty tables the old code left out are spelled out.
    for key in [k for k, v in state.items() if v == {} and k not in one.get(ALERTS, {})]:
        del state[key]
    return bool(times) and all(isinstance(t, float) for t in times.values()) and one == two


SEVERAL = r"routes file [^\"]*: route '[a-z]+': several worker runtimes are installed \(claude, codex\) and it names none: using 'claude'; add worker = 'claude' to it, or set default_worker"


def _unwarned(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _unwarned(v) for k, v in value.items()}
    if isinstance(value, list):
        return [
            _unwarned(v) for v in value if not (isinstance(v, str) and re.fullmatch(SEVERAL, v))
        ]
    return value


def names_its_runtime(old: list[Any], new: list[Any]) -> bool:
    """The same output, plus one warning per route that names no runtime, and each route's
    agent and plugin folders, which these routes do not have."""
    for key, empty in (("agent", "null"), ("plugin_dirs", "\\[\\]")):
        said = re.findall(rf'"{key}": (null|\[[^\]]*\]|"[^"]*")', text(new))
        if any(not re.fullmatch(empty, value) for value in said):
            return False
    plain = without(without(_unwarned(new), "agent"), "plugin_dirs")
    return re.search(SEVERAL, text(new)) is not None and plain == old


def doctor_per_runtime(old: list[Any], new: list[Any]) -> bool:
    """The Claude report unchanged, under ``runtimes``, beside an empty Codex one."""
    [[args, code, body]], [[args2, code2, body2]] = old, new
    data = body2.get("data", {})
    runtimes = data.get("runtimes", {})
    return (
        (args, code) == (args2, code2)
        and runtimes.get("claude") == body["data"]
        and runtimes.get("codex") == {"ok": True, "workers": []}
        and data.get("ok") == body["data"]["ok"]
    )


def still_queued(old: list[Any], new: list[Any]) -> bool:
    """Everything the same, except that the one alert waits instead of having been handed over."""
    [one], [two] = json.loads(json.dumps([old, new]))
    waiting = two[ALERTS]["pending"].pop("support-worker", [])
    return (
        one == two
        and [e["key"] for e in waiting] == list(two[LEDGER]["items"])
        and all(
            e["source"] == "slack" and e["prompt"].startswith("[alerta Slack]") for e in waiting
        )
    )


def waits_instead_of_failing(old: list[Any], new: list[Any]) -> bool:
    """Everything the same, except that each alert is queued, in order, and not a failed one."""
    [one], [two] = json.loads(json.dumps([old, new]))
    for entry in one[LEDGER]["items"].values():
        last = entry["history"].pop()
        if (last["status"], entry["status"]) != ("dispatch-error", "dispatch-error"):
            return False
        entry["status"], entry["note"] = "dispatched", ""
    if two[ALERTS]["pending"].keys() != {"support-worker"}:
        return False
    keys = [e["key"] for e in two[ALERTS]["pending"].pop("support-worker")]
    return list(dict.fromkeys(keys)) == list(one[LEDGER]["items"]) and without(
        one, "updated_at"
    ) == without(two, "updated_at")


def told_as_waiting(*pairs: tuple[str, str]) -> Callable[[list[Any], list[Any]], bool]:
    """The same notice, cause and advice; it says the alerts are queued, not lost."""

    def accepts(old: list[Any], new: list[Any]) -> bool:
        head = r":hourglass_flowing_sand: El agente `support-worker` no puede recibir ahora\. "
        head += r"En cola \(\d+\): .*?; se entregarán solos cuando se libere\."
        lost = r":warning: No se pudo responder el mensaje/thread .*? porque el agente "
        lost += r"`support-worker` no está disponible\."
        before = re.sub(lost, "@", text(old))
        for pattern, with_ in pairs:
            before = before.replace(pattern, with_)
        after = re.sub(head, "@", text(new))
        return "@" in before and before == after

    return accepts


def recorded_as_failed(why: str) -> Callable[[list[Any], list[Any]], bool]:
    """Everything the same, except one last history record, the status and the note saying so."""

    def accepts(old: list[Any], new: list[Any]) -> bool:
        [one], [two] = json.loads(json.dumps([old, new]))
        for entry in two[LEDGER]["items"].values():
            last = entry["history"].pop()
            if (last["status"], last["by"]) != ("dispatch-error", "bridge"):
                return False
            if entry["status"] != "dispatch-error" or entry["note"] != why:
                return False
            entry["status"], entry["note"] = "dispatched", ""
        return without(one, "updated_at") == without(two, "updated_at")

    return accepts


def _health(value: list[Any]) -> list[Any]:
    """``health`` without what a requirement is called and says."""
    shown = json.loads(json.dumps(value))
    for run in shown:
        for row in run[2]["data"]["requirements"]:
            for key in ("requirement", "purpose", "install", "binary"):
                row.pop(key)
    return shown


def health_rows(old: list[Any], new: list[Any]) -> bool:
    """The same answer, with one row per program of each engine instead of three fixed ones."""
    before, after = _health(old), _health(new)
    for one, two in zip(before, after, strict=True):
        rows_old, rows_new = one[2]["data"].pop("requirements"), two[2]["data"].pop("requirements")
        if not rows_old or {tuple(sorted(r)) for r in rows_new} != {tuple(sorted(rows_old[0]))}:
            return False
    return before == after


def refusal(old: list[Any], new: list[Any]) -> bool:
    """The same refusal and exit code; which programs it names is each engine's own list."""
    for one, two in zip(old, new, strict=True):
        if one[:2] != two[:2] or {one[2]["error"], two[2]["error"]} != {"ConfigError"}:
            return False
        if not all(
            re.match(r"cannot start: .* not installed$", x[2]["message"]) for x in (one, two)
        ):
            return False
    return True


ROUTE = r'no injection route for pid 900101[^"]*'
AMBIGUOUS = r"El id '\w+' corresponde a 2 sesiones de (Claude|Codex); escribe más de él: [0-9a-f-]+, [0-9a-f-]+"
GATEWAYS_WORDS = "the session manager says it, so it names neither Slack nor its command; same error, same exit code"
NO_TERMINALS = "a channel does not know which kinds of terminal or worker there are"


def in_their_own_chat(old: list[Any], new: list[Any]) -> bool:
    """The same calls, in the chat of who pressed, which is asked for first."""
    asked = [c for c in new if c[0] == "conversations.open"]
    rest = [c for c in new if c[0] != "conversations.open"]
    return bool(asked) and text(rest).replace("DU0OPERATOR", "C0CONTROL") == text(old)


def prompt_is_chunked(old: list[Any], new: list[Any]) -> bool:
    """The prompt is typed in safe chunks, with an explicit submit between chunks."""
    if not old or not new:
        return False
    old_text = [entry[6] for entry in old if len(entry) > 6 and entry[1:5] == ["send-keys", "-t", entry[3], "-l"]]
    new_text = [entry[6] for entry in new if len(entry) > 6 and entry[1:5] == ["send-keys", "-t", entry[3], "-l"]]
    if not old_text or not new_text:
        return False
    joined = " ".join(value for value in new_text if value != "\u001b\r")
    before = re.sub(r"\s+", " ", " ".join(old_text)).strip()
    after = re.sub(r"\s+", " ", joined).strip()
    return after == before and any(value == "\u001b\r" for value in new_text)


IDLE_STOP = r"(button|menu)_stop|reply_word_(stop|Detener|cancel)|cli_sessions_stop_live"
STOP_SAID = (
    r"⏹️ Interrupción enviada a 0a1b2c3d \(tmux:main:0\.0 \(ESC\)\)"
    r"|stop no soportado para este terminal \(usa tmux/Konsole/VS Code-bridge\)"
)
IDLE = (
    "only a session at work is stopped: ESC answers an open prompt, and twice on an idle session "
    "opens a menu (claude-sessions). One at work is still sent it: button_stop_at_work is equal"
)

RULES: tuple[Rule, ...] = (
    *(
        Rule(
            f"an idle session is not stopped, {stream}",
            IDLE,
            stream,
            rf"{IDLE_STOP}|reply_stop_no_route",
            replaced((STOP_SAID, "`0a1b2c3d` no está trabajando ahora")),
        )
        for stream in ("slack", "cli")
    ),
    Rule(
        "an idle session is sent no ESC",
        IDLE,
        "programs",
        IDLE_STOP,
        only_old(r'^\["tmux", "send-keys", "-t", "main:0\.0", "Escape"'),
    ),
    Rule(
        "a button of Home answers in private",
        "asked for: what one person pressed in Home goes to the app's Messages tab, theirs alone, "
        "and no longer to the control channel",
        "slack",
        r"button_(close|last)_home",
        in_their_own_chat,
    ),
    Rule(
        "no slash commands",
        "asked for: Slack shows an app's commands in every channel of the workspace, so the three "
        "there were are gone, and three handlers fewer are registered",
        "cli",
        r"cli_check(_routes)?",
        replaced((r'"listeners_registered": 18', '"listeners_registered": 15')),
    ),
    Rule(
        "codex end of options",
        "`--` before the prompt: one that is a subcommand's name or starts with a dash was read "
        "as an instruction to the CLI (decided in codex-sessions)",
        "programs",
        r"top_.*|reply_codex.*|cli_sessions_send",
        lambda old, new: [[a for a in run if a != "--"] for run in new] == old,
    ),
    Rule(
        "codex missing",
        "the configured program's name instead of a fixed one (decided in codex-sessions)",
        "slack",
        "top_codex_missing_program",
        replaced((r"codex CLI not found on PATH", "codex program 'codex' not found")),
    ),
    Rule(
        "no injection route",
        "English before and after; it now says which hosts were tried (decided in terminals)",
        "slack",
        "reply_no_injection_route",
        lambda old, new: (
            re.sub(ROUTE, "X", text(old)) == re.sub(ROUTE, "X", text(new))
            and "none of the enabled hosts" in text(new)
        ),
    ),
    Rule(
        "ambiguous id, thread",
        "asked for: the same in a thread, where silence read as a dead bridge",
        "slack",
        r"reply_ambiguous_(claude|codex)",
        only_new(AMBIGUOUS),
    ),
    Rule(
        "ambiguous id, command line",
        "asked for: the same in `sessions last`",
        "cli",
        "cli_sessions_last",
        lambda old, new: (
            re.sub(AMBIGUOUS, "X", text(new))
            == re.sub(r"session not found: 'deadbeef'", "X", text(old))
        ),
    ),
    Rule(
        "long thread",
        "the reply that arrived comes with its event, so it is not read back from Slack when the "
        "thread is longer than one page",
        "slack",
        "reply_long_thread",
        only_old(r'"conversations.replies".*"inclusive": true'),
    ),
    Rule(
        "note that cannot be posted",
        "the failure is logged instead of ending the thread with a traceback; nothing is "
        "dispatched either way",
        "errors",
        "reply_note_fails",
        only_old("scripted_failure"),
    ),
    Rule(
        "queued entries name their channel",
        "a `source` key in each queued entry, so a notice goes back through the channel it came "
        "from; the old code ignores it, so a rollback reads the queue",
        "files",
        r"deliver_relaunch_mid_turn|background_busy",
        lambda old, new: without(new, "source") == old and without(new, "source") != new,
    ),
    Rule(
        "agents view is not killed",
        "a pane showing the agents view is left alone (claude-sessions): the old code relaunched "
        "the worker, killing the view the operator was looking at",
        "programs",
        "deliver_agents_view",
        only_old('"kill-session"', '"new-session"'),
    ),
    Rule(
        "agents view is announced once",
        "and the operator is told what waits, once",
        "slack",
        r"deliver_agents_view(_then_closed)?",
        only_new(r"En cola \(1\).*shows the agents view.*abrir el worker en `tmux attach"),
    ),
    Rule(
        "agents view keeps the queue",
        "and the alert waits in the queue, its item untouched in the ledger",
        "files",
        "deliver_agents_view",
        still_queued,
    ),
    Rule(
        "prompts are typed in chunks",
        "long or attachment-bearing prompts are submitted as safe chunks, preserving their text "
        "while avoiding terminal truncation",
        "programs",
        r"reply_.*|alert_.*|deliver_agents_view_then_closed",
        prompt_is_chunked,
    ),
    Rule(
        "refused typing is announced",
        "a failed `tmux send-keys` is a failure (terminals): it was reported as delivered",
        "slack",
        "deliver_typing_refused",
        only_new("inject failed: tmux refused"),
    ),
    Rule(
        "refused typing is recorded",
        "and the ledger says so",
        "files",
        "deliver_typing_refused",
        recorded_as_failed("inject failed: tmux refused the keys for support-worker:0.0: exit 1"),
    ),
    Rule(
        "open dialog is announced",
        "asked for: once per episode, saying the messages are queued. Nothing is typed into the "
        "dialog (claude-sessions): the old code answered it with the prompt",
        "slack",
        "deliver_waiting_dialog",
        only_new("has a dialog open.*responder el diálogo"),
    ),
    Rule(
        "a conflict in the drain is announced",
        "the old drainer had no Slack client, so a queue that failed there failed in silence",
        "slack",
        "deliver_drain_fails",
        only_new(r":hourglass_flowing_sand: .*En cola \(7\).*slackbridge worker restart"),
    ),
    Rule(
        "a conflict in the drain keeps the queue",
        "and it was dropped; now it waits",
        "files",
        "deliver_drain_fails",
        lambda old, new: (
            old[0][ALERTS]["pending"] == {}
            and [e["key"] for e in new[0][ALERTS]["pending"]["support-worker"]]
            == [f"C0ALERTS:{i}.1" for i in range(7)]
        ),
    ),
    Rule(
        "a conflict keeps the queue",
        "asked for: nothing was typed, so the alert waits instead of being dropped",
        "files",
        r"deliver_(conflict_(no_record|other_session|no_claude|other_command)|backend_down|"
        r"continued_in|parked_pane|notice_cooldown|notice_fails_then_next|failed_reply|"
        r"old_record_shape)|start_catch_up_worker_down",
        waits_instead_of_failing,
    ),
    Rule(
        "a conflict is told as waiting",
        "and the notice says so, with the same cause and advice",
        "slack",
        r"deliver_(conflict_(no_record|other_session|no_claude)|backend_down|continued_in|"
        r"parked_pane|notice_cooldown|notice_fails_then_next|failed_reply|old_record_shape)",
        told_as_waiting(),
    ),
    Rule(
        "a conflict at the catch-up says what is queued",
        "the old notice of the start, same cause, silenced it",
        "slack",
        "start_catch_up_worker_down",
        only_new(r":hourglass_flowing_sand: .*En cola \(1\).*not ours, left alone"),
    ),
    Rule(
        "advice names the configured command",
        "asked for: the `command` setting, which SLACKBRIDGE_BIN is the old name of",
        "slack",
        "deliver_conflict_other_command",
        told_as_waiting(("`slackbridge worker restart`", "`/opt/bin/slackbridge worker restart`")),
    ),
    Rule(
        "item key hint",
        GATEWAYS_WORDS,
        "cli",
        "cli_items_get",
        replaced(
            ("CHANNEL:TS", "CHANNEL:MESSAGE"),
            ("a Slack message permalink", "a link to the message"),
        ),
    ),
    Rule(
        "ledger hint",
        GATEWAYS_WORDS,
        "cli",
        "cli_items_set",
        replaced(("`slackbridge items list`", "`items list`")),
    ),  # fmt: skip
    Rule(
        "routes hint",
        GATEWAYS_WORDS,
        "cli",
        "cli_routes_bad_empty",
        replaced(("`slackbridge routes example`", "`routes example`")),
    ),  # fmt: skip
    Rule(
        "which workers restart",
        NO_TERMINALS,
        "cli",
        r"cli_worker_restart.*",
        lambda old, new: (
            text(old)
            .replace("is not a tmux worker", "is not a worker to restart")
            .replace("tmux workers are", "workers are")
            == text(new)
        ),
    ),
    Rule(
        "health rows",
        "each engine lists the programs it needs; the bridge named Claude, Codex and tmux itself. "
        "Their names, purposes and install lines are not compared",
        "cli",
        r"cli_health.*",
        health_rows,
    ),
    Rule(
        "what is missing",
        "the same: `serve` refuses with the same error and code, naming the engines' own lists. "
        "Which programs it names, and how, is not compared",
        "cli",
        r"cli_serve_no_(programs|tmux)",
        refusal,
    ),
    Rule(
        "unit comment",
        "a comment of the unit named Claude and Codex",
        "cli",
        "cli_service_unit",
        replaced(
            (
                r"# The claude and codex CLIs must be reachable: claude is in ~/\.local/bin, codex"
                r"\\n# under a versioned nvm node bin, and a minimal systemd environment has "
                r"neither\.",
                "# The agents' programs must be reachable: they may be in ~/.local/bin or under a "
                r"versioned\n# directory, and a minimal systemd environment has neither.",
            )
        ),
    ),
    Rule(
        "new commands",
        "`config show` and `config example`, which every product has (ARCHITECTURE)",
        "cli",
        "cli_surface",
        lambda old, new: not old and all(re.match(r'\["config', text(n)) for n in new),
    ),
    Rule(
        "mcp tools grew",
        "slack_read_channel is new (agent-plugins #5); slack_reply and slack_edit take kind and "
        "sources for the grounding check (#6). Old properties and requirements are unchanged",
        "answers",
        "mcp_tools",
        tools_grew,
    ),
    Rule(
        "reply and edit report their kind",
        "the grounding check depends on it, so the result says which one was applied (#6)",
        "answers",
        "mcp_(reply|edit)",
        answer_adds_kind,
    ),
    Rule(
        "launches are remembered",
        "the state file keeps when each worker was last launched (`launched`, agent-plugins #11), "
        "so a launch by a command and one by the service share the grace; an older reader "
        "ignores the key",
        "files",
        r".*",
        launch_remembered,
    ),
    Rule(
        "a second runtime asks routes to name theirs",
        "with the Codex worker runtime installed beside Claude's, a route that names none still "
        "gets Claude's, and every command that reads the routes says so, naming the fix",
        "cli",
        r"cli_routes_.*",
        names_its_runtime,
    ),
    Rule(
        "several Slack apps",
        "the group that shows the apps of the apps file, and the option that says which one a "
        "one-shot command acts as; without that file there is one app and nothing to say",
        "cli",
        "cli_surface",
        lambda old, new: (
            not old
            and bool(new)
            and all(
                e.split(" ")[0].rstrip(":") == "apps" or e.endswith(": --app (optional)")
                for [e] in new
            )
        ),
    ),
    Rule(
        "an item is also set over MCP",
        "the same refusals, said without the command line's option names: the session manager "
        "gives them to its MCP tools too (agent-plugins #27)",
        "cli",
        "cli_items_set",
        lambda old, new: (
            text(old)
            .replace(
                "pass --status, --note and/or --handler", "give a status, a note and/or a handler"
            )
            .replace("empty --handler", "empty handler")
            == text(new)
            != text(old)
        ),
    ),
    Rule(
        "doctor reports per runtime",
        "with two worker runtimes installed, each diagnoses its own workers; Claude's report is "
        "the old one, unchanged, and Codex has none to diagnose",
        "cli",
        r"cli_worker_doctor.*",
        doctor_per_runtime,
    ),
)
