"""A stand-in for `agent-sessions --json`: two sessions, one history, and the refusals."""

import json
import os
import sys
import time

FORMATTED = """## What changed

The check **passes** now; see `make check` and [the docs](https://example.com/docs).

1. Fixed the parser
2. Added a test

```bash
make check --verbose --with-a-long-option --and-another-long-option
```

| Part | State |
|---|---|
| Parser | done |"""
CONTEXT = "\n\nContext (JSON, from the application):\n{}"
KEPT = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
"""A chat on a model that remembers nothing, as its program keeps it."""


def chats():
    """What the scripted channel of the browser test was told and answered: ``{sid: chat}``."""
    try:
        with open(os.environ.get("FAKE_CHATS") or "", encoding="utf-8") as file:
            return json.load(file)
    except OSError:
        return {}


def kept():
    return [
        {
            "engine": "codex" if one["model"].startswith("codex:") else "claude",
            "sid": sid,
            "short": sid[:8],
            "title": one["messages"][0]["content"],
            "status": "closed",
            "pid": None,
            "app": "Sessions",
            "project": "/var/tmp/chats",
            "model": one["model"].split(":", 1)[1],
            "context_tokens": 12400,
            "context_window": 65536,
            "updated_at": one["at"],
        }
        for sid, one in chats().items()
    ]


def ended(sid, before=0):
    """Whether it was closed, and not written to nor opened since; ``before``: the newest calls
    left out, this one's own among them."""
    try:
        with open(os.environ.get("FAKE_AGENT_SESSIONS_CALLS") or "", encoding="utf-8") as calls:
            asked = [json.loads(line) for line in calls][: -before or None]
    except OSError:
        return False
    verbs = [one[2] for one in asked if sid in one and one[2:3] in (["close"], ["send"], ["open"])]
    return verbs[-1:] == ["close"]


args = sys.argv[1:]
if os.environ.get("FAKE_AGENT_SESSIONS_CALLS"):
    with open(os.environ["FAKE_AGENT_SESSIONS_CALLS"], "a") as calls:
        calls.write(json.dumps(args) + "\n")
if args[:1] == ["transcribe"]:
    print("hello from the recording")
elif args[:1] == ["limits"]:
    # plan-limits --json list, as it answers: a window read and one that has reset.
    if os.environ.get("FAKE_LIMITS_FAIL"):
        sys.exit(1)
    print(
        json.dumps(
            {
                "ok": True,
                "data": [
                    {
                        "sensor": "claude.week",
                        "engine": "claude",
                        "window": "week",
                        "percent": 45.0,
                        "resets_at": 4e9,
                        "at": time.time() - 60,
                        "state": "ok",
                    },
                    {
                        "sensor": "codex.week",
                        "engine": "codex",
                        "window": "week",
                        "percent": 8.0,
                        "resets_at": time.time() + 5 * 86400,
                        "at": time.time() - 120,
                        "state": "ok",
                    },
                    {
                        "sensor": "codex.5h",
                        "engine": "codex",
                        "window": "5h",
                        "percent": None,
                        "resets_at": 1798149617.0,
                        "at": 1798131600.0,
                        "state": "reset",
                    },
                ],
            }
        )
    )
elif args[:1] == ["speak"]:
    # A voice: the words it was given, and their language, as the "sound" it writes.
    words = sys.stdin.read()
    if "cannot be said" in words:
        print("no voice for that", file=sys.stderr)
        sys.exit(1)
    import wave

    said = f"{args[args.index('--lang') + 1]}:{words}".encode()
    with wave.open(args[args.index("--out") + 1], "wb") as sound:  # a real one: a browser plays it
        sound.setnchannels(1)
        sound.setsampwidth(1)
        sound.setframerate(8000)
        sound.writeframes(said + b"x" * 2400)  # about a third of a second, near silence
elif args[:1] == ["connectors"]:
    if any(a.startswith("--off=https://stuck") for a in args):
        print("a wider entry lets it through", file=sys.stderr)
        sys.exit(1)
    switched = any(a.startswith(("--on", "--off")) for a in args)
    print(
        json.dumps(
            {}
            if switched
            else {
                "codex": [{"name": "Board", "id": "b1", "on": False}],
                "claude": [
                    {
                        "name": "Mail",
                        "url": "https://mail.example.com/mcp",
                        "status": "Connected",
                        "on": False,
                    }
                ],
            }
        )
    )
