"""Workers declared in several repositories, joined by the projects file."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import ALERTS, QA, route_toml
from opscore.errors import ConfigError

from agent_sessions import projects, routes, settings
from agent_sessions.testing import FakeWorker

ONE = {"worker": FakeWorker()}


class Machine:
    """A home with a projects file and the checkouts it names."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.config = tmp, tmp / "xdg"
        self.index = self.config / "agent-sessions" / "projects.toml"
        self.index.parent.mkdir(parents=True)
        self.env = {"XDG_CONFIG_HOME": str(self.config)}

    def project(self, name: str, text: str, file: str = "workers/routes.toml") -> Path:
        path = self.tmp / name / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return self.tmp / name

    def listing(self, *names: str, extra: str = "") -> None:
        tables = [f'[{name}]\npath = "{self.tmp / name}"\n' for name in names]
        self.index.write_text("".join(tables) + extra)

    def load(self, **env: str) -> routes.Routes:
        return routes.load(settings.load({}, {**self.env, **env}), ONE)


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def worker(name: str, channel: str = "", extra: str = "") -> str:
    text = f'[profile.{name}]\ncwd = "{{project}}"\n'
    return (
        extra
        + text
        + f"""
[[route]]
name = "{name}-route"
channels = ["{channel or ALERTS}"]
trigger = "*"
worker_profile = "{name}"
instructions = "Read {{project}}/workers/{name}.md"
"""
    )


def test_every_projects_workers_are_read_from_its_own_checkout(machine: Machine) -> None:
    """Rule: the index only says where the checkouts are; {project} is each one's own path."""
    shop = machine.project("shop", worker("clerk"))
    library = machine.project("library", worker("reader", QA))
    machine.listing("shop", "library")
    loaded = machine.load()
    assert {r.name: r.cwd for r in loaded.routes} == {
        "clerk-route": shop,
        "reader-route": library,
    }
    assert loaded.routes[0].instructions == f"Read {shop}/workers/clerk.md"
    assert set(loaded.profiles) == {"clerk", "reader"} and loaded.source == str(machine.index)
    assert loaded.warnings == ()


def test_an_edit_in_the_repository_is_what_the_next_load_reads(machine: Machine) -> None:
    """Rule: nothing is copied. A copied block went stale in one of two installed files."""
    machine.project("shop", worker("clerk"))
    machine.listing("shop")
    assert set(machine.load().profiles) == {"clerk"}
    machine.project("shop", worker("cashier"))
    assert set(machine.load().profiles) == {"cashier"}


def test_a_project_may_name_its_files(machine: Machine) -> None:
    root = machine.project("shop", worker("clerk"), "a/one.toml")
    machine.project("shop", worker("cashier", QA), "b/two.toml")
    machine.index.write_text(f'[shop]\npath = "{root}"\nroutes = ["a/one.toml", "b/two.toml"]\n')
    assert set(machine.load().profiles) == {"clerk", "cashier"}


def test_what_belongs_to_one_project_cannot_be_declared_by_two(machine: Machine) -> None:
    """Rule: a session is named after its profile, and a channel has one route."""
    machine.project("shop", worker("clerk"))
    machine.project("library", worker("clerk", QA))
    machine.listing("shop", "library")
    with pytest.raises(ConfigError, match="profile 'clerk' is declared twice") as caught:
        machine.load()
    assert "shop" in str(caught.value.detail) and "library" in str(caught.value.detail)
    machine.project("library", worker("reader", ALERTS))
    with pytest.raises(ConfigError, match="already routed by 'clerk-route'"):
        machine.load()
    machine.project("library", worker("reader", QA))
    assert len(machine.load().routes) == 2  # control


