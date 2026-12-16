"""The notifiers: who gets the push, and that nothing is guessed."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from notifiers import Command, DryRun, KdeConnect, Silent, runner


def phone(kde: Sequence[str] = ("kde0001",)) -> dict[str, Any]:
    return {"kde": list(kde), "pushes": []}


class FakeRun:
    """``kdeconnect-cli`` over a state: which devices are reachable, and what was pushed."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def __call__(self, argv: Sequence[str], timeout: float) -> runner.Result:
        args = list(argv[1:])
        if args == ["-a", "--id-only"]:
            return runner.Result(0, "".join(f"{d}\n" for d in self.state["kde"]).encode())
        if args[:1] == ["--device"] and args[2] in ("--ping-msg", "--share"):
            self.state["pushes"].append(args[3])
            return runner.Result(0)
        return runner.Result(1)


def test_kde_with_no_id_uses_the_one_reachable_device() -> None:
    state = phone(kde=["kde0001"])
    assert KdeConnect("kdeconnect-cli", FakeRun(state)).send("hello") == ""
    assert state["pushes"] == ["hello"]


def test_kde_refuses_to_guess_among_several() -> None:
    """Rule: a push to the wrong phone is a push nobody reads. Control: the test above."""
    state = phone(kde=["kde0001", "kde0002"])
    notifier = KdeConnect("kdeconnect-cli", FakeRun(state), variable="X_KDE_DEVICE")
    assert "X_KDE_DEVICE" in notifier.send("hello")
    assert state["pushes"] == [] and notifier.reachable() is False
    chosen = KdeConnect("kdeconnect-cli", FakeRun(state), device="kde0002")
    assert chosen.send("hello") == "" and chosen.reachable() is True


def test_kde_reports_a_configured_device_that_is_away() -> None:
    state = phone(kde=["kde0001"])
    notifier = KdeConnect("kdeconnect-cli", FakeRun(state), device="kde0009")
    assert notifier.reachable() is False and notifier.send("x") and state["pushes"] == []


def test_a_command_gets_the_message_as_its_first_argument(tmp_path: Path) -> None:
    """Rule: the message is ``$1``, never spliced into the command text, so a quote in a
    reason cannot change what runs. Real ``sh``, through the real runner."""
    out = tmp_path / "pushed"
    text = "it's $(not run) `either`"
    notifier = Command(f'printf %s "$1" > {out}', runner.run)
    assert notifier.send(text) == ""
    assert out.read_text() == text
    assert Command("exit 3", runner.run).send("x") == "the notify command exited 3"


def test_none_and_dry_run_send_nothing() -> None:
    state = phone()
    inner = KdeConnect("kdeconnect-cli", FakeRun(state))
    assert DryRun(inner).send("x") == "" and state["pushes"] == []
    assert DryRun(inner).reachable() is True and DryRun(inner).kind == "kdeconnect"
    assert Silent().send("x") and Silent().reachable() is None


def test_the_runner_times_out_and_reports_a_missing_program() -> None:
    """Rule: no call blocks a monitor forever; a missing program is a code, not a traceback."""
    assert runner.run(["sleep", "5"], 0.2).code == runner.TIMED_OUT
    assert runner.run(["/nonexistent/program"], 1).code == runner.MISSING
    assert runner.run(["true"], 5).ok


def test_a_link_goes_alone_because_kde_connect_shows_it_as_the_text(tmp_path: Path) -> None:
    """Rule: with a link the push is one that opens it. Control: without, the text is the push.
    A command is given both."""
    state = phone()
    place = KdeConnect("kdeconnect-cli", FakeRun(state))
    assert place.send("words", "app://one/needs-you") == "" and place.send("words") == ""
    assert state["pushes"] == ["app://one/needs-you", "words"]
    out = tmp_path / "pushed"
    assert Command(f'printf "%s|%s" "$1" "$2" > {out}', runner.run).send("a b", "x://y") == ""
    assert out.read_text() == "a b|x://y"
