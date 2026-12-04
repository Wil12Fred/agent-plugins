#!/usr/bin/env python3
"""webapp_launch — open a web page as its own desktop application.

A Chromium-family browser can show a page in an app window (``--app``), but the
result is not yet an application of the desktop: the window carries the
browser's 16x16 favicon (blurry in the window switcher), the menu cannot match
it to a launcher, a user agent set by hand is lost the next time it opens, and a
shortcut the browser writes itself is rewritten on its next update.

This script keeps everything about one app in a TOML file the user owns,
``$XDG_CONFIG_HOME/webapp-launch/<id>.toml``::

    title      = "Example TV"                       # required
    url        = "https://example.com/tv"           # required
    browser    = "<command on PATH>"                # required, no default
    icon       = "~/Pictures/example.png"           # required for `install`
    user_agent = "Mozilla/5.0 (...)"                # optional
    fullscreen = true                               # optional, default false
    keep_active = true                              # optional, default false
    categories = ["AudioVideo", "Video"]            # optional
    profile    = "~/.config/example-profile"        # optional, absolute or ~; this app's only
    extra_args = []                                 # optional

Commands::

    webapp_launch.py install <id>     icons + menu entry for <id>
    webapp_launch.py run <id>         open it (what the menu entry runs)
    webapp_launch.py argv <id>        print the browser command, run nothing
    webapp_launch.py uninstall <id>   remove what `install` wrote (not the profile)

`install` copies this script to $XDG_DATA_HOME/webapp-launch/ and points the menu
entry there, so the entry survives the directory it was run from (a plugin
cache, for one) being replaced.

Nothing has a default that names something: no browser, no URL. A missing key
stops the script with the key and the file that fix it. Stdlib only; the window
icon is written through Xlib with ctypes, because ``xprop -set`` truncates a
list property to 64 elements and an icon is thousands.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import fcntl
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ICON_SIZES = (32, 48, 64, 128, 256)
WINDOW_ICON_SIZES = (64, 32)  # what the window switcher and the task list read
APP_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DESKTOP_CATEGORY = re.compile(r"^[A-Za-z0-9-]+$")
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
COMMANDS = ("install", "run", "argv", "uninstall")
REQUIRED_KEYS = ("title", "url", "browser")
OPTIONAL_KEYS = ("icon", "user_agent", "fullscreen", "keep_active", "categories",
                 "profile", "extra_args")
USAGE = f"""usage:
    webapp_launch.py install <id>     icons + menu entry for <id>
    webapp_launch.py run <id>         open it (what the menu entry runs)
    webapp_launch.py argv <id>        print the browser command, run nothing
    webapp_launch.py uninstall <id>   remove what `install` wrote (not the profile)

