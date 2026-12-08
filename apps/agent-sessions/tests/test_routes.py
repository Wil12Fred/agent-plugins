"""A routes file that would route silently wrong is refused, naming the file, route and key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import ALERTS, HUMAN, QA, route_toml
from opscore.errors import ConfigError

from agent_sessions import routes, settings
from agent_sessions.routesexample import EXAMPLE, example
from agent_sessions.testing import FakeWorker

ONE = {"worker": FakeWorker()}


def parse(text: str, runtimes: Any = None, default: str = "") -> routes.Routes:
    return routes.parse(text, "routes.toml", ONE if runtimes is None else runtimes, default)


def test_a_valid_route_parses_and_its_worker_keys_reach_the_runtime(project: Path) -> None:
    [route] = parse(route_toml(project, mode="strict")).routes
    assert route.trigger_for(ALERTS) == "URGENT ALERT" and route.trigger_for(QA) == "*"
    assert route.spec.mode == "strict" and route.spec.session == "support-worker"
    assert route.ignore_users == {HUMAN} and route.runtime is ONE["worker"]
    summary = route.summary()
    assert summary["mode"] == "strict" and summary["worker"] == "worker"


def test_a_runtime_only_gets_its_own_keys_the_session_and_the_cwd(project: Path) -> None:
    """Rule: the channel half of a route is the session manager's; a runtime never sees it."""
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
    """Rule: installing a second runtime does not break the routes there are: one that names
    none keeps the configured default, else the first, and ``routes check`` says which."""
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    found = parse(route_toml(project), two)
    assert found.routes[0].runtime.key == "a"
    [warning] = found.warnings
    assert "a, b" in warning and "using 'a'" in warning and "default_worker" in warning
    chosen = parse(route_toml(project), two, "b")
    assert chosen.routes[0].runtime.key == "b" and chosen.warnings == ()
    with pytest.raises(ConfigError, match="default_worker is 'c'"):
        parse(route_toml(project), two, "c")
    assert parse(route_toml(project), {"a": two["a"]}).warnings == ()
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


@pytest.mark.parametrize("name", ["AGENT_SESSIONS_ROUTES_FILE", "SLACKBRIDGE_ROUTES_FILE"])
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


def test_the_watched_channels_are_known_without_any_worker_runtime(
    tmp_path: Path, project: Path
) -> None:
    """Rule: whoever only needs to know where the routes point must not need a plugin."""
    file = tmp_path / "r.toml"
    file.write_text(
        route_toml(project, channels=["C1"], channel_triggers=None, test_channels=["C2"])
        + route_toml(project, name="b", channels=["C3"], channel_triggers=None, via="chat")
    )
    mine = settings.load({"routes_file": str(file)}, {})
    assert routes.watched(mine, "chat") == {"C1", "C2", "C3"}
    assert routes.watched(mine, "slack") == {"C1", "C2"}
    assert routes.watched(settings.load({}, {}), "chat") == frozenset()
    old = {
        "SLACK_ALERTS_CHANNEL_ID": "C9",
        "SLACK_ALERTS_TRIGGER": "x",
        "SLACK_ALERTS_SESSION_NAME": "w",
    }
    assert routes.watched(settings.load({}, old), "slack") == {"C9"}
    assert routes.watched(settings.load({}, old), "chat") == frozenset()
    file.write_text("[[route")
    with pytest.raises(ConfigError, match="not valid TOML"):
        routes.watched(mine, "chat")


def test_the_old_variables_route_is_that_channels_only(project: Path) -> None:
    """Rule: its ids are one service's."""
    old = {
        "SLACK_ALERTS_CHANNEL_ID": "C9",
        "SLACK_ALERTS_TRIGGER": "x",
        "SLACK_ALERTS_SESSION_NAME": "w",
        "SLACK_ALERTS_SESSION_CWD": str(project),
    }
    found = routes.load(settings.load({}, old), {"a": FakeWorker("a")})
    assert found.find("C9", "slack") is not None and found.find("C9", "chat") is None


