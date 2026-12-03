"""A routes file that would route silently wrong is refused, naming the file, route and key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import ALERTS, HUMAN, QA, route_toml
from opscore.errors import ConfigError

from gateway import routes, settings
from gateway.routesexample import EXAMPLE, example
from gateway.testing import FakeWorker

ONE = {"worker": FakeWorker()}


def parse(text: str, runtimes: Any = None) -> routes.Routes:
    return routes.parse(text, "routes.toml", ONE if runtimes is None else runtimes)


def test_a_valid_route_parses_and_its_worker_keys_reach_the_runtime(project: Path) -> None:
    [route] = parse(route_toml(project, mode="strict")).routes
    assert route.trigger_for(ALERTS) == "URGENT ALERT" and route.trigger_for(QA) == "*"
    assert route.spec.mode == "strict" and route.spec.session == "support-worker"
    assert route.ignore_users == {HUMAN} and route.runtime is ONE["worker"]
    summary = route.summary()
    assert summary["mode"] == "strict" and summary["worker"] == "worker"


def test_a_runtime_only_gets_its_own_keys_the_session_and_the_cwd(project: Path) -> None:
    """Rule: the channel half of a route is the gateway's; a runtime never sees it."""
    seen: dict[str, Any] = {}

    class Spy(FakeWorker):
        def parse(self, raw: Any, where: str) -> Any:
            seen.update(raw, where=where)
            return super().parse(raw, where)

    parse(route_toml(project, mode="auto", other=1), {"worker": Spy()})
    assert seen.pop("where") == "routes file routes.toml: route 'support'"
    assert set(seen) == {"session", "cwd", "mode"}


def test_the_runtimes_refusal_and_warnings_are_kept(project: Path) -> None:
    with pytest.raises(ConfigError, match="route 'support': key 'mode' is 'x'"):
        parse(route_toml(project, mode="x"))

    class Warner(FakeWorker):
        def parse(self, raw: Any, where: str) -> Any:
            return super().parse(raw, where)[0], [f"{where}: careful"]

    assert parse(route_toml(project), {"w": Warner("w")}).warnings == (
        "routes file routes.toml: route 'support': careful",
    )


# --- which runtime ------------------------------------------------------------
def test_with_one_runtime_a_route_need_not_name_it(project: Path) -> None:
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    with pytest.raises(ConfigError, match="missing key 'worker'"):
        parse(route_toml(project), two)
    [route] = parse(route_toml(project, worker="b"), two).routes
    assert route.runtime.key == "b"
    with pytest.raises(ConfigError, match="key 'worker' is 'c'"):
        parse(route_toml(project, worker="c"), two)


def test_without_a_runtime_the_refusal_says_what_is_missing(project: Path) -> None:
    with pytest.raises(ConfigError, match="no worker runtime is installed"):
        parse(route_toml(project), {})


# --- refusals -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("keys", "said"),
    [
        ({"session": None}, "missing required key 'session'"),
        ({"cwd": None}, "missing required key 'cwd'"),
        ({"cwd": "relative"}, "must be an absolute path"),
        ({"cwd": "/no/such/directory"}, "is not a directory"),
        ({"channels": []}, "'channels' must not be empty"),
        ({"channels": "C1"}, "must be a list"),
        ({"test_channels": [QA]}, "'test_channels' repeats"),
        ({"channel_triggers": {"C0NOTHERE": "*"}}, "does not watch"),
        ({"channel_triggers": "*"}, "must be a table"),
        ({"trigger": None}, f"missing key 'trigger' for {ALERTS}"),
        ({"from": [HUMAN]}, f"'from' repeats {HUMAN}"),
        ({"follow_thread_days": 0}, "'follow_thread_days' must be a number > 0"),
        ({"backfill_hours": -1}, "'backfill_hours' must be a number >= 0"),
        ({"backfill_hours": True}, "'backfill_hours' must be a number >= 0"),
        ({"seed_state": "seed.json"}, "'seed_state' must be an absolute path"),
        ({"instructions": " "}, "'instructions' must be a non-empty string"),
        ({"name": ""}, "'name' must be a non-empty string"),
    ],
)
def test_a_bad_value_is_refused(project: Path, keys: dict[str, Any], said: str) -> None:
    with pytest.raises(ConfigError, match=said) as caught:
        parse(route_toml(project, **keys))
    assert caught.value.message.startswith("routes file routes.toml: route ")


def test_the_trigger_is_optional_when_every_channel_has_its_own(project: Path) -> None:
    covered = route_toml(project, trigger=None, channel_triggers={ALERTS: "X", QA: "*"})
    assert parse(covered).routes[0].trigger == ""


@pytest.mark.parametrize(
    ("second", "said"),
    [
        ({"name": "other", "session": "w2"}, "already routed by 'support'"),
        ({"channels": ["C0B"], "session": "w2"}, "'name' is duplicated"),
        ({"name": "b", "channels": ["C0B"], "mode": "strict"}, "also the session of route 'supp"),
    ],
)
def test_two_routes_that_cannot_both_hold(project: Path, second: dict[str, Any], said: str) -> None:
    extra = {} if "channels" not in second else {"channel_triggers": {}}
    with pytest.raises(ConfigError, match=said):
        parse(route_toml(project) + route_toml(project, **extra, **second))
    same = route_toml(project, name="b", channels=["C0B"], channel_triggers={})
    assert len(parse(route_toml(project) + same).routes) == 2  # control: one worker, two routes


