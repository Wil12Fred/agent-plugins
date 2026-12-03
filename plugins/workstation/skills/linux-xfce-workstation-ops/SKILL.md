---
name: linux-xfce-workstation-ops
description: Use for operational issues on an Arch Linux machine running XFCE with LightDM — converting an Arch derivative (EndeavourOS and similar) to plain Arch in place, replacing dracut with mkinitcpio under systemd-boot without losing a bootable entry, a keyring that asks for a password after autologin, two terminal entries in the menu, and finding what the derivative left behind (labels, keys, skeleton files, orphans). Local-environment ops, not product/application code. Do not use for a KDE Plasma machine — Wi-Fi, webcams, KDE Wallet and kernel modules are `linux-workstation-ops`, sound is `linux-pipewire-audio-ops`.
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
