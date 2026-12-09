"""Server-sent events in and out, the keep-alive, and the CLI's refusals."""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from typer.testing import CliRunner

from model_gateway import cli, sse
from model_gateway.ports import SseEvent


def test_events_survive_any_split() -> None:
    """Rule: an event split across chunks, CRLF or not, is read whole; comments are skipped."""
    raw = b'event: a\r\ndata: {"x":1}\r\n\r\n: ping\n\nevent: b\ndata: l1\ndata: l2\n\n'
    for size in (1, 2, 3, 7, len(raw)):
        chunks = [raw[i : i + size] for i in range(0, len(raw), size)]
        assert list(sse.parse(chunks)) == [SseEvent("a", '{"x":1}'), SseEvent("b", "l1\nl2")]


def test_encode_round_trips() -> None:
    """Control: what encode writes, parse reads back."""
    event = SseEvent("message_delta", "one\ntwo")
    assert list(sse.parse([sse.encode(event)])) == [event]


def test_a_silent_stream_is_kept_alive() -> None:
    """Rule: the client's idle timeout counts on pings; silence longer than the period sends
    one, and the producer's data still arrives in order."""

    def slow() -> Iterator[bytes]:
        yield b"a"
        time.sleep(0.25)
        yield b"b"

    found = list(sse.heartbeat(slow(), b"PING", 0.05))
    assert found[0] == b"a" and found[-1] == b"b" and b"PING" in found


def test_no_ping_when_data_flows() -> None:
    """Control: a stream that keeps talking gets no pings."""
    assert list(sse.heartbeat(iter([b"a", b"b"]), b"PING", 5)) == [b"a", b"b"]


def test_a_producer_failure_reaches_the_consumer() -> None:
    """Rule: an error in the producer thread is raised where the stream is read."""

    def broken() -> Iterator[bytes]:
        yield b"a"
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        list(sse.heartbeat(broken(), b"PING", 5))


@pytest.mark.parametrize(
    ("args", "env", "said"),
    [
        (["serve"], {"MODEL_GATEWAY_KEY": "k"}, "MODEL_GATEWAY_PORT"),
        (["serve", "--port", "4999"], {}, "MODEL_GATEWAY_KEY"),
        (
            ["serve", "--port", "4999", "--host", "0.0.0.0"],
            {"MODEL_GATEWAY_KEY": "k"},
            "--allow-remote",
        ),
    ],
)
def test_serve_refuses_and_names_the_fix(
    args: list[str],
    env: dict[str, str],
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule (acceptance 1): each refusal names the variable or flag that fixes it, exit 2."""
    from model_gateway.server import GatewayServer

    def never(self: object) -> None:
        raise SystemExit(99)  # a refusal that did not happen must not serve forever

    monkeypatch.setattr(GatewayServer, "serve_forever", never)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit) as caught:
        _run(args)
    assert caught.value.code == 2
    captured = capsys.readouterr()
    assert said in captured.out + captured.err


def _run(args: list[str]) -> None:
    from opscore.cli import run

    run(cli.app, args)


def test_config_example_names_no_default_profile() -> None:
    """Control: the template documents profiles with placeholders only."""
    result = CliRunner().invoke(cli.app, ["config", "example"])
    assert result.exit_code == 0 and "<backend key>" in result.output
