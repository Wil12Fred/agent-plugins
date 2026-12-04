"""Tests for the web-app launcher shipped with the XFCE workstation skill.

The script is a standalone file (a skill's `scripts/` travels by copy), so it is
loaded by path rather than imported from a package.
"""

from __future__ import annotations

import ctypes
import fcntl
import importlib.util
import os
import subprocess
import sys
import threading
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


# ── review findings ──────────────────────────────────────────────────────────


def test_icon_read_settings_come_before_the_input() -> None:
    """ImageMagick applies -background and -density when it reads the file. Put
    after the input, an SVG icon came out with a white square behind it and
    blurry at 256 px."""
    argv = wl.scale_icon_argv("magick", "/i/logo.svg[0]", 64, Path("/o/x.png"))
    src = argv.index("/i/logo.svg[0]")
    assert argv.index("-background") < src and argv.index("-density") < src
    assert argv[argv.index("-background") + 1] == "none"
    assert argv[-1] == "PNG32:/o/x.png"


def test_icon_is_reset_when_only_its_size_matches() -> None:
    """The watcher once compared only the first width: a browser icon set that
    starts with a 64x64 image was taken as ours and never replaced."""
    ours = [2, 2, 1, 2, 3, 4]
    assert wl.icon_needs_setting([2, 2, 9, 9, 9, 9], ours)
    assert wl.icon_needs_setting([], ours)
    assert wl.icon_needs_setting([*ours, 7], ours)  # a longer property is not ours


def test_icon_is_left_alone_when_it_is_already_ours_control() -> None:
    """Control: an identical property is not rewritten every 5 s."""
    ours = [2, 2, 1, 2, 3, 4]
    assert not wl.icon_needs_setting(list(ours), ours)


@pytest.mark.parametrize("title", ["Live\nTV", "Tab\tbed", "Bell\x07"])
def test_a_title_with_control_characters_is_refused(title: str) -> None:
    """A newline in Name= splits the .desktop line; menus drop the broken entry."""
    with pytest.raises(wl.ConfigError, match="`title`"):
        _parse(title=title)


def test_a_title_with_ordinary_punctuation_is_accepted_control() -> None:
    """Control: spaces, accents and symbols are fine."""
    assert _parse(title="Tele & Más: v2").title == "Tele & Más: v2"


@pytest.mark.parametrize("key", ["profile", "icon"])
def test_a_relative_path_is_refused(key: str) -> None:
    """A relative path follows the working directory: the menu (cwd = home) and a
    terminal elsewhere would open two different profiles."""
    with pytest.raises(wl.ConfigError, match=f"`{key}`"):
        _parse(**{key: "relative/dir"})


def test_a_home_relative_path_is_accepted_control() -> None:
    """Control: ~ expands to an absolute path and passes."""
    app = _parse(profile="~/p", icon="~/i.png")
    assert app.profile.is_absolute() and app.icon is not None and app.icon.is_absolute()


def test_exec_doubles_backslashes_for_the_string_level() -> None:
    """Exec is unescaped as a string before quoting is applied, so a literal
    backslash inside a quoted argument must be written as four."""
    entry = wl.desktop_entry(_parse(), Path("/x/a\\b c/w.py"))
    assert 'Exec="/x/a\\\\\\\\b c/w.py" run sample\n' in entry


def test_exec_escapes_a_percent_even_when_unquoted() -> None:
    """A bare % in Exec starts a field code; a literal one is %%."""
    assert wl._desktop_escape("50%").replace("%%", "").count("%") == 0
    assert "%%" in wl._desktop_escape("50%")
    assert wl._desktop_escape("plain") == "plain"


def test_usage_lists_every_command_and_survives_stripped_docstrings() -> None:
    """The usage text is printed on a bad call. It was cut out of the docstring,
    which is None under python -OO, so the module failed to import there; and
    it left out `argv`."""
    for command in wl.COMMANDS:
        assert f"webapp_launch.py {command} <id>" in wl.USAGE
    assert "Commands::" not in wl.USAGE