config: $XDG_CONFIG_HOME/webapp-launch/<id>.toml
    required: {", ".join(REQUIRED_KEYS)}
    optional: {", ".join(OPTIONAL_KEYS)}
    (`icon` is required by install; details in webapp_launch.md)"""
# Without these a browser treats a covered window as hidden and throttles it.
KEEP_ACTIVE_FLAGS = (
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
)


class ConfigError(Exception):
    """The configuration is missing or wrong; the message says what fixes it."""


@dataclass(frozen=True)
class App:
    app_id: str
    title: str
    url: str
    browser: str
    profile: Path
    icon: Path | None = None
    user_agent: str | None = None
    fullscreen: bool = False
    keep_active: bool = False
    categories: tuple[str, ...] = ()
    extra_args: tuple[str, ...] = field(default_factory=tuple)

    @property
    def wm_class(self) -> str:
        return f"webapp-{self.app_id}"


# ── paths ────────────────────────────────────────────────────────────────────


def _xdg(var: str, fallback: str) -> Path:
    value = os.environ.get(var)
    # The XDG spec says a relative value is invalid and must be ignored; used,
    # it would write a relative path into the menu entry's Exec.
    return Path(value) if value and Path(value).is_absolute() else Path.home() / fallback


def config_path(app_id: str) -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "webapp-launch" / f"{app_id}.toml"


def data_dir(app_id: str) -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "webapp-launch" / app_id


def desktop_path(app_id: str) -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "applications" / f"webapp-{app_id}.desktop"


def icon_path(app_id: str, size: int) -> Path:
    base = _xdg("XDG_DATA_HOME", ".local/share") / "icons" / "hicolor"
    return base / f"{size}x{size}" / "apps" / f"webapp-{app_id}.png"


# ── configuration ────────────────────────────────────────────────────────────


def check_app_id(app_id: str) -> str:
    """An id becomes a file name and a window class, so it may not carry a path."""
    if not APP_ID.fullmatch(app_id):
        raise ConfigError(
            f"invalid app id {app_id!r}: use lowercase letters, digits and '-' "
            "(it names files and the window class)"
        )
    return app_id


def parse_config(app_id: str, raw: dict[str, object], source: Path) -> App:
    """Build an App, refusing a missing required key rather than guessing one."""

    def required(key: str) -> str:
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{source}: set `{key}` (a non-empty string)")
        if value != value.strip():
            raise ConfigError(f"{source}: `{key}` has leading or trailing whitespace")
        return value

    def absolute(key: str, value: str) -> Path:
        """A relative path would follow the working directory, so the menu and a
        terminal would open different profiles."""
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            raise ConfigError(f"{source}: `{key}` must be an absolute path or start with ~")
        return path

    def command(key: str) -> str:
        """A bare name is looked up on PATH; anything with a slash or a ~ must
        be absolute, or the menu and a terminal would resolve different files."""
        value = required(key)
        if "/" in value or value.startswith("~"):
            return str(absolute(key, value))
        return value

    def optional_str(key: str) -> str | None:
        value = raw.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value:
            raise ConfigError(f"{source}: `{key}` must be a non-empty string")
        return value

    def optional_bool(key: str) -> bool:
        value = raw.get(key, False)
        if not isinstance(value, bool):
            raise ConfigError(f"{source}: `{key}` must be true or false")
        return value

    def optional_list(key: str) -> tuple[str, ...]:
        value = raw.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{source}: `{key}` must be a list of strings")
        return tuple(value)

    unknown = sorted(set(raw) - {*REQUIRED_KEYS, *OPTIONAL_KEYS})
    if unknown:
        # A misspelt optional key (`user-agent`) would otherwise run without it.
        raise ConfigError(f"{source}: unknown key(s) {', '.join(unknown)}; "
                          f"known: {', '.join((*REQUIRED_KEYS, *OPTIONAL_KEYS))}")
    url = required("url")
    if not url.startswith(("https://", "http://")):
        raise ConfigError(f"{source}: `url` must start with https:// or http://")
    categories = optional_list("categories")
    for category in categories:
        if not DESKTOP_CATEGORY.fullmatch(category):
            raise ConfigError(f"{source}: category {category!r} is not a desktop category name")
    title = required("title")
    if CONTROL_CHARS.search(title):
        raise ConfigError(f"{source}: `title` must be one line, without control characters")
    icon = optional_str("icon")
    profile = optional_str("profile")
    return App(
        app_id=app_id,
        title=title,
        url=url,
        browser=command("browser"),
        profile=absolute("profile", profile) if profile else data_dir(app_id) / "profile",
        icon=absolute("icon", icon) if icon else None,
        user_agent=optional_str("user_agent"),
        fullscreen=optional_bool("fullscreen"),
        keep_active=optional_bool("keep_active"),
        categories=categories,
        extra_args=optional_list("extra_args"),
    )


def load_app(app_id: str) -> App:
    path = config_path(check_app_id(app_id))
    if not path.is_file():
        raise ConfigError(f"no configuration for {app_id!r}: create {path} "
                          "(keys: webapp_launch.py --help)")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path}: not UTF-8 text ({exc.reason})") from exc
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read it ({exc.strerror})") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: not valid TOML ({exc})") from exc
    return parse_config(app_id, raw, path)


# ── what gets run and written ────────────────────────────────────────────────


def browser_argv(app: App) -> list[str]:
    """The browser command line. Its own profile, so its own browser process:
    a second launch on a profile already running is handed to that process,
    which ignores this launch's --class and --user-agent."""
    argv = [
        app.browser,
        f"--user-data-dir={app.profile}",
        f"--class={app.wm_class}",
        f"--app={app.url}",
        "--no-first-run",
    ]
    if app.user_agent:
        argv.append(f"--user-agent={app.user_agent}")
    if app.fullscreen:
        argv.append("--start-fullscreen")
    if app.keep_active:
        argv.extend(KEEP_ACTIVE_FLAGS)
    argv.extend(app.extra_args)
    return argv


