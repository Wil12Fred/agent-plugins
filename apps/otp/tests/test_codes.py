"""The digits are the phone's: the RFCs' own vectors, and the links accounts come in."""

from __future__ import annotations

import base64
import shutil
import subprocess
from urllib.parse import quote

import pytest
from opscore.errors import ValidationError

from otp import codes
from otp.codes import Account

RFC_SECRETS = {
    "SHA1": b"12345678901234567890",
    "SHA256": b"12345678901234567890123456789012",
    "SHA512": b"1234567890" * 6 + b"1234",
}


def b32(raw: bytes) -> str:
    return base64.b32encode(raw).decode().rstrip("=")


def test_hotp_gives_the_codes_of_rfc_4226() -> None:
    """Rule: the counter-based code is RFC 4226's, appendix D, all ten of its values."""
    want = ["755224", "287082", "359152", "969429", "338314"]
    want += ["254676", "287922", "162583", "399871", "520489"]
    assert [codes.hotp(RFC_SECRETS["SHA1"], n) for n in range(10)] == want


@pytest.mark.parametrize(
    ("at", "sha1", "sha256", "sha512"),
    [
        (59, "94287082", "46119246", "90693936"),
        (1111111109, "07081804", "68084774", "25091201"),
        (1111111111, "14050471", "67062674", "99943326"),
        (1234567890, "89005924", "91819424", "93441116"),
        (2000000000, "69279037", "90698825", "38618901"),
        (20000000000, "65353130", "77737706", "47863826"),
    ],
)
def test_totp_gives_the_codes_of_rfc_6238(at: int, sha1: str, sha256: str, sha512: str) -> None:
    """Rule: the time-based code is RFC 6238's, appendix B, with each of its three hashes; a
    leading zero is kept (07081804), which a number would drop."""
    for algorithm, want in (("SHA1", sha1), ("SHA256", sha256), ("SHA512", sha512)):
        one = Account("t", b32(RFC_SECRETS[algorithm]), digits=8, algorithm=algorithm)
        assert codes.code(one, at)[0] == want


def test_a_code_says_how_long_it_lasts() -> None:
    one = Account("t", b32(RFC_SECRETS["SHA1"]))
    assert codes.code(one, 59)[1] == 1
    assert codes.code(one, 60)[1] == 30
    assert codes.code(one, 61)[0] == codes.code(one, 89.9)[0] != codes.code(one, 90)[0]


