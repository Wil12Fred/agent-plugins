"""Typing into whichever terminal hosts a process — no real terminal is touched."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import terminals
from terminals import konsole, submit, tmux, vscode
from terminals.konsole import Konsole

TAB = ("qdbus6", "org.kde.konsole-1", "/Sessions/2")


def stuck_if_pasted(screen: str, message: str) -> bool:
    return "[Pasted" in screen


class FakeHost:
    def __init__(self, name: str, target: str | None) -> None:
        self.name, self.target, self.sent = name, target, []  # type: ignore[var-annotated]

    def find(self, pid: int, family: set[int]) -> str | None:
        return self.target

    def describe(self, target: str) -> str:
        return f"{self.name}:{target}"

    def send(self, target: str, message: str, unsent: Any) -> tuple[bool, str]:
        self.sent.append(message)
        return True, self.name

    def interrupt(self, target: str) -> str:
        return f"{self.name} ESC"


def test_the_first_host_that_finds_the_process_gets_the_text_on_one_line() -> None:
    """Rule: an embedded newline inserts a line in a TUI instead of submitting."""
    none, first, second = FakeHost("a", None), FakeHost("b", "t"), FakeHost("c", "t")
    hosts = (none, first, second)
    assert terminals.send(1, "uno\n dos", hosts=hosts) == (True, "b")
    assert first.sent == ["uno dos"] and second.sent == []
    assert terminals.interrupt(1, hosts=hosts) == (True, "b ESC")


def test_a_dry_run_names_the_route_and_types_nothing() -> None:
    host = FakeHost("b", "t")
    assert terminals.send(1, "x", dry_run=True, hosts=(host,)) == (True, "b:t")
    assert host.sent == []


def test_a_process_in_no_known_terminal_is_refused() -> None:
    ok, info = terminals.send(1, "x", hosts=(FakeHost("a", None),))
    assert not ok and "no injection route" in info
    assert not terminals.interrupt(1, hosts=())[0]


def test_tmux_is_preferred_then_konsole_then_vscode() -> None:
    assert [h.name for h in terminals.HOSTS] == ["tmux", "konsole", "vscode"]


def test_vscode_is_told_the_process_pid_itself_under_both_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the extension matches a tab by that pid, not by an ancestor's; the published one
    reads only the old key."""
    monkeypatch.setattr(vscode, "comm", lambda pid: "code" if pid == 900 else "zsh")
    assert vscode.VSCode().find(50, {50, 900}) == 50
    assert vscode.VSCode().find(50, {50, 60}) is None
    inbox = tmp_path / "inbox.jsonl"
    monkeypatch.setenv("TERMINALS_VSCODE_INBOX", str(inbox))
    vscode.VSCode().send(50, "hola", None)
    vscode.VSCode().interrupt(50)
    text, key = map(json.loads, inbox.read_text().splitlines())
    assert text == {"pid": 50, "claude_pid": 50, "text": "hola"}
    assert key == {"pid": 50, "claude_pid": 50, "interrupt": True}


def fake_konsole(
    monkeypatch: pytest.MonkeyPatch, screens: list[str]
) -> tuple[list[str], Callable[..., tuple[bool, str]]]:
    events: list[str] = []
    monkeypatch.setattr(konsole.time, "sleep", lambda s: events.append(f"sleep:{s:.1f}"))

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if cmd[-1] == "false":
            events.append("look")
            return subprocess.CompletedProcess(cmd, 0, screens.pop(0) if screens else "", "")
        events.append("enter" if cmd[-1] == "\r" else "text")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(konsole.subprocess, "run", run)
    return events, lambda m, u: Konsole().send(TAB, m, u)


