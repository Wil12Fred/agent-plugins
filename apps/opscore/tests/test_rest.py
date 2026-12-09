"""Rules for calling somebody else's API. Every one has its control beside it."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from opscore import rest
from opscore.errors import (
    ApiError,
    AuthenticationError,
    ConfigError,
    GuardError,
    NotFoundError,
    UpstreamTimeoutError,
)
from opscore.rest import Call, NoAnswer, NotSent, Request, Response, Rest

SECRET = "s3cr3t-value-of-a-test"  # namegate: allow


class Fake:
    """A transport that answers from a list and remembers what it was asked."""

    def __init__(self, *answers: Response | Exception) -> None:
        self.answers = list(answers)
        self.seen: list[Request] = []

    def __call__(self, request: Request) -> Response:
        self.seen.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(fake: Fake, **more: object) -> Rest:
    fields: dict[str, object] = {"headers": {"X-Key": SECRET}, "transport": fake, **more}
    return Rest("https://api.test", sleep=lambda _: None, **fields)  # type: ignore[arg-type]


READ = Call("GET", "/x", "read x")


@pytest.mark.parametrize("failure", [NoAnswer("t"), NotSent("c"), Response(503), Response(429)])
def test_a_read_is_repeated(failure: Response | Exception) -> None:
    fake = Fake(failure, Response(200, b"[]"))
    assert client(fake).perform(READ) == [] and len(fake.seen) == 2


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
@pytest.mark.parametrize("failure", [NoAnswer("t"), NotSent("c"), Response(503), Response(429)])
def test_a_write_is_never_repeated(method: str, failure: Response | Exception) -> None:
    fake = Fake(failure, Response(200))
    with pytest.raises(ApiError):
        client(fake).perform(Call(method, "/x", "write x"))
    assert len(fake.seen) == 1


def test_a_write_with_no_answer_is_not_called_a_failure() -> None:
    """Rule: it may have happened. Control: one that was never sent says so."""
    with pytest.raises(UpstreamTimeoutError) as found:
        client(Fake(NoAnswer("ReadTimeout"))).perform(Call("POST", "/x", "write x"))
    assert "may have happened" in (found.value.detail or "")
    with pytest.raises(ApiError) as other:
        client(Fake(NotSent("ConnectError"))).perform(Call("POST", "/x", "write x"))
    assert not isinstance(other.value, UpstreamTimeoutError)


def test_repeats_end() -> None:
    fake = Fake(*[NoAnswer("t")] * 3)
    with pytest.raises(UpstreamTimeoutError):
        client(fake, retries=2).perform(READ)
    assert len(fake.seen) == 3


def test_a_plain_refusal_is_not_repeated() -> None:
    fake = Fake(Response(422, b"no"))
    with pytest.raises(ApiError):
        client(fake).perform(READ)
    assert len(fake.seen) == 1


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, AuthenticationError), (403, AuthenticationError), (404, NotFoundError), (500, ApiError)],
)
def test_no_secret_reaches_an_error(status: int, kind: type[Exception]) -> None:
    """Rule: header, call and extra-header values are removed. Control: the rest of it stays."""
    body = f'{{"a": "{SECRET}", "b": "path-token", "c": "bearer-token", "why": "kept"}}'.encode()
    call = Call("PUT", "/x/path-token", "write x", secrets=("path-token",))
    with pytest.raises(kind) as found:
        client(Fake(Response(status, body))).perform(call, {"Authorization": "Bearer bearer-token"})
    text = str(found.value.as_dict())  # type: ignore[attr-defined]
    assert "kept" in text
    for value in (SECRET, "path-token", "bearer-token"):
        assert value not in text


def test_a_secret_that_json_escapes_is_still_removed() -> None:
    call = Call("PUT", "/x", "w", {"k": 'a"b\\c'}, secrets=('a"b\\c',))
    assert call.view()["body"] == {"k": rest.HIDDEN}


def test_a_dry_view_hides_secrets_and_shows_the_rest() -> None:
    view = Call("PUT", "/x/tok", "w", {"a": Decimal("1.10"), "u": "tok"}, secrets=("tok",)).view()
    assert view == {
        "method": "PUT",
        "path": "/x/<redacted>",
        "body": {"a": "1.10", "u": "<redacted>"},
    }


def test_an_unreadable_answer_is_not_shown() -> None:
    """Rule: a good answer may hold a secret just issued."""
    with pytest.raises(ApiError) as found:
        client(Fake(Response(200, b"token=abc"))).perform(READ)
    assert "abc" not in str(found.value.as_dict())


def test_production_needs_a_confirmation_even_to_read() -> None:
    """Rule: refused before anything is sent. Controls: confirmed, and not production."""
    fake = Fake()
    with pytest.raises(GuardError, match="--confirm-production"):
        client(fake, production=True).perform(READ)
    assert fake.seen == []
    assert (
        client(Fake(Response(200)), production=True, production_confirmed=True).perform(READ) == {}
    )
    assert client(Fake(Response(200))).perform(READ) == {}


def test_a_redirect_is_an_error() -> None:
    with pytest.raises(ApiError):
        client(Fake(Response(302))).perform(READ)


def test_the_real_transport_does_not_follow_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the credential in a header never reaches another host, and a timeout is always set."""
    seen: dict[str, object] = {}

    def request(*_: object, **options: object) -> httpx.Response:
        seen.update(options)
        return httpx.Response(302, headers={"Location": "https://other.test"})

    monkeypatch.setattr(httpx, "request", request)
    with pytest.raises(ApiError):
        client(Fake(), transport=rest.network, timeout=7.0).perform(READ)
    assert seen["follow_redirects"] is False and seen["timeout"] == 7.0