@pytest.mark.skipif(shutil.which("oathtool") is None, reason="oathtool is not installed here")
def test_it_agrees_with_another_implementation() -> None:
    """The control that is not this package: `oathtool`, given the same secret and time."""
    secret = "JBSWY3DPEHPK3PXP"
    for at in (59, 1_700_000_000, 1_767_323_045):
        theirs = subprocess.run(
            ["oathtool", "--totp", "-b", "-N", f"@{at}", secret],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert codes.code(Account("t", secret), at)[0] == theirs


def test_a_secret_is_read_as_services_write_it_and_refused_when_it_is_not_base32() -> None:
    """Rule: spaces, lower case and padding are how services show a secret; none changes it.
    The control: a digit 1 or 8, not in base32, is refused rather than read as something."""
    assert codes.key("jbsw y3dp ehpk 3pxp") == codes.key("JBSWY3DPEHPK3PXP====")
    for bad in ("JBSWY3DP1", "", "    "):
        with pytest.raises(ValidationError):
            codes.key(bad)


def test_a_service_link_gives_its_account() -> None:
    """Rule: what an ``otpauth://totp`` link says is kept, its issuer said once in the name."""
    link = (
        "otpauth://totp/Example%20Co:someone%40example.org?secret=JBSWY3DPEHPK3PXP"
        "&issuer=Example%20Co&digits=8&period=60&algorithm=sha256"
    )
    one = codes.from_uri(link)
    assert one.shown() == {
        "name": "Example Co:someone@example.org",
        "issuer": "Example Co",
        "digits": 8,
        "period": 60,
        "algorithm": "SHA256",
    }
    assert codes.from_uri("otpauth://totp/someone?secret=JBSWY3DPEHPK3PXP").name == "someone"
    # Its issuer only in the label is its issuer too.
    assert codes.from_uri("otpauth://totp/Ex:me?secret=JBSWY3DPEHPK3PXP").issuer == "Ex"


def test_a_counter_link_or_one_without_a_secret_is_refused() -> None:
    """Rule: a counter-based account is not copied, its counter would fall out of step with the
    phone's; and a link is not half read."""
    for bad in (
        "otpauth://hotp/me?secret=JBSWY3DPEHPK3PXP&counter=1",
        "otpauth://totp/me?issuer=Ex",
        "otpauth://totp/me?secret=JBSWY3DPEHPK3PXP&algorithm=MD5",
        "https://example.org/?secret=JBSWY3DPEHPK3PXP",
    ):
        with pytest.raises(ValidationError):
            codes.from_uri(bad)


# The export, written by hand from its schema, so that the reader is not checked against itself.
def varint(n: int) -> bytes:
    out = b""
    while True:
        byte, n = n & 0x7F, n >> 7
        out += bytes([byte | (0x80 if n else 0)])
        if not n:
            return out


def field(number: int, value: int | bytes) -> bytes:
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    return varint(number << 3 | 2) + varint(len(value)) + value


def entry(secret: bytes, name: str, issuer: str, algorithm: int, digits: int, kind: int) -> bytes:
    body = field(1, secret) + field(2, name.encode()) + field(3, issuer.encode())
    return field(1, body + field(4, algorithm) + field(5, digits) + field(6, kind) + field(7, 0))


def export(*entries: bytes) -> str:
    payload = b"".join(entries) + field(2, 1) + field(3, 1) + field(4, 0) + field(5, 7)
    return "otpauth-migration://offline?data=" + quote(base64.b64encode(payload).decode())


def test_an_authenticators_export_gives_every_time_based_account() -> None:
    """Rule: every account of the export is read, with its hash and its digits, and its code is
    the one its secret gives. A counter-based one is left with why, not dropped in silence."""
    link = export(
        entry(b"Hello!\xde\xad\xbe\xef", "Ex:someone@example.org", "Ex", 1, 1, 2),
        entry(RFC_SECRETS["SHA256"], "other", "", 2, 2, 2),
        entry(b"counted secret", "Counted:me", "Counted", 1, 1, 1),
    )
    found, left = codes.from_export(link)
    assert [a.shown() for a in found] == [
        {
            "name": "Ex:someone@example.org",
            "issuer": "Ex",
            "digits": 6,
            "period": 30,
            "algorithm": "SHA1",
        },
        {"name": "other", "issuer": "", "digits": 8, "period": 30, "algorithm": "SHA256"},
    ]
    assert found[0].secret == "JBSWY3DPEHPK3PXP"
    assert codes.code(found[1], 59)[0] == "46119246"
    assert left == ["Counted:me: counter-based (HOTP), which a copy would fall out of step with"]


def test_a_broken_export_is_refused_rather_than_read_in_part() -> None:
    """Rule: an account cut in the middle, or data that is not the export's, is an error, not
    the accounts before the cut presented as all there were."""
    one = entry(b"Hello!", "a", "", 1, 1, 2)
    cut = "otpauth-migration://offline?data=" + quote(
        base64.b64encode(one + one[: len(one) // 2]).decode()
    )
    for bad in (cut, "otpauth-migration://offline?data=%FF%FF", "otpauth://totp/x?secret=A"):
        with pytest.raises(ValidationError):
            codes.from_export(bad)


def test_links_of_both_kinds_are_read_one_per_line_as_a_scanner_gives_them() -> None:
    text = "\n".join(
        [
            "QR-Code:" + export(entry(b"Hello!\xde\xad\xbe\xef", "one", "", 1, 1, 2)),
            "",
            "otpauth://totp/two?secret=JBSWY3DPEHPK3PXP",
        ]
    )
    found, left = codes.read_links(text)
    assert ([a.name for a in found], left) == (["one", "two"], [])
    with pytest.raises(ValidationError):
        codes.read_links("JBSWY3DPEHPK3PXP")