def test_install_points_the_entry_at_a_stable_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plugin update replaces the directory the script was run from; an entry
    pointing there stops working. The entry points at a copy install owns."""
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"png")

    def fake_run(argv: list[str], **_: object) -> object:
        if argv[1:2] == ["identify"]:
            return subprocess.CompletedProcess(argv, 0, b"0 256\n")
        if argv[0] != "magick":
            return subprocess.CompletedProcess(argv, 0, b"")
        out = argv[-1]
        if out.startswith("PNG32:"):
            Path(out[6:]).write_bytes(b"png")
            return subprocess.CompletedProcess(argv, 0, b"")
        size = int(argv[1].split("/")[-3].split("x")[0])
        return subprocess.CompletedProcess(argv, 0, b"\0" * size * size * 4)

    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", fake_run)
    wl.install(_parse(icon=str(icon)), SCRIPT)
    entry = wl.desktop_path("sample").read_text()
    copy = wl.installed_script()
    assert copy.read_bytes() == SCRIPT.read_bytes()
    assert f"Exec={wl._desktop_escape(str(copy))} run sample\n" in entry
    assert str(SCRIPT) not in entry


def test_a_failed_install_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """ImageMagick failing on a bad icon used to surface as a traceback and leave
    some icon sizes written without a menu entry."""
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"not an image")
    calls = []

    def fake_run(argv: list[str], **_: object) -> object:
        if argv[1:2] == ["identify"]:
            return subprocess.CompletedProcess(argv, 0, b"0 256\n")
        if argv[0] != "magick":
            return subprocess.CompletedProcess(argv, 0, b"")
        calls.append(argv)
        if len(calls) == 3:
            raise subprocess.CalledProcessError(1, argv, b"", b"improper image header")
        Path(argv[-1][6:]).write_bytes(b"png")
        return subprocess.CompletedProcess(argv, 0, b"")

    cfg = wl.config_path("sample")
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        f'title = "S"\nurl = "https://example.com/"\nbrowser = "b"\nicon = "{icon}"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", fake_run)
    assert wl.main(["install", "sample"]) == 1
    err = capsys.readouterr().err
    assert "improper image header" in err and "Traceback" not in err
    assert not any(wl.icon_path("sample", s).exists() for s in wl.ICON_SIZES)
    assert not wl.desktop_path("sample").exists()


def test_a_filesystem_error_is_a_message_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unwritable data directory raised PermissionError straight to the
    terminal; the entry point renders it with exit 1."""

    def deny(_app: object, _script: Path) -> list[Path]:
        raise PermissionError(13, "Permission denied", "/data/icons")

    cfg = wl.config_path("sample")
    cfg.parent.mkdir(parents=True)
    cfg.write_text('title = "S"\nurl = "https://example.com/"\nbrowser = "b"\n', encoding="utf-8")
    monkeypatch.setattr(wl, "install", deny)
    assert wl.main(["install", "sample"]) == 1
    assert "Permission denied" in capsys.readouterr().err


# ── second review round ──────────────────────────────────────────────────────


def _fake_magick(fail_at: int | None = None) -> object:
    """A stand-in for ImageMagick: writes the PNG32: target, or returns blank
    RGBA for the size in the path; raises on call number `fail_at`."""
    calls: list[list[str]] = []

    def run(argv: list[str], **_: object) -> object:
        if argv[1:2] == ["identify"]:
            return subprocess.CompletedProcess(argv, 0, b"0 256\n")
        if argv[0] != "magick":  # cache refresh tools
            return subprocess.CompletedProcess(argv, 0, b"")
        calls.append(argv)
        if fail_at is not None and len(calls) == fail_at:
            raise subprocess.CalledProcessError(1, argv, b"", b"improper image header")
        if argv[-1].startswith("PNG32:"):
            Path(argv[-1][6:]).write_bytes(b"new")
            return subprocess.CompletedProcess(argv, 0, b"")
        size = int(argv[1].split("/")[-3].split("x")[0])
        return subprocess.CompletedProcess(argv, 0, b"\0" * size * size * 4)

    return run