# --- profiles -------------------------------------------------------------------
def profiled(project: Path, profile: str = "", route: str = "") -> str:
    return f"""
[profile.support-worker]
cwd = "{project}"
instances = 1
mode = "strict"
{profile}

[[route]]
name = "critical"
channels = ["{ALERTS}"]
trigger = "URGENT"
worker_profile = "support-worker"
instructions = "Triage it."
{route}

[[route]]
name = "questions"
channels = ["{QA}"]
trigger = "*"
worker_profile = "support-worker"
instructions = "Answer it."
"""


def test_a_profile_is_declared_once_and_every_route_naming_it_gets_it(project: Path) -> None:
    """Rule: a worker is declared once; its session is named after its profile, and the
    routes naming it share one worker, with the profile's launch keys."""
    loaded = parse(profiled(project))
    assert loaded.warnings == ()
    assert set(loaded.workers()) == {"support-worker"}
    for route in loaded.routes:
        assert route.spec.session == "support-worker" and route.spec.mode == "strict"
        assert (route.profile, route.instances, route.cwd) == ("support-worker", 1, project)
    assert loaded.routes[0].summary()["profile"] == "support-worker"


def test_rule_the_old_alert_variables_do_not_drop_the_profiles(
    tmp_path: Path, project: Path
) -> None:
    """Rule: a routes file read beside the old `SLACK_ALERTS_*` variables keeps its profiles.

    The warning about the ignored variables rebuilt the routes without them, so on a
    machine whose environment still carried one, `workers start --profile` answered
    "is not a profile; declared: []" and every session started by name from a profile
    was listed as unusable. The control: the same file without the variables.
    """
    file = tmp_path / "routes.toml"
    file.write_text(profiled(project))
    with_old = load({"SLACKBRIDGE_ROUTES_FILE": str(file), "SLACK_ALERTS_CHANNEL_ID": "C0ENV"})
    assert any("SLACK_ALERTS_CHANNEL_ID" in w for w in with_old.warnings)
    assert set(with_old.profiles) == {"support-worker"}
    assert set(load({"SLACKBRIDGE_ROUTES_FILE": str(file)}).profiles) == {"support-worker"}


def test_a_route_without_a_profile_is_a_profile_of_one(project: Path) -> None:
    """Control: the form before profiles still holds, named after its session."""
    [route] = parse(route_toml(project)).routes
    assert (route.profile, route.worker_profile, route.instances) == ("", "support-worker", 1)


@pytest.mark.parametrize(
    ("profile", "route", "said"),
    [
        ("", 'session = "other"', "key 'session' belongs to profile 'support-worker'"),
        ("", 'mode = "auto"', "key 'mode' belongs to profile 'support-worker'"),
        ('session = "x"', "", "key 'session' does not belong in a profile"),
        ("", "", None),
    ],
)
def test_a_route_names_a_profile_or_declares_its_worker_never_half(
    project: Path, profile: str, route: str, said: str | None
) -> None:
    """Rule: half of each would leave it unclear which launch keys hold."""
    text = profiled(project, profile, route)
    if said is None:
        assert parse(text).routes
        return
    with pytest.raises(ConfigError, match=said):
        parse(text)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ("instances = 2", "a profile that routes name may have 1 session for now"),
        ("instances = 0", "key 'instances' must be a whole number from 1"),
        ('engine = "nope"', "key 'engine' is 'nope'"),
    ],
)
def test_a_profile_that_cannot_hold_is_refused(project: Path, change: str, said: str) -> None:
    """Rule: several instances are not implemented; a number above one is refused, not read as
    one (refuse rather than guess)."""
    text = profiled(project).replace("instances = 1\n", change + "\n")
    with pytest.raises(ConfigError, match=said):
        parse(text)


def test_naming_an_undeclared_profile_lists_the_declared_ones(project: Path) -> None:
    text = profiled(project).replace(
        'worker_profile = "support-worker"', 'worker_profile = "typo"', 1
    )
    with pytest.raises(
        ConfigError, match="key 'worker_profile' is 'typo', which no \\[profile.typo\\] declares"
    ):
        parse(text)


def test_instances_outside_a_profile_is_refused(project: Path) -> None:
    with pytest.raises(ConfigError, match="key 'instances' belongs to a profile"):
        parse(route_toml(project, instances=1))