@pytest.mark.parametrize("key", ["workspace_url", "agents_dir"])
def test_what_is_the_whole_machines_must_agree(machine: Machine, key: str) -> None:
    machine.project("shop", worker("clerk", extra=f'{key} = "/one"\n'))
    machine.project("library", worker("reader", QA, extra=f'{key} = "/two"\n'))
    machine.listing("shop", "library")
    with pytest.raises(ConfigError, match=f"two projects set '{key}' differently"):
        machine.load()
    machine.project("library", worker("reader", QA, extra=f'{key} = "/one"\n'))
    assert str(getattr(machine.load(), key)) == "/one"  # control


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "names no project"),
        ("[shop", "not valid TOML"),
        ("shop = 3", "must be a table"),
        ("[shop]", "key 'path' must be a non-empty string"),
        ('[shop]\npath = "src/shop"', "must be an absolute path"),
        ('[shop]\npath = "/no/such/folder"', "is not a directory"),
        ('[shop]\npath = "{shop}"\nroute = []', "unknown key 'route'"),
        ('[shop]\npath = "{shop}"\nroutes = []', "non-empty list"),
        ('[shop]\npath = "{shop}"\nroutes = ["nope.toml"]', "nope.toml does not exist"),
        ('[shop]\npath = "{shop}"\nroutes = ["../x.toml"]', "not inside the project"),
    ],
)
def test_a_wrong_index_is_refused_naming_what_is_wrong(
    machine: Machine, text: str, said: str
) -> None:
    """Rule: a project skipped in silence reads exactly like a project with no alerts."""
    root = machine.project("shop", worker("clerk"))
    machine.index.write_text(text.replace("{shop}", str(root)))
    with pytest.raises(ConfigError, match=said):
        machine.load()


def test_which_file_wins(machine: Machine, project: Path) -> None:
    """Rule: a routes file set by name is used alone; the default one yields, and is named."""
    machine.project("shop", worker("clerk"))
    default = machine.config / "slackbridge" / "routes.toml"
    default.parent.mkdir()
    default.write_text(route_toml(project))
    assert [r.name for r in machine.load().routes] == ["support"]  # no index yet
    machine.listing("shop")
    loaded = machine.load(SLACK_ALERTS_CHANNEL_ID="C0ENV")
    assert [r.name for r in loaded.routes] == ["clerk-route"]
    assert any(f"{default} is not read" in w for w in loaded.warnings)
    assert any("SLACK_ALERTS_CHANNEL_ID" in w for w in loaded.warnings)
    named = machine.load(AGENT_SESSIONS_ROUTES_FILE=str(default))
    assert [r.name for r in named.routes] == ["support"] and named.warnings == ()


def test_a_projects_file_asked_for_must_exist(machine: Machine) -> None:
    with pytest.raises(ConfigError, match="AGENT_SESSIONS_PROJECTS_FILE points at it"):
        machine.load(AGENT_SESSIONS_PROJECTS_FILE="/no/such.toml")
    assert machine.load().routes == ()  # control: nobody asked


def test_the_watched_channels_are_every_projects(machine: Machine) -> None:
    machine.project("shop", worker("clerk"))
    machine.project("library", worker("reader", QA))
    machine.listing("shop", "library")
    assert routes.watched(settings.load({}, machine.env), "slack") == {ALERTS, QA}


def test_the_machine_completes_what_the_project_leaves_to_it(machine: Machine) -> None:
    """Rule: a repository names no machine's folder; the index gives it, for that project only."""
    shop = machine.project("shop", worker("clerk"))
    machine.project("library", worker("reader", QA))
    machine.listing(
        "shop",
        "library",
        extra='[shop.machine.profile.clerk]\nmode = "strict"\ncwd = "{project}/workers"\n',
    )
    by_name = {r.name: r for r in machine.load().routes}
    assert by_name["clerk-route"].spec.mode == "strict"
    assert by_name["clerk-route"].cwd == shop / "workers"
    assert by_name["reader-route"].spec.mode != "strict"  # control
    assert routes.watched(settings.load({}, machine.env), "slack") == {ALERTS, QA}


def test_tables_are_joined_and_any_other_value_is_replaced() -> None:
    base = {"a": {"x": 1, "list": [1, 2]}, "b": 1}
    over = {"a": {"list": [3], "y": 2}, "c": 3}
    assert projects.merged(base, over) == {"a": {"x": 1, "list": [3], "y": 2}, "b": 1, "c": 3}
    assert base["a"] == {"x": 1, "list": [1, 2]}  # the project's own data is left as it was


@pytest.mark.parametrize(
    ("extra", "said"),
    [
        ("[shop.machine.profile.typo]\nmode = 'x'", "declares no profile 'typo'"),
        ("[[shop.machine.route]]\nname = 'x'", "machine cannot set 'route'"),
        ("[shop.machine]\nprofile = 3", "must be tables"),
    ],
)
def test_a_machine_that_completes_nothing_of_the_project_is_refused(
    machine: Machine, extra: str, said: str
) -> None:
    """Rule: a name that matches nothing would leave the worker without what it was given."""
    machine.project("shop", worker("clerk"))
    machine.listing("shop", extra=extra + "\n")
    with pytest.raises(ConfigError, match=said):
        machine.load()