elif args[:3] == ["--json", "sessions", "models"]:
    claude = args[args.index("--engine") + 1] == "claude"
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions models",
                "data": {
                    "default": "opus" if claude else "fast",
                    "default_effort": "high" if claude else "",
                    "models": [
                        {"id": "opus", "label": "Opus (latest)", "efforts": ["low", "high"]},
                        {"id": "qwen:30b", "label": "qwen:30b (local GPU)"},
                    ]
                    if claude
                    else [{"id": "fast", "label": "Fast"}],
                },
            }
        )
    )
elif args[:3] == ["--json", "sessions", "skills"]:
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions skills",
                "data": [
                    {
                        "name": "deploy",
                        "description": "Use when asked to deploy.",
                        "call": "/deploy",
                    },
                    {"name": "review", "description": "Reviews the change.", "call": "/review"},
                ],
            }
        )
    )
elif args[:3] == ["--json", "sessions", "list"] and "--archived" in args:
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions list",
                "data": [
                    {
                        "engine": "codex",
                        "sid": "cccc3333-z",
                        "short": "cccc3333",
                        "title": "old work",
                        "status": "archived",
                        "pid": None,
                        "project": "/q",
                        "model": "n",
                        "updated_at": 0.5,
                    },
                ],
            }
        )
    )
elif args[:3] == ["--json", "sessions", "list"] and "--live" in args:
    # The one of a worker that is kept stays open, whatever is asked.
    still = ["ffff5555-v", *([] if ended("dddd4444-w") else ["dddd4444-w"])]
    data = [{"engine": "claude", "sid": sid, "pid": 77} for sid in still]
    print(json.dumps({"ok": True, "command": "sessions list", "data": data}))
elif args[:3] == ["--json", "sessions", "list"]:
    # The active list is the slow one on a real machine; the browser test needs it slow too.
    time.sleep(float(os.environ.get("FAKE_AGENT_SESSIONS_LIST_DELAY") or 0))
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions list",
                "data": [
                    {
                        "engine": "claude",
                        "sid": "aaaa1111-x",
                        "short": "aaaa1111",
                        "title": "fix the build",
                        "status": "busy",
                        "doing": "Run the checks",
                        "running": {"agents": 2, "commands": 1},
                        "pid": 4242,
                        "project": "/p",
                        "model": "m",
                        "updated_at": 2.0,
                    },
                    {
                        "engine": "codex",
                        "sid": "bbbb2222-y",
                        "short": "bbbb2222",
                        "title": "write tests",
                        "status": "idle",
                        "pid": None,
                        "project": "/q",
                        "model": "n",
                        "updated_at": 1.0,
                    },
                    *(
                        [
                            {
                                "engine": "claude",
                                "sid": "dddd4444-w",
                                "short": "dddd4444",
                                "title": "left open",
                                "status": "closed" if ended("dddd4444-w") else "idle",
                                "pid": None if ended("dddd4444-w") else 77,
                                "project": "/q",
                                "model": "n",
                                "updated_at": 0.5,
                            }
                        ]
                        if os.environ.get("FAKE_AGENT_SESSIONS_FORMATTED")
                        else []
                    ),
                    *kept(),
                ],
            }
        )
    )
elif args[:3] == ["--json", "sessions", "history"]:
    sid = args[3]
    if sid.startswith("slow"):
        time.sleep(5)
    if sid.startswith("aaaa"):
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": "sessions history",
                    "data": {
                        "engine": "claude",
                        "sid": "aaaa1111-x",
                        "messages": [
                            {"role": "user", "content": "hi", "at": "t1"},
                            {"role": "assistant", "content": "hello", "at": "t2"},
                            *(
                                [{"role": "assistant", "at": "t3", "content": FORMATTED}]
                                if os.environ.get("FAKE_AGENT_SESSIONS_FORMATTED")
                                else []
                            ),
                        ],
                    },
                }
            )
        )
    elif sid.startswith("bbbb"):
        # Long enough that only scrolling reaches the end.
        said = [
            {
                "role": "user" if n % 2 else "assistant",
                "content": f"message {n}\n" + "a long line of words to fill the screen " * 6,
                "at": f"t{n}",
            }
            for n in range(1, 61)
        ]
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": "sessions history",
                    "data": {"engine": "codex", "sid": "bbbb2222-y", "messages": said},
                }
            )
        )
    elif sid in chats():
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": "sessions history",
                    "data": {"engine": "claude", "sid": sid, "messages": chats()[sid]["messages"]},
                }
            )
        )
    elif sid == KEPT:
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": "sessions history",
                    "data": {
                        "engine": "claude",
                        "sid": KEPT,
                        "messages": [
                            {
                                "role": "user",
                                "content": "what is it?" + CONTEXT,
                            },
                            {"role": "assistant", "content": '{"reply": "a **cart**"}'},
                            {"role": "user", "content": "left without an answer"},
                        ],
                    },
                }
            )
        )
    elif sid.startswith("broken"):
        print("Traceback: something broke", file=sys.stderr)
        sys.exit(1)
    else:
        print(
            json.dumps(
                {"ok": False, "error": "NotFoundError", "message": f"session not found: {sid!r}"}
            )
        )
        sys.exit(4)
