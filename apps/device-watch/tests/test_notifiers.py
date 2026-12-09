"""The notifiers: who gets the push, and that nothing is guessed."""

from __future__ import annotations

from pathlib import Path

from fakes import FakeRun, phone

from device_watch import runner
from device_watch.notifiers import Command, DryRun, KdeConnect, Silent


def test_kde_with_no_id_uses_the_one_reachable_device() -> None:
    state = phone(kde=["kde0001"])
    assert KdeConnect("kdeconnect-cli", FakeRun(state)).send("hello") == ""
    assert state["pushes"] == ["hello"]


def test_kde_refuses_to_guess_among_several() -> None:
    """Rule: a push to the wrong phone is a push nobody reads. Control: the test above."""
    state = phone(kde=["kde0001", "kde0002"])
    notifier = KdeConnect("kdeconnect-cli", FakeRun(state))
    assert "DEVICE_WATCH_KDE_DEVICE" in notifier.send("hello")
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
