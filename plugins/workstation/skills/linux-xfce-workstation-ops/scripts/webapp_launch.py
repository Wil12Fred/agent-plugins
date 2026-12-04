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
    browser    = "chromium"                         # required: command on PATH
    icon       = "~/Pictures/example.png"           # required for `install`
    user_agent = "Mozilla/5.0 (...)"                # optional
    fullscreen = true                               # optional, default false
    keep_active = true                              # optional, default false
    categories = ["AudioVideo", "Video"]            # optional
    profile    = "~/.config/example-profile"        # optional
    extra_args = []                                 # optional

Commands::

    webapp_launch.py install <id>     icons + menu entry for <id>
    webapp_launch.py run <id>         open it (what the menu entry runs)
    webapp_launch.py uninstall <id>   remove what `install` wrote (not the profile)

Nothing has a default that names something: no browser, no URL. A missing key
stops the script with the key and the file that fix it. Stdlib only; the window
icon is written through Xlib with ctypes, because ``xprop -set`` truncates a
list property to 64 elements and an icon is thousands.
"""

from __future__ import annotations

import ctypes
import ctypes.util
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
    return Path(value) if value else Path.home() / fallback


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
    if not APP_ID.match(app_id):
        raise ConfigError(
            f"invalid app id {app_id!r}: use lowercase letters, digits and '-' "
            "(it names files and the window class)"
        )
    return app_id


def _path(value: str) -> Path:
    return Path(os.path.expanduser(value))


def parse_config(app_id: str, raw: dict[str, object], source: Path) -> App:
    """Build an App, refusing a missing required key rather than guessing one."""

    def required(key: str) -> str:
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{source}: set `{key}` (a non-empty string)")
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

    url = required("url")
    if not url.startswith(("https://", "http://")):
        raise ConfigError(f"{source}: `url` must start with https:// or http://")
    categories = optional_list("categories")
    for category in categories:
        if not DESKTOP_CATEGORY.match(category):
            raise ConfigError(f"{source}: category {category!r} is not a desktop category name")
    icon = optional_str("icon")
    profile = optional_str("profile")
    return App(
        app_id=app_id,
        title=required("title"),
        url=url,
        browser=required("browser"),
        profile=_path(profile) if profile else data_dir(app_id) / "profile",
        icon=_path(icon) if icon else None,
        user_agent=optional_str("user_agent"),
        fullscreen=optional_bool("fullscreen"),
        keep_active=optional_bool("keep_active"),
        categories=categories,
        extra_args=optional_list("extra_args"),
    )


def load_app(app_id: str) -> App:
    path = config_path(check_app_id(app_id))
    if not path.is_file():
        raise ConfigError(f"no configuration for {app_id!r}: create {path} (see --help)")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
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
    """Quote one Exec argument per the Desktop Entry spec."""
    if re.fullmatch(r"[A-Za-z0-9_./=:+-]+", arg):
        return arg
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`")
    escaped = escaped.replace("$", "\\$").replace("%", "%%")
    return f'"{escaped}"'


def desktop_entry(app: App, script: Path) -> str:
    """A menu entry the browser does not own, so its updates never rewrite it.
    StartupWMClass is what lets the task list match the window to this entry."""
    exec_line = " ".join(_desktop_escape(a) for a in (str(script), "run", app.app_id))
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={app.title}",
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
        raise ConfigError("`install` needs ImageMagick's `magick` on PATH to scale the icon")
    return found


def install(app: App, script: Path) -> list[Path]:
    if app.icon is None:
        raise ConfigError(f"{config_path(app.app_id)}: set `icon` (a PNG or SVG) to install")
    if not app.icon.is_file():
        raise ConfigError(f"{config_path(app.app_id)}: `icon` {app.icon} does not exist")
    magick = _magick()
    written: list[Path] = []
    for size in ICON_SIZES:
        target = icon_path(app.app_id, size)
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [magick, str(app.icon), "-background", "none", "-resize", f"{size}x{size}",
             "-gravity", "center", "-extent", f"{size}x{size}", f"PNG32:{target}"],
            check=True,
        )
        written.append(target)
    cardinals: list[int] = []
    for size in WINDOW_ICON_SIZES:
        raw = subprocess.run(
            [magick, str(icon_path(app.app_id, size)), "-depth", "8", "rgba:-"],
            check=True, capture_output=True,
        ).stdout
        cardinals.extend(rgba_to_cardinals(raw, size))
    data = window_icon_path(app.app_id)
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text(",".join(map(str, cardinals)), encoding="ascii")
    written.append(data)
    entry = desktop_path(app.app_id)
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(desktop_entry(app, script), encoding="utf-8")
    entry.chmod(0o755)
    written.append(entry)
    return written


def uninstall(app_id: str) -> list[Path]:
    removed = []
    for path in (desktop_path(app_id), window_icon_path(app_id),
                 *(icon_path(app_id, s) for s in ICON_SIZES)):
        if path.exists():
            path.unlink()
            removed.append(path)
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
        n = len(raw) // ctypes.sizeof(ctypes.c_ulong)
        return list((ctypes.c_ulong * n).from_buffer_copy(raw))

    def client_windows(self) -> list[int]:
        return self._longs(self.root, "_NET_CLIENT_LIST", 4096)

    def wm_class(self, window: int) -> bytes:
        return self._get(window, "WM_CLASS", 256)[1]

    def icon_width(self, window: int) -> int | None:
        head = self._longs(window, "_NET_WM_ICON", 1)
        return head[0] if head else None

    def set_icon(self, window: int, cardinals: list[int]) -> None:
        data = (ctypes.c_ulong * len(cardinals))(*cardinals)
        self.lib.XChangeProperty(self.dpy, window, self.atom("_NET_WM_ICON"),
                                 self.atom("CARDINAL"), 32, 0, data, len(cardinals))
        self.lib.XFlush(self.dpy)


def class_matches(wm_class: bytes, wanted: str) -> bool:
    """WM_CLASS is "instance\\0class\\0"; the window class is the second field."""
    parts = wm_class.split(b"\0")
    return len(parts) >= 2 and parts[1] == wanted.encode()


def watch_icon(app: App, *, wait: float = 60.0, period: float = 5.0) -> int:
    """Give the app's window its real icon, and keep it while the window lives:
    the browser puts its own back each time the page changes its favicon."""
    cardinals = read_window_icon(window_icon_path(app.app_id))
    x = _X11()
    deadline = time.monotonic() + wait
    seen: set[int] = set()
    while True:
        windows = [w for w in x.client_windows() if class_matches(x.wm_class(w), app.wm_class)]
        for window in windows:
            if x.icon_width(window) != cardinals[0]:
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
        subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve()), "_watch-icon", app.app_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    os.execvp(argv[0], argv)


USAGE = (__doc__ or "").split("Commands::", 1)[1].split("Nothing has", 1)[0].rstrip()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in {"install", "run", "uninstall", "_watch-icon", "argv"}:
        print("usage:" + USAGE, file=sys.stderr)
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