def test_the_same_channel_id_in_two_services_is_two_channels(project: Path) -> None:
    both = [route_toml(project, name=n, via=n) for n in ("a", "b")]
    assert len(parse("".join(both)).routes) == 2
    with pytest.raises(ConfigError, match="already routed"):
        parse(both[0] + route_toml(project, name="any"))


def test_one_session_under_two_runtimes_is_refused(project: Path) -> None:
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    text = route_toml(project, worker="a") + route_toml(
        project, name="x", worker="b", channels=["C0B"], channel_triggers={}
    )
    with pytest.raises(ConfigError, match="also the session of"):
        parse(text, two)


@pytest.mark.parametrize("text", ["route = 3", "[[route", "route = [1]", "x = 1"])
def test_a_file_that_is_not_routes_is_refused(text: str) -> None:
    with pytest.raises(ConfigError, match="routes file routes.toml"):
        parse(text)


def test_an_unknown_key_is_a_warning_not_a_refusal(project: Path) -> None:
    loaded = parse("top = 1\n" + route_toml(project, tigger="x"))
    assert [w for w in loaded.warnings if "'tigger'" in w]
    assert [w for w in loaded.warnings if "'top'" in w]


def test_the_example_is_valid_once_its_path_exists(project: Path) -> None:
    loaded = parse(EXAMPLE.replace("/path/to/project", str(project)))
    assert [r.name for r in loaded.routes] == ["critical", "questions", "owner"]
    assert loaded.warnings == () and loaded.workspace_url == "https://chat.example.com"
    assert loaded.routes[2].from_users == {"U0000000001"}
    assert example(ONE).endswith("# Keys of the 'worker' worker runtime: mode\n")
    assert example({}) == EXAMPLE


# --- where they come from -------------------------------------------------------
def load(env: dict[str, str], **options: Any) -> routes.Routes:
    return routes.load(settings.load(options, env), ONE)


def test_the_file_is_read_where_it_always_was(tmp_path: Path, project: Path) -> None:
    file = tmp_path / "xdg" / "slackbridge" / "routes.toml"
    file.parent.mkdir(parents=True)
    file.write_text(route_toml(project))
    env = {"XDG_CONFIG_HOME": str(tmp_path / "xdg"), "SLACK_ALERTS_CHANNEL_ID": "C0ENV"}
    loaded = load(env)
    assert loaded.source == str(file) and [r.name for r in loaded.routes] == ["support"]
    assert any("SLACK_ALERTS_CHANNEL_ID" in w for w in loaded.warnings)
    assert load({"XDG_CONFIG_HOME": str(tmp_path / "none")}).routes == ()  # control


@pytest.mark.parametrize("name", ["GATEWAY_ROUTES_FILE", "SLACKBRIDGE_ROUTES_FILE"])
def test_a_routes_file_asked_for_must_exist(tmp_path: Path, project: Path, name: str) -> None:
    """Rule: falling back would run a configuration nobody asked for."""
    with pytest.raises(ConfigError, match=f"does not exist .{name} points at it"):
        load({name: str(tmp_path / "nope.toml")})
    file = tmp_path / "there.toml"
    file.write_text(route_toml(project))
    assert load({name: str(file)}).source == str(file)


LEGACY = {
    "SLACK_ALERTS_CHANNEL_ID": f"{ALERTS},{QA}",
    "SLACK_ALERTS_TRIGGER": "URGENT ALERT",
    "SLACK_ALERTS_CHANNEL_TRIGGERS": f" {QA}=* ; {ALERTS}=OTRA, FRASE ",
    "SLACK_ALERTS_SESSION_NAME": "triage",
    "SLACK_ALERTS_BACKFILL_HOURS": "6",
    "SLACK_PRIVATE_USER_ID": HUMAN,
}


def test_the_old_variables_are_one_equivalent_route(project: Path) -> None:
    [route] = load({**LEGACY, "SLACK_ALERTS_SESSION_CWD": str(project)}).routes
    assert (route.name, route.session, route.cwd) == ("env", "triage", project)
    assert route.channels == {ALERTS, QA} and route.trigger_for(QA) == "*"
    assert route.trigger_for(ALERTS) == "OTRA, FRASE" and route.backfill_hours == 6.0
    assert route.ignore_users == {HUMAN} and route.instructions.startswith("Atiéndelo")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"SLACK_ALERTS_SESSION_NAME": ""}, "SLACK_ALERTS_SESSION_NAME"),
        ({"SLACK_ALERTS_CHANNEL_TRIGGERS": "", "SLACK_ALERTS_TRIGGER": ""}, "ALERTS_TRIGGER"),
        ({"SLACK_ALERTS_CHANNEL_TRIGGERS": "C0NO=*"}, "C0NO"),
        ({"SLACK_ALERTS_CHANNEL_TRIGGERS": "C0NO"}, "CHANNEL=TRIGGER"),
        ({"SLACK_ALERTS_BACKFILL_HOURS": "ayer"}, "BACKFILL_HOURS"),
        ({"SLACK_ALERTS_BACKFILL_HOURS": "-1"}, "BACKFILL_HOURS"),
    ],
)
def test_half_a_set_of_old_variables_is_refused(change: dict[str, str], said: str) -> None:
    """Rule: it would not fail, it would route nothing, which reads like "no alerts"."""
    with pytest.raises(ConfigError, match=said):
        load({**LEGACY, **change})


def test_the_old_trigger_is_optional_when_every_channel_has_its_own() -> None:
    assert load({**LEGACY, "SLACK_ALERTS_TRIGGER": ""}).routes[0].trigger == ""
