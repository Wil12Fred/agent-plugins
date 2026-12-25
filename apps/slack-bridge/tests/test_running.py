"""Several Slack apps: who uses each, where its events go, and that none acts as another."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from agent_sessions.ports import Message
from agent_sessions.testing import FakeEngine, FakeWorker, make_core
from conftest import ALERTS, SID, FakeSlack, route
from opscore.errors import ApiError, ConfigError

from slackbridge import bolt_app, cli_apps, destinations, manifest, mcp_server, running
from slackbridge.apps import NONE
from slackbridge.channel import SlackChannel
from slackbridge.destinations import Delivery, Http, Sender
from slackbridge.running import Address

TWO = f"""
[apps.support]
control_channel = "C0SUPPORT"
bot_user_id = "U0BOTSUP"
allowed_users = ["U0ANA"]
[apps.support.events]
message = "sessions"

[apps.sales]
control_channel = "C0SALES"
bot_user_id = "U0BOTSAL"
allowed_users = ["*"]
surface = "{NONE}"
[apps.sales.events]
message = "crm"
reaction_added = "crm"

[destinations.crm]
url = "https://crm.example.com/slack"
secret = "env:CRM_SECRET"
"""
TOKENS = """
[apps.support]
bot = "env:SUP_BOT"
app = "env:SUP_APP"
user = "env:SUP_USER"
[apps.sales]
bot = "env:SAL_BOT"
app = "env:SAL_APP"
"""


@pytest.fixture
def two(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Path]:
    """Both files in place, and the variables of the single app set, to see they are not used."""
    for name in ("SUP_BOT", "SUP_USER", "SAL_BOT"):
        monkeypatch.setenv(name, f"xox{'p' if 'USER' in name else 'b'}-{name}")
    for name in ("SUP_APP", "SAL_APP"):
        monkeypatch.setenv(name, f"xapp-{name}")
    monkeypatch.setenv("CRM_SECRET", "s3cret")
    for name, value in (("BOT_TOKEN", "xoxb-x"), ("APP_TOKEN", "xapp-x"), ("TOKEN", "xoxp-x")):
        monkeypatch.setenv(f"SLACK_{name}", value)

    def write(text: str = TWO) -> Path:
        base = tmp_path / "home/.config"
        for folder, name, body in (
            ("slackctl", "config.toml", TOKENS),
            ("slack-bridge", "apps.toml", text),
        ):
            (base / folder).mkdir(parents=True, exist_ok=True)
            (base / folder / name).write_text(body)
        return base / "slack-bridge/apps.toml"

    write()
    return write


def built(tmp: Path, text: str = "") -> tuple[Any, dict[str, SlackChannel]]:
    options: dict[str, Any] = {
        "state_file": str(tmp / "s.json"),
        "ledger_file": str(tmp / "i.json"),
    }
    if text:
        (tmp / "routes.toml").write_text(text)
        options["routes_file"] = str(tmp / "routes.toml")
    core = make_core(
        engines=[FakeEngine("agent", sid=SID)],
        workers=[FakeWorker()],
        channels=[SlackChannel()],
        options=options,
        environ={},
    )
    return core, {c.spec.name: c for c in core.registry.channels()}


# --- the file -------------------------------------------------------------------------
def test_without_a_file_there_is_the_one_app_there_always_was() -> None:
    assert running.load() is None
    only = SlackChannel()
    assert only.several() == (only,) and only.operated is None
    assert only.key == "slack" and only.events == {"message": "sessions"}


@pytest.mark.usefixtures("two")
def test_each_app_acts_with_its_own_tokens_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: an app that lacks a token is an error; the variables' belong to another app."""
    support, sales = SlackChannel().several()
    assert (support.key, sales.key) == ("slack:support", "slack:sales")
    assert support.config.require_bot_token() == "xoxb-SUP_BOT"
    assert sales.config.require_app_token() == "xapp-SAL_APP"
    assert support.config.user_token == "xoxp-SUP_USER" and sales.config.user_token == ""
    with pytest.raises(ConfigError, match="'sales' has no user token"):
        sales.config.require_user_token()
    monkeypatch.delenv("SAL_BOT")
    with pytest.raises(ConfigError, match="env:SAL_BOT"):
        sales.config.require_bot_token()


