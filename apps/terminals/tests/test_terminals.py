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


ALT_ENTER = "\x1b\r"


def test_with_its_new_line_key_a_message_keeps_its_lines_indents_and_blank_lines() -> None:
    """Rule: the program's own key for a new line goes between the lines, which arrive as
    written. Typed on one line, a list or a block of code a person wrote from the app reached
    the session as one run-on line (2026-12-24)."""
    typed = terminals.pieces("\n\nuno\r\n\n  - dos\t \n\ttres\n\n", ALT_ENTER)
    assert typed == ["uno", ALT_ENTER, ALT_ENTER, "  - dos", ALT_ENTER, "    tres"]


def test_without_one_the_message_is_one_line() -> None:
    """Control: a program whose new-line key is not known gets what it got before."""
    assert terminals.pieces("uno\n\n  dos\r\ntres") == ["uno dos tres"]


def test_no_piece_is_longer_than_a_paste() -> None:
    """Rule: a TUI can take a long burst as a paste, and give its program a pasted text in place
    of the person's message: 1518 characters at once came so (2026-12-24)."""
    line = "x" * (terminals.PIECE * 2 + 7)
    for newline in ("", ALT_ENTER):
        typed = terminals.pieces(f"{line}\nfin", newline)
        assert max(map(len, typed)) == terminals.PIECE
        assert "".join(typed).replace(ALT_ENTER, "\n") == (
            f"{line}\nfin" if newline else f"{line} fin"
        )


def test_a_control_character_in_a_message_is_not_typed() -> None:
    """Rule: an ESC in the text would be a key: it stops what the session is doing."""
    assert terminals.pieces("a\x1bb\x07c\x7f", ALT_ENTER) == ["abc"]
    assert terminals.pieces("a\x1b[Bb") == ["a[Bb"]


class PieceHost(FakeHost):
    def send_pieces(self, target: str, typed: list[str], unsent: Any) -> tuple[bool, str]:
        self.sent.append(typed)
        return True, self.name


def test_a_host_that_takes_pieces_gets_them_and_any_other_gets_them_joined() -> None:
    """Rule: a host of another package, which has only ``send``, still works."""
    old, new = FakeHost("old", "t"), PieceHost("new", "t")
    terminals.send(1, "uno\ndos", hosts=(old,), newline=ALT_ENTER)
    terminals.send(1, "uno\ndos", hosts=(new,), newline=ALT_ENTER)
    assert old.sent == [f"uno{ALT_ENTER}dos"] and new.sent == [["uno", ALT_ENTER, "dos"]]


def test_tmux_types_each_piece_then_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    pressed: list[tuple[str, ...]] = []
    monkeypatch.setattr(tmux.time, "sleep", lambda s: None)
    monkeypatch.setattr(tmux.TmuxPane, "_keys", lambda self, t, *k: pressed.append(k) or "")
    assert tmux.TmuxPane().send_pieces("s:0", ["uno", ALT_ENTER, "dos"], None)[0]
    assert pressed == [
        ("-l", "--", "uno"),
        ("-l", "--", ALT_ENTER),
        ("-l", "--", "dos"),
        ("Enter",),
    ]


def test_konsole_types_each_piece_then_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    events, _ = fake_konsole(monkeypatch, [])
    assert Konsole().send_pieces(TAB, ["uno", ALT_ENTER, "dos"], None)[0]
    assert [e for e in events if not e.startswith("sleep")] == ["text", "text", "text", "enter"]


def test_vscode_is_given_the_pieces_and_the_whole_for_an_older_extension(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    inbox = tmp_path / "inbox.jsonl"
    monkeypatch.setenv("TERMINALS_VSCODE_INBOX", str(inbox))
    vscode.VSCode().send_pieces(50, ["uno", ALT_ENTER, "dos"], None)
    given = json.loads(inbox.read_text())
    assert given["text"] == f"uno{ALT_ENTER}dos" and given["pieces"] == ["uno", ALT_ENTER, "dos"]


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
