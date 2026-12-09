"""The stages of a turn (contract v1.1) against a fake Ollama over a real socket, shaped as
the real one was measured to behave: ``/api/ps`` lists a model only once its load ended, and
``/api/chat`` sends its headers with the first token. A live run only when one is set."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from model_gateway import service
from model_gateway.gateway import Gateway
from model_gateway.ports import Profile
from model_gateway.usage import Ledger

from ollama_models.backend import Kind

MODEL = "small-model"
PROFILE = Profile("local", "ollama", MODEL, options={"base_url_env": "OLLAMA_TEST_URL"})
SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string"}, "n": {"type": "integer"}},
    "required": ["verdict", "n"],
}


class FakeOllama:
    """``load`` seconds to load a model that is not resident, ``prefill`` seconds to the
    first token, then each of the answer's tokens ``every`` seconds apart. ``answers`` are
    served in turn (the last one again when they run out)."""

    def __init__(
        self, answers: list[list[str]], *, load: float, prefill: float, every: float
    ) -> None:
        self.answers, self.load, self.prefill, self.every = answers, load, prefill, every
        self.ready_at: float | None = None  # None: not resident
        self.chats = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_: Any) -> None:
                return None

            def do_GET(self) -> None:  # noqa: N802 - the base's name
                ready = fake.ready_at is not None and time.monotonic() >= fake.ready_at
                listed = [{"name": f"{MODEL}:latest", "model": f"{MODEL}:latest"}] if ready else []
                body = json.dumps({"models": listed}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:  # noqa: N802 - the base's name
                self.rfile.read(int(self.headers.get("content-length", "0")))
                began = time.monotonic()
                loaded = 0.0
                if fake.ready_at is None:
                    fake.ready_at = began + fake.load
                    loaded = fake.load
                answer = fake.answers[min(fake.chats, len(fake.answers) - 1)]
                fake.chats += 1
                time.sleep(max(0.0, fake.ready_at - time.monotonic()) + fake.prefill)
                self.send_response(200)  # headers with the first token, as Ollama does
                self.send_header("content-type", "application/x-ndjson")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for index, token in enumerate(answer):
                    if index:
                        time.sleep(fake.every)
                    self._chunk({"message": {"role": "assistant", "content": token}, "done": False})
                self._chunk(
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "done_reason": "stop",
                        "prompt_eval_count": 12,
                        "eval_count": len(answer),
                        "load_duration": int(loaded * 1e9),
                        "prompt_eval_duration": int(fake.prefill * 1e9),
                        "eval_duration": int(fake.every * (len(answer) - 1) * 1e9),
                    }
                )
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def _chunk(self, data: dict[str, Any]) -> None:
                line = json.dumps(data).encode() + b"\n"
                self.wfile.write(f"{len(line):x}\r\n".encode() + line + b"\r\n")
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def fake() -> Iterator[Any]:
    made: list[FakeOllama] = []

    def make(answers: list[list[str]], **timing: float) -> FakeOllama:
        made.append(FakeOllama(answers, **timing))
        return made[-1]

    yield make
    for one in made:
        one.close()


def _gateway(tmp_path: Path, url: str, interval: float) -> Gateway:
    gateway = Gateway(
        {"local": PROFILE},
        {"ollama": Kind()},
        [],
        Ledger(tmp_path / "usage.jsonl"),
        "k",
        environ={"OLLAMA_TEST_URL": url},
    )
    gateway.backend(PROFILE).interval = interval  # type: ignore[attr-defined]
    return gateway


def _chat(stream: bool = True) -> service.Request:
    body = {"profile": "local", "messages": [{"role": "user", "content": "x" * 40}]}
    return service.parse_chat({**body, "stream": stream})


def _stages(found: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [data for name, data in found if name == "status"]


def _collapsed(stages: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for one in stages:
        if not out or out[-1] != one["stage"]:
            out.append(one["stage"])
    return out


def test_a_cold_model_goes_loading_prompt_generating_done(
    fake: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule (v1.1): absent from /api/ps -> `loading`, repeated until it is listed; then
    `prompt` until the first token; then `generating`; `done` carries the timings Ollama
    measured, and the usage row records them."""
    monkeypatch.setattr(service, "STATUS_GAP", 0.05)
    server = fake([["Hel", "lo", " the", "re"]], load=0.5, prefill=0.35, every=0.12)
    found = list(service.run(_gateway(tmp_path, server.url, 0.1), _chat()))
    stages = _stages(found)
    assert _collapsed(stages) == ["loading", "prompt", "generating"]
    loading = [s for s in stages if s["stage"] == "loading"]
    assert len(loading) >= 3, "loading is repeated while the model loads"
    assert "load_estimate_ms" not in loading[0]["detail"]  # no load measured yet
    prompt = next(s for s in stages if s["stage"] == "prompt")
    assert prompt["detail"] == {"model": MODEL, "messages": 1, "prompt_tokens": 10}
    generating = [s["detail"] for s in stages if s["stage"] == "generating"]
    assert generating[0]["tokens"] == 1 and generating[-1]["tokens"] >= 2
    assert any("tokens_per_s" in d and d["tokens_per_s"] > 0 for d in generating)
    elapsed = [s["elapsed_ms"] for s in stages]
    assert elapsed == sorted(elapsed) and elapsed[-1] >= 850
    assert [n for n, _ in found][-2:] == ["usage", "done"]
    timings = {"load_ms": 500, "prompt_ms": 350, "generate_ms": 360}
    assert found[-1][1]["timings"] == timings and found[-1][1]["text"] == "Hello there"
    [row] = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert row["timings"] == timings and row["status"] == "ok"


