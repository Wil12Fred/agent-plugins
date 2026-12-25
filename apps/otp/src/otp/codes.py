"""One-time codes: the arithmetic (RFC 4226, RFC 6238) and the links accounts come in.

An authenticator does not receive its codes, it computes them: a shared secret and the time give
the same digits on every device that holds the secret. So nothing here talks to a network; what
matters is that the digits are the phone's, which the tests check against the RFCs' own vectors.

Two kinds of link hold accounts: ``otpauth://totp/<label>?secret=...`` (one account, the QR a
service shows), and ``otpauth-migration://offline?data=...`` (several, the QR an authenticator app
shows to move them to another device: a protocol buffer, read here by hand).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from opscore.errors import ValidationError

ALGORITHMS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
"""The hashes RFC 6238 names. MD5, which the export format also has a number for, is refused."""


@dataclass(frozen=True)
class Account:
    """What a code is computed from. ``secret`` is base32, as services show it, without padding."""

    name: str
    secret: str
    issuer: str = ""
    digits: int = 6
    period: int = 30
    algorithm: str = "SHA1"

    def __post_init__(self) -> None:
        key(self.secret)  # refuses one that is not base32
        if self.digits not in (6, 7, 8):
            raise ValidationError(f"{self.digits} digits: a code has 6, 7 or 8")
        if not 1 <= self.period <= 300:
            raise ValidationError(f"a period of {self.period} s: from 1 to 300")
        if self.algorithm not in ALGORITHMS:
            raise ValidationError(f"{self.algorithm}: the hash is SHA1, SHA256 or SHA512")

    def stored(self) -> dict[str, Any]:
        return asdict(self)

    def shown(self) -> dict[str, Any]:
        """What may be shown of it: everything but the secret."""
        return {k: v for k, v in asdict(self).items() if k != "secret"}


def key(secret: str) -> bytes:
    """The bytes of a base32 secret as services write it: any case, spaces, padding or none."""
    plain = "".join(secret.split()).upper().rstrip("=")
    if not plain:
        raise ValidationError("the secret is empty")
    try:
        return base64.b32decode(plain + "=" * (-len(plain) % 8))
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("the secret is not base32 (letters A-Z and digits 2-7)") from exc


def hotp(secret: bytes, counter: int, digits: int = 6, algorithm: str = "SHA1") -> str:
    """RFC 4226: the code for one counter value."""
    mac = hmac.new(secret, struct.pack(">Q", counter), ALGORITHMS[algorithm]).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def code(account: Account, at: float | None = None) -> tuple[str, int]:
    """RFC 6238: ``(code, seconds it is good for)`` at ``at``, now by default."""
    now = time.time() if at is None else at
    step = int(now // account.period)
    left = account.period - int(now % account.period)
    return hotp(key(account.secret), step, account.digits, account.algorithm), left


def _secret_text(raw: bytes) -> str:
    return base64.b32encode(raw).decode().rstrip("=")


def from_uri(uri: str) -> Account:
    """One ``otpauth://totp/...`` link. An HOTP one is refused: its counter has to be kept and
    moved on with each use, and a copy here would fall out of step with the phone's."""
    parts = urlsplit(uri.strip())
    if parts.scheme != "otpauth":
        raise ValidationError("not an otpauth:// link")
    if parts.netloc.lower() != "totp":
        raise ValidationError(f"a {parts.netloc or 'typeless'} link: only time-based (totp) ones")
    query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
    label = unquote(parts.path.lstrip("/"))
    issuer = query.get("issuer", "")
    if not issuer and ":" in label:
        issuer = label.split(":", 1)[0]
    if "secret" not in query:
        raise ValidationError("the link has no secret")
    try:
        digits, period = int(query.get("digits", 6)), int(query.get("period", 30))
    except ValueError as exc:
        raise ValidationError("digits and period are numbers") from exc
    return Account(
        name=label_name(label, issuer),
        secret="".join(query["secret"].split()).upper().rstrip("="),
        issuer=issuer,
        digits=digits,
        period=period,
        algorithm=query.get("algorithm", "SHA1").upper(),
    )