def test_konsole_refusing_sendtext_is_reported_not_claimed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: Konsole 26.08 refuses sendText unless its security-sensitive D-Bus API is on.
    The exit code was ignored, success reported, and the caller waited out its whole
    timeout for an answer to a message that never arrived (2026-12-02)."""
    calls: list[list[str]] = []

    def refused(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(
            cmd, 1, "", "Error\nSecurity sensitive DBus API is disabled in the settings.\n"
        )

    monkeypatch.setattr(konsole.subprocess, "run", refused)
    ok, info = Konsole().send(TAB, "hola", None)
    assert not ok and "Security sensitive DBus API is disabled" in info
    assert len(calls) == 1  # no Enter is sent after a refused text


def test_enter_waits_for_the_typed_text_to_settle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a fast burst becomes a paste and swallows an Enter that arrives during it."""
    events, send = fake_konsole(monkeypatch, [])
    assert send("x" * 1000, stuck_if_pasted)[0]
    assert events == ["text", "sleep:1.8", "enter", "sleep:1.5", "look"]
    assert submit.submit_settle("x" * 100_000) == 3.0


def test_a_swallowed_enter_is_pressed_again(monkeypatch: pytest.MonkeyPatch) -> None:
    events, send = fake_konsole(monkeypatch, ["[Pasted Content]", "sent"])
    assert send("x", stuck_if_pasted)[0]
    assert events.count("enter") == 2


def test_a_prompt_that_never_leaves_the_composer_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, send = fake_konsole(monkeypatch, ["[Pasted Content]"] * 10)
    ok, info = send("x", stuck_if_pasted)
    assert not ok and "not submitted" in info


def test_without_a_check_enter_is_pressed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: a program that supplies no check is never second-guessed."""
    events, send = fake_konsole(monkeypatch, ["[Pasted Content]"] * 10)
    assert send("x", None)[0] and events.count("enter") == 1 and "look" not in events


def test_a_scoped_launch_leaves_the_callers_cgroup_with_its_environment() -> None:
    """Rule: a restart of a systemd unit must not kill the session it launched."""
    scoped = tmux.launch_argv("w", "/srv", ["prog"], scoped=True, environment={"A": "1"})
    assert scoped[:3] == ["systemd-run", "--user", "--scope"] and "--setenv=A=1" in scoped
    assert scoped[scoped.index("tmux") :][:4] == ["tmux", "new-session", "-d", "-s"]
    assert tmux.launch_argv("w", "/srv", ["prog"], scoped=False)[0] == "tmux"


def test_rule_a_command_tmux_would_refuse_goes_through_a_self_removing_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: tmux refuses a command over ~16 KB, so a long launch (an agent profile passed as an
    argument) is run from a 0700 script that deletes itself and execs the exact argv.
    Control: a short launch is passed as it is."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    short = tmux.launch_argv("w", "/", ["prog", "--x", "1"], scoped=False)
    assert short[-3:] == ["prog", "--x", "1"]
    long = ["prog", "--agents", "y" * 20_000]
    built = tmux.launch_argv("w", "/", long, scoped=False)
    script = Path(built[-1])
    assert built[-2] == "/bin/sh" and oct(script.stat().st_mode)[-3:] == "700"
    body = script.read_text()
    assert 'rm -f -- "$0"' in body and f"exec prog --agents {'y' * 20_000}" in body


def test_keys_go_with_no_enter_and_only_where_there_is_a_way() -> None:
    """Rule: an Enter would send the draft a person left in the box. Control: a host that cannot
    be read says so, and is not taken for an empty screen."""

    class Full(FakeHost):
        def press(self, target: str, keys: str) -> str:
            self.sent.append(keys)
            return self.name

        def screen(self, target: str) -> str:
            return "shown"

    full, plain = Full("a", "t"), FakeHost("b", "t")
    assert terminals.press(1, "\x1b[Z", hosts=(full,)) == (True, "a")
    assert full.sent == ["\x1b[Z"] and terminals.screen(1, hosts=(full,)) == "shown"
    assert terminals.press(1, "x", hosts=(plain,))[0] is False and plain.sent == []
    assert terminals.screen(1, hosts=(plain,)) is None