def test_a_profile_no_route_names_is_a_worker_and_may_have_several(project: Path) -> None:
    """Rule: a profile is a worker by itself; one no route names may have several sessions,
    each started by name, and only names of its own are its sessions."""
    spare = f'\n[profile.tech]\ncwd = "{project}"\ninstances = 3\nenabled = false\n'
    solo = f'\n[profile.solo]\ncwd = "{project}"\n'
    loaded = parse(profiled(project) + spare + solo)
    assert loaded.warnings == (
        "routes file routes.toml: profile 'solo' is named by no route and is enabled: the "
        "service starts it and keeps it up; set enabled = false to start it only by name",
    )
    workers = loaded.workers({"tech-T-1": "tech", "other-1": "tech", "tech": "tech"})
    assert set(workers) == {"support-worker", "solo", "tech-T-1", "tech"}
    assert workers["tech-T-1"].spec.session == "tech-T-1"
    assert workers["tech-T-1"].by_name and not workers["solo"].by_name
    assert (workers["tech-T-1"].profile, workers["tech-T-1"].enabled) == ("tech", False)
    assert workers["solo"].enabled and workers["support-worker"].enabled
    assert "tech" not in loaded.workers()  # several sessions: none exists until started


def test_enabled_belongs_to_a_profile(project: Path) -> None:
    with pytest.raises(ConfigError, match="key 'enabled' belongs to a profile"):
        parse(route_toml(project, enabled=False))
    with pytest.raises(ConfigError, match="key 'enabled' must be true or false"):
        parse(profiled(project, 'enabled = "no"'))


def test_with_several_runtimes_a_profile_names_its_engine(project: Path) -> None:
    """Rule: the runtime is the profile's `engine`; without it, the default, and a warning."""
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    named = parse(profiled(project, 'engine = "b"'), two)
    assert {r.runtime.key for r in named.routes} == {"b"} and named.warnings == ()
    unnamed = parse(profiled(project), two)
    assert "add engine = 'a' to it" in unnamed.warnings[0]


class WithProfileKey(FakeWorker):
    """A runtime with a launch option called ``profile`` of its own."""

    def keys(self) -> frozenset[str]:
        return frozenset({"mode", "profile"})

    def parse(self, raw: Any, where: str) -> Any:
        spec, warnings = super().parse(raw, where)
        return (spec, raw.get("profile")), warnings

    def summary(self, spec: Any) -> dict[str, Any]:
        return {"launch_profile": spec[1]}

    def same(self, one: Any, other: Any) -> bool:
        return bool(one == other)


def test_a_runtime_may_have_a_launch_option_called_profile(project: Path) -> None:
    """Failure (review): routes named their profile with `profile`, which one runtime already
    used for a launch option; its routes stopped loading. The reference is `worker_profile`."""
    runtime = {"worker": WithProfileKey()}
    [old] = parse(route_toml(project, profile="fast"), runtime).routes
    assert old.spec[1] == "fast" and old.profile == ""
    new = parse(profiled(project, 'profile = "fast"'), runtime)
    assert {r.spec[1] for r in new.routes} == {"fast"} and new.warnings == ()


def test_a_route_cannot_add_a_launch_key_its_profile_left_unset(project: Path) -> None:
    """Failure (review): only keys the profile set were checked, so a route could still add
    one, and the worker launched with it."""
    text = profiled(project).replace('mode = "strict"\n', "")
    with pytest.raises(ConfigError, match="key 'mode' belongs to profile 'support-worker'"):
        parse(
            text.replace(
                'instructions = "Triage it."', 'instructions = "Triage it."\nmode = "auto"'
            )
        )
    assert parse(text).routes  # control: without it, the profile's default holds


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        ('cwd = "relative/dir"', "profile 'spare': key 'cwd' must be an absolute path"),
        ('cwd = "/nonexistent/dir"', "profile 'spare': key 'cwd' — /nonexistent/dir is not a dir"),
        ('mode = "x"', "profile 'spare': key 'mode' is 'x'"),
    ],
)
def test_a_profile_is_checked_as_itself_even_unused(project: Path, bad: str, said: str) -> None:
    """Failure (review): a profile's keys were checked only through a route naming it, and
    the error named that route; an unused profile was never checked."""
    spare = f'\n[profile.spare]\ncwd = "{project}"\n' + bad + "\n"
    with pytest.raises(ConfigError, match=said):
        parse(profiled(project) + spare.replace(f'cwd = "{project}"\ncwd', "cwd"))