def test_an_app_called_slack_keeps_the_key_of_the_only_one_there_was(
    two: Callable[..., Path],
) -> None:
    """Rule: what was queued before the file existed is still that app's."""
    two(TWO.replace("support", "slack"))
    assert [c.key for c in SlackChannel().several()] == ["slack", "slack:sales"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (("[apps.support]", "[app.support]"), "unknown key 'app'"),
        (("bot_user_id = ", "bot_user = "), "unknown key 'bot_user'"),
        (('bot_user_id = "U0BOTSUP"\n', ""), "'bot_user_id' is required"),
        (('control_channel = "C0SUPPORT"\n', ""), "'control_channel' is required"),
        (('allowed_users = ["U0ANA"]', 'allowed_users = "U0ANA"'), "must be a list"),
        (('[apps.support.events]\nmessage = "sessions"\n', ""), "nothing says where"),
        (('reaction_added = "crm"', 'reaction_added = "sessions"'), "takes messages only"),
        (('reaction_added = "crm"', 'app_home_opened = "crm"'), "own package"),
        (("https://crm", "http://crm"), "must be https"),
        (("https://crm", "https://u:p@crm"), "holds a password"),
        (('secret = "env:CRM_SECRET"\n', ""), "'secret' is required"),
        (('"env:CRM_SECRET"', '"s3cret"'), 'must be "env:VARIABLE"'),
        (("[destinations.crm]", "[destinations.none]"), "always is"),
    ],
)
def test_a_wrong_file_is_refused_naming_what_is_wrong(
    two: Callable[..., Path], change: tuple[str, str], said: str
) -> None:
    text = TWO.replace(*change, 1)
    assert text != TWO
    two(text)
    with pytest.raises(ConfigError) as caught:
        running.load()
    assert said in caught.value.message


def test_the_example_is_a_valid_file(two: Callable[..., Path]) -> None:
    two(running.EXAMPLE)
    found = running.load()
    assert found is not None and found.apps[0].key == "slack:support"


# --- messages -------------------------------------------------------------------------
@pytest.mark.usefixtures("two")
def test_a_message_is_answered_by_the_app_it_came_to_and_by_whom_that_app_allows(
    tmp_path: Path, slack: FakeSlack
) -> None:
    from agent_sessions import service

    core, apps = built(tmp_path)
    support = apps["support"]
    for user in ("U0BOB", "U0ANA"):
        event = {"channel": "C0SUPPORT", "user": user, "text": "hola", "ts": f"1.{user[-1]}"}
        service.handler(core, support)(support.message(event))
    posted = [identity for method, identity, _ in slack.calls if method == "chat.postMessage"]
    assert posted and len(core.registry.engines()[0].sent) == 1
    support.api.post("C1", "x")
    apps["sales"].api.post("C1", "x")
    assert support.api is not apps["sales"].api


@pytest.mark.usefixtures("two")
def test_only_the_app_that_takes_messages_needs_the_routes(tmp_path: Path) -> None:
    core, _ = built(tmp_path, route(tmp_path))
    assert core.routes.find(ALERTS, "slack:support")


def test_two_that_take_messages_need_a_route_to_say_which(
    two: Callable[..., Path], tmp_path: Path
) -> None:
    two(TWO.replace('message = "crm"', 'message = "sessions"'))
    with pytest.raises(ConfigError, match="slack:sales and slack:support could both answer"):
        built(tmp_path, route(tmp_path))
    core, _ = built(tmp_path, route(tmp_path) + 'via = "slack:sales"\n')
    assert not core.routes.find(ALERTS, "slack:support")


@pytest.mark.usefixtures("two")
def test_the_workers_tools_act_as_the_app_whose_channel_it_is(slack: FakeSlack) -> None:
    support, sales = SlackChannel().several()
    one = mcp_server.Access(support.config, frozenset({"C1"}))
    both = mcp_server.Access(
        support.config, frozenset({"C1"}), (mcp_server.Access(sales.config, frozenset({"C2"})),)
    )
    found = both.of("C2")
    assert found is not None and found.config.app == "sales"
    assert both.of("C3") is None and one.of("C2") is None
    again = mcp_server.Access(one.config, one.channels, (one,))
    with pytest.raises(ValueError, match="several apps"):
        again.of("C1")


# --- destinations ---------------------------------------------------------------------
class Crm:
    def __init__(self, text: str = "") -> None:
        self.text, self.got = text, []  # type: ignore[var-annotated]

    def deliver(self, delivery: Delivery) -> str:
        self.got.append(delivery)
        return self.text


