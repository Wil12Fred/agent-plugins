"""Several models per keyed profile: discovered, allowed, one per transcript, switched explicitly.

Two fake engines (``talker``, ``other``) stand for any two; a model is ``engine:model`` and the
fakes take it in their ``mode`` key. ``fixtures/channel-v1/models-*.json`` hold the recorded
HTTP exchanges (``APP_CHANNEL_RECORD=1`` re-records them).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_sessions import catalog, routes
from agent_sessions.testing import FakeConversant
from conftest import KEY, SCHEMA, Clock, events
from opscore.errors import ConfigError

from app_channel.lifecycle import Channel, ChannelError, Pool
from app_channel.server import ChannelServer

FIXTURES = Path(__file__).parent / "fixtures" / "channel-v1"
RECORD = os.environ.get("APP_CHANNEL_RECORD") == "1"


def models_toml(tmp_path: Path, head: str = "", tail: str = "") -> str:
    schema = tmp_path / "answer.schema.json"
    schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return (
        "[profile.tutor]\n"
        f'cwd = "{project}"\n'
        "instances = 2\n"
        "keyed = true\n"
        f'output_schema = "{schema}"\n'
        'archive_offline_after = "10m"\n'
        'archive_idle_after = "30m"\n'
        + (head or 'allow = ["talker:*", "other:fast"]\ndefault = "talker:slow"\n')
        + (tail if tail else '[[profile.tutor.models]]\nid = "other:fast"\nlabel = "Fast one"\n')
    )


class Two:
    def __init__(self, tmp_path: Path) -> None:
        self.talker = FakeConversant("talker")
        self.other = FakeConversant("other")
        self.talker.listed = [
            {
                "id": "slow",
                "label": "Slow",
                "available": True,
                "reason": "",
                "context_window": 258400,
            },
            {"id": "quick", "label": "Quick", "available": True, "reason": ""},
        ]
        self.other.listed = [
            {"id": "fast", "label": "fast", "available": True, "reason": ""},
            {"id": "hidden", "label": "Hidden", "available": True, "reason": ""},
        ]
        self.runtimes = {"talker": self.talker, "other": self.other}
        loaded = routes.parse(models_toml(tmp_path), "r.toml", self.runtimes)
        self.clock = Clock()
        self.channel = Channel.build(loaded.profiles, tmp_path / "state", self.clock)
        self.pool: Pool = self.channel.pool("tutor")


@pytest.fixture(autouse=True)
def _fresh_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    catalog.forget()
    now = [1000.0]
    monkeypatch.setattr(catalog, "clock", lambda: now[0])


@pytest.fixture
def two(tmp_path: Path) -> Two:
    return Two(tmp_path)


def say(pool: Pool, key: str, text: str = "hi", model: str | None = None) -> list[Any]:
    found: list[tuple[str, Any]] = []
    ticket = pool.begin(key, model)
    pool.run(ticket, text, None, lambda n, d: found.append((n, d)))
    return found


# --- the profile -------------------------------------------------------------
@pytest.mark.parametrize(
    ("head", "fragment"),
    [
        ('allow = ["talker:*"]\n', "needs 'default'"),
        ('engine = "talker"\ndefault = "talker:slow"\n', "one-model form"),
        ('default = "nowhere:x"\n', "not installed"),
        ('default = "slow"\n', "key 'default' is"),
        ('allow = "talker"\ndefault = "talker:slow"\n', "engine:model globs"),
    ],
)
def test_a_profile_that_offers_models_is_checked(tmp_path: Path, head: str, fragment: str) -> None:
    runtimes = {"talker": FakeConversant("talker")}
    with pytest.raises(ConfigError, match=fragment):
        routes.parse(models_toml(tmp_path, head, "\n"), "r.toml", runtimes)


def test_models_belong_to_a_keyed_profile(tmp_path: Path) -> None:
    text = models_toml(tmp_path, 'default = "talker:slow"\n', "\n").replace(
        "keyed = true", "keyed = false"
    )
    with pytest.raises(ConfigError, match="belongs to a keyed profile"):
        routes.parse(text, "r.toml", {"talker": FakeConversant("talker")})


def test_an_engine_with_terminals_must_run_headless(tmp_path: Path) -> None:
    runtimes = {"talker": FakeConversant("talker", terminals=True)}
    with pytest.raises(ConfigError, match="runs headless"):
        routes.parse(models_toml(tmp_path, 'default = "talker:slow"\n', "\n"), "r", runtimes)
    head = 'default = "talker:slow"\nterminal = "headless"\n'
    assert routes.parse(models_toml(tmp_path, head, "\n"), "r", runtimes).profiles["tutor"]


# --- what is offered ---------------------------------------------------------
def test_the_offered_models_are_discovered_and_allowed(two: Two) -> None:
    found = two.pool.models()
    assert found["default"] == "talker:slow"
    assert [(m["id"], m["label"], m["engine"]) for m in found["models"]] == [
        ("talker:slow", "Slow", "talker"),
        ("other:fast", "Fast one", "other"),  # the list's label
        ("talker:quick", "Quick", "talker"),
    ]  # other:hidden is discovered and not allowed
    assert all(m["available"] for m in found["models"])


def test_discovery_is_kept_a_minute(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    two.pool.models()
    two.pool.models()
    assert (two.talker.listings, two.other.listings) == (1, 1)
    monkeypatch.setattr(catalog, "clock", lambda: 1000.0 + catalog.TTL + 1)
    two.pool.models()
    assert two.talker.listings == 2


def test_an_engine_that_cannot_answer_says_why(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    def down(keys: Any) -> Any:
        raise RuntimeError("gateway unreachable: connection refused")

    monkeypatch.setattr(two.other, "models", down)
    rows = {m["id"]: m for m in two.pool.models()["models"]}
    assert rows["other:fast"]["available"] is False
    assert rows["other:fast"]["reason"] == "gateway unreachable: connection refused"
    assert rows["talker:slow"]["available"] is True


def test_a_named_model_the_engine_does_not_list_is_still_offered(two: Two) -> None:
    two.other.listed = []
    rows = {m["id"]: m for m in two.pool.models()["models"]}
    assert rows["other:fast"]["available"] is True
    assert rows["other:fast"]["reason"] == catalog.NOT_CHECKED


# --- one model per transcript ------------------------------------------------
def test_a_first_message_runs_on_the_default_or_the_model_asked_for(two: Two) -> None:
    say(two.pool, "u1")
    assert two.talker.exchanges[-1][2].text == "hi"
    say(two.pool, "u2", model="other:fast")
    assert len(two.other.exchanges) == 1
    rows = {r["key"]: r["model"] for r in two.pool.rows()}
    assert rows == {"u1": "talker:slow", "u2": "other:fast"}


def test_the_engine_is_given_the_model(two: Two) -> None:
    seen: list[str] = []
    two.other.reply = lambda spec, record, exchange: seen.append(spec.mode) or {"reply": "ok"}
    say(two.pool, "u1", model="other:fast")
    assert seen == ["fast"]


def test_another_model_mid_transcript_is_refused(two: Two) -> None:
    say(two.pool, "u1")
    with pytest.raises(ChannelError) as refused:
        two.pool.begin("u1", "other:fast")
    assert (refused.value.code, refused.value.status) == ("model_mismatch", 409)
    say(two.pool, "u1", model="talker:slow")  # its own model is fine


def test_a_model_not_offered_is_refused(two: Two) -> None:
    for model in ("other:hidden", "nowhere:x", "plain"):
        with pytest.raises(ChannelError) as refused:
            two.pool.begin("u1", model)
        assert (refused.value.code, refused.value.status) == ("unknown_model", 404)


def test_switching_models_is_a_new_transcript_and_the_old_one_resumes_on_its_own(
    two: Two,
) -> None:
    say(two.pool, "u1")
    first = say(two.pool, "u1", "again")[0][1]["session_id"]
    switched = two.pool.resume("u1", None, "other:fast")
    assert switched == {"session_id": None, "previous": first, "model": "other:fast"}
    start = say(two.pool, "u1", "on the other")[0][1]
    assert start["resumed"] is False and len(two.other.exchanges) == 1
    other_sid = start["session_id"]
    assert two.other.exchanges[0][1] == {}  # the other engine never sees talker's record
    back = two.pool.resume("u1", first)
    assert back == {"session_id": first, "previous": other_sid, "model": "talker:slow"}
    again = say(two.pool, "u1", "back")[0][1]
    assert again == {"session_id": first, "resumed": True, "key": "u1", "profile": "tutor"}
    assert two.talker.exchanges[-1][1]["sid"] == first
    forth = two.pool.resume("u1", other_sid)
    assert forth["model"] == "other:fast"
    assert say(two.pool, "u1", "forth")[0][1]["session_id"] == other_sid


def test_resume_with_null_and_no_model_starts_on_the_default(two: Two) -> None:
    say(two.pool, "u1", model="other:fast")
    assert two.pool.resume("u1", None)["model"] == "talker:slow"
    say(two.pool, "u1")
    assert len(two.talker.exchanges) == 1


def test_an_earlier_transcript_takes_no_model(two: Two) -> None:
    say(two.pool, "u1")
    with pytest.raises(ChannelError) as refused:
        two.pool.resume("u1", "sid-tutor-u1-1", "other:fast")
    assert (refused.value.code, refused.value.status) == ("invalid_request", 400)
    with pytest.raises(ChannelError) as unknown:
        two.pool.resume("u1", None, "other:hidden")
    assert unknown.value.code == "unknown_model"


def test_a_new_transcript_may_ask_for_another_model_in_its_first_message(two: Two) -> None:
    say(two.pool, "u1")
    two.pool.resume("u1", None)
    say(two.pool, "u1", model="other:fast")
    assert len(two.other.exchanges) == 1


# --- one engine: one model ---------------------------------------------------
def test_a_one_engine_profile_offers_its_one_model(world: Any) -> None:
    pool = world.channel.pool("tutor")
    found = pool.models()
    assert found["default"] == "talker:default"
    assert [m["id"] for m in found["models"]] == ["talker:default"]
    say(pool, "u1", model="talker:default")
    with pytest.raises(ChannelError) as refused:
        pool.begin("u2", "talker:other")
    assert refused.value.code == "unknown_model"


# --- over HTTP ---------------------------------------------------------------
@pytest.fixture
def served_two(two: Two) -> Iterator[tuple[Two, str]]:
    server = ChannelServer(("127.0.0.1", 0), two.channel, KEY, ping_seconds=60)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield two, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


SCENARIO: list[dict[str, Any]] = [
    {
        "name": "models-list",
        "description": "What the profile offers now: discovered, allowed, labelled; the default.",
        "method": "GET",
        "path": "/v1/apps/tutor/models",
    },
    {
        "name": "models-message-on-model",
        "description": "A key's first message may name the model its transcript runs on.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "Hello", "model": "other:fast"},
    },
    {
        "name": "models-mismatch",
        "description": "Another model mid-transcript: 409 model_mismatch, before any stream.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "Hello", "model": "talker:slow"},
    },
    {
        "name": "models-unknown",
        "description": "A model the profile does not offer: 404 unknown_model.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "Hello", "model": "other:hidden"},
    },
    {
        "name": "models-resume-new",
        "description": "Resume with null and a model: the next message starts a transcript on it.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/resume",
        "body": {"transcript": None, "model": "talker:slow"},
    },
    {
        "name": "models-message-new-model",
        "description": "The new transcript runs on the model resume chose.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "Hello again"},
    },
    {
        "name": "models-resume-earlier",
        "description": "Resuming an earlier transcript resumes it on its own model.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/resume",
        "body": {"transcript": "sid-other-tutor-u1-1"},
    },
]


def test_the_recorded_model_exchanges_replay(served_two: tuple[Two, str]) -> None:
    """Rule: a contract change is a fixture change."""
    _, url = served_two
    for step in SCENARIO:
        answer = httpx.request(
            step["method"],
            url + step["path"],
            json=step.get("body"),
            headers={"Authorization": f"Bearer {KEY}"},
            timeout=10,
        )
        kind = answer.headers.get("content-type", "")
        found: dict[str, Any] = {"status": answer.status_code, "content_type": kind}
        if kind.startswith("text/event-stream"):
            found["sse"] = answer.text
        else:
            found["body"] = answer.json()
        path = FIXTURES / f"{step['name']}.json"
        request = {k: step[k] for k in ("method", "path", "body") if k in step}
        recorded = {"name": step["name"], "description": step["description"]}
        recorded |= {"request": {**request, "key": True}, "response": found}
        if RECORD:
            path.write_text(json.dumps(recorded, indent=2) + "\n", encoding="utf-8")
        expected = json.loads(path.read_text(encoding="utf-8"))
        assert found == expected["response"], step["name"]
        if "sse" in found:
            assert [n for n, _ in events(found["sse"])][-1] == "done"


# --- a model the profile allows but has no engine for -----------------------------------
@pytest.fixture
def served_any(tmp_path: Path) -> Iterator[tuple[Two, str]]:
    """``allow = ["*:*"]``: the glob passes models of engines the profile has no keys for."""
    two = Two(tmp_path)
    text = models_toml(tmp_path, 'allow = ["*:*"]\ndefault = "talker:slow"\n', "\n")
    loaded = routes.parse(text, "r.toml", two.runtimes)
    two.channel = Channel.build(loaded.profiles, tmp_path / "state-any", two.clock)
    two.pool = two.channel.pool("tutor")
    server = ChannelServer(("127.0.0.1", 0), two.channel, KEY, ping_seconds=60)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield two, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_a_model_of_an_engine_the_profile_lacks_is_a_json_refusal(
    served_any: tuple[Two, str],
) -> None:
    """Failure: with ``allow = ["*:*"]`` a model of an engine the profile has no keys for was
    admitted, and the ConfigError the worker raised later killed the handler thread (the
    connection was reset). Rule: it is refused before any stream, as JSON, and an entry left
    on such a model answers a 4xx JSON instead of a reset."""
    from dataclasses import replace

    two, base = served_any
    auth = {"authorization": f"Bearer {KEY}"}
    say(two.pool, "u1")
    sessions = f"{base}/v1/apps/tutor/sessions/u1"
    fresh = f"{base}/v1/apps/tutor/sessions/u2/messages"
    asked = httpx.post(fresh, headers=auth, json={"text": "hi", "model": "x:y"})
    assert asked.status_code == 404 and asked.json()["error"]["code"] == "unknown_model"
    moved = httpx.post(
        f"{sessions}/resume", headers=auth, json={"transcript": None, "model": "x:y"}
    )
    assert moved.status_code == 404 and moved.json()["error"]["code"] == "unknown_model"
    entry = two.pool.store.get("u1")
    assert entry is not None and entry.model == "talker:slow"
    two.pool.store.put(replace(entry, model="x:y"))  # written by an older channel
    left = httpx.post(f"{sessions}/resume", headers=auth, json={"transcript": None})
    assert 400 <= left.status_code < 500
    assert left.json()["error"]["code"] == "unconfigured"


def test_an_unexpected_failure_is_a_500_json_and_logged(
    served_any: tuple[Two, str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule: whatever breaks inside a route answers JSON, never a reset connection."""
    two, base = served_any

    def broken() -> Any:
        raise RuntimeError("the catalogue fell over")

    monkeypatch.setattr(two.pool, "models", broken)
    found = httpx.get(f"{base}/v1/apps/tutor/models", headers={"authorization": f"Bearer {KEY}"})
    assert found.status_code == 500
    assert found.json()["error"]["code"] == "internal"
    assert "the catalogue fell over" in caplog.text


def test_a_row_carries_its_category_only_when_the_engine_says_one(two: Two) -> None:
    """Rule: ``category`` is left out, never null, so an application can group by itself."""
    two.talker.listed[0]["category"] = "Group"
    rows = {r["id"]: r for r in two.pool.models()["models"]}
    assert rows["talker:slow"]["category"] == "Group"
    assert "category" not in rows["talker:quick"]
    assert rows["talker:quick"]["context_window"] is None  # control: this one stays, null