def label_name(label: str, issuer: str) -> str:
    """What an account is called here: ``issuer:who``, said once."""
    label = " ".join(label.split())
    who = label.split(":", 1)[1].strip() if ":" in label else label
    if not issuer:
        return label
    return f"{issuer}:{who}" if who else issuer


# The export's protocol buffer: MigrationPayload { repeated OtpParameters otp_parameters = 1; ... }
# OtpParameters { bytes secret = 1; string name = 2; string issuer = 3; Algorithm algorithm = 4;
# DigitCount digits = 5; OtpType type = 6; int64 counter = 7 }.
EXPORT_ALGORITHMS = {0: "SHA1", 1: "SHA1", 2: "SHA256", 3: "SHA512", 4: "MD5"}
EXPORT_DIGITS = {0: 6, 1: 6, 2: 8}
EXPORT_TOTP = (0, 2)
"""Of its types: 0 unspecified, 1 HOTP, 2 TOTP."""


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        if at >= len(data) or shift > 63:
            raise ValidationError("the export is cut short")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
        shift += 7


def _fields(data: bytes) -> list[tuple[int, int | bytes]]:
    """``(field, value)`` of one message: a number, or the bytes of a length-delimited one."""
    found: list[tuple[int, int | bytes]] = []
    at = 0
    while at < len(data):
        tag, at = _varint(data, at)
        field, kind = tag >> 3, tag & 7
        if kind == 0:
            value, at = _varint(data, at)
            found.append((field, value))
        elif kind == 2:
            length, at = _varint(data, at)
            if at + length > len(data):
                raise ValidationError("the export is cut short")
            found.append((field, data[at : at + length]))
            at += length
        elif kind in (1, 5):
            at += 8 if kind == 1 else 4
        else:
            raise ValidationError("the export is not one this reads")
    return found


def _number(one: dict[int, int | bytes], field: int) -> int:
    value = one.get(field, 0)
    if not isinstance(value, int):
        raise ValidationError("the export is not one this reads")
    return value


def from_export(uri: str) -> tuple[list[Account], list[str]]:
    """``(accounts, why each that was left was left)`` of one ``otpauth-migration://`` link."""
    parts = urlsplit(uri.strip())
    if parts.scheme != "otpauth-migration":
        raise ValidationError("not an otpauth-migration:// link")
    data = parse_qs(parts.query).get("data", [""])[-1]
    try:
        payload = base64.b64decode(data + "=" * (-len(data) % 4), validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("the export's data is not base64") from exc
    accounts: list[Account] = []
    left: list[str] = []
    for field, value in _fields(payload):
        if field != 1 or not isinstance(value, bytes):
            continue
        one: dict[int, int | bytes] = dict(_fields(value))
        raw = one.get(1, b"")
        name = one.get(2, b"")
        issuer = one.get(3, b"")
        if not (isinstance(raw, bytes) and isinstance(name, bytes) and isinstance(issuer, bytes)):
            raise ValidationError("the export is not one this reads")
        said = label_name(name.decode("utf-8", "replace"), issuer.decode("utf-8", "replace"))
        kind = _number(one, 6)
        algorithm = EXPORT_ALGORITHMS.get(_number(one, 4), "?")
        if kind not in EXPORT_TOTP:
            left.append(f"{said}: counter-based (HOTP), which a copy would fall out of step with")
            continue
        if algorithm not in ALGORITHMS:
            left.append(f"{said}: {algorithm}, which is not a hash RFC 6238 names")
            continue
        accounts.append(
            Account(
                name=said,
                secret=_secret_text(raw),
                issuer=issuer.decode("utf-8", "replace"),
                digits=EXPORT_DIGITS.get(_number(one, 5), 6),
                algorithm=algorithm,
            )
        )
    return accounts, left


def read_links(text: str) -> tuple[list[Account], list[str]]:
    """Every account in what was given: links one per line, of either kind."""
    accounts: list[Account] = []
    left: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("QR-Code:"):  # how `zbarimg` says it without --raw
            line = line[len("QR-Code:") :]
        if not line:
            continue
        if line.startswith("otpauth-migration://"):
            got, skipped = from_export(line)
            accounts += got
            left += skipped
        elif line.startswith("otpauth://"):
            accounts.append(from_uri(line))
        else:
            raise ValidationError("each line is an otpauth:// or otpauth-migration:// link")
    return accounts, left