def wired(
    tmp_path: Path, crm: Crm, monkeypatch: pytest.MonkeyPatch
) -> tuple[SlackChannel, Callable[..., None], list[Message]]:
    """The sales app's receiver of one kind of event, delivering at once."""
    _, apps = built(tmp_path)
    found = running.load()
    assert found is not None
    sender = Sender(found)
    sender._found["crm"] = crm
    monkeypatch.setattr(sender._pool, "submit", lambda fn, *a: fn(*a))
    taken: list[Message] = []

    def receive(kind: str, event: dict[str, Any]) -> None:
        sales = apps["sales"]
        bolt_app._receiver(sales, kind, sales.events[kind], taken.append, sender)(
            event, {"event_id": "Ev1"}
        )

    return apps["sales"], receive, taken


@pytest.mark.usefixtures("two")
def test_an_event_goes_to_its_destination_and_only_there(
    tmp_path: Path, slack: FakeSlack, monkeypatch: pytest.MonkeyPatch
) -> None:
    crm = Crm("recibido")
    _, receive, taken = wired(tmp_path, crm, monkeypatch)
    event = {"type": "message", "channel": "C9", "user": "U0BOB", "text": "hola", "ts": "1.1"}
    receive("message", event)
    receive("reaction_added", {"type": "reaction_added", "user": "U0BOB", "reaction": "eyes"})
    assert [(d.app, d.type, d.event_id) for d in crm.got] == [
        ("sales", "message", "Ev1"),
        ("sales", "reaction_added", "Ev1"),
    ]
    assert crm.got[0].event == event and taken == []
    [answer] = slack.posts  # a message is answered in its thread; a reaction is not
    assert (answer["channel"], answer["thread_ts"], answer["text"]) == ("C9", "1.1", "recibido")


