---
name: linux-monitor-wake-edid
description: >
  Use when windows come back small after this Arch/KDE machine wakes from sleep or its screen
  turns on again: an editor's terminal panel lost its height, the desktop was 640x480 for some
  seconds, or the kernel logs `EDID has corrupt header`. Shows how to prove the monitor answered
  with a corrupt EDID, which fixes act too late, and a root service that keeps the last good
  EDID (`scripts/edid_last_good.py`). Do not use when the cable moved between GPUs
  (`linux-gpu-output-switch`), when the screen will not turn off or the music stops with it
  (`linux-pipewire-audio-ops` §6), or for a monitor that stays at "no signal".
---

# A monitor that wakes up with a corrupt EDID

## Overview

Windows that shrink after sleep look like a fault of the editor or the desktop.
Here both only obeyed:

| Step | Who | What happens |
|---|---|---|
| 1 | Monitor or cable | announces itself before it is ready and answers with a corrupt EDID |
| 2 | Kernel | rejects it (`EDID has corrupt header`) and offers only its 640x480 fail-safe |
| 3 | KWin | applies 640x480 and resizes the windows |
| 4 | The application | shrinks its panels, and does not grow them back |

The monitor recovers by itself 1 to 12 seconds later, so by the time anyone
looks, every tool reports the right resolution. Only the logs show step 1.

## 1. Prove it before changing anything

```bash
journalctl -b -o short-precise | grep -E \
  'PM: suspend (entry|exit)|EDID has corrupt|Could not find edid|prop_hotplug: +1'
```

It is this fault when `EDID has corrupt header` (kernel) and `Could not find edid
for connector` (KWin) follow a `suspend exit`. If neither appears, stop: this is
another problem.

To see the sizes KWin really applied, load a script that only logs. It is gone
at logout:

```bash
cat > /tmp/watch-windows.js <<'J'
function hook(w) {
  w.frameGeometryChanged.connect(() => console.info("WATCH", w.resourceClass,
    w.frameGeometry.width + "x" + w.frameGeometry.height, w.output ? w.output.name : "-"));
}
workspace.windowList().forEach(hook);
workspace.windowAdded.connect(hook);
J
id=$(qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.loadScript /tmp/watch-windows.js watch)
qdbus6 org.kde.KWin /Scripting/Script$id org.kde.kwin.Script.run
journalctl --user -f | grep WATCH
# when done
qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.unloadScript watch
```

**One good wake-up proves nothing.** The fault is intermittent. Moving the
monitor to another power outlet was followed by one clean wake-up, and the next
one failed again. Count at least three in a row, and compare with how often it
failed before.

Short sleeps fail more: a machine woken after 10 seconds catches the monitor
still going to sleep. That makes them a good test and a bad estimate of daily use.

## 2. What does not fix it

| Tried | Why not |
|---|---|
| Maximizing the window | it comes back maximized, but its panels do not recover |
| Changing the dim, lock or screen-off times | the monitor is reconnected either way |
| Turning the signal off and on 3 s after waking | the 640x480 was applied within 1 s; nothing that retries can undo it. It is also suspected of upsetting the monitor's audio |
| `echo detect > /sys/class/drm/<connector>/status` | useful only when the output **stays** at 640x480 |
| A kernel option to wait longer | none was found: the EDID read is retried up to 4 times with no pause |

## 3. The workaround: keep the last good EDID

The kernel accepts an EDID override per output in debugfs, and then does not
depend on what the monitor answers. `scripts/edid_last_good.py` fills it with the
monitor's own EDID, only after checking its header, length and checksums. It goes
on asking the monitor directly, so a different monitor replaces the copy.

Installation, limits and what was measured: [`scripts/edid_last_good.md`](scripts/edid_last_good.md).

The alternative is a fixed file: `drm.edid_firmware=<connector>:edid/<file>.bin`
on the kernel command line, with the file also in the initramfs
([Arch Wiki](https://wiki.archlinux.org/title/Kernel_mode_setting#Forcing_modes_and_EDID)).
It also covers boot, but it names one connector and one monitor, and has to be
edited when either changes. It was not tried here.

It is a workaround. The fault is in the monitor or the cable: the same monitor
had also fallen to 640x480 after sleep on the other GPU, with another driver.
Still worth trying, one at a time: another cable, and a "DisplayPort deep sleep"
option in the monitor's own menu, if it has one.

## 4. Open questions

- **The monitor's sound can be wrong after waking, and this does not fix it.** It
  was heard with the override in place and no retry running. The PC's side
  measured clean: 48 kHz, no dropouts, a valid ELD. The cause is not known.
- **Why it became frequent is not known.** Wake-ups with a corrupt EDID went from
  1 in 45 to 4 in 14 from one day to the next, with no package or connector change.

## Safety rules

- Try it first as a transient unit (`systemd-run`): a reboot undoes it.
- Never write an EDID that failed its checks, nor one taken from another model.
- Install the service from a copy owned by root. A root service that runs a file
  your user can edit gives root to anything that runs as your user.

## References / related

- `linux-gpu-output-switch` — the display cable moved to another GPU.
- `linux-pipewire-audio-ops` §6 — the screen will not turn off, or the music stops when it does.
- [KDE bug 530069](https://bugs.kde.org/show_bug.cgi?id=530069) — an output that stays at
  640x480 after waking; closed as a matter for the kernel driver.
- [KDE Discuss 51450](https://discuss.kde.org/t/51450) — the same kernel message and
  resolution with another monitor; a firmware update did not help there.