@pytest.mark.parametrize(
    ("raised", "kind"),
    [
        (httpx.ConnectError("x"), NotSent),
        (httpx.ConnectTimeout("x"), NotSent),
        (httpx.ReadTimeout("x"), NoAnswer),
        (httpx.RemoteProtocolError("x"), NoAnswer),
    ],
)
def test_what_was_sent_is_told_from_what_was_not(
    monkeypatch: pytest.MonkeyPatch, raised: Exception, kind: type[Exception]
) -> None:
    def request(*_: object, **__: object) -> httpx.Response:
        raise raised

    monkeypatch.setattr(httpx, "request", request)
    with pytest.raises(kind):
        rest.network(Request("POST", "https://api.test", {}, {}, None, 1.0))


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_a_call_always_has_a_timeout(timeout: float) -> None:
    fake = Fake()
    with pytest.raises(ValueError):
        client(fake, timeout=timeout).perform(READ)
    assert fake.seen == []


def test_numbers_are_exact_both_ways() -> None:
    fake = Fake(Response(200, b'{"a": 0.1}'))
    got = client(fake).perform(
        Call("POST", "/x", "w", {"a": Decimal("24.50"), "n": [1, True, None]})
    )
    assert fake.seen[0].content == b'{"a": 24.50, "n": [1, true, null]}'
    assert got == {"a": Decimal("0.1")}


@pytest.mark.parametrize("value", [1.5, Decimal("NaN"), Decimal("Infinity"), object()])
def test_a_float_is_refused(value: object) -> None:
    fake = Fake()
    with pytest.raises(TypeError):
        client(fake).perform(Call("POST", "/x", "w", {"a": value}))
    assert fake.seen == []


@pytest.mark.parametrize("good", ["https://a.test", "https://a.test/", "http://127.0.0.1:8080"])
def test_a_known_host_is_accepted(good: str) -> None:
    assert rest.endpoint(good, ["a.test"]) == good.rstrip("/")


@pytest.mark.parametrize(
    "bad",
    [
        "http://a.test",
        "https://b.test",
        "https://a.test.b.test",
        "https://u:p@a.test",
        "https://a.test@b.test",
        "https://a.test:8443",
        "https://a.test/path",
        "https://a.test?x=1",
        "a.test",
        "",
    ],
)
def test_any_other_host_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        rest.endpoint(bad, ["a.test"])


@pytest.mark.parametrize("bad", ["", "  ", "two words", "new\nline", "ñ"])
def test_a_secret_that_would_break_a_header_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        rest.secret(bad)
    assert rest.secret(" good ") == "good"


def test_masking_reaches_any_depth() -> None:
    found = rest.mask({"a": [{"Token": "x", "b": 1}], "token": None}, frozenset({"token"}))
    assert found == {"a": [{"Token": "<redacted>", "b": 1}], "token": None}