@pytest.mark.usefixtures("two")
def test_an_apps_own_message_is_never_sent_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a destination that answers would be answering itself, for ever."""
    crm = Crm("eco")
    _, receive, _ = wired(tmp_path, crm, monkeypatch)
    receive("message", {"channel": "C9", "user": "U0BOTSAL", "text": "eco", "ts": "1.2"})
    assert crm.got == []


@pytest.mark.parametrize(
    ("users", "got"), [('["U0ANA"]', 1), ("[]", 0), ('["*"]', 3)], ids=["list", "nobody", "all"]
)
def test_a_destination_hears_only_who_may_use_the_app(
    two: Callable[..., Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    users: str,
    got: int,
) -> None:
    """Rule: a post that names nobody is not one by nobody, which an empty list would let in."""
    two(TWO.replace('allowed_users = ["*"]', f"allowed_users = {users}"))
    crm = Crm()
    _, receive, _ = wired(tmp_path, crm, monkeypatch)
    for author in ({"user": "U0ANA"}, {"user": "U0BOB"}, {"bot_id": "B9"}):
        receive("message", {"channel": "C9", "text": "x", "ts": "1.1", **author})
    assert len(crm.got) == got


DELIVERY = Delivery("sales", "message", "Ev1", {"text": "ñ"})
CRM = Address("crm", "https://crm.example.com/slack", "env:CRM_SECRET")


def http(*answers: Any) -> tuple[Http, list[httpx.Request], list[float]]:
    left, seen, waits = iter(answers), [], []  # type: ignore[var-annotated]

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        one = next(left)
        if isinstance(one, Exception):
            raise one
        return one if isinstance(one, httpx.Response) else httpx.Response(one)

    return Http(CRM, httpx.MockTransport(serve), waits.append, lambda: 1700000000.0), seen, waits


def test_a_delivery_is_signed_as_slack_signs_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRM_SECRET", "s3cret")
    to, [*_], _ = http(httpx.Response(200, json={"text": " vale "}))
    to, seen, _ = http(httpx.Response(200, json={"text": " vale "}))
    assert to.deliver(DELIVERY) == "vale"
    [request] = seen
    body = request.content
    expected = hmac.new(b"s3cret", b"v0:1700000000:" + body, hashlib.sha256).hexdigest()
    assert request.headers["X-Slack-Bridge-Signature"] == f"v0={expected}"
    assert json.loads(body) == {
        "app": "sales", "type": "message", "event_id": "Ev1", "event": {"text": "ñ"},
    }  # fmt: skip
    assert "s3cret" not in str(request.headers) + body.decode()


def test_a_failure_is_tried_again_and_a_refusal_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRM_SECRET", "s3cret")
    to, seen, waits = http(503, httpx.ConnectError("x"), 204)
    assert to.deliver(DELIVERY) == "" and len(seen) == 3 and waits == [1.0, 5.0]
    assert len({r.content for r in seen}) == 1  # the same event_id: a receiver can tell
    to, seen, _ = http(400)
    with pytest.raises(ApiError, match="HTTP 400"):
        to.deliver(DELIVERY)
    assert len(seen) == 1
    to, seen, _ = http(500, 500, 500)
    with pytest.raises(ApiError, match="HTTP 500"):
        to.deliver(DELIVERY)
    monkeypatch.delenv("CRM_SECRET")
    with pytest.raises(ConfigError, match="its secret is empty"):
        http(200)[0].deliver(DELIVERY)


def test_a_destination_that_is_not_there_is_an_error_and_a_name_is_one_thing() -> None:
    plugin = SimpleNamespace(name="queue", load=lambda: Crm())
    assert isinstance(destinations.find("queue", {}, lambda: [plugin]), Crm)
    assert isinstance(destinations.find("crm", {"crm": CRM}, lambda: [plugin]), Http)
    with pytest.raises(ConfigError, match="no destination 'typo'"):
        destinations.find("typo", {"crm": CRM}, lambda: [plugin])
    with pytest.raises(ConfigError, match="both an address and an installed plugin"):
        destinations.find("queue", {"queue": CRM}, lambda: [plugin])


# --- connections ----------------------------------------------------------------------
@pytest.mark.usefixtures("two")
def test_one_app_that_cannot_connect_is_tried_again_and_does_not_stop_the_rest(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _, apps = built(tmp_path)
    opened: list[str] = []
    waits: list[float] = []

    def connect(app: Any, token: str) -> None:
        opened.append(token)
        if len(opened) < 3:
            raise ApiError("apps.connections.open: invalid_auth")

    bolt_app.serve(apps["sales"], lambda m: None, connect=connect, sleep=waits.append)
    assert opened == ["xapp-SAL_APP"] * 3 and waits == [5.0, 10.0]
    assert "slack:sales is not connected" in caplog.text and "xapp" not in caplog.text

    alone = apps["sales"]
    alone.peers = 0
    opened.clear()
    with pytest.raises(ApiError):  # control: alone, the service ends and whoever runs it sees it
        bolt_app.serve(alone, lambda m: None, connect=connect, sleep=waits.append)


def test_what_the_file_alone_cannot_show_stops_the_start(
    two: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def validate() -> None:
        found = running.load()
        assert found is not None
        cli_apps.validate(found)

    validate()  # control
    face = TWO.replace(f'surface = "{NONE}"\n', "")
    drawn = SimpleNamespace(commands={"sessions": ("Lista", "")}, home=True)
    real = cli_apps.faces.find
    monkeypatch.setattr(cli_apps.faces, "find", lambda n: real(n) if n == NONE else drawn)
    two(face)
    with pytest.raises(ConfigError, match="both answer /sessions"):
        validate()
    two(face.replace("[apps.sales.events]", 'command_prefix = "sales-"\n[apps.sales.events]'))
    validate()  # control
    two(TWO.replace('reaction_added = "crm"', 'reaction_added = "typo"'))
    with pytest.raises(ConfigError, match="no destination 'typo'"):
        validate()
    two()
    monkeypatch.delenv("CRM_SECRET")
    with pytest.raises(ConfigError, match="its secret is empty"):
        validate()
    monkeypatch.setenv("CRM_SECRET", "x")
    monkeypatch.delenv("SAL_APP")
    with pytest.raises(ConfigError, match="env:SAL_APP"):
        validate()


# --- the manifest ---------------------------------------------------------------------
def test_the_manifest_asks_for_what_the_configuration_uses() -> None:
    app: Any = SimpleNamespace(commands={"sessions": ("Lista", "[texto]")}, home=True)
    made = manifest.build("Ventas", app, ["message", "reaction_added"], "sales-")
    assert [c["command"] for c in made["features"]["slash_commands"]] == ["/sales-sessions"]
    events = made["settings"]["event_subscriptions"]["bot_events"]
    assert {"message.channels", "reaction_added", "app_home_opened"} <= set(events)
    assert {"commands", "reactions:read"} <= set(made["oauth_config"]["scopes"]["bot"])
    assert made["settings"]["socket_mode_enabled"] is True
    plain = manifest.build("Ventas", None, ["message"])  # control: no face
    assert "slash_commands" not in plain["features"]
    assert "commands" not in plain["oauth_config"]["scopes"]["bot"]
    assert manifest.unknown(["message", "team_join"]) == ["team_join"]
