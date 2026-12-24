"""Tokens, hosts and what an answer may show."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from fake import EVENTS, PARTNER, PLACE, SLOT, Service, ok
from opscore.errors import ApiError, AuthenticationError, ConfigError, GuardError
from opscore.rest import Response

from totalpass import config, operations
from totalpass.client import Client, without_people
from totalpass.tokens import LIFETIME, Tokens

KEYS = {"TOTALPASS_PARTNER_API_KEY": PARTNER, "TOTALPASS_PLACE_API_KEY": PLACE}


def client(service: Service, tokens: Tokens | None = None, **env: str) -> Client:
    found = config.load(environ={**KEYS, **env})
    store = tokens or Tokens()
    return Client(found, transport=service, sleep=lambda _: None, tokens=store)


def test_a_token_is_used_until_its_margin_and_not_after() -> None:
    """Rule: renewed before 24 hours. Both sides of the limit."""
    clock = [1000.0]
    service = Service()
    tokens = Tokens(margin=300, now=lambda: clock[0])
    one = client(service, tokens)
    one.perform(operations.events())
    clock[0] += LIFETIME - 301
    one.perform(operations.events())
    assert service.logins == 1
    clock[0] += 1
    one.perform(operations.events())
    assert service.logins == 2
    assert service.calls[-1].headers["Authorization"] == "Bearer token-2"


def test_a_token_from_the_future_is_not_used() -> None:
    """Rule: a clock that went back must not make a token eternal."""
    clock = [1000.0]
    tokens = Tokens(now=lambda: clock[0])
    tokens.put("k", "t")
    assert tokens.get("k") == "t"
    clock[0] = 999.0
    assert tokens.get("k") is None


@pytest.mark.parametrize("change", ["PLACE_API_KEY", "PARTNER_API_KEY", "BOOKING_URL"])
def test_one_token_per_place_partner_and_host(tmp_path: Path, change: str) -> None:
    """Rule: another place's token reads another gym. Control: the same three share it."""
    file = tmp_path / "t.json"
    service = Service()
    client(service, Tokens(file)).perform(operations.events())
    client(service, Tokens(file)).perform(operations.events())
    assert service.logins == 1
    other = "http://127.0.0.1:1" if change == "BOOKING_URL" else "another"
    client(service, Tokens(file), **{f"TOTALPASS_{change}": other}).perform(operations.events())
    assert service.logins == 2


def test_the_two_apis_have_their_own_token_and_host() -> None:
    service = Service()
    one = client(service)
    one.perform(operations.events())
    one.perform(operations.checkin_webhooks(), "checkin")
    assert service.logins == 2
    hosts = [r.url.split("/")[2] for r in service.calls]
    assert hosts == [config.BOOKING["staging"], config.CHECKIN["staging"]]


def test_the_file_is_private_and_holds_no_key(tmp_path: Path) -> None:
    file = tmp_path / "deep" / "t.json"
    client(Service(), Tokens(file)).perform(operations.events())
    text = file.read_text()
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert PARTNER not in text and PLACE not in text and "token-1" in text


@pytest.mark.parametrize("text", ["", "[]", "{", '{"k": 1}', '{"k": {"token": "t"}}'])
def test_a_damaged_file_is_no_token(tmp_path: Path, text: str) -> None:
    file = tmp_path / "t.json"
    file.write_text(text)
    tokens = Tokens(file)
    assert tokens.get("k") is None
    tokens.put("k", "t")
    assert Tokens(file).get("k") == "t"


def test_a_refused_cached_token_is_renewed_for_a_read() -> None:
    service = Service(ok([]), Response(401), ok([1]))
    one = client(service)
    one.perform(operations.events())
    assert one.perform(operations.events()) == [1] and service.logins == 2


def test_a_write_is_not_repeated_after_a_401_and_the_token_is_forgotten() -> None:
    service = Service(ok([]), Response(401))
    one = client(service)
    one.perform(operations.events())
    with pytest.raises(AuthenticationError):
        one.perform(operations.cancel_slot("s1"))
    assert len(service.calls) == 2
    one.perform(operations.events())
    assert service.logins == 2


def test_a_fresh_token_that_is_refused_is_not_tried_twice() -> None:
    service = Service(Response(401))
    with pytest.raises(AuthenticationError):
        client(service).perform(operations.events())
    assert service.logins == 1 and len(service.calls) == 1


@pytest.mark.parametrize("answer", [b"[]", b"{}", b'{"token": ""}', b'{"token": "a\\nb"}'])
def test_a_login_without_a_usable_token_is_an_error(answer: bytes) -> None:
    class Broken(Service):
        def __call__(self, request: object) -> Response:
            return Response(201, answer)

    with pytest.raises(ApiError, match="no token"):
        client(Broken()).perform(operations.events())


def test_production_is_refused_unless_confirmed() -> None:
    """Rule: configured is not enough, for a read either, and not even a login goes out."""
    url = f"https://{config.BOOKING['production']}"
    service = Service()
    one = client(service, TOTALPASS_BOOKING_URL=url)
    with pytest.raises(GuardError, match="--confirm-production"):
        one.perform(operations.events())
    assert service.seen == []
    one.production_confirmed = True
    one.perform(operations.events())
    assert service.logins == 1
    client(Service()).perform(operations.events())  # control: staging asks nothing


@pytest.mark.parametrize("name", ["BOOKING_URL", "CHECKIN_URL"])
def test_an_undocumented_host_is_refused(name: str) -> None:
    for bad in ("https://example.com", "http://booking-api.totalpass.com"):
        with pytest.raises(ConfigError, match=name):
            config.load(environ={f"TOTALPASS_{name}": bad})


def test_each_key_is_required_by_name() -> None:
    for name in KEYS:
        with pytest.raises(ConfigError, match=name):
            Client(config.load(environ={k: v for k, v in KEYS.items() if k != name})).login()


def test_no_key_or_token_is_shown() -> None:
    """Rule: an answer repeats API keys, and an error may repeat a token. Control: ids stay."""
    service = Service(ok(EVENTS), Response(400, f"{PARTNER} {PLACE} token-1 why".encode()))
    one = client(service)
    shown = str(one.perform(operations.events()))
    assert PLACE not in shown and "Yoga" in shown
    with pytest.raises(ApiError) as found:
        one.perform(operations.cancel_slot("s1"))
    text = str(found.value.as_dict())
    assert "why" in text
    assert not [v for v in (PARTNER, PLACE, "token-1") if v in text]


def test_people_are_hidden() -> None:
    shown = without_people([SLOT])
    assert shown[0]["user"] == "<redacted>" and shown[0]["userId"] == 7