def test_a_profile_needs_a_name_a_session_can_have(project: Path) -> None:
    text = profiled(project).replace("[profile.support-worker]", '[profile." "]')
    with pytest.raises(ConfigError, match="a profile's name is its session's"):
        parse(text)


def test_a_session_started_by_name_stays_by_name_when_the_profile_shrinks(project: Path) -> None:
    """Failure (review): `by name` came from the profile's current `instances`; lowered to 1,
    its remembered sessions became ordinary workers the service started all at once."""
    shrunk = f'\n[profile.tech]\ncwd = "{project}"\nenabled = false\n'
    workers = parse(profiled(project) + shrunk).workers({"tech-T-1": "tech"})
    assert workers["tech-T-1"].by_name and not workers["tech"].by_name


def test_a_profile_may_be_started_on_each_engine_it_has_keys_for(project: Path) -> None:
    """Rule: one profile, several engines: each gets its own launch keys in [profile.X.<engine>];
    the keys at the top are its own engine's, and routes use that one."""
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    text = profiled(project, 'engine = "a"') + '\n[profile.support-worker.b]\nmode = "auto"\n'
    loaded = parse(text, two)
    profile = loaded.profiles["support-worker"]
    assert sorted(profile.engines) == ["a", "b"] and profile.engine == "a"
    assert {r.runtime.key for r in loaded.routes} == {"a"}
    on_b = profile.instance("support-worker", "b")
    assert (on_b.runtime.key, on_b.spec.mode) == ("b", "auto")
    assert profile.instance("support-worker").spec.mode == "strict"
    with pytest.raises(ConfigError, match="has no launch keys for engine 'c'"):
        profile.instance("support-worker", "c")


@pytest.mark.parametrize(
    ("section", "said"),
    [
        ('[profile.support-worker.a]\nmode = "auto"\n', r"set both in the profile and in its \["),
        ('[profile.support-worker.b]\nmode = "x"\n', r"profile 'support-worker' \(b\): key 'mode'"),
    ],
)
def test_an_engine_section_is_checked_as_itself(project: Path, section: str, said: str) -> None:
    """Rule: a launch key lives in one place, and a section's keys are checked by its engine,
    with the section named in the error."""
    two = {"a": FakeWorker("a"), "b": FakeWorker("b")}
    with pytest.raises(ConfigError, match=said):
        parse(profiled(project, 'engine = "a"') + "\n" + section, two)


def test_a_section_for_an_engine_not_installed_is_a_warning(project: Path) -> None:
    """Rule: an engine that is not installed here must not stop the file from loading."""
    text = profiled(project) + '\n[profile.support-worker.missing]\nmode = "auto"\n'
    assert "[missing] names no installed engine" in parse(text).warnings[0]


def test_a_launch_key_shaped_as_a_table_is_still_refused(project: Path) -> None:
    """Failure (review): any table in a profile became an engine section, so a launch key
    written as a table was dropped with a warning instead of refused by its runtime."""

    class Listed(FakeWorker):
        def keys(self) -> frozenset[str]:
            return frozenset({"mode", "extra"})

        def parse(self, raw: Any, where: str) -> Any:
            if isinstance(raw.get("extra"), dict):
                raise ConfigError(f"{where}: key 'extra' must be a list")
            return super().parse(raw, where)

    text = profiled(project) + "\n[profile.support-worker.extra]\nx = 1\n"
    with pytest.raises(ConfigError, match="key 'extra' must be a list"):
        parse(text, {"worker": Listed()})


def test_a_session_on_an_engine_its_profile_lost_does_not_stop_the_listing(
    project: Path,
) -> None:
    """Failure (review): one remembered session on an engine whose section was removed made
    every listing raise, `forget` included."""
    spare = f'\n[profile.tech]\ncwd = "{project}"\ninstances = 2\nenabled = false\n'
    loaded = parse(profiled(project) + spare)
    workers = loaded.workers({"tech-T-1": "tech", "tech-T-2": "tech"}, {"tech-T-1": "gone"})
    assert "tech-T-1" not in workers and "tech-T-2" in workers