def test_a_failed_reinstall_keeps_the_working_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cleaning up by deleting what was written removed the previous install's
    good icons, leaving its menu entry iconless. Staged files are moved into
    place only when every step succeeded."""
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"png")
    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", _fake_magick())
    app = _parse(icon=str(icon))
    wl.install(app, SCRIPT)
    before = {p: p.read_bytes() for p in (wl.desktop_path("sample"),
                                          *(wl.icon_path("sample", s) for s in wl.ICON_SIZES))}
    monkeypatch.setattr(wl.subprocess, "run", _fake_magick(fail_at=3))
    with pytest.raises(subprocess.CalledProcessError):
        wl.install(app, SCRIPT)
    assert {p: p.read_bytes() for p in before} == before
    leftovers = [p for p in (tmp_path / "data").rglob(".*.new")]
    assert leftovers == []


def test_a_successful_install_moves_every_file_into_place_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: on success every target exists and no staged file is left."""
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"png")
    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", _fake_magick())
    written = wl.install(_parse(icon=str(icon)), SCRIPT)
    assert all(p.exists() for p in written)
    assert wl.desktop_path("sample") in written
    assert list((tmp_path / "data").rglob(".*.new")) == []


def test_an_unknown_key_is_refused_and_named() -> None:
    """A misspelt optional key (`user-agent`) was ignored, so the app ran
    without the user agent asked for and nothing said why."""
    with pytest.raises(wl.ConfigError, match="user-agent"):
        _parse(**{"user-agent": "TV/1.0"})


def test_every_documented_optional_key_is_accepted_control() -> None:
    """Control: each known key parses, so the unknown-key check is not just
    refusing everything optional."""
    app = _parse(icon="/i.png", user_agent="UA", fullscreen=True, keep_active=True,
                 categories=["Video"], profile="/p", extra_args=["--x"])
    assert app.user_agent == "UA" and app.extra_args == ("--x",)


def test_a_backslash_in_the_title_is_escaped_in_name() -> None:
    """Name= is a string value: an unescaped `\\n` in a title became a line break."""
    entry = wl.desktop_entry(_parse(title="Docs\\news"), Path("/x/w.py"))
    assert "Name=Docs\\\\news\n" in entry


def test_help_lists_the_config_keys_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """The missing-config error points at --help, so --help must succeed and
    name the keys the file needs."""
    assert wl.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert all(k in out for k in (*wl.REQUIRED_KEYS, *wl.OPTIONAL_KEYS))


# ── third review round ───────────────────────────────────────────────────────


def test_an_app_id_with_a_trailing_newline_is_refused() -> None:
    """`$` in re.match also matches before a final newline, so "tv\\n" passed and
    became a file name, a window class and a split StartupWMClass line."""
    with pytest.raises(wl.ConfigError):
        wl.check_app_id("tv\n")


@pytest.mark.parametrize("key", ["browser", "title", "url"])
def test_a_required_value_with_stray_whitespace_is_refused(key: str) -> None:
    """`browser = "cmd "` passed and then failed as "not on PATH" with no hint."""
    value = {"browser": "cmd ", "title": " T", "url": "https://example.com/ "}[key]
    with pytest.raises(wl.ConfigError, match=f"`{key}`"):
        _parse(**{key: value})


def _write_config(raw: bytes) -> Path:
    cfg: Path = wl.config_path("sample")
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_bytes(raw)
    return cfg


def test_a_config_that_is_not_utf8_is_a_configuration_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A Latin-1 file raised UnicodeDecodeError as a traceback, not exit 2."""
    _write_config('title = "Más"\nurl = "https://example.com/"\nbrowser = "b"\n'.encode("latin-1"))
    assert wl.main(["argv", "sample"]) == 2
    assert "not UTF-8" in capsys.readouterr().err


def test_an_unreadable_config_is_a_configuration_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unreadable file exited 1 ("a step failed"); it is configuration: 2."""
    cfg = _write_config(b'title = "T"\nurl = "https://example.com/"\nbrowser = "b"\n')
    cfg.chmod(0)
    try:
        if os.access(cfg, os.R_OK):
            pytest.skip("running as a user that can read a mode-000 file")
        assert wl.main(["argv", "sample"]) == 2
        assert "cannot read" in capsys.readouterr().err
    finally:
        cfg.chmod(0o600)


