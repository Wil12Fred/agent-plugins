"""The machine's config: refused when absent or wrong, never guessed."""

from __future__ import annotations

from pathlib import Path

import pytest
from opscore.errors import ConfigError

from warden import config, runtime


def test_an_unset_config_refuses_naming_the_variable_and_the_default_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: no config file means no services, not an empty machine. Read as empty, ``status``
    would answer "nothing declared" on a machine full of services."""
    monkeypatch.delenv("WARDEN_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    with pytest.raises(ConfigError) as refused:
        config.load()
    assert "WARDEN_CONFIG" in refused.value.message
    assert str(tmp_path / "xdg" / "warden" / "config.toml") in refused.value.message


def test_the_default_path_is_read_when_it_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: the default path, written, is the config; the refusal above is about its
    absence, not about the default being ignored."""
    monkeypatch.delenv("WARDEN_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "warden").mkdir()
    (tmp_path / "warden" / "config.toml").write_text(
        '[[services]]\nname = "lantern"\nunit = "lantern.service"\n'
    )
    assert list(config.load().services) == ["lantern"]


def test_a_variable_naming_a_missing_file_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: WARDEN_CONFIG pointing nowhere refuses, rather than falling back to the default."""
    monkeypatch.setenv("WARDEN_CONFIG", str(tmp_path / "missing.toml"))
    with pytest.raises(ConfigError, match="WARDEN_CONFIG"):
        config.load()


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("servics = []\n", "servics"),
        ('[[services]]\nname = "a"\nunit = "a.service"\nhealth_timout = 3\n', "health_timout"),
        ("[heavy]\nslots = 1\nmax_load = 1\nmin_mem_gb = 1\nmin_tmp_gb = 1\nslot = 2\n", "slot"),
        ('[[checkouts]]\nname = "c"\npath = "/x"\nsink = [["true"]]\n', "sink"),
        ("[ports]\nrange = [2000, 2001]\nfirst = 1\n", "first"),
    ],
)
def test_an_unknown_key_refuses_naming_it(tmp_path: Path, text: str, key: str) -> None:
    """Rule: a misspelt key is refused by name. Ignored, ``health_timout = 3`` would run with
    the default timeout while its author believes it is 3."""
    target = tmp_path / "c.toml"
    target.write_text(text)
    with pytest.raises(ConfigError) as refused:
        config.parse(config.PRODUCT.read({"WARDEN_CONFIG": str(target)})[0], target)
    assert repr(key) in refused.value.message


def test_the_invented_machine_parses(machine: config.Machine) -> None:
    """Control: a config with every table, every key spelt right, is accepted as written."""
    api = machine.services["quill-api"]
    assert api.before == (("make", "migrate"), ("make", "assets"))
    assert api.idle == "http://127.0.0.1:1/api/idle"
    assert machine.groups["front"].services == ("quill-api", "quill-chat")
    assert machine.checkouts["quill"].timer == "quill-pull.timer"
    assert machine.need_heavy().sides == {"north": 1}
    assert machine.heavy is not None and machine.heavy.nice == 10


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('[[groups]]\nname = "g"\nservices = ["ghost"]\n', "no service 'ghost'"),
        ('[[services]]\nname = "a"\nunit = "a.service"\ncheckout = "nowhere"\n', "no checkout"),
        (
            '[[services]]\nname = "a"\nunit = "a.service"\n'
            '[[groups]]\nname = "g"\nservices = ["a"]\n'
            '[[checkouts]]\nname = "c"\npath = "/x"\nrestart = ["a"]\n',
            "name the group",
        ),
        (
            '[[services]]\nname = "a"\nunit = "a.service"\n'
            '[[checkouts]]\nname = "a"\npath = "/x"\n',
            "declared as a",
        ),
        ("[heavy]\nslots = 1\nmax_load = 1\nmin_mem_gb = 1\n", "min_tmp_gb"),
    ],
)
def test_a_reference_to_nothing_refuses(tmp_path: Path, text: str, said: str) -> None:
    """Rule: every name a config uses is declared in it, and a required limit is given. A
    group of a service that does not exist would restart nothing and report success."""
    target = tmp_path / "c.toml"
    target.write_text(text)
    with pytest.raises(ConfigError, match=said):
        config.parse(config.PRODUCT.read({"WARDEN_CONFIG": str(target)})[0], target)


def test_heavy_and_ports_refuse_when_not_declared(tmp_path: Path) -> None:
    """Rule: no default slot count, load limit or port range: each is the machine's to say."""
    found = config.parse({}, tmp_path / "c.toml")
    with pytest.raises(ConfigError, match=r"\[heavy\]"):
        found.need_heavy()
    with pytest.raises(ConfigError, match=r"\[ports\]"):
        found.need_ports()


def test_an_unset_runtime_dir_refuses_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: leases live under $XDG_RUNTIME_DIR, never a shared /tmp anyone can lock."""
    with pytest.raises(ConfigError, match="XDG_RUNTIME_DIR"):
        runtime.root({})
    assert runtime.root({"XDG_RUNTIME_DIR": str(tmp_path)}) == tmp_path / "warden"


def test_the_runtime_override_takes_the_whole_dir(tmp_path: Path) -> None:
    """Rule: WARDEN_RUNTIME_DIR moves warden's state alone; XDG_RUNTIME_DIR, which the user
    bus lives under, need not move. Relative is refused, not resolved against the cwd."""
    found = runtime.root({"WARDEN_RUNTIME_DIR": str(tmp_path / "trial")})
    assert found == tmp_path / "trial" and found.is_dir()
    with pytest.raises(ConfigError, match="absolute"):
        runtime.root({"WARDEN_RUNTIME_DIR": "trial"})
