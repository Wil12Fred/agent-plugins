# `webapp_launch.py`

Open a web page as an application of the desktop rather than as a browser tab:
its own menu entry, its own icon in the task list and the window switcher, its
own browser profile and, if wanted, its own user agent. The reasoning is in
`SKILL.md` §6; this is the tool's reference.

Needs: Python 3.11+, a Chromium-family browser (it uses `--app`, `--class`,
`--user-data-dir`, `--user-agent`), an X11 session for the window icon, and
ImageMagick's `magick` for `install`.

## Configure

One file per app, `$XDG_CONFIG_HOME/webapp-launch/<id>.toml` (`<id>`: lowercase
letters, digits, `-`):

```toml
title      = "Example TV"                 # required
url        = "https://example.com/tv"     # required, http(s) only
browser    = "<command on PATH>"          # required, no default; a path must be absolute or ~
icon       = "~/Pictures/example.png"     # required for install
user_agent = "Mozilla/5.0 (...)"          # optional
fullscreen = true                         # optional: --start-fullscreen
keep_active = true                        # optional: do not throttle a covered window
categories = ["AudioVideo", "Video"]      # optional: where the menu files it
profile    = "~/.config/<dir>"            # optional: absolute or ~, used by this app only
extra_args = []                           # optional: more browser flags
```

A missing required key stops the script with that key and the file named. There
is no default browser and no default page. `profile` and `icon` must be absolute
(or start with `~`): a relative path would follow the working directory, so the
menu and a terminal would open different profiles. `title` must be one line.
An unknown key is refused, so a misspelt one (`user-agent`) is not silently
ignored. `webapp_launch.py --help` lists the keys.

`profile` must belong to this app alone. Pointing it at a profile an ordinary
browser window also uses hands every launch to that browser process, which
drops this app's window class and user agent.

## Use

```bash
webapp_launch.py install <id>     # icons, window-icon data, menu entry
webapp_launch.py run <id>         # what the menu entry runs
webapp_launch.py argv <id>        # print the browser command, run nothing
webapp_launch.py uninstall <id>   # remove what install wrote; the profile stays
```

An SVG icon is rasterised at 384 dpi on a transparent background before scaling.
A file with several sizes (a favicon file) is read at its widest frame. After
`install` and `uninstall`, the icon cache and desktop database are refreshed when
`gtk-update-icon-cache` and `update-desktop-database` are on PATH.

Exit codes: `0` done, `1` a step failed (the message names it), `2` configuration
or usage.

## What it writes

| Path | What |
|---|---|
| `~/.local/share/applications/webapp-<id>.desktop` | the menu entry; `StartupWMClass=webapp-<id>` |
| `~/.local/share/icons/hicolor/<n>x<n>/apps/webapp-<id>.png` | the icon, 32 to 256 px |
| `~/.local/share/webapp-launch/<id>/window-icon` | the icon as `_NET_WM_ICON` values (64 and 32 px) |
| `~/.local/share/webapp-launch/<id>/profile/` | the browser profile, unless `profile` is set |
| `~/.local/share/webapp-launch/<id>/watch.lock` | held by the running icon watcher |
| `~/.local/share/webapp-launch/webapp_launch.py` | a copy of this script; every entry's `Exec` points here |

`uninstall` never deletes the profile: it holds the sign-in. It removes the lock and
the app's data directory when nothing else is in it, and leaves the script copy,
since other apps may use it.

The copy exists because `install` may run from a directory that is later replaced
(an installed plugin lives in a versioned cache that an update deletes). Run
`install` again after updating the script to refresh the copy.

`install` writes every file beside its target first and moves them into place only
when all steps succeed. If ImageMagick or writing a file fails, it prints the failing
step, exits 1, and an earlier install of the same app is left as it was. Each final
move is atomic but the set is not: a target that cannot be replaced (read-only) can
leave some files new and some old; running `install` again repairs it.

## How it works

- **`run`** starts the watcher through a shell that backgrounds it and exits, so
  init adopts it (a direct child would be a zombie of the browser), then replaces
  itself with the browser. The
  browser gets its own profile and `--class=webapp-<id>`. A second launch on a
  profile that is already running is handed to that process and loses its flags,
  so a profile shared with an ordinary browser window breaks both the class and
  the user agent.
- **The watcher** finds the window whose `WM_CLASS` class is `webapp-<id>` and
  sets `_NET_WM_ICON` from the stored data whenever the property differs from it
  (compared whole, not by size), every 5 s while the window lives,
  because the browser puts its 16x16 favicon back when the page changes it. It
  exits when the window closes, or after 60 s if none appeared. Only one watcher
  works per app (a lock in its data directory), however often the entry is clicked.
  A watcher that finds the lock taken waits up to 60 s for it, so a quick close and
  reopen still gets its icon; it then exits like any other.
- **Values read back from X are masked to 32 bits.** On a 64-bit system Xlib
  sign-extends them; unmasked, the watcher saw its own icon as different and
  rewrote it every 5 s. It writes the
  property through Xlib with `ctypes`: `xprop -set` stops at 64 values.

## Not covered

- Wayland-native windows: there is no `_NET_WM_ICON` to set.
- Pinning to a panel is the panel's job; the matching `StartupWMClass` is what
  lets a pinned launcher and the running window be the same icon.