def test_an_unset_value_is_refused_naming_its_variable() -> None:
    from opscore.config import Product, Setting

    product = Product("p", (Setting("k", rest.secret, None, "help", "P_K", secret=True),))
    with pytest.raises(ConfigError, match="P_K"):
        product.load(environ={}).need("k")
    assert product.load(environ={"P_K": "v"}).need("k") == "v"


def test_waiting_grows() -> None:
    waits: list[float] = []
    record: Callable[[float], None] = waits.append
    fake = Fake(Response(503), Response(503), Response(200))
    Rest("https://api.test", transport=fake, sleep=record).perform(READ)
    assert waits == [0.5, 1.0]


def test_exchange_returns_the_response_with_its_headers_and_still_checks_the_status() -> None:
    """Rule: `exchange` hands back the response itself (headers are where some APIs put their
    next page) but a failed status raises exactly as `perform` does, secrets removed.
    Control: the same 200 through `perform` is decoded JSON, the headers gone."""
    ok = Response(200, b"[1]", {"x-next-page": "2"})
    answer = client(Fake(ok)).exchange(READ)
    assert answer.headers == {"x-next-page": "2"} and answer.content == b"[1]"
    assert client(Fake(ok)).perform(READ) == [1]
    with pytest.raises(AuthenticationError) as caught:
        client(Fake(Response(401, f"bad {SECRET}".encode()))).exchange(READ)
    assert SECRET not in str(caught.value.detail)
    with pytest.raises(NotFoundError):
        client(Fake(Response(404))).exchange(READ)


def test_exchange_does_not_decode_so_an_answer_that_is_not_json_is_the_callers() -> None:
    """Rule: `perform` refuses a body that is not JSON; `exchange` returns it untouched, for a
    caller that knows it asked for text."""
    with pytest.raises(ApiError):
        client(Fake(Response(200, b"plain text"))).perform(READ)
    assert client(Fake(Response(200, b"plain text"))).exchange(READ).content == b"plain text"


def waiting(fake: Fake, waited: list[float]) -> Rest:
    return Rest("https://api.test", transport=fake, sleep=waited.append)


def test_a_read_waits_what_retry_after_asks_bounded_and_a_write_still_never_repeats() -> None:
    """Rule: a 429 with `Retry-After: 7` is waited 7 seconds before the read is repeated, never
    more than the bound. Controls: without the header the backoff is the usual one, and a
    write that gets a 429 is not repeated at all."""
    waited: list[float] = []
    fake = Fake(Response(429, b"", {"retry-after": "7"}), Response(200, b"[]"))
    assert waiting(fake, waited).perform(READ) == []
    assert waited == [7.0]
    waited.clear()
    fake = Fake(Response(429, b"", {"retry-after": "3600"}), Response(200, b"[]"))
    waiting(fake, waited).perform(READ)
    assert waited == [rest.RETRY_AFTER_LIMIT]
    waited.clear()
    waiting(Fake(Response(429), Response(200, b"[]")), waited).perform(READ)
    assert waited == [0.5]
    write = Fake(Response(429, b"", {"retry-after": "1"}))
    with pytest.raises(ApiError):
        waiting(write, waited).perform(Call("POST", "/x", "write x", body={}))
    assert len(write.seen) == 1


def test_retry_after_reads_ascii_seconds_only_and_never_raises() -> None:
    """Rule: `Retry-After: ²` passed `str.isdigit()` and then crashed `float()` with a bare
    ValueError inside every Rest user. Controls: plain seconds are read, and bounded."""
    for odd in ("²", "１２", "-5", "1.5", "Wed, 21 Oct 2026 07:28:00 GMT", ""):
        assert rest.retry_after(Response(429, b"", {"retry-after": odd})) == 0.0, odd
    assert rest.retry_after(Response(429, b"", {"retry-after": "5"})) == 5.0
    assert rest.retry_after(Response(429, b"", {"retry-after": "99999"})) == rest.RETRY_AFTER_LIMIT
    waited: list[float] = []
    fake = Fake(Response(503, b"", {"retry-after": "²"}), Response(200, b"[]"))
    assert waiting(fake, waited).perform(READ) == []