def _desktop_escape(arg: str) -> str:
    """Quote one Exec argument per the Desktop Entry spec. Exec is a string
    value, so a reader first undoes string escapes (backslash pairs) and only
    then applies the quoting rules: every backslash the quoting level needs is
    written twice. A literal backslash in an argument becomes four."""
    if re.fullmatch(r"[A-Za-z0-9_./=:+-]+", arg):
        return arg.replace("%", "%%")
    quoted = arg.replace("\\", "\\\\")
    for char in ('"', "`", "$"):
        quoted = quoted.replace(char, "\\" + char)
    quoted = quoted.replace("%", "%%")
    return '"' + quoted.replace("\\", "\\\\") + '"'


def desktop_entry(app: App, script: Path) -> str:
    """A menu entry the browser does not own, so its updates never rewrite it.
    StartupWMClass is what lets the task list match the window to this entry."""
    exec_line = " ".join(_desktop_escape(a) for a in (str(script), "run", app.app_id))
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        # Name is a string value: a literal backslash is written as two.
        "Name=" + app.title.replace("\\", "\\\\"),
        f"Exec={exec_line}",
        f"Icon=webapp-{app.app_id}",
        "Terminal=false",
        f"StartupWMClass={app.wm_class}",
        "StartupNotify=true",
    ]
    if app.categories:
        lines.append("Categories=" + ";".join(app.categories) + ";")
    return "\n".join(lines) + "\n"


def rgba_to_cardinals(raw: bytes, size: int) -> list[int]:
    """_NET_WM_ICON is width, height, then one ARGB value per pixel."""
    if len(raw) != size * size * 4:
        raise ValueError(f"expected {size * size * 4} bytes of RGBA, got {len(raw)}")
    pixels = [
        (raw[i + 3] << 24) | (raw[i] << 16) | (raw[i + 1] << 8) | raw[i + 2]
        for i in range(0, len(raw), 4)
    ]
    return [size, size, *pixels]


def window_icon_path(app_id: str) -> Path:
    return data_dir(app_id) / "window-icon"


def read_window_icon(path: Path) -> list[int]:
    return [int(v) for v in path.read_text(encoding="ascii").split(",")]


# ── install / uninstall ──────────────────────────────────────────────────────


def _magick() -> str:
    found = shutil.which("magick")
    if not found:
        raise ConfigError("`install` needs the `magick` command on PATH to scale the icon")
    return found


def largest_frame(identify_output: str) -> int:
    """Index of the widest frame in `magick identify -format "%p %w\\n"` output.
    A multi-frame source (a favicon file holds several sizes) made `magick`
    write one file per frame, none at the expected path."""
    frames = [line.split() for line in identify_output.splitlines() if line.strip()]
    if not frames:
        raise ValueError("the icon has no readable frame")
    return int(max(frames, key=lambda f: int(f[1]))[0])


def scale_icon_argv(magick: str, source: str, size: int, target: Path) -> list[str]:
    """`-background` and `-density` are read-time settings: before the input
    they keep an SVG transparent and sharp; after it, the SVG is already a
    white-backed 96 dpi raster. `source` names one frame (`file[n]`)."""
    return [magick, "-background", "none", "-density", "384", source,
            "-resize", f"{size}x{size}", "-gravity", "center",
            "-extent", f"{size}x{size}", f"PNG32:{target}"]


def installed_script() -> Path:
    """Where the menu entries point: a copy owned by this tool, so replacing the
    directory the script ran from (a plugin update does) does not break them."""
    return _xdg("XDG_DATA_HOME", ".local/share") / "webapp-launch" / "webapp_launch.py"


