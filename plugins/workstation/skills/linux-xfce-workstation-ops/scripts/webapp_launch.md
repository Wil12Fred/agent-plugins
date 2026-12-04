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
browser    = "<command on PATH>"          # required, no default
icon       = "~/Pictures/example.png"     # required for install
user_agent = "Mozilla/5.0 (...)"          # optional
fullscreen = true                         # optional: --start-fullscreen
keep_active = true                        # optional: do not throttle a covered window
categories = ["AudioVideo", "Video"]      # optional: where the menu files it
profile    = "~/.config/<dir>"            # optional: reuse an existing profile
extra_args = []                           # optional: more browser flags
```

A missing required key stops the script with that key and the file named. There
is no default browser and no default page.

## Use

```bash
webapp_launch.py install <id>     # icons, window-icon data, menu entry
webapp_launch.py run <id>         # what the menu entry runs
webapp_launch.py argv <id>        # print the browser command, run nothing
webapp_launch.py uninstall <id>   # remove what install wrote; the profile stays
```

## What it writes

| Path | What |
|---|---|
| `~/.local/share/applications/webapp-<id>.desktop` | the menu entry; `StartupWMClass=webapp-<id>` |
| `~/.local/share/icons/hicolor/<n>x<n>/apps/webapp-<id>.png` | the icon, 32 to 256 px |
| `~/.local/share/webapp-launch/<id>/window-icon` | the icon as `_NET_WM_ICON` values (64 and 32 px) |
| `~/.local/share/webapp-launch/<id>/profile/` | the browser profile, unless `profile` is set |

`uninstall` never deletes the profile: it holds the sign-in.

## How it works

- **`run`** starts a detached watcher, then replaces itself with the browser. The
  browser gets its own profile and `--class=webapp-<id>`. A second launch on a
  profile that is already running is handed to that process and loses its flags,
  so a profile shared with an ordinary browser window breaks both the class and
  the user agent.
- **The watcher** finds the window whose `WM_CLASS` class is `webapp-<id>` and
  sets `_NET_WM_ICON` from the stored data, every 5 s while the window lives,
  because the browser puts its 16x16 favicon back when the page changes it. It
  exits when the window closes, or after 60 s if none appeared. It writes the
  property through Xlib with `ctypes`: `xprop -set` stops at 64 values.

## Not covered

- Wayland-native windows: there is no `_NET_WM_ICON` to set.
- Pinning to a panel is the panel's job; the matching `StartupWMClass` is what
  lets a pinned launcher and the running window be the same icon.