def test_the_next_load_is_estimated_from_the_last(
    fake: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: `load_estimate_ms` is the load this model last measured (kept in memory); a
    resident model starts at `prompt`."""
    monkeypatch.setattr(service, "STATUS_GAP", 0.05)
    server = fake([["a", "b"]], load=0.3, prefill=0.25, every=0.01)
    gateway = _gateway(tmp_path, server.url, 0.1)
    list(service.run(gateway, _chat()))
    warm = _stages(list(service.run(gateway, _chat())))
    assert _collapsed(warm)[0] == "prompt"
    server.ready_at = None  # unloaded (keep_alive ran out)
    cold = _stages(list(service.run(gateway, _chat())))
    assert cold[0]["stage"] == "loading" and cold[0]["detail"]["load_estimate_ms"] == 300


def test_status_is_said_about_once_a_second_per_stage(fake: Any, tmp_path: Path) -> None:
    """Rule: however often the backend reports, the stream carries at most one `status`
    per stage every STATUS_GAP (0.9 s); a new stage goes at once."""
    server = fake([["a", "b"]], load=1.4, prefill=0.1, every=0.01)
    found = list(service.run(_gateway(tmp_path, server.url, 0.05), _chat()))
    loading = [s for s in _stages(found) if s["stage"] == "loading"]
    assert 1 <= len(loading) <= 2, "~1.4 s of loading reported every 0.05 s"
    gaps = [b["elapsed_ms"] - a["elapsed_ms"] for a, b in zip(loading, loading[1:], strict=False)]
    assert all(gap >= 900 for gap in gaps)


def test_a_schema_retry_goes_back_to_prompt(
    fake: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the answer failed the schema, so the gateway retries: the stage goes back to
    `prompt`, then `generating` again, naming the field being written (`part`)."""
    monkeypatch.setattr(service, "STATUS_GAP", 0.0)
    wrong = ['{"verdict"', ': "ok"', "}"]
    right = ['{"verdict"', ': "ok", ', '"n"', ": 4", "}"]
    server = fake([wrong, right], load=0.0, prefill=0.15, every=0.12)
    server.ready_at = 0.0  # resident
    request = service.parse_task(
        {"profile": "local", "instructions": "x", "input": "y", "schema": SCHEMA, "stream": True}
    )
    found = list(service.run(_gateway(tmp_path, server.url, 0.1), request))
    stages = _stages(found)
    assert _collapsed(stages) == ["prompt", "generating", "prompt", "generating"]
    parts = [s["detail"].get("part") for s in stages if s["stage"] == "generating"]
    assert "verdict" in parts and "n" in parts
    assert found[-1][0] == "done" and found[-1][1]["output"] == {"verdict": "ok", "n": 4}
    assert found[-1][1]["timings"]["prompt_ms"] == 300  # both attempts, summed


def test_a_non_streamed_answer_keeps_the_timings(fake: Any, tmp_path: Path) -> None:
    """Rule: without a stream the stages are not said, and the body carries the timings."""
    server = fake([["ok"]], load=0.1, prefill=0.05, every=0.0)
    status, body = service.collect(service.run(_gateway(tmp_path, server.url, 0.05), _chat(False)))
    assert status == 200 and body["timings"] == {"load_ms": 100, "prompt_ms": 50, "generate_ms": 0}


LIVE_URL = os.environ.get("MODEL_GATEWAY_TEST_OLLAMA_URL", "")


@pytest.mark.integration
@pytest.mark.skipif(not LIVE_URL, reason="set MODEL_GATEWAY_TEST_OLLAMA_URL to run")
def test_live_stages(tmp_path: Path) -> None:
    """Opt-in: the real sequence, measured. The model is MODEL_GATEWAY_TEST_OLLAMA_MODEL, or
    the first one the server lists. Unload it first (``ollama stop <model>``) to see
    `loading`. Run with ``-s`` to print each event and when it came."""
    import httpx

    model = os.environ.get("MODEL_GATEWAY_TEST_OLLAMA_MODEL", "")
    if not model:
        listed = httpx.get(f"{LIVE_URL}/api/tags", timeout=5).json().get("models") or []
        if not listed:
            pytest.skip("the server has no model pulled")
        model = str(listed[0]["name"])
    profile = Profile(
        "local", "ollama", model, options={"base_url_env": "MODEL_GATEWAY_TEST_OLLAMA_URL"}
    )
    gateway = Gateway(
        {"local": profile},
        {"ollama": Kind()},
        [],
        Ledger(tmp_path / "usage.jsonl"),
        "k",
        environ=dict(os.environ),
    )
    cold = not gateway.backend(profile).resident(model)  # type: ignore[attr-defined]
    request = service.parse_task(
        {
            "profile": "local",
            "instructions": "Judge the sentence and count its words.",
            "input": "She go to school every day.",
            "schema": SCHEMA,
            "stream": True,
        }
    )
    began = time.monotonic()
    found = []
    for name, data in service.run(gateway, request):
        found.append((name, data))
        if name != "json.delta":
            print(f"{time.monotonic() - began:7.2f}s {name} {json.dumps(data)}")
    stages = _collapsed(_stages(found))
    order = ["loading", "prompt", "generating"]
    assert stages == sorted(stages, key=order.index) or "prompt" in stages[2:]
    assert "generating" in stages
    if cold:
        assert stages[0] == "loading"
    assert found[-1][0] == "done" and set(found[-1][1]["timings"]) == {
        "load_ms",
        "prompt_ms",
        "generate_ms",
    }