# --- a profile that runs an agent ------------------------------------------------------------
class AgentWorker(FakeWorker):
    """A fake engine that, like the real ones, takes an agent profile and records its keys."""

    def __init__(self, key: str = "worker") -> None:
        super().__init__(key)
        self.seen: list[dict[str, Any]] = []

    def keys(self) -> frozenset[str]:
        return frozenset({"mode", "agent", "mcp_servers"})

    def parse(self, raw: Any, where: str) -> Any:
        self.seen.append(dict(raw))
        return super().parse(raw, where)


def _route(profile: str) -> str:
    return (
        f'\n[[route]]\nname = "r"\nchannels = ["{QA}"]\ntrigger = "*"\n'
        f'worker_profile = "{profile}"\ninstructions = "Do it."\n'
    )


def _agents(root: Path) -> Path:
    folder = root / "agents" / "reviewer"
    folder.mkdir(parents=True)
    (folder / "agent.toml").write_text('name = "reviewer"\ndescription = "d"\n')
    (folder / "prompt.md").write_text("p")
    return root / "agents"


def test_rule_a_profile_names_its_agent_once_for_every_engine(
    project: Path, tmp_path: Path
) -> None:
    """Rule: the agent and the server map are the profile's, given to each engine it runs on;
    the deployment's map is the base and the profile's own entries win."""
    agents_dir = _agents(tmp_path)
    one, two = AgentWorker("one"), AgentWorker("two")
    text = f"""
agents_dir = "{agents_dir}"
[mcp_servers]
tracker = "http://shared/mcp"
slack = "http://shared/slack"
[profile.reviewer]
cwd = "{project}"
engine = "one"
agent = "reviewer"
mcp_servers = {{ tracker = "http://mine/mcp" }}
[profile.reviewer.two]
mode = "strict"
""" + _route("reviewer")
    routes.parse(text, "routes.toml", {"one": one, "two": two}, "one")
    for engine in (one, two):
        keys = engine.seen[-1]
        assert keys["agent"] == str(agents_dir / "reviewer")
        assert keys["mcp_servers"] == {"tracker": "http://mine/mcp", "slack": "http://shared/slack"}


@pytest.mark.parametrize(
    ("profile", "said"),
    [
        ('agent = "reviewer"', "sets no 'agents_dir'"),
        ('agent = "/nowhere/reviewer"', "no agent.toml"),
        ('mcp_servers = { a = "http://x" }', "no 'agent' is set"),
    ],
)
def test_an_agent_that_cannot_be_found_is_refused(project: Path, profile: str, said: str) -> None:
    text = f'[profile.r]\ncwd = "{project}"\n{profile}\n' + _route("r")
    with pytest.raises(ConfigError, match=said):
        routes.parse(text, "routes.toml", {"worker": AgentWorker()}, "worker")


def test_rule_an_engine_that_takes_no_agent_is_refused_not_started_bare(
    project: Path, tmp_path: Path
) -> None:
    """Rule: an engine without an 'agent' key would start the profile without its agent, as a
    plain session — refused, naming the engine. Control: the same profile on an agent engine
    parses (previous test)."""
    text = (
        f'agents_dir = "{_agents(tmp_path)}"\n[profile.r]\ncwd = "{project}"\nagent = "reviewer"\n'
        + _route("r")
    )
    with pytest.raises(ConfigError, match="cannot run an agent profile"):
        routes.parse(text, "routes.toml", {"worker": FakeWorker()}, "worker")


def test_agent_keys_inside_one_engine_table_are_refused(project: Path, tmp_path: Path) -> None:
    text = (
        f'agents_dir = "{_agents(tmp_path)}"\n[profile.r]\ncwd = "{project}"\n'
        '[profile.r.eng]\nagent = "reviewer"\n' + _route("r")
    )
    with pytest.raises(ConfigError, match="belongs to the profile"):
        routes.parse(text, "routes.toml", {"eng": AgentWorker("eng")}, "eng")


@pytest.mark.parametrize("agent", ["..", "Reviewer", "a/b"])
def test_an_agent_name_cannot_leave_agents_dir(project: Path, tmp_path: Path, agent: str) -> None:
    """Rule: a name is looked up under agents_dir and is a name — `..` cannot reach a parent."""
    text = (
        f'agents_dir = "{_agents(tmp_path)}"\n[profile.r]\ncwd = "{project}"\nagent = "{agent}"\n'
        + _route("r")
    )
    with pytest.raises(ConfigError):
        routes.parse(text, "routes.toml", {"worker": AgentWorker()}, "worker")