def install(app: App, script: Path) -> list[Path]:
    if app.icon is None:
        raise ConfigError(f"{config_path(app.app_id)}: set `icon` (a PNG or SVG) to install")
    if not app.icon.is_file():
        raise ConfigError(f"{config_path(app.app_id)}: `icon` {app.icon} does not exist")
    magick = _magick()
    # Everything is written beside its target first and moved into place only
    # when every step has succeeded. Deleting on failure instead would remove a
    # previous, working install's icons and leave its menu entry iconless.
    staged: dict[Path, Path] = {}

    def stage(target: Path) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged[target] = target.with_name(f".{target.name}.new")
        return staged[target]

    copy = installed_script()
    try:
        identify = subprocess.run(
            [magick, "identify", "-format", "%p %w\n", str(app.icon)],
            check=True, capture_output=True,
        ).stdout.decode(errors="replace")
        source = f"{app.icon}[{largest_frame(identify)}]"
        for size in ICON_SIZES:
            subprocess.run(
                scale_icon_argv(magick, source, size, stage(icon_path(app.app_id, size))),
                check=True, capture_output=True,
            )
        cardinals: list[int] = []
        for size in WINDOW_ICON_SIZES:
            raw = subprocess.run(
                [magick, str(staged[icon_path(app.app_id, size)]), "-depth", "8", "rgba:-"],
                check=True, capture_output=True,
            ).stdout
            cardinals.extend(rgba_to_cardinals(raw, size))
        stage(window_icon_path(app.app_id)).write_text(
            ",".join(map(str, cardinals)), encoding="ascii")
        if copy.resolve() != script.resolve():
            shutil.copyfile(script, stage(copy))
            staged[copy].chmod(0o755)
        entry = stage(desktop_path(app.app_id))
        entry.write_text(desktop_entry(app, copy), encoding="utf-8")
        entry.chmod(0o755)
    except BaseException:
        for tmp in staged.values():
            tmp.unlink(missing_ok=True)
        raise
    # Each move is atomic, the set is not: a failure here (a read-only target)
    # can leave some files new and some old. Staged leftovers are removed.
    try:
        for target, tmp in staged.items():
            os.replace(tmp, target)
    finally:
        for tmp in staged.values():
            tmp.unlink(missing_ok=True)
    refresh_caches()
    return list(staged)


def cache_refresh_commands() -> list[list[str]]:
    """Commands that make the menu see new icons and entries at once. An
    existing hicolor icon-theme.cache otherwise keeps serving the old icon."""
    share = _xdg("XDG_DATA_HOME", ".local/share")
    commands = []
    if shutil.which("gtk-update-icon-cache"):
        commands.append(["gtk-update-icon-cache", "-f", "-t", "-q", str(share / "icons/hicolor")])
    if shutil.which("update-desktop-database"):
        commands.append(["update-desktop-database", "-q", str(share / "applications")])
    return commands


def refresh_caches() -> None:
    """Best effort: a missing or failing cache tool does not undo the install."""
    for argv in cache_refresh_commands():
        subprocess.run(argv, check=False, capture_output=True)


def uninstall(app_id: str) -> list[Path]:
    removed = []
    for path in (desktop_path(app_id), window_icon_path(app_id),
                 *(icon_path(app_id, s) for s in ICON_SIZES)):
        if path.exists():
            path.unlink()
            removed.append(path)
    lock = data_dir(app_id) / "watch.lock"
    if lock.exists():
        lock.unlink()
        removed.append(lock)
    with contextlib.suppress(OSError):  # not empty: the default profile lives here
        data_dir(app_id).rmdir()
    refresh_caches()
    return removed


# ── the window icon, through Xlib ────────────────────────────────────────────


