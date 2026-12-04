"""Tests for the web-app launcher shipped with the XFCE workstation skill.

The script is a standalone file (a skill's `scripts/` travels by copy), so it is
loaded by path rather than imported from a package.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/linux-xfce-workstation-ops/scripts/webapp_launch.py"
)


def _load() -> ModuleType:
    """Compile the source on every run. The import machinery would reuse a cached
    .pyc whose source has the same size and the same mtime second, which is
    exactly what a mutation and its restore produce: the restored file was
    tested as the mutant (observed while proving these tests fail)."""
    spec = importlib.util.spec_from_loader("webapp_launch", loader=None, origin=str(SCRIPT))
    assert spec
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(SCRIPT)
    sys.modules["webapp_launch"] = module
    exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), module.__dict__)
    return module


wl = _load()

MINIMAL = {"title": "Sample", "url": "https://example.com/tv", "browser": "browser-cmd"}


@pytest.fixture(autouse=True)
def _xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))


def _parse(**over: object) -> Any:
    raw: dict[str, object] = {**MINIMAL, **over}
    return wl.parse_config("sample", raw, Path("sample.toml"))


@pytest.mark.parametrize("key", ["title", "url", "browser"])
def test_a_missing_required_key_is_refused_and_named(key: str) -> None:
    """Refuse rather than guess: no default browser or URL. The error names the
    key that fixes it, because an error without the fix is half an error."""
    raw = {k: v for k, v in MINIMAL.items() if k != key}
    with pytest.raises(wl.ConfigError, match=f"`{key}`"):
        wl.parse_config("sample", raw, Path("sample.toml"))


def test_a_complete_config_is_accepted_control() -> None:
    """Control for the refusals above: the minimal config parses, and the
    profile defaults to a directory derived from the id, not to anyone's path."""
    app = _parse()
    assert app.url == "https://example.com/tv"
    assert app.profile == wl.data_dir("sample") / "profile"


@pytest.mark.parametrize("bad", ["../escape", "Upper", "", "a/b", "-lead"])
def test_an_app_id_that_could_name_a_path_is_refused(bad: str) -> None:
    """The id becomes a file name and a window class; a slash or dot-dot in it
    would write outside the directories install owns."""
    with pytest.raises(wl.ConfigError):
        wl.check_app_id(bad)


def test_a_plain_app_id_is_accepted_control() -> None:
    """Control: lowercase letters, digits and dashes pass unchanged."""
    assert wl.check_app_id("my-app-2") == "my-app-2"


def test_a_url_without_a_web_scheme_is_refused() -> None:
    """--app with a file: or javascript: URL is not what this tool is for."""
    with pytest.raises(wl.ConfigError, match="`url`"):
        _parse(url="file:///etc/passwd")


def test_browser_argv_uses_its_own_profile_and_class() -> None:
    """A second launch on a profile that is already running is handed to that
    browser process, which ignores this launch's --class (measured: the new
    window kept the browser's generic class). So every app gets its own
    profile, and the class is always passed."""
    app = _parse(user_agent="TV-Agent/1.0", fullscreen=True, keep_active=True)
    argv = wl.browser_argv(app)
    assert argv[0] == "browser-cmd"
    assert f"--user-data-dir={app.profile}" in argv
    assert "--class=webapp-sample" in argv
    assert "--app=https://example.com/tv" in argv
    assert "--user-agent=TV-Agent/1.0" in argv
    assert "--start-fullscreen" in argv
    assert "--disable-backgrounding-occluded-windows" in argv


def test_optional_flags_stay_off_unless_asked_control() -> None:
    """Control: without the options, no user agent, fullscreen or keep-active flag."""
    argv = wl.browser_argv(_parse())
    assert not any(a.startswith("--user-agent") for a in argv)
    assert "--start-fullscreen" not in argv
    assert "--disable-renderer-backgrounding" not in argv


def test_desktop_entry_matches_the_window_class() -> None:
    """StartupWMClass must equal the class passed to the browser, or the task
    list shows the window under the browser's own icon instead of this entry."""
    app = _parse(categories=["AudioVideo", "Video"])
    entry = wl.desktop_entry(app, Path("/opt/tools/webapp_launch.py"))
    assert "StartupWMClass=webapp-sample\n" in entry
    assert f"StartupWMClass={app.wm_class}" in entry
    assert "Exec=/opt/tools/webapp_launch.py run sample\n" in entry
    assert "Icon=webapp-sample\n" in entry
    assert "Categories=AudioVideo;Video;\n" in entry


def test_desktop_exec_quotes_a_path_with_spaces() -> None:
    """A script path with a space must be quoted per the Desktop Entry spec, or
    the menu runs the first half of the path."""
    entry = wl.desktop_entry(_parse(), Path("/home/x/My Tools/webapp_launch.py"))
    assert 'Exec="/home/x/My Tools/webapp_launch.py" run sample\n' in entry


def test_rgba_becomes_argb_cardinals() -> None:
    """_NET_WM_ICON is width, height, then ARGB per pixel. A byte-order slip
    paints a red icon blue, which no reader of the code notices."""
    red_opaque = bytes([255, 0, 0, 255])
    blue_half = bytes([0, 0, 255, 128])
    assert wl.rgba_to_cardinals(red_opaque + blue_half * 3, 2) == [
        2, 2, 0xFFFF0000, 0x800000FF, 0x800000FF, 0x800000FF,
    ]


def test_rgba_of_the_wrong_length_is_refused() -> None:
    """A truncated conversion must fail, not produce a shifted icon."""
    with pytest.raises(ValueError):
        wl.rgba_to_cardinals(b"\0" * 12, 2)


def test_class_matches_reads_the_class_field_only() -> None:
    """WM_CLASS is instance then class. The instance of an app window is the
    page's host and path, so matching on it would follow the URL, not the app."""
    assert wl.class_matches(b"example.com__tv\0webapp-sample\0", "webapp-sample")
    assert not wl.class_matches(b"webapp-sample\0Browser\0", "webapp-sample")
    assert not wl.class_matches(b"", "webapp-sample")


def test_main_refuses_an_unconfigured_app_and_says_where(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No config file: exit 2 and name the file to create, not a traceback."""
    assert wl.main(["run", "absent"]) == 2
    assert "absent.toml" in capsys.readouterr().err


def test_main_prints_argv_for_a_configured_app_control(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Control: with a config file, `argv` prints the command `run` would exec."""
    cfg = tmp_path / "config" / "webapp-launch" / "sample.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        'title = "Sample"\nurl = "https://example.com/tv"\nbrowser = "browser-cmd"\n',
        encoding="utf-8",
    )
    assert wl.main(["argv", "sample"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("browser-cmd ") and "--class=webapp-sample" in out


def test_uninstall_removes_only_what_install_owns(tmp_path: Path) -> None:
    """Uninstall deletes the entry, icons and icon data, and leaves the browser
    profile alone: the profile holds the user's sign-in."""
    entry = wl.desktop_path("sample")
    icon = wl.icon_path("sample", 64)
    profile = wl.data_dir("sample") / "profile" / "State"
    for path in (entry, icon, profile):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    removed = wl.uninstall("sample")
    assert entry in removed and icon in removed
    assert not entry.exists() and not icon.exists()
    assert profile.exists()
