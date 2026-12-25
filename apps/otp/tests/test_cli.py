"""What the command does with the keyring, and what it never says."""

from __future__ import annotations

import io
import json
import subprocess
from typing import Any

import pytest
from opscore.errors import ConfigError, NotFoundError, ValidationError

from otp import cli, codes, store
from otp.codes import Account

SECRET = "JBSWY3DPEHPK3PXP"


class Kept:
    """The keyring, in memory."""

    def __init__(self, *accounts: Account) -> None:
        self.items = {a.name: a for a in accounts}

    def accounts(self) -> list[Account]:
        return sorted(self.items.values(), key=lambda a: a.name.lower())

    def put(self, account: Account) -> None:
        self.items[account.name] = account

    def remove(self, name: str) -> None:
        del self.items[name]


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> Kept:
    one = Kept(Account("Ex:someone@example.org", SECRET, issuer="Ex"))
    monkeypatch.setattr(cli, "keyring", lambda: one)
    return one


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    """``otp --json <args>`` as its console script runs it, ``given`` on stdin: the envelope,
    and all that was written."""
    from opscore.cli import run as shared

    def call(*args: str, given: str = "") -> tuple[dict[str, Any], str]:
        monkeypatch.setattr("sys.stdin", io.StringIO(given))
        with pytest.raises(SystemExit):
            shared(cli.app, ["--json", *args])
        out = capsys.readouterr()
        return json.loads(out.out.strip().splitlines()[-1]), out.out + out.err

    return call


def test_a_code_is_given_and_its_secret_never_is(kept: Kept, run: Any) -> None:
    """Rule: what can be listed or asked for says no secret, so a script or an agent can be
    given codes without what makes them."""
    said, result = run("code", "someone")
    assert said["data"]["code"] == codes.code(kept.accounts()[0])[0]
    assert 1 <= said["data"]["seconds_left"] <= 30
    listed, again = run("list")
    assert listed["data"] == [kept.accounts()[0].shown()]
    for out in (result, again):
        assert SECRET not in out


def test_an_account_is_named_by_a_part_only_it_has(kept: Kept, run: Any) -> None:
    """Rule: a part of a name that two accounts have is refused rather than one of them guessed;
    the control, the whole name, finds one though another name holds it."""
    kept.put(Account("Ex:someone-else@example.org", SECRET))
    with pytest.raises(ValidationError):
        store.find(kept.accounts(), "someone")
    assert store.find(kept.accounts(), "EX:SOMEONE@example.org").name == "Ex:someone@example.org"
    with pytest.raises(NotFoundError):
        store.find(kept.accounts(), "nobody")


def test_nothing_is_kept_without_the_confirmation_and_a_rehearsal_says_what_would(
    kept: Kept,
    run: Any,
) -> None:
    """Rule: the keyring is the machine's, outside any repository: a write is confirmed."""
    said, _ = run("add", "new", given=SECRET)
    assert (said["ok"], said["error"]) == (False, "GuardError")
    said, _ = run("add", "new", "--dry-run", given=SECRET)
    assert said["data"]["would_keep"] == ["new"]
    assert "new" not in kept.items
    said, _ = run("add", "new", "--confirm-prod-write", given=SECRET.lower())
    assert said["data"]["kept"] == ["new"]
    assert kept.items["new"].secret == SECRET


def test_a_link_given_to_add_says_what_the_options_would(kept: Kept, run: Any) -> None:
    link = f"otpauth://totp/Ex:x?secret={SECRET}&digits=8&period=60"
    run("add", "mine", "--confirm-prod-write", given=link)
    assert kept.items["mine"].shown() == {
        "name": "mine",
        "issuer": "Ex",
        "digits": 8,
        "period": 60,
        "algorithm": "SHA1",
    }


def test_one_already_kept_is_left_unless_replaced(kept: Kept, run: Any) -> None:
    """Rule: an import does not overwrite in silence; the others of it are kept."""
    name = "Ex:someone@example.org"
    lines = f"otpauth://totp/{name}?secret=AAAAAAAA\notpauth://totp/two?secret={SECRET}"
    said, _ = run("import", "--confirm-prod-write", given=lines)
    assert (said["data"]["kept"], said["data"]["taken"]) == (["two"], [name])
    assert kept.items[name].secret == SECRET
    said, _ = run("import", "--confirm-prod-write", given=lines.splitlines()[0])
    assert said["ok"] is False
    run("import", "--replace", "--confirm-prod-write", given=lines)
    assert kept.items[name].secret == "AAAAAAAA"


def test_an_account_is_removed_only_when_confirmed(kept: Kept, run: Any) -> None:
    said, _ = run("remove", "someone")
    assert said["ok"] is False and kept.items
    said, _ = run("remove", "someone", "--confirm-prod-write")
    assert said["data"]["removed"] == "Ex:someone@example.org" and not kept.items


# The keyring itself, with `secret-tool` as it answered on this machine (libsecret 0.21).
SEARCH_STDOUT = (
    "[/17]\nlabel = One-time codes: a\nsecret = {}\ncreated = 2026-12-24 21:40:01\n"
    "modified = 2026-12-24 21:40:01\n[/18]\nlabel = x\nsecret = not an account\n"
)
SEARCH_STDERR = "attribute.account = a\nattribute.service = otp\n"


def test_the_keyring_is_given_the_secret_on_stdin_and_read_from_what_search_prints() -> None:
    """Rule: a secret is never an argument, which every process can read; what is listed is read
    from the secrets, since `secret-tool search` writes the attributes to stderr. An item that is
    not an account of this package is passed over."""
    calls: list[tuple[list[str], str | None]] = []
    account = Account("a", SECRET, issuer="Ex")

    def fake(args: list[str], **given: Any) -> subprocess.CompletedProcess[str]:
        calls.append((args, given.get("input")))
        out = (
            SEARCH_STDOUT.replace("{}", json.dumps(account.stored())) if args[1] == "search" else ""
        )
        return subprocess.CompletedProcess(args, 0, out, SEARCH_STDERR)

    keyring = store.Keyring(run=fake)
    keyring.put(account)
    assert keyring.accounts() == [account]
    keyring.remove("a")
    assert all(SECRET not in " ".join(args) for args, _ in calls)
    assert SECRET in (calls[0][1] or "")
    assert [args[:2] for args, _ in calls] == [
        ["secret-tool", "store"],
        ["secret-tool", "search"],
        ["secret-tool", "clear"],
    ]


def test_a_keyring_that_refuses_says_so() -> None:
    def refuses(args: list[str], **given: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args, 1, "", "Cannot create an item in a locked collection"
        )

    with pytest.raises(ConfigError, match="locked collection"):
        store.Keyring(run=refuses).put(Account("a", SECRET))
