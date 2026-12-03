"""The programs an installation drives, over one JSON state file: ``claude``, ``codex``,
``tmux`` and ``pgrep`` are this file under their names. Every call is logged.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

WORLD = Path(os.environ["PARITY_WORLD"])
STATE = WORLD / "state.json"


def load() -> dict[str, Any]:
    found: dict[str, Any] = json.loads(STATE.read_text())
    return found


def save(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state))


def claude(args: list[str], state: dict[str, Any]) -> int:
    if args[:1] == ["agents"]:
        if state.get("agents_fail"):
            print("Please run /login")
            return 1
        print(json.dumps(state["agents"]))
        return 0
    if args[:1] == ["stop"]:
        state["agents"] = [
            {k: v for k, v in a.items() if k != "pid"}
            if args[1] in (a.get("id"), a.get("sessionId"))
            else a
            for a in state["agents"]
        ]
        save(state)
        print("stopped")
        return int(state.get("stop_exit", 0))
    if args[:1] == ["--bg"]:
        if state.get("bg_exit"):
            print("bg refused", file=sys.stderr)
        return int(state.get("bg_exit", 0))
    if "--output-format" in args:
        print(json.dumps({"session_id": state.get("headless_sid"), "result": state["answer"]}))
        return 0
    print(state["answer"])
    return int(state.get("resume_exit", 0))


def codex(args: list[str], state: dict[str, Any]) -> int:
    if "--json" in args:
        print(json.dumps({"type": "thread.started", "thread_id": state.get("codex_sid")}))
        item = {"type": "agent_message", "text": state["answer"]}
        print(json.dumps({"type": "item.completed", "item": item}))
    else:
        print(state["answer"])
    return int(state.get("codex_exit", 0))


def option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1] if name in args else ""


def tmux(args: list[str], state: dict[str, Any]) -> int:
    sessions = state["tmux"]
    target = option(args, "-t").lstrip("=").split(":")[0]
    if args[0] == "has-session":
        return 0 if target in sessions else 1
    if args[0] == "list-panes":
        if "-a" in args:
            for name, pane in sessions.items():
                print(f"{pane['pid']} {name}:0.0")
        elif target in sessions:
            print(sessions[target]["pid"])
        return 0
    if args[0] == "capture-pane":
        print(sessions.get(target, {}).get("screen", ""))
        return 0
    if args[0] == "kill-session":
        sessions.pop(target, None)
        save(state)
        return 0
    if args[0] == "show-environment":
        print("\n".join(state.get("tmux_env", [])))
        return 0
    if args[0] == "new-session":
        return launch(args, state)
    if args[0] == "send-keys" and args[-1] == "Enter":
        pane = sessions.get(target) or {}
        if state.get("typing_exit"):
            return int(state["typing_exit"])
        if pane.get("answers"):
            line = {"type": "assistant", "message": {"content": pane["answers"]}}
            with open(WORLD / pane["transcript"], "a") as out:
                out.write("\n" + json.dumps(line))
    return 0


def launch(args: list[str], state: dict[str, Any]) -> int:
    if state.get("launch_exit"):
        print("no space for new pane", file=sys.stderr)
        return int(state["launch_exit"])
    name, pid = option(args, "-s"), 900500 + len(state["tmux"])
    sid = option(args, "--resume") or option(args, "--session-id")
    state["tmux"][name] = {"pid": pid, "screen": state.get("footer", "auto mode on")}
    state["agents"].append(
        {
            "pid": pid,
            "sessionId": state.get("launched_sid") or sid,
            "kind": "interactive",
            "status": "idle",
            "name": name,
            "cwd": option(args, "-c"),
            "startedAt": 1796300000000,
        }
    )
    save(state)
    return 0


def main() -> int:
    name, args = Path(sys.argv[0]).name, sys.argv[1:]
    with open(WORLD / "programs.jsonl", "a") as out:
        out.write(json.dumps([name, *args, {"cwd": os.getcwd()}]) + "\n")
    state = load()
    if name == "pgrep":
        return 0 if state.get("vscode") else 1
    return {"claude": claude, "codex": codex, "tmux": tmux}[name](args, state)


raise SystemExit(main())
