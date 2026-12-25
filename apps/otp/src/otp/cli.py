"""``otp``: one-time codes from accounts kept in the OS keyring.

``code`` answers the digits of the moment and how long they last, never the secret, so a script
or an agent can be given codes without being given what makes them. Nothing writes to the keyring
without ``--confirm-prod-write``; a secret is read from stdin, never from an argument, which every
process on the machine can read.
"""

from __future__ import annotations

import getpass
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated

import typer
from opscore.errors import ConfigError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output

from otp import codes, store
from otp.codes import Account

app = typer.Typer(
    name="otp",
    help="One-time codes (TOTP): accounts kept in the OS keyring, a code without its secret.",
    no_args_is_help=True,
)

DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: show what would be kept, change nothing.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually change the keyring.")
]
ReplaceOption = Annotated[
    bool, typer.Option("--replace", help="Put it in place of an account of the same name.")
]
NameArgument = Annotated[str, typer.Argument(help="Its name, any case, or a part only it has.")]


def keyring() -> store.Store:
    """Where accounts are; tests put another in its place."""
    return store.Keyring()


def _given(prompt: str) -> str:
    """What was piped in, or typed without echo at a terminal."""
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    return sys.stdin.read()


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


@app.command("list")
def list_() -> None:
    """The accounts kept: name, issuer, digits and period. Never a secret."""
    found = [a.shown() for a in keyring().accounts()]
    lines = [f"{a['name']}  ({a['digits']} digits, {a['period']} s)" for a in found]
    get_output().result(
        found, human="\n".join(lines) or "No accounts yet: `otp add` or `otp import`."
    )


@app.command("code")
def code_(
    name: NameArgument,
    fresh: Annotated[
        int,
        typer.Option(
            "--fresh",
            help="Wait for the next code when this one lasts fewer seconds; 0: never wait.",
            min=0,
            max=29,
        ),
    ] = 0,
) -> None:
    """The code of this moment and the seconds it is good for."""
    account = store.find(keyring().accounts(), name)
    digits, left = codes.code(account)
    if left < fresh:
        time.sleep(left)
        digits, left = codes.code(account)
    get_output().result(
        {"name": account.name, "code": digits, "seconds_left": left, "period": account.period},
        human=f"{digits}  ({left} s left)",
    )


def _keep(found: list[Account], *, replace: bool, dry_run: bool, confirm: bool) -> None:
    """Keep each of ``found``; one whose name is taken is left unless ``replace``."""
    kept = keyring()
    names = {a.name.lower() for a in kept.accounts()}
    taken = [a.name for a in found if a.name.lower() in names]
    new = [a for a in found if replace or a.name.lower() not in names]
    out = get_output()
    if not new:
        raise ValidationError(
            f"{', '.join(taken)}: already kept; --replace puts the new one in its place"
        )
    intent = WriteIntent(
        action=f"keep {len(new)} account(s) in the keyring",
        target=", ".join(a.name for a in new),
        consequence=Consequence.WORKSTATION,
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        out.result({"would_keep": [a.name for a in new], "taken": taken, "kept": []})
        return
    for account in new:
        kept.put(account)
    left = [] if replace else taken
    said = f"Kept: {', '.join(a.name for a in new)}." + (
        f" Already kept, left as they were: {', '.join(left)}." if left else ""
    )
    out.result({"kept": [a.name for a in new], "taken": left}, human=said)


@app.command("add")
def add(
    name: Annotated[str, typer.Argument(help="What to call it, e.g. issuer:you@example.org.")],
    issuer: Annotated[str, typer.Option("--issuer", help="Who it is for.")] = "",
    digits: Annotated[int, typer.Option("--digits", help="Of a code: 6, 7 or 8.")] = 6,
    period: Annotated[int, typer.Option("--period", help="Seconds a code lasts.")] = 30,
    algorithm: Annotated[str, typer.Option("--algorithm", help="SHA1, SHA256 or SHA512.")] = "SHA1",
    replace: ReplaceOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Keep one account. Its secret, or the otpauth:// link of its QR, is read from stdin: the
    options are for a bare secret, a link says them itself."""
    given = _given("Secret or otpauth:// link: ").strip()
    if not given:
        raise ValidationError("nothing was given: pipe the secret or the link in")
    if given.startswith("otpauth://"):
        account = codes.from_uri(given)
        account = Account(**{**account.stored(), "name": " ".join(name.split()) or account.name})
    else:
        secret = "".join(given.split()).upper().rstrip("=")
        account = Account(
            name=" ".join(name.split()),
            secret=secret,
            issuer=issuer,
            digits=digits,
            period=period,
            algorithm=algorithm.upper(),
        )
    if not account.name:
        raise ValidationError("name the account")
    _keep([account], replace=replace, dry_run=dry_run, confirm=confirm)


def _scanned(image: Path) -> str:
    """The links in the QR codes of a picture, read with ``zbarimg``."""
    if not image.is_file():
        raise ValidationError(f"{image}: no such picture")
    if shutil.which("zbarimg") is None:
        raise ConfigError(
            "zbarimg is not installed: install zbar to read a QR from a picture, "
            "or pipe the link in"
        )
    done = subprocess.run(
        ["zbarimg", "--quiet", "--raw", str(image)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if done.returncode != 0 or not done.stdout.strip():
        raise ValidationError(f"{image}: no QR code was read in it")
    return done.stdout


@app.command("import")
def import_(
    image: Annotated[
        Path | None,
        typer.Option(
            "--image", help="A picture of the QR; otherwise the links are read from stdin."
        ),
    ] = None,
    replace: ReplaceOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Keep every account in an authenticator's export (otpauth-migration://, several QR codes
    each a link) or in otpauth:// links, one per line."""
    text = _scanned(image) if image else _given("Links, then Ctrl-D: ")
    found, left = codes.read_links(text)
    out = get_output()
    for why in left:
        out.warn(f"left out: {why}")
    if not found:
        raise ValidationError("no time-based account was found in what was given")
    _keep(found, replace=replace, dry_run=dry_run, confirm=confirm)


@app.command("remove")
def remove(
    name: NameArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Take one account out of the keyring. The service still asks for codes: turn its second
    factor off there first, or keep it on another device."""
    kept = keyring()
    account = store.find(kept.accounts(), name)
    intent = WriteIntent(
        action="remove the account from the keyring",
        target=account.name,
        consequence=Consequence.WORKSTATION,
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"would_remove": account.name, "removed": False})
        return
    kept.remove(account.name)
    get_output().result({"removed": account.name}, human=f"Removed: {account.name}.")


def main() -> None:
    """Console-script entry point: the shared runner renders errors as one envelope."""
    from opscore.cli import run

    run(app)
