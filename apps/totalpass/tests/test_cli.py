"""The command: one envelope, dry until confirmed, production until confirmed too."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fake import BOOKING, EVENTS, PARTNER, PLACE, SLOT, Service, ok
from opscore.cli import run
from opscore.output import Output, set_output

from totalpass import cli, client, config


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Service:
    found = Service()
    load = client.Client.load.__func__  # type: ignore[attr-defined]

    def patched(*args: Any, **kwargs: Any) -> client.Client:
        made: client.Client = load(client.Client, *args, **kwargs)
        made.transport = found
        return made

    monkeypatch.setattr(client.Client, "load", patched)
    monkeypatch.setenv("TOTALPASS_PARTNER_API_KEY", PARTNER)
    monkeypatch.setenv("TOTALPASS_PLACE_API_KEY", PLACE)
    return found


def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any], str]:
    set_output(Output())
    with pytest.raises(SystemExit) as done:
        run(cli.app, ["--json", *argv])
    out = capsys.readouterr()
    lines = out.out.strip().splitlines()
    assert len(lines) == 1, "exactly one envelope"
    return int(done.value.code or 0), json.loads(lines[0]), out.err


WRITES = [
    ("slots", "cancel", "s1"),
    ("slots", "confirm", "s1"),
    ("slots", "deny", "s1"),
    ("events", "delete", "1"),
    ("occurrences", "delete", "o1"),
    ("occurrences", "capacity", "o1", "--slots", "1"),
    ("occurrences", "status", "HIDDEN", "o1"),
    ("place", "slot-confirmation", "on"),
    ("webhooks", "subscribe", "https://a.test"),
    ("webhooks", "delete"),
    ("checkin-webhooks", "create", "https://a.test"),
    ("checkin-webhooks", "update", "https://a.test"),
    ("checkin-webhooks", "delete"),
]
FILES = [
    ("events", "create", "EVENT"),
    ("events", "update", "1", "CLASS"),
    ("occurrences", "create", "OCCURRENCE"),
    ("occurrences", "update", "o1", "TITLE"),
]


@pytest.mark.parametrize("write", [*WRITES, *FILES], ids=" ".join)
def test_a_write_is_refused_until_confirmed(
    service: Service, capsys: pytest.CaptureFixture[str], tmp_path: Path, write: tuple[str, ...]
) -> None:
    """Rule: nothing is sent, a login included. Control: the same command, confirmed, sends
    exactly the request the dry run showed."""
    import fake

    bodies = {
        "EVENT": fake.EVENT,
        "OCCURRENCE": fake.OCCURRENCE,
        "CLASS": {"title": "a", "responsible": "b", "duration": 1, "slots": 1},
        "TITLE": {"title": "a"},
    }
    if write[-1] in bodies:
        file = tmp_path / "body.json"
        file.write_text(json.dumps(bodies[write[-1]]))
        write = (*write[:-1], "--file", str(file))
    code, out, _ = call(capsys, *write)
    assert code == 5 and "--confirm-prod-write" in out["message"] and service.seen == []
    for flags in (["--dry-run"], ["--dry-run", "--confirm-prod-write"]):
        code, out, _ = call(capsys, *write, *flags)
        assert code == 0 and out["data"]["dry_run"] is True
        assert service.seen == []
    shown = out["data"]["request"]
    code, out, _ = call(capsys, *write, "--confirm-prod-write")
    assert code == 0 and out["data"]["dry_run"] is False
    [sent] = service.calls
    assert sent.method == shown["method"] and sent.url.endswith(shown["path"])
    assert (json.loads(sent.content) if sent.content else None) == shown.get("body")


def test_a_dry_run_needs_no_key(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert call(capsys, "slots", "cancel", "s1", "--dry-run")[0] == 0
    code, out, _ = call(capsys, "slots", "cancel", "s1", "--confirm-prod-write")
    assert code == 2 and "TOTALPASS_" in out["message"]


def test_production_needs_its_own_flag(
    service: Service, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: --confirm-prod-write does not open production, and neither does configuring it."""
    monkeypatch.setenv("TOTALPASS_BOOKING_URL", f"https://{config.BOOKING['production']}")
    for command in (["events", "list"], ["slots", "cancel", "s", "--confirm-prod-write"]):
        code, out, _ = call(capsys, *command)
        assert (code, out["error"]) == (5, "GuardError")
    assert service.seen == []
    assert call(capsys, "--confirm-production", "events", "list")[0] == 0


def test_slots_hide_people_unless_asked(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.answers = [ok([SLOT]), ok([SLOT])]
    assert "person@example.com" not in str(call(capsys, "slots", "list"))
    assert "person@example.com" in str(call(capsys, "slots", "list", "--personal-data"))


def test_a_write_hides_people_too(service: Service, capsys: pytest.CaptureFixture[str]) -> None:
    service.answers = [ok(SLOT)]
    assert "person@" not in str(call(capsys, "slots", "cancel", "s1", "--confirm-prod-write"))


def test_login_never_prints_the_token(service: Service, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: kept between commands, not shown. Control: forgetting it logs in again."""
    seen = [call(capsys, "auth", "login") for _ in range(2)]
    assert [s[1]["data"]["cached"] for s in seen] == [False, True] and "token-1" not in str(seen)
    call(capsys, "auth", "forget")
    assert call(capsys, "auth", "login")[1]["data"]["cached"] is False


def test_a_saved_answer_is_summarised_without_a_call(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    file = tmp_path / "events.json"
    file.write_text(json.dumps(EVENTS))
    code, out, _ = call(capsys, "events", "summarise", "--file", str(file))
    assert code == 0 and out["data"]["events"] == 2
    code, out, _ = call(capsys, "events", "summarise", "--file", str(tmp_path / "none"))
    assert (code, out["error"]) == (7, "ValidationError")


def test_a_notification_file_is_read(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    file = tmp_path / "n.json"
    file.write_text(json.dumps(BOOKING))
    assert call(capsys, "webhooks", "read", "--file", str(file))[1]["data"]["slot"] == "s1"


def test_config_shows_sources_and_no_secret(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = call(capsys, "config", "show")
    rows = {r["key"]: r for r in out["data"]}
    assert code == 0 and rows["partner_api_key"]["source"] == "env TOTALPASS_PARTNER_API_KEY"
    assert PARTNER not in str(out) and rows["timeout"]["source"] == "default"
    example = call(capsys, "config", "example")[1]["data"]["example"]
    assert all(s.key in example for s in config.PRODUCT.settings)