elif args[:3] == ["--json", "sessions", "folders"]:
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions folders",
                "data": [
                    {"path": "/home/u/code/shop", "engines": "claude, codex", "used_at": 2.0},
                    {"path": "/home/u/code/site", "engines": "codex", "used_at": None},
                ],
            }
        )
    )
elif args[:3] == ["--json", "sessions", "new"]:
    text = args[args.index("--") + 1]
    if text.startswith("fail"):
        print(json.dumps({"ok": False, "error": "ValidationError", "message": "no terminal here"}))
        sys.exit(7)
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions new",
                "data": {
                    "engine": args[args.index("--engine") + 1],
                    "sid": "aaaa1111-x",
                    "where": "tmux",
                    "response": None,
                },
            }
        )
    )
elif args[:3] == ["--json", "sessions", "inside"]:
    if args[3].startswith("zzzz"):
        print(json.dumps({"ok": False, "error": "NotFoundError", "message": "session not found"}))
        sys.exit(4)
    agent = {
        "id": "a1b2c3d4",
        "kind": "agent",
        "name": "Look for the cause",
        "about": "Explore",
        "state": "running",
        "at": 1.0,
    }
    command = {
        "id": "b5c6d7e8",
        "kind": "command",
        "name": "Run every test",
        "about": "make check",
        "state": "done",
        "at": 1.0,
    }
    data = [agent, command] if args[3].startswith("aaaa") else []
    if len(args) > 4:
        step = {"kind": "tool", "name": "Read", "text": "parser.py", "state": "done", "at": "t"}
        said = {"kind": "text", "text": "The parser drops a line", "state": "done", "at": "t"}
        looks = {
            agent["id"]: {**agent, "steps": [step, said]},
            command["id"]: {**command, "output": "12 passed\n"},
        }
        data = looks[args[4]]
    print(json.dumps({"ok": True, "command": "sessions inside", "data": data}))
elif args[:3] == ["--json", "sessions", "events"]:
    # The start, then one session that said something, then nothing until it is stopped.
    print(json.dumps({"change": "resync", "how": "inotify"}), flush=True)
    if not os.environ.get("FAKE_AGENT_SESSIONS_EVENT"):
        time.sleep(600)
        sys.exit(0)
    time.sleep(float(os.environ.get("FAKE_AGENT_SESSIONS_EVENT_DELAY") or 0.3))
    row = {
        "engine": "claude",
        "sid": "aaaa1111-x",
        "short": "aaaa1111",
        "status": "idle",
        "title": "fix the build",
        "project": "/p",
        "pid": 4,
        "updated_at": 2.0,
    }
    said = {"change": "message", "sid": "aaaa1111-x", "engine": "claude", "row": row}
    print(json.dumps(said), flush=True)
    time.sleep(60)
elif args[:3] == ["--json", "sessions", "watch"]:
    if args[3].startswith("zzzz"):
        print(json.dumps({"ok": False, "error": "NotFoundError", "message": "session not found"}))
        sys.exit(4)
    busy = args[3].startswith("aaaa")
    steps = [
        {"kind": "text", "text": "Looking at the build", "state": "done", "at": "t"},
        {"kind": "tool", "name": "Bash", "text": "Run the checks", "state": "running", "at": "t"},
    ]
    held = {"tokens": 12400, "window": 200000}
    print(
        json.dumps({"running": busy, "since": "t1", "steps": steps if busy else [], "held": held}),
        flush=True,
    )
    if busy:
        time.sleep(float(os.environ.get("FAKE_AGENT_SESSIONS_STEP_DELAY") or 0.2))
        steps[1]["state"] = "done"
        steps.append(
            {"kind": "tool", "name": "Edit", "text": "/p/app.py", "state": "running", "at": "t"}
        )
        print(
            json.dumps(
                {"running": True, "since": "t1", "steps": steps, "held": {**held, "tokens": 190000}}
            ),
            flush=True,
        )
    time.sleep(60)
elif args[1:3] == ["sessions", "switch"] and "--confirm-prod-write" in args:
    live, refused = args[-1].startswith("dddd"), "xhigh" in args
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions switch",
                "data": {
                    "sid": args[-1],
                    "open": live,
                    "switched": live and not refused,
                    "result": "it is at work" if refused else "Set model to Opus" if live else "",
                },
            }
        )
    )