class _X11:
    """The few Xlib calls needed to find a window by class and set its icon."""

    def __init__(self) -> None:
        name = ctypes.util.find_library("X11")
        if not name:
            raise OSError("libX11 not found")
        lib = ctypes.CDLL(name)
        vp, ul, c_int = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
        lib.XOpenDisplay.restype = vp
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XDefaultRootWindow.restype = ul
        lib.XDefaultRootWindow.argtypes = [vp]
        lib.XInternAtom.restype = ul
        lib.XInternAtom.argtypes = [vp, ctypes.c_char_p, c_int]
        lib.XGetWindowProperty.restype = c_int
        lib.XGetWindowProperty.argtypes = [
            vp, ul, ul, ctypes.c_long, ctypes.c_long, c_int, ul,
            ctypes.POINTER(ul), ctypes.POINTER(c_int), ctypes.POINTER(ul),
            ctypes.POINTER(ul), ctypes.POINTER(ctypes.c_void_p),
        ]
        lib.XChangeProperty.argtypes = [vp, ul, ul, ul, c_int, c_int, vp, c_int]
        lib.XFree.argtypes = [vp]
        lib.XFlush.argtypes = [vp]
        lib.XCloseDisplay.argtypes = [vp]
        lib.XSetErrorHandler.restype = vp
        lib.XSetErrorHandler.argtypes = [vp]
        self.lib = lib
        # A window can close between listing it and reading it. Xlib's default
        # handler exits the process on that BadWindow; this one ignores it.
        handler_type = ctypes.CFUNCTYPE(c_int, vp, vp)
        self._handler = handler_type(lambda _d, _e: 0)
        lib.XSetErrorHandler(ctypes.cast(self._handler, vp))
        self.dpy = lib.XOpenDisplay(None)
        if not self.dpy:
            raise OSError("cannot open the X display (is DISPLAY set?)")
        self.root = lib.XDefaultRootWindow(self.dpy)

    def atom(self, name: str) -> int:
        return int(self.lib.XInternAtom(self.dpy, name.encode(), 0))

    def _get(self, window: int, prop: str, length: int) -> tuple[int, bytes]:
        """(format, raw bytes) of a property; format 0 when it is absent."""
        ul = ctypes.c_ulong
        actual_type, actual_format = ul(), ctypes.c_int()
        nitems, after, data = ul(), ul(), ctypes.c_void_p()
        status = self.lib.XGetWindowProperty(
            self.dpy, window, self.atom(prop), 0, length, 0, 0,  # 0 = AnyPropertyType
            ctypes.byref(actual_type), ctypes.byref(actual_format),
            ctypes.byref(nitems), ctypes.byref(after), ctypes.byref(data),
        )
        if status != 0 or not data.value:
            return 0, b""
        fmt, count = actual_format.value, nitems.value
        # Xlib returns format-32 data as C longs, whatever their width.
        width = {8: 1, 16: ctypes.sizeof(ctypes.c_short), 32: ctypes.sizeof(ctypes.c_long)}
        raw = ctypes.string_at(data.value, count * width.get(fmt, 1))
        self.lib.XFree(data)
        return fmt, raw

    def _longs(self, window: int, prop: str, length: int) -> list[int]:
        fmt, raw = self._get(window, prop, length)
        if fmt != 32:
            return []
        return format32_values(raw)

    def client_windows(self) -> list[int]:
        return self._longs(self.root, "_NET_CLIENT_LIST", 4096)

    def wm_class(self, window: int) -> bytes:
        # Length is in 32-bit units. The instance field of an --app window is the
        # page's host and path, so a short limit could cut off the class field.
        return self._get(window, "WM_CLASS", 1 << 16)[1]

    def icon(self, window: int, length: int) -> list[int]:
        """Up to `length` values of the window's _NET_WM_ICON."""
        return self._longs(window, "_NET_WM_ICON", length)

    def set_icon(self, window: int, cardinals: list[int]) -> None:
        data = (ctypes.c_ulong * len(cardinals))(*cardinals)
        self.lib.XChangeProperty(self.dpy, window, self.atom("_NET_WM_ICON"),
                                 self.atom("CARDINAL"), 32, 0, data, len(cardinals))
        self.lib.XFlush(self.dpy)


def format32_values(raw: bytes) -> list[int]:
    """Format-32 property data as Xlib returns it: one C long per value. Xlib
    widens each 32-bit value by sign extension, so a pixel with alpha >= 0x80
    came back as 0xFFFFFFFF_xxxxxxxx, never compared equal to the stored icon,
    and was rewritten every 5 s (measured). Keep the low 32 bits."""
    n = len(raw) // ctypes.sizeof(ctypes.c_ulong)
    return [v & 0xFFFFFFFF for v in (ctypes.c_ulong * n).from_buffer_copy(raw)]


