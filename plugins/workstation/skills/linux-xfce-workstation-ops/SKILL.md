---
name: linux-xfce-workstation-ops
description: Use for operational issues on an Arch Linux machine running XFCE with LightDM — converting an Arch derivative (EndeavourOS and similar) to plain Arch in place, replacing dracut with mkinitcpio under systemd-boot without losing a bootable entry, a keyring that asks for a password after autologin, two terminal entries in the menu, finding what the derivative left behind (labels, keys, skeleton files, orphans), and opening a web page as its own application (menu entry, task-list and window-switcher icon, own profile and user agent) with `scripts/webapp_launch.py`, and shutting it down over SSH without a password while its desktop session is open (rebooting the same way is documented but unmeasured). Local-environment ops, not product/application code. Do not use for a KDE Plasma machine — Wi-Fi, webcams, KDE Wallet and kernel modules are `linux-workstation-ops`, sound is `linux-pipewire-audio-ops`.
---

# Arch + XFCE workstation operations

## Overview

Sibling of `linux-workstation-ops` for a machine whose desktop is XFCE rather than
KDE. Sections 1-3 come from one conversion done remotely over SSH, on a UEFI
machine whose EFI variables `bootctl` could not read. Treat a step as proven on
that shape of machine and check it on another.

## 1. Converting an Arch derivative to plain Arch

No reinstall: the derivative already uses the Arch repositories plus one of its own.

**Inventory before changing anything.**

- `pacman -Sl <derivative-repo> | grep installed` — what came from its repository.
- `pacman -Qm` — foreign packages. Some are leftovers of official packages renamed
  since: query the **synced** database before treating them as AUR.
- The boot chain: `bootctl list`, `/efi/loader`, `/etc/kernel`, and who owns the
  hooks in `/usr/share/libalpm/hooks`.

**Order that kept it bootable.**

1. Archive `/etc`, the ESP and `/var/lib/pacman/local`; test the archives.
2. Remove the derivative's repository from `pacman.conf`. Simulate the upgrade with
   a separate `--dbpath`, and read the Arch news since the last upgrade.
3. `archlinux-keyring` first, then the full upgrade **in the same run**. Over SSH,
   run it as a `systemd-run` unit with a log file so a dropped link cannot stop it.
4. Reboot on the **old** boot tooling. This proves the upgrade by itself.
5. Swap the initramfs tooling (section 2), reboot again.
6. Only then remove the derivative's keyring, mirrorlist and dracut.
7. Boot the LTS kernel once, then delete the dracut entries and the archives.

**Traps met on the way.**

| Trap | What it looked like |
|---|---|
| `HoldPkg` lists the boot package | `pacman -R --noconfirm` answers **no** and exits; a script with `set -e` stops silently. Read its log. |
| Package conflict | `--noconfirm` also answers **no**, so nothing is installed |
| Old kernel as a fallback | it is not one: the upgrade deletes its modules |
| Grep for a driver in the initramfs | absence may mean built in: check `modules.builtin`, and the real driver with `udevadm info -a` |
| `bootctl set-default` | no effect and no error without EFI variables; set `default` in `loader.conf` and read it back |
| `tee /dev/stderr` with output sent to a file | truncates the captured output; early lines vanish |

## 2. dracut to mkinitcpio, keeping systemd-boot

The derivative's `kernel-install-for-dracut` conflicts with `mkinitcpio`, so both
cannot coexist. Removing that package does **not** remove the boot entry it already
wrote on the ESP; that entry stays usable until the kernel it names is upgraded.

Unified kernel images need no entry files; systemd-boot finds them:

```bash
# /etc/mkinitcpio.d/linux.preset, and the same for linux-lts
ALL_kver="/boot/vmlinuz-linux"
PRESETS=("default")
default_uki="/efi/EFI/Linux/arch-linux.efi"
```

The command line comes from `/etc/kernel/cmdline`. Before rebooting, verify the
image itself: `.cmdline` and `.uname` with `objcopy -O binary --only-section`, the
root UUID against `blkid`, the modules with `lsinitcpio`. Enable
`systemd-boot-update.service`: the hook that updated the loader left with the
derivative's package. **Rebuilding the images after a test boot makes them untested
again** — boot once more before calling it done.

## 3. The keyring asks for a password after login

**Cause.** LightDM autologin has no password to hand to `pam_gnome_keyring`:

```
gkr-pam: no password is available for user
gkr-pam: couldn't unlock the login keyring.
```

**Fix.** Comment `autologin-user` in `/etc/lightdm/lightdm.conf`. The password typed
at the greeter then opens `login`; the journal says `unlocked login keyring`.

- The default keyring may be a different, separately encrypted one. If `login`
  holds an item named *Unlock password for: …*, that keyring opens on demand, so it
  reads as locked until an application asks for it. Locked is not broken.
- An SSH login by key never unlocks anything. Unlocking by hand over SSH proves the
  password is right, **not** that the login does it.
- Never delete a keyring to silence a prompt: its credentials go with it.
- GNOME Keyring here and KDE Wallet on a Plasma machine both serve
  `org.freedesktop.secrets`. Making both machines use one backend means migrating
  credentials, and does not synchronise anything.

## 4. "Xfce Terminal" and "Terminal Emulator" are not duplicates

`xfce4-terminal.desktop` (package `xfce4-terminal`) opens that terminal.
`xfce4-terminal-emulator.desktop` (package `xfce4-settings`) opens whichever terminal
is the default. Both ship with XFCE; leave them.

