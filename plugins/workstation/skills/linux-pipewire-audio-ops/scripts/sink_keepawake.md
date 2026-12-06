# `sink_keepawake.py`

A user service that keeps the screen on while sound plays through **one chosen
output**. It is meant not to stop the session from locking: the call it makes
does not block the lock. A clean measurement of that is still pending (see
`SKILL.md` §6). It exists for monitors with
built-in speakers: when the screen sleeps, the monitor mutes its speakers, and
the music stops. Why Plasma lets that happen is in `SKILL.md` §6. This file is
the tool's own reference.

## Verified against

Measured on 2026-12-05. While the watched output played, the inhibition was
listed in `ActiveInhibitions`. It was gone within 2 s of the process being
killed.

| Component | Version |
|---|---|
| OS | Arch Linux, kernel 6.18.65-1-lts |
| Desktop | KDE Plasma 6.8.3 (PowerDevil 6.8.3, kscreenlocker 6.8.3), Wayland |
| Sound | PipeWire 1.6.12, WirePlumber 0.5.19 (`pactl` from pipewire-pulse) |
| Tools | Python 3.14.10 (stdlib only), systemd `--user` |

It is KDE-only: it talks to PowerDevil's own D-Bus interface.

## What it does

1. **Polls one sink.** Every `KEEPAWAKE_INTERVAL` seconds it reads that sink's
   state from `pactl list sinks short`. The name must match exactly, so a
   sibling sink with a longer name is never read by mistake.
2. **Waits for real playback.** It inhibits only after the sink has been
   `RUNNING` without a break for `KEEPAWAKE_MIN_SECONDS`, so a notification
   sound does not hold the screen on. Any other state resets the wait.
3. **Holds a screen-only inhibition.** It calls
   `org.kde.Solid.PowerManagement.PolicyAgent.AddInhibition(4, …)`. Type 4 is
   *ChangeScreenSettings*, which stops dimming and turning the screen off.
4. **Releases by disconnecting.** PowerDevil drops an inhibition when the
   connection that asked for it goes away. So pausing, switching to another
   output, stopping the service or the script crashing all release it.

The inhibition shows in the Power applet under the name `sink-keepawake`.

## Verified state

```yaml
verified_at: 2026-12-05          # measured on the author's machine, not edited
script: { commit: "a71efac" }   # sink_keepawake.py as measured; later commits are review fixes
measured:
  - claim: the inhibition is listed in ActiveInhibitions while the sink plays
    result: listed as "sink-keepawake", policy "idle", mode "block"
  - claim: killing the process releases it
    result: gone within 2 s
  - claim: kde-inhibit --screenSaver goes through org.freedesktop.ScreenSaver.Inhibit
    result: bus trace shows ScreenSaver.Inhibit, then the locker's AddInhibition(4)
not_measured:
  - the session still locks while the inhibition is held
  - reacquiring after a real PowerDevil restart (fake bus only)
components: { plasma: "6.8.3", powerdevil: "6.8.3", pipewire: "1.6.12", wireplumber: "0.5.19" }
```

## Why not `kde-inhibit --screenSaver`

A trace of the session bus while `kde-inhibit --screenSaver` ran showed what
it does. It calls `org.freedesktop.ScreenSaver.Inhibit`. The screen locker then
honours that itself **and** forwards `AddInhibition(4)` to PowerDevil. The first
part blocks locking. A session left alone with music playing would then stay
unlocked. Calling PowerDevil directly takes only the half that is wanted.

`kde-inhibit --power` is no substitute either: it asks only that the machine not
suspend.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `KEEPAWAKE_SINK` | none: **refuses to start** | sink name, as `pactl list sinks short` prints it |
| `KEEPAWAKE_INTERVAL` | 5 | seconds between polls |
| `KEEPAWAKE_MIN_SECONDS` | 5 | continuous playback needed before inhibiting |

A missing env file reaches the script, whose refusal names `KEEPAWAKE_SINK`.
A configuration error exits with status 2, and the unit's
`RestartPreventExitStatus=2` leaves it failed rather than restarting it in a
loop. A `pactl` that hangs or is missing counts as "not playing" for that poll.

There is no default sink. With none set, the service would watch nothing, and
that would look exactly like "nothing is playing".

## Install

```bash
cd plugins/workstation/skills/linux-pipewire-audio-ops/scripts
ln -sfn "$PWD/sink_keepawake.py" ~/.local/bin/sink-keepawake
ln -sfn "$PWD/sink-keepawake.service" ~/.config/systemd/user/sink-keepawake.service
pactl list sinks short                       # pick the monitor's sink
echo 'KEEPAWAKE_SINK=<sink name>' > ~/.config/sink-keepawake.env
systemctl --user daemon-reload
systemctl --user enable --now sink-keepawake.service
```

## Check it

```bash
journalctl --user -u sink-keepawake -f        # "holding screen on" / "released"
busctl --user get-property org.kde.Solid.PowerManagement \
  /org/kde/Solid/PowerManagement/PolicyAgent \
  org.kde.Solid.PowerManagement.PolicyAgent ActiveInhibitions
```

PowerDevil applies an inhibition a few seconds after it is requested. A query
made right after starting the service can show nothing yet and still be fine.

## Limits

- **A PowerDevil restart drops the inhibition.** While holding, every poll
  compares PowerDevil's unique bus name with the one seen at acquire, and takes
  the inhibition again when it changed. So the gap is at most one interval.
- **It follows one sink, not the default.** If the speakers move to another
  output, set `KEEPAWAKE_SINK` again.
- **Polling, not events.** The state is sampled once per poll, so the minimum
  wait is rounded up to whole intervals. Up to
  `INTERVAL + ceil(MIN_SECONDS / INTERVAL) × INTERVAL` can pass between playback
  starting and the screen being held: 10 s with the defaults, plus the time
  each poll's `pactl` call takes (normally milliseconds, at most its 10 s timeout). That is far below
  any screen-off timeout.