elif args[1:3] == ["sessions", "answer"] and "--confirm-prod-write" in args:
    given = json.loads(sys.stdin.read())
    if calls_path := os.environ.get("FAKE_AGENT_SESSIONS_CALLS"):
        with open(calls_path, "a", encoding="utf-8") as file:
            file.write(json.dumps(["stdin", given]) + "\n")
    done, half = given["id"] == "toolu_1", given["id"] == "toolu_half"
    told = "Answered." if done else "finish it in its terminal" if half else "it is no longer open"
    data = {"sid": args[3], "answered": done, "half": half, "result": told}
    print(json.dumps({"ok": True, "command": "sessions answer", "data": data}))
elif args[1:3] == ["sessions", "approve"] and "--confirm-prod-write" in args:
    call, allow = args[args.index("--id") + 1], "--allow" in args
    done = call == "toolu_ask"
    told = ("Allowed, this once." if allow else "Refused.") if done else "it is no longer asked"
    data = {"sid": args[3], "done": done, "allowed": allow, "result": told}
    print(json.dumps({"ok": True, "command": "sessions approve", "data": data}))
elif args[1:3] == ["sessions", "mode"] and "--confirm-prod-write" in args:
    stuck = args[4] == "manual"
    told = {"changed": not stuck, "mode": "auto" if stuck else args[4]}
    data = {"sid": args[3], **told, "result": "a dialog is open in it" if stuck else ""}
    print(json.dumps({"ok": True, "command": "sessions mode", "data": data}))
elif args[1:3] == ["sessions", "rename"] and "--confirm-prod-write" in args:
    cut = args.index("--")
    sid, name = args[cut - 1], args[cut + 1]
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions rename",
                "data": {
                    "sid": sid,
                    "renamed": name != "refuse me",
                    "result": f"{sid} is a worker's"
                    if name == "refuse me"
                    else f"{sid} is now {name}",
                },
            }
        )
    )
elif args[1:3] == ["sessions", "send"] and "--" in args:
    cut = args.index("--")
    sid, text = args[cut - 1], args[cut + 1]
    if text.startswith("slow"):
        time.sleep(2)
    if text.startswith("fail"):
        print(
            json.dumps({"ok": False, "error": "BridgeError", "message": "claude timed out (900s)"})
        )
        sys.exit(3)
    print(
        json.dumps(
            {
                "ok": True,
                "command": "sessions send",
                "data": {"sid": sid, "response": f"answered: {text}"},
            }
        )
    )
elif args[1:3] == ["sessions", "open"] and "--confirm-prod-write" in args:
    # Only one that was closed opens: one still open is refused, as `agent-sessions` does.
    sid = args[3]
    if not ended(sid, before=1):
        message = f"`{sid[:8]}` is already open"
        print(json.dumps({"ok": False, "error": "ValidationError", "message": message}))
        sys.exit(7)
    told = {"sid": sid, "where": f"tmux session claude-{sid[:8]}"}
    print(json.dumps({"ok": True, "command": "sessions open", "data": told}))
elif (
    args[1:3]
    in (
        ["sessions", "archive"],
        ["sessions", "unarchive"],
        ["sessions", "delete"],
        ["sessions", "stop"],
        ["sessions", "close"],
        ["sessions", "send"],
    )
    and "--confirm-prod-write" in args
):
    verb, sid = args[2], args[3]
    if sid.startswith("zzzz"):
        print(
            json.dumps(
                {"ok": False, "error": "NotFoundError", "message": f"session not found: {sid!r}"}
            )
        )
        sys.exit(4)
    if verb == "close":
        kept_one = sid.startswith("ffff")
        told = {"sid": sid, "result": "it is a worker's" if kept_one else f"close {sid} done"}
        print(json.dumps({"ok": True, "command": "sessions close", "data": told}))
        sys.exit(0)
    if verb == "stop":
        done = sid.startswith("aaaa")
        told = {"sid": sid, "stopped": done, "result": "stopped" if done else "it is not working"}
        print(json.dumps({"ok": True, "command": "sessions stop", "data": told}))
        sys.exit(0)
    if verb in ("archive", "delete"):
        refused = sid.startswith("dddd") and "--close" not in args
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": f"sessions {verb}",
                    "data": {
                        "sid": sid,
                        verb + "d": not refused,
                        "result": f"{sid} is still open" if refused else f"{verb} {sid} done",
                    },
                }
            )
        )
        sys.exit(0)
    print(
        json.dumps(
            {
                "ok": True,
                "command": f"sessions {verb}",
                "data": {"sid": sid, "result": f"{verb} {sid} done"},
            }
        )
    )
else:
    sys.exit(7)
