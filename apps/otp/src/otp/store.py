"""Where accounts are kept: the OS keyring, through ``secret-tool`` (libsecret), never a file.

Each account is one item, ``service=otp account=<name>``, whose secret is the account as one line
of JSON. Its name is in that JSON too: ``secret-tool search`` writes an item's attributes to
stderr and only its label and secret to stdout (measured with libsecret 0.21 on 2026-12-24), so
what is listed is read from the secrets.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from typing import Protocol

from opscore.errors import ConfigError, NotFoundError, ValidationError

from otp.codes import Account

SERVICE = "otp"
"""The keyring attribute every account of this package carries."""
TIMEOUT = 15


class Store(Protocol):
    def accounts(self) -> list[Account]: ...
    def put(self, account: Account) -> None: ...
    def remove(self, name: str) -> None: ...


Run = Callable[..., "subprocess.CompletedProcess[str]"]


def _account(text: str) -> Account | None:
    try:
        given = json.loads(text)
        return Account(**given) if isinstance(given, dict) else None
    except (ValueError, TypeError, ValidationError):
        return None


class Keyring:
    """The accounts in the OS keyring. ``run`` is :func:`subprocess.run`, but for tests."""

    def __init__(self, run: Run = subprocess.run) -> None:
        self._run = run

    def _call(
        self, args: Sequence[str], given: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        if self._run is subprocess.run and shutil.which("secret-tool") is None:
            raise ConfigError(
                "secret-tool is not installed: install libsecret (the package that has "
                "secret-tool) to keep accounts in the keyring"
            )
        try:
            return self._run(
                ["secret-tool", *args],
                input=given,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConfigError(
                f"the keyring did not answer within {TIMEOUT} s: is it locked, waiting for its "
                "password in a window?"
            ) from exc

    def accounts(self) -> list[Account]:
        done = self._call(["search", "--all", "--unlock", "service", SERVICE])
        found = []
        for line in done.stdout.splitlines():
            if line.startswith("secret = ") and (one := _account(line[len("secret = ") :])):
                found.append(one)
        return sorted(found, key=lambda a: a.name.lower())

    def put(self, account: Account) -> None:
        label = f"One-time codes: {account.name}"
        done = self._call(
            ["store", f"--label={label}", "service", SERVICE, "account", account.name],
            given=json.dumps(account.stored()),
        )
        if done.returncode != 0:
            raise ConfigError(f"the keyring did not keep it: {done.stderr.strip() or 'no reason'}")

    def remove(self, name: str) -> None:
        done = self._call(["clear", "service", SERVICE, "account", name])
        if done.returncode != 0:
            raise ConfigError(
                f"the keyring did not remove it: {done.stderr.strip() or 'no reason'}"
            )


def find(accounts: Sequence[Account], asked: str) -> Account:
    """The one account ``asked`` names: its whole name, any case, or a part only it has."""
    wanted = asked.strip().lower()
    if not wanted:
        raise ValidationError("name an account")
    exact = [a for a in accounts if a.name.lower() == wanted]
    if exact:
        return exact[0]
    some = [a for a in accounts if wanted in a.name.lower()]
    if len(some) == 1:
        return some[0]
    if not some:
        known = ", ".join(a.name for a in accounts) or "none yet"
        raise NotFoundError(f"no account is called {asked!r}; there are: {known}")
    raise ValidationError(
        f"{asked!r} is in several: {', '.join(a.name for a in some)}; say more of the name"
    )
