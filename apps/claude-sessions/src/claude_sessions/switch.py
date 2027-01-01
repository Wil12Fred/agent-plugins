"""Another model or effort for a session that is open, as a person would give it there.

``/model`` and ``/effort`` are typed into its terminal. Measured with Claude Code 2.1.348:

* with a conversation under way ``/model`` asks "Switch model?", its first answer being yes: an
  Enter settles it, and one sent when nothing is asked does nothing;
* both also become the person's default for new sessions, in ``settings.json``. Nobody asked for
  that here, so what those keys said is put back; the open session keeps what it was given.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from opscore.said import Said, said

from claude_sessions import live, noted, paths, transcripts

EFFORTS = ("low", "medium", "high", "xhigh", "max")
"""Every level ``claude --effort`` takes."""

MODEL_EFFORTS: dict[str, tuple[str, ...]] = {
    "opus": EFFORTS,  # claude-opus-5-6
    "sonnet": EFFORTS,  # claude-sonnet-5-6
    "haiku": EFFORTS,  # claude-haiku-5-5
    "fable": EFFORTS,  # claude-fable-5-2
    "claude-opus-4-6": ("low", "medium", "high", "max"),
    "claude-sonnet-4-6": ("low", "medium", "high", "max"),
    "claude-haiku-4-5": (),
}
"""The effort levels each model takes, by the name ``--model`` is given. Written down by
hand: on a subscription nothing lists them - ``claude`` has no models command, and the
Models API (``capabilities.effort.<level>.supported``) needs API credentials. Taken from
Anthropic's model docs and checked on 2027-01-01 with Claude Code 2.1.358: ``claude -p
--model <alias> --effort xhigh`` and ``max`` answered for opus (claude-opus-5-6), sonnet
(claude-sonnet-5-6) and haiku (claude-haiku-5-5). ``xhigh`` came with Opus 4.7, so the 4.6
models stop at ``max`` without it; Haiku 4.5 takes no effort. When an alias moves to a new
model, check its row again."""


def efforts_of(model: str) -> tuple[str, ...]:
    """The levels ``model`` takes; all of them for a model this table does not know."""
    return MODEL_EFFORTS.get(model, EFFORTS)


ANSWER = re.compile(r"<local-command-stdout>(.*?)</local-command-stdout>", re.DOTALL)
NAME = re.compile(r"[\w.:\[\]-]{1,80}")
ASKED_AFTER, PATIENCE, STEP = 1.5, 8.0, 0.25
"""Seconds until the question is taken as asked, until it is given up, and between looks."""


def switch_open(sid: str, model: str = "", effort: str = "") -> tuple[bool, str]:
    """Give the open session ``sid`` a model, an effort or both; ``(done, words)``."""
    pid = live.live_pid(sid)
    if not pid:
        return False, said("`{short}` is not open", "claude.switch_closed", short=sid[:8])
    if live.is_busy(sid):
        return False, Said(
            "It is at work: wait for it to finish to change its model.", "claude.switch_busy"
        )
    if live.prompt_open(sid):
        return False, live.prompt_is_open()
    if (model and not NAME.fullmatch(model)) or (effort and effort not in efforts_of(model)):
        return False, Said("That model or effort is not one Claude Code has.", "claude.switch_bad")
    transcript = transcripts.find_session(sid)
    now = noted.held(transcript).model if transcript else ""
    if model and (_local(model) or _local(now)):
        return False, Said(
            "A session goes to or from a local model only when it is closed: close it, choose "
            "the model and write to it.",
            "claude.switch_local",
        )
    told = []
    for command in (f"/model {model}" if model else "", f"/effort {effort}" if effort else ""):
        if not command:
            continue
        before = _defaults()
        try:
            done, words = _type(sid, pid, command)
        finally:
            _put_back(before)
        if not done:
            return False, words
        told.append(words)
    return True, " ".join(told)


def _local(model: str) -> bool:
    return bool(model) and model.lower().startswith("qwen")


def _type(sid: str, pid: int, command: str) -> tuple[bool, str]:
    seen = len(_answers(sid))
    ok, why = live.send_live(pid, command)
    if not ok:
        return False, said(
            "could not type into the live session: {info}", "claude.not_typed", info=why
        )
    started, settled = time.monotonic(), False
    while (waited := time.monotonic() - started) < PATIENCE:
        time.sleep(STEP)
        found = _answers(sid)
        if len(found) > seen:
            words = found[-1].replace("`", "").split(" (saved")[0].split(" and saved as")[0]
            return words.startswith("Set "), words
        if waited > ASKED_AFTER and not settled:
            live.send_live(pid, "")
            settled = True
    return False, said(
        "`{command}` was typed and the session did not answer it: look at its terminal",
        "claude.switch_silent",
        command=command,
    )


def _answers(sid: str) -> list[str]:
    """What the program answered to commands typed in this session, oldest first."""
    path = transcripts.find_session(sid)
    if path is None:
        return []
    found = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "<local-command-stdout>" not in line or '"assistant"' in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else record.get("content")
        if isinstance(content, str) and (answer := ANSWER.match(content.strip())):
            found.append(answer.group(1).strip())
    return found


def _file() -> Path:
    return (paths.CLAUDE_HOME / "settings.json").resolve()


def _read() -> dict[str, Any] | None:
    try:
        found = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _defaults() -> dict[str, Any] | None:
    """What the person's settings say of model and effort; ``None``: they cannot be read."""
    kept = _read()
    if kept is None:
        return None
    each = kept.get("modelSettings")
    return {
        **{k: kept[k] for k in ("model", "effortLevel") if k in kept},
        "each": {
            m: s["effortLevel"]
            for m, s in (each.items() if isinstance(each, dict) else ())
            if isinstance(s, dict) and "effortLevel" in s
        },
    }


def _put_back(before: dict[str, Any] | None) -> None:
    """Those keys as they were, in the file as it is now; nothing else of it is touched."""
    if before is None:
        return
    time.sleep(2 * STEP)  # the program writes the file just after it answers
    now = _read()
    if now is None or _defaults() == before:
        return
    for key in ("model", "effortLevel"):
        if key in before:
            now[key] = before[key]
        else:
            now.pop(key, None)
    found = now.get("modelSettings")
    each: dict[str, Any] = found if isinstance(found, dict) else {}
    for name, kept in list(each.items()):
        if not isinstance(kept, dict):
            continue
        if name in before["each"]:
            kept["effortLevel"] = before["each"][name]
        elif "effortLevel" in kept:
            del kept["effortLevel"]
            if not kept:
                del each[name]
    path = _file()
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(json.dumps(now, indent=2, ensure_ascii=False) + "\n")
    os.chmod(name, path.stat().st_mode & 0o777)
    os.replace(name, path)