Real launcher litter: autostart entries whose `Exec` no longer exists.

## 5. Finding what the derivative left

- **Labels:** filesystem (`e2label`) and GPT partition name (`sfdisk --part-label`).
  Safe only when `fstab` and the kernel command line use UUIDs — check both first.
- **Identity:** `/etc/lsb-release`, `/usr/lib/os-release`, unowned `*-release` files.
- **Trust:** the derivative's keys in pacman's keyring (`pacman-key --delete`).
- **Skeleton:** `/etc/skel` settings pointing at its wallpaper.
- **Stale databases:** `/var/lib/pacman/sync/<repo>.db`.
- **Unmerged:** every `*.pacnew`; a derivative's `pacman.conf` may disable `CheckSpace`.
- **Orphans:** `pacman -Qdtq`, including build dependencies you added yourself.

Leave shell history, bookmarks and application logs alone: they are the user's data.

## 6. A web page as its own application

Goal: one menu entry that opens a page in its own window, with its own icon in the
task list and the window switcher, a user agent of your choosing, and nothing a
browser update can rewrite. [`scripts/webapp_launch.py`](scripts/webapp_launch.py)
does it from one TOML file per app; its reference is
[`scripts/webapp_launch.md`](scripts/webapp_launch.md).

What was measured on the way, with a Chromium-family browser on X11:

| Finding | What it looked like |
|---|---|
| A second launch on a running profile keeps nothing of its own flags | the new window kept the browser's generic `WM_CLASS`; `--class` and `--user-agent` of that launch were ignored. Give every app its **own** `--user-data-dir`. |
| `--class` sets the window class of an `--app` window | `WM_CLASS = "<host>__<path>", "<class>"`; a kiosk window keeps the browser's class |
| An `--app` window's icon is the 16x16 favicon | blurry in the window switcher; set `_NET_WM_ICON` yourself |
| `xprop -set` cannot set an icon | "Maximum number of elements reached (64). List truncated." An icon is thousands of values; write it through Xlib |
| A shortcut the browser makes itself is the browser's file | its `chrome-*.desktop` is rewritten on update; write your own entry under another name |
| `--load-extension` no longer loads an unpacked extension | measured headless only, on a branded build; do not design around it |

- `StartupWMClass` in the entry must equal the class passed to the browser, or the
  task list files the window under the browser's icon.
- Keep a page running when another window covers it with
  `--disable-backgrounding-occluded-windows`, `--disable-renderer-backgrounding`
  and `--disable-background-timer-throttling`. Minimising is not covered by
  these; it was not measured.
- A site that serves a TV layout to a TV's user agent and redirects everyone else
  decides in the page's script: `curl` with either agent gets the same `200`. Check
  the rendered page (`--headless=new --dump-dom`) instead.

## 7. Powering it off from another machine

Goal: shut the machine down over SSH, as the desktop user, with no password to
type. **Go straight to the last row of the table.** The first three are what was
tried first, and each one failed.

| Attempt over SSH | Result | Why |
|---|---|---|
| `sudo systemctl poweroff` | `sudo: a password is required` | no password can be typed in a non-interactive SSH command |
| `systemctl poweroff` | `Access denied … requires interactive authentication` | polkit lets an **active local** session power off; an SSH session is neither |
| `DISPLAY=:0 xfce4-session-logout --halt` | returned nothing, machine stayed up | not diagnosed; do not spend time on it |
| `dbus-send … org.xfce.Session.Manager.Shutdown boolean:true` | **powered off** | the session manager runs inside the active local session, so polkit allows it |

It only works while the user's XFCE session is open on the machine's own seat
(`who` shows a `tty7`/`:0` login). With no graphical session, the only route is
an interactive `ssh -t <host> sudo systemctl poweroff`, which asks for a password.

```bash
ssh <user>@<host> '
  export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus
  dbus-send --session --print-reply --dest=org.xfce.SessionManager \
    /org/xfce/SessionManager org.xfce.Session.Manager.Shutdown boolean:true'
```

- The boolean is `allow_save`: whether the session is saved for the next login.
  It does not force anything. `CanShutdown` answers `boolean true` when the call
  is allowed; ask it first if unsure.
- `Restart` takes the same argument and should reboot the same way. That was not
  measured.
- Confirm from outside, not from the reply. The reply only means the request
  was accepted. Wait about 30 s, then check that the host stops answering
  `ping` and port 22 is closed.

The measurements behind this section are in *Verified state* at the end.


Finding the machine first: when its address is not in `~/.ssh/config`, look for
local neighbours with port 22 open (`ip neigh`, then a TCP connect to `:22`) and
identify each with
`ssh -o BatchMode=yes <user>@<ip> 'grep PRETTY /etc/os-release; pgrep -a xfce4-session; who'`.
The entries in `known_hosts` can be stale: DHCP leases move.

## Verified state

```yaml
verified_at: 2026-12-05          # §7 only, measured once against one machine
doc: { commit: "ba9f607" }
measured:
  - claim: org.xfce.Session.Manager.Shutdown over SSH powers off with a session open
    result: host stopped answering ping and port 22 within 30 s
  - claim: sudo / systemctl poweroff / xfce4-session-logout over SSH do not
    result: password required / polkit "interactive authentication" / no effect
not_measured: [Restart, the same with no graphical session open]
components: { os: Arch Linux, desktop: XFCE, display_manager: LightDM }  # versions not recorded at the time
```
