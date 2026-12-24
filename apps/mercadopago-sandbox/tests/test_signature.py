"""The published recipe. The digests were computed with openssl over a hand-written manifest."""

from __future__ import annotations

import pytest
from opscore.errors import ValidationError

from mercadopago_sandbox.signature import manifest, sign, verify

SECRET = "a-secret-of-a-test"  # namegate: allow
TS = "1704908010"
FULL = f"ts={TS},v1=19132c7493efdd45a30a0bd38a91e45845a33e5a25c0a6c267a080396b01a83b"
NO_REQUEST = f"ts={TS},v1=5da7f0c5f7e4c5f30b5ba924e2ab19513adc0cf80d7c63ede0d069e1dbcb248d"
BARE = f"ts={TS},v1=c7e594b1d4e6a6e28bbc8828bf311117ad01e6f394f15b4dd4f3e921471fe55b"
GOOD = {"data_id": "ORD01AB", "request_id": "req-1"}


def test_the_manifest_is_the_documented_one() -> None:
    """Rule: lower case, a trailing semicolon, and an absent part left out, not empty."""
    assert manifest("ORD01AB", "req-1", TS) == f"id:ord01ab;request-id:req-1;ts:{TS};"
    assert manifest("1", "", TS) == f"id:1;ts:{TS};"
    assert manifest("", "", TS) == f"ts:{TS};"


@pytest.mark.parametrize(
    ("header", "parts"),
    [
        (FULL, GOOD),
        (FULL, {"data_id": "ord01ab", "request_id": "req-1"}),
        (FULL.replace(",", " , "), GOOD),
        (NO_REQUEST, {"data_id": "ord01ab"}),
        (BARE, {}),
    ],
)
def test_a_good_signature_is_valid(header: str, parts: dict[str, str]) -> None:
    assert verify(SECRET, header, **parts).valid


@pytest.mark.parametrize(
    ("header", "parts"),
    [
        (FULL, {**GOOD, "data_id": "ord01ac"}),
        (FULL, {**GOOD, "request_id": "req-2"}),
        (FULL, {"data_id": "ORD01AB"}),
        (FULL, {}),
        (FULL.replace(TS, "1704908011"), GOOD),
        (FULL[:-1] + ("0" if FULL[-1] != "0" else "1"), GOOD),
    ],
)
def test_any_change_is_invalid(header: str, parts: dict[str, str]) -> None:
    verdict = verify(SECRET, header, **parts)
    assert not verdict.valid and "match" in verdict.reason


def test_another_secret_is_invalid() -> None:
    assert not verify("another", FULL, **GOOD).valid


@pytest.mark.parametrize(
    "header",
    [
        "",
        "ts",
        f"ts={TS}",
        FULL.split(",")[1],
        f"ts={TS},v1=",
        f"ts=,{FULL.split(',')[1]}",
        f"ts=abc,{FULL.split(',')[1]}",
        f"{FULL},{FULL.split(',')[1]}",
        f"ts=1,{FULL}",
        f"ts={TS},v1=ñ",
    ],
)
def test_a_malformed_header_is_invalid_and_not_a_crash(header: str) -> None:
    """Rule: two values of one name are refused: which one counts would be a guess."""
    assert not verify(SECRET, header, **GOOD).valid


def test_an_empty_secret_is_refused() -> None:
    """Rule: anybody can sign with it."""
    for act in (lambda: sign("", ts=TS), lambda: verify("", FULL, **GOOD)):
        with pytest.raises(ValidationError):
            act()


@pytest.mark.parametrize("unit", [1, 1000])
def test_age_is_checked_when_asked_in_either_unit(unit: int) -> None:
    """Rule: the text says milliseconds and the example has seconds. Controls: unasked, in time."""
    header = sign(SECRET, data_id="1", ts=str(int(TS) * unit))

    def at(seconds: float, age: float | None) -> bool:
        return verify(SECRET, header, data_id="1", max_age=age, now=lambda: int(TS) + seconds).valid

    assert at(10**6, None) and at(300, 300) and at(-300, 300)
    assert not at(301, 300) and not at(-301, 300)


def test_signing_and_verifying_agree() -> None:
    assert sign(SECRET, data_id="ORD01AB", request_id="req-1", ts=TS) == FULL
    with pytest.raises(ValidationError):
        sign(SECRET, ts="now")