def test_a_failed_final_move_leaves_no_staged_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The moves into place ran outside the cleanup, so a failure there left
    `.new` files in the applications and icon directories."""
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"png")
    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", _fake_magick())
    real_replace = os.replace
    moves = []

    def flaky_replace(src: Path, dst: Path) -> None:
        moves.append(dst)
        if len(moves) == 3:
            raise PermissionError(13, "Permission denied", str(dst))
        real_replace(src, dst)

    monkeypatch.setattr(wl.os, "replace", flaky_replace)
    with pytest.raises(PermissionError):
        wl.install(_parse(icon=str(icon)), SCRIPT)
    assert list((tmp_path / "data").rglob(".*.new")) == []


def test_only_one_icon_watcher_runs_per_app() -> None:
    """Every click on the entry started another watcher polling the same
    window. A second one now finds the lock held and exits at once."""
    app = _parse()
    lock_path = wl.data_dir("sample") / "watch.lock"
    lock_path.parent.mkdir(parents=True)
    with lock_path.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert wl.watch_icon(app, wait=0.05, period=0.01) == 0


def test_a_watcher_without_a_rival_gets_past_the_lock_control() -> None:
    """Control: with the lock free the watcher proceeds; here it reaches the
    icon data, finds it corrupt, and exits 1 before touching the display."""
    app = _parse()
    data = wl.window_icon_path("sample")
    data.parent.mkdir(parents=True)
    data.write_text("64,64,not-a-number", encoding="ascii")
    assert wl.watch_icon(app, wait=0.05, period=0.01) == 1


# ── fourth review round ──────────────────────────────────────────────────────


def test_format32_values_drop_the_sign_extension() -> None:
    """On a 64-bit system Xlib sign-extends each value. Unmasked, every opaque
    pixel differed from the stored icon and the icon was rewritten every 5 s
    (measured with xprop -spy)."""
    wide = (ctypes.c_ulong * 3)(0xFFFFFFFFFF336699, 0x7F000001, 64)
    assert wl.format32_values(bytes(wide)) == [0xFF336699, 0x7F000001, 64]


def test_a_read_icon_equals_the_stored_one_after_masking_control() -> None:
    """Control: what the watcher reads back, masked, matches what it wrote, so
    it stops rewriting."""
    stored = [2, 1, 0xFF336699, 0x80FFFFFF]
    read_back = (ctypes.c_ulong * 4)(2, 1, 0xFFFFFFFFFF336699, 0xFFFFFFFF80FFFFFF)
    assert not wl.icon_needs_setting(wl.format32_values(bytes(read_back)), stored)


def test_a_watcher_waits_for_a_lock_released_by_a_closing_one() -> None:
    """On a quick close-and-reopen the new watcher found the lock still held by
    the old one and left; the old one then left too, before the new window
    mapped. A waiting watcher takes over once the lock is free."""
    app = _parse()
    data = wl.window_icon_path("sample")
    data.parent.mkdir(parents=True)
    data.write_text("64,64,not-a-number", encoding="ascii")  # exits 1 past the lock
    lock_path = wl.data_dir("sample") / "watch.lock"
    held = lock_path.open("w")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    threading.Timer(0.1, held.close).start()
    assert wl.watch_icon(app, wait=2.0, period=0.02) == 1


def test_a_category_with_a_trailing_newline_is_refused() -> None:
    """`$` also matches before a final newline: "Video\\n" was accepted and
    split the Categories line, so menus dropped the whole entry."""
    with pytest.raises(wl.ConfigError, match="category"):
        _parse(categories=["Video\n"])


def test_a_relative_xdg_directory_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """The XDG spec says a relative value must be ignored. Used, it put a
    relative path into the menu entry's Exec, which then ran nowhere."""
    monkeypatch.setenv("XDG_DATA_HOME", "relative/data")
    assert wl.installed_script().is_absolute()
    assert wl.installed_script().parts[-3:] == ("share", "webapp-launch", "webapp_launch.py")


def test_an_absolute_xdg_directory_is_used_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: an absolute value is honoured."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "d"))
    assert wl.installed_script() == tmp_path / "d" / "webapp-launch" / "webapp_launch.py"