def test_a_path_to_agent_toml_is_accepted(project: Path, tmp_path: Path) -> None:
    folder = _agents(tmp_path) / "reviewer"
    engine = AgentWorker()
    text = f'[profile.r]\ncwd = "{project}"\nagent = "{folder}/agent.toml"\n' + _route("r")
    routes.parse(text, "routes.toml", {"worker": engine}, "worker")
    assert engine.seen[-1]["agent"] == str(folder)


def test_rule_an_agent_on_a_route_is_refused_naming_profiles(project: Path) -> None:
    """Rule: agent keys are a profile's; on a route they would skip agents_dir and the
    deployment's server map."""
    text = (
        f'[[route]]\nname = "r"\nchannels = ["{QA}"]\ntrigger = "*"\nsession = "s"\n'
        f'cwd = "{project}"\ninstructions = "x"\nagent = "/a"\n'
    )
    with pytest.raises(ConfigError, match="belongs to a profile"):
        routes.parse(text, "routes.toml", {"worker": AgentWorker()}, "worker")


def test_rule_identified_servers_learn_each_session_s_signed_name(
    project: Path, tmp_path: Path
) -> None:
    """Rule: a server the routes file lists under `identify` is given, at launch, a header
    with the session's name signed; the others are not (control), and the routed worker too."""
    from agent_sessions import caller

    agents_dir = _agents(tmp_path)
    engine = AgentWorker("one")
    text = f"""
agents_dir = "{agents_dir}"
identify = ["sessions"]
[mcp_servers]
sessions = "http://hub/sessions/mcp"
tracker = "http://hub/jira/mcp"
[profile.reviewer]
cwd = "{project}"
engine = "one"
agent = "reviewer"
[profile.tech]
cwd = "{project}"
engine = "one"
agent = "reviewer"
instances = 3
""" + _route("reviewer")
    secret = b"k"
    loaded = routes.parse(
        text, "routes.toml", {"one": engine}, "one", lambda s: caller.sign(secret, s)
    )
    routed = engine.seen[-1]["mcp_servers"]
    assert caller.verify(secret, routed["sessions"]["headers"][caller.HEADER]) == "reviewer"
    assert routed["tracker"] == "http://hub/jira/mcp"  # control: not told
    loaded.profiles["tech"].instance("tech-T-9")
    sent = engine.seen[-1]["mcp_servers"]["sessions"]["headers"][caller.HEADER]
    assert caller.verify(secret, sent) == "tech-T-9"


def test_identify_must_name_a_mapped_server(project: Path, tmp_path: Path) -> None:
    text = f'agents_dir = "{_agents(tmp_path)}"\nidentify = ["sessions"]\n' + (
        f'[profile.r]\ncwd = "{project}"\nagent = "reviewer"\n' + _route("r")
    )
    with pytest.raises(ConfigError, match="which \\[mcp_servers\\] does not map"):
        routes.parse(text, "routes.toml", {"worker": AgentWorker()}, "worker")


def test_rule_profiles_whose_names_overlap_are_refused(project: Path) -> None:
    """Failure (review): with profiles `ops` and `ops-readonly`, the session `ops-readonly`
    could be either's, and the first declared one's agent was used — a wider talks_to."""
    text = (
        f'[profile.ops]\ncwd = "{project}"\nenabled = false\n'
        f'[profile.ops-readonly]\ncwd = "{project}"\nenabled = false\n'
    ) + _route("ops")
    # Control (review): with no agent the overlap is harmless, as it always was.
    routes.parse(text, "routes.toml", {"worker": AgentWorker()}, "worker")
    agents = _agents(project.parent / "a")
    with_agent = f'agents_dir = "{agents}"\n' + text.replace(
        "[profile.ops]\n", '[profile.ops]\nagent = "reviewer"\n', 1
    )
    with pytest.raises(ConfigError, match="begins with profile 'ops'"):
        routes.parse(with_agent, "routes.toml", {"worker": AgentWorker()}, "worker")