def class_matches(wm_class: bytes, wanted: str) -> bool:
    """WM_CLASS is "instance\\0class\\0"; the window class is the second field."""
    parts = wm_class.split(b"\0")
    return len(parts) >= 2 and parts[1] == wanted.encode()


def icon_needs_setting(current: list[int], wanted: list[int]) -> bool:
    """Compare the whole property: a browser icon that merely starts with a
    64x64 image is still the browser's icon. `current` is read with one value
    more than `wanted`, so a longer property also counts as different."""
    return current != wanted


def watch_icon(app: App, *, wait: float = 60.0, period: float = 5.0) -> int:
    """Give the app's window its real icon, and keep it while the window lives:
    the browser puts its own back each time the page changes its favicon."""
    # One watcher per app. A second launch is handed to the running browser,
    # which opens its window with this app's class; the first watcher already
    # sets the icon on every window of that class (measured: 4 launches, 4
    # windows, one watcher, every window iconed). A watcher that finds the
    # lock held keeps trying for `wait` seconds rather than leaving at once:
    # after a quick close-and-reopen the old watcher may still hold it, see no
    # window yet, and exit, and the new window would then have no watcher.
    lock_path = data_dir(app.app_id) / "watch.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_path.open("w")
    give_up = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() > give_up:
                return 0
            time.sleep(period)
    try:
        cardinals = read_window_icon(window_icon_path(app.app_id))
    except ValueError:
        return 1  # corrupt icon data; `install` again rewrites it
    x = _X11()
    deadline = time.monotonic() + wait
    seen: set[int] = set()
    while True:
        windows = [w for w in x.client_windows() if class_matches(x.wm_class(w), app.wm_class)]
        for window in windows:
            if icon_needs_setting(x.icon(window, len(cardinals) + 1), cardinals):
                x.set_icon(window, cardinals)
            seen.add(window)
        if not windows and (seen or time.monotonic() > deadline):
            return 0
        time.sleep(period)


# ── command line ─────────────────────────────────────────────────────────────


def run(app: App) -> None:
    """Start the icon watcher detached, then become the browser."""
    argv = browser_argv(app)
    if not shutil.which(app.browser):
        raise ConfigError(f"{config_path(app.app_id)}: `browser` {app.browser!r} is not on PATH")
    app.profile.mkdir(parents=True, exist_ok=True)
    if window_icon_path(app.app_id).is_file() and os.environ.get("DISPLAY"):
        # Through a shell that backgrounds it and exits at once (waited for
        # here), so the watcher is adopted by init: a direct child would stay a
        # zombie of the browser this process becomes, which never waits for it.
        subprocess.run(
            watcher_argv(Path(__file__).resolve(), app.app_id),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, check=False,
        )
    os.execvp(argv[0], argv)


def watcher_argv(script: Path, app_id: str) -> list[str]:
    return ["sh", "-c", '"$@" &', "sh",
            sys.executable, "-I", str(script), "_watch-icon", app_id]


def main(argv: list[str]) -> int:
    if argv in (["--help"], ["-h"], ["help"]):
        print(USAGE)
        return 0
    if len(argv) != 2 or argv[0] not in {*COMMANDS, "_watch-icon"}:
        print(USAGE, file=sys.stderr)
        return 2
    command, app_id = argv
    try:
        if command == "uninstall":
            for path in uninstall(check_app_id(app_id)):
                print(f"removed {path}")
            return 0
        app = load_app(app_id)
        if command == "install":
            for path in install(app, Path(__file__).resolve()):
                print(f"wrote {path}")
            print(f"menu entry: {app.title} (window class {app.wm_class})")
        elif command == "argv":  # what `run` would execute, for checking a config
            print(shlex.join(browser_argv(app)))
        elif command == "_watch-icon":
            return watch_icon(app)
        else:
            run(app)
    except ConfigError as exc:
        print(f"webapp_launch: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode(errors="replace").strip().splitlines()
        print(f"webapp_launch: {shlex.join(map(str, exc.cmd))} failed with exit "
              f"{exc.returncode}" + (f": {detail[-1]}" if detail else ""), file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"webapp_launch: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