# ── fifth review round ───────────────────────────────────────────────────────


def test_the_widest_frame_of_a_multi_frame_icon_is_chosen() -> None:
    """A favicon file holds several sizes; given whole, `magick` wrote one file
    per frame and none at the expected path, so install failed."""
    assert wl.largest_frame("0 16\n1 48\n2 32\n") == 1


def test_a_single_frame_icon_uses_frame_zero_control() -> None:
    """Control: a PNG or SVG has one frame, index 0."""
    assert wl.largest_frame("0 512\n") == 0


def test_an_icon_without_frames_is_refused() -> None:
    """Empty identify output must not silently pick a frame."""
    with pytest.raises(ValueError):
        wl.largest_frame("")


def test_install_scales_one_frame_and_refreshes_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every scaling call names one frame, and after the files are in place the
    icon cache and desktop database are refreshed: an existing hicolor cache
    otherwise kept serving the old icon."""
    icon = tmp_path / "icon.ico"
    icon.write_bytes(b"ico")
    seen: list[list[str]] = []
    inner = _fake_magick()

    def spy(argv: list[str], **kw: object) -> object:
        seen.append(argv)
        return inner(argv, **kw)  # type: ignore[operator]

    monkeypatch.setattr(wl, "_magick", lambda: "magick")
    monkeypatch.setattr(wl.subprocess, "run", spy)
    monkeypatch.setattr(wl.shutil, "which", lambda name: f"/usr/bin/{name}")
    wl.install(_parse(icon=str(icon)), SCRIPT)
    scaling = [a for a in seen if a[-1].startswith("PNG32:")]
    assert scaling and all(f"{icon}[0]" in a for a in scaling)
    tools = [a[0] for a in seen]
    assert "gtk-update-icon-cache" in tools and "update-desktop-database" in tools
    assert tools.index("gtk-update-icon-cache") > max(i for i, a in enumerate(seen)
                                                      if a[-1].startswith("PNG32:"))


def test_no_cache_tool_is_run_when_none_is_installed_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: refreshing is best effort; with no tool on PATH nothing runs."""
    monkeypatch.setattr(wl.shutil, "which", lambda name: None)
    assert wl.cache_refresh_commands() == []


@pytest.mark.parametrize("value", ["bin/browser", "./browser"])
def test_a_relative_browser_path_is_refused(value: str) -> None:
    """A browser path relative to the working directory resolves differently
    from the menu and from a terminal."""
    with pytest.raises(wl.ConfigError, match="`browser`"):
        _parse(browser=value)


def test_a_home_browser_path_is_expanded_and_a_bare_name_kept_control() -> None:
    """Control: ~ expands to an absolute path; a bare command name stays as is
    for the PATH lookup."""
    assert _parse(browser="~/apps/browser").browser.startswith("/")
    assert _parse(browser="browser-cmd").browser == "browser-cmd"


def test_a_value_error_during_install_is_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A size mismatch from the converter raised ValueError as a traceback."""

    def bad(_app: object, _script: Path) -> list[Path]:
        raise ValueError("expected 16384 bytes of RGBA, got 12")

    _write_config(b'title = "T"\nurl = "https://example.com/"\nbrowser = "b"\n')
    monkeypatch.setattr(wl, "install", bad)
    assert wl.main(["install", "sample"]) == 1
    assert "16384" in capsys.readouterr().err


def test_uninstall_removes_the_lock_and_an_empty_data_directory() -> None:
    """With a custom profile, uninstall left the watcher lock and an empty
    per-app directory behind."""
    lock = wl.data_dir("sample") / "watch.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("")
    removed = wl.uninstall("sample")
    assert lock in removed
    assert not wl.data_dir("sample").exists()


def test_the_watcher_is_started_through_a_shell_that_exits_control_and_rule() -> None:
    """The watcher started as a direct child became a zombie of the browser
    that `run` turns into. A shell that backgrounds it and exits hands it to
    init; the shell itself is waited for."""
    argv = wl.watcher_argv(Path("/x/w.py"), "sample")
    assert argv[:4] == ["sh", "-c", '"$@" &', "sh"]
    assert argv[-2:] == ["_watch-icon", "sample"]
