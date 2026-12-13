# device-watch

The physical device an agent needs — the owner's phone, not an emulator — as four verbs: is it
ready, ask its owner for it, watch it, and take a screenshot of **one** app only. Needs nothing
from this repository but `opscore`. Design and decisions: [the spec](../../specs/device-watch).

```bash
device-watch status                              # what is true now; changes nothing
device-watch need adb    --reason "install build 7"
device-watch need screen --reason "look at the settings screen"
device-watch watch                               # one line per change, for a monitor
device-watch shot out.png --package org.example.app
device-watch config show | example
```

`--json` and `--quiet` go before the subcommand. `status`, `need` and `shot` then print one
envelope; `watch` prints JSON Lines (below).

## The watchers

Each one: what it detects, how, when it pushes. Every adb command below is read-only on the
device. `S` is the chosen serial; every call has a timeout (`adb_timeout_seconds`, 5 s), because
adb waits forever on a stale wireless connection.

`shot` needs **Android 11 or later**: it reads the `* Task{… #id … visible=… mode=…}` headers of
`dumpsys activity activities`. Android 10 prints `TaskRecord{…}` and `Stack #` lines instead, so
there `shot` finds no task headers and always refuses (it never captures blind).

### The probe — shared by all four

**Detects:** connected over adb, wireless debugging on, screen on, unlocked; and whether a push
can reach the owner.

| Fact | Command | Read as |
|---|---|---|
| which device | `adb devices` | the first serial in state `device` that matches `serial` (a glob); `emulator-*` skipped unless `emulators` |
| reconnect | `adb mdns services`, then `adb connect HOST:PORT` | only when nothing matched and `mdns_connect`: the first `_adb-tls-connect._tcp` service whose name matches `serial`. Wireless debugging changes port each time it is switched on; this finds the new one |
| connected | `adb -s S get-state` | exit 0 |
| wireless debugging | `adb -s S shell settings get global adb_wifi_enabled` | `1` |
| screen on | `adb -s S shell dumpsys power` | contains `mWakefulness=Awake` |
| unlocked | `adb -s S shell dumpsys window` | locked if any of `mDreamingLockscreen`, `mShowingLockscreen`, `isStatusBarKeyguard`, `isKeyguardShowing`, `KeyguardServiceDelegate … showing` is `true`; unlocked only if none is `true` and at least one is `false`; otherwise unknown |
| notifier | `kdeconnect-cli -a --id-only` | the configured id is listed (or exactly one is, with none configured); a `command` notifier cannot tell, and says so |

A command that fails or times out is **unknown** (`null`), never `false` and never `true`: a
failed lock check must not read as "unlocked". So is a dump in a format none of the markers
match: "unlocked" needs a positive signal. Unknown does not satisfy `need screen`.

### `status` — once

Prints the probe and exits 0. Needs no notifier: an unset one is reported as "none configured".

```
adb: 192.0.2.10:40001, wireless debugging on, screen off, locked
notifier: kdeconnect, reachable
```

The notifier line is `notifier: <kind>, reachable` / `not reachable`, `notifier: command
(reachability unknown)`, `notifier: none (pushes are not sent)`, or `notifier: not configured`.

`--json`: `{"connected", "serial", "wireless_debugging", "screen_on", "unlocked", "notifier",
"notifier_kind"}` in the envelope's `data`, booleans or `null`, and the kind as text.

### `need adb|screen --reason TEXT` — ask, then wait

- **adb** is met when the device is connected; **screen** when it is also on and unlocked.
- **Met already:** prints the probe, exits 0. **Nothing is pushed.**
- **Not met:** pushes once — `<prefix> needs wireless debugging: <reason>`, or
  `… needs the screen unlocked: …`, or `… needs wireless debugging and the screen unlocked: …`
  — then probes every `poll_seconds` (3), printing a line at each change, and `ready` when met.
- **Reminds** with the same text plus ` (reminder)` every `remind_seconds` (600).
- **Gives up** after `timeout_seconds` (3600): exit 8.
- A push that fails (the notifier unreachable, its program missing) is a warning on stderr; the
  wait goes on.
- `--dry-run` or `dry_run = true` prints `[dry run] would push: …` and pushes nothing.

The notifier must be set: unset, `need` exits 2 naming `DEVICE_WATCH_NOTIFIER`, even when the
device is ready — a missing setting should not hide until the day it matters.

### `watch` — a monitor

Probes every `poll_seconds` and prints the state **at once and then only when it changes**:

```
14:02:11 adb: 192.0.2.10:40001, wireless debugging on, screen on, unlocked; notifier: kdeconnect, reachable
14:05:47 adb: 192.0.2.10:40001, wireless debugging on, screen off, locked; notifier: kdeconnect, reachable
14:31:02 adb: not connected (wireless debugging off or device away); notifier: kdeconnect, reachable
```

With `--json`, one JSON object per line (JSON Lines, no envelope — a stream that never ends
cannot carry one): the `status` fields plus `time`. `--count N` stops after N lines. It never
pushes, and it **never reads which app is in front**: that is the owner's business.

### `shot FILE --package P` — one app, nothing else

1. No package (`--package` or `shot_package`): **refused**, exit 5, before the device is asked
   anything.
2. Screen not on and unlocked: exit 4.
3. `adb -s S shell dumpsys activity activities`, which must show P **alone on the display**
   (`screencap` takes the whole display, so a second app would be captured too):
   - exactly one resumed activity record (`topResumedActivity`, `ResumedActivity`,
     `mResumedActivity`), of package P; split screen resumes two;
   - its own task — the `* Task{… #<id> … visible=… mode=…}` header whose id is the record's
     `t<id>` — says `mode=fullscreen`;
   - no other task header says `visible=true`, or leaves `visible=` out (a freeform or
     multi-window task, a translucent app over P); the root task around P's task is allowed;
   - no task is `mode=pinned` at all: a picture-in-picture window is *paused*, not resumed,
     so only its task header shows it.

   Otherwise **refused**, exit 5; nothing is captured. No task headers at all is a refusal
   too: nothing could be checked.
4. `adb -s S exec-out screencap -p`.
5. The foreground is read **again**. If P left the front during the capture the bytes are
   discarded, exit 5.
6. Only then is FILE written (through a temporary file in the same directory, then renamed).

The refusals never say which app *was* in front.

**Not guarded:** what Android draws over a fullscreen app without resuming another activity —
a heads-up notification, the notification shade, a system dialog, another app's overlay
(chat heads, a floating window drawn with the overlay permission), the keyboard's suggestions.
Any of these is in the capture. Ask for the screenshot at a quiet moment, and look at the file
before sharing it.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done; for `need`, ready |
| 2 | configuration or usage: a program not found, the notifier unset, a bad value, a missing `--reason` |
| 4 | `shot`: the screen is off or locked, or the device is away |
| 5 | `shot` refused: no package (checked first, before adb is located), another app in front before or after, another visible or pinned task |
| 6 | `shot`: the capture returned no image |
| 8 | `need` gave up |

## Configuration

Option → environment → `$XDG_CONFIG_HOME/device-watch/config.toml` (or the file in
`DEVICE_WATCH_CONFIG`) → default. Every variable is `DEVICE_WATCH_` + the key in capitals.
`device-watch config example` prints a commented file.

| Key | Default | |
|---|---|---|
| `device` | `android` | the device backend |
| `adb` | `adb` | the program, on PATH or a path |
| `serial` | unset | a glob over adb serials and mDNS names; unset: the first non-emulator device |
| `emulators` | `false` | accept an emulator |
| `mdns_connect` | `true` | `adb connect` an advertised wireless-debugging endpoint when none is listed |
| `notifier` | unset | `kdeconnect`, `command` or `none`; unset: `need` refuses |
| `kdeconnect` | `kdeconnect-cli` | the program |
| `kde_device` | unset | the device id (`kdeconnect-cli -a`); unset: the one reachable device, several refused |
| `notify_command` | unset | for `command`: a shell command, the message as `$1` |
| `prefix` | `device-watch` | first words of every push |
| `ready_message` | unset | an instruction `watch` prints (`action` in `--json`) each time the device becomes ready |
| `poll_seconds`, `remind_seconds`, `timeout_seconds` | `3`, `600`, `3600` | |
| `adb_timeout_seconds`, `shot_timeout_seconds` | `5`, `15` | |
| `shot_package` | unset | the only app `shot` may capture |
| `dry_run` | `false` | print pushes instead of sending them |

`notify_command` examples — the message is always `$1`, never spliced into the command, so a
quote in a reason cannot change what runs:

```toml
notifier = "command"
notify_command = 'curl -fsS -d "$1" https://ntfy.example.com/my-topic'
# notify_command = 'notify-send device-watch "$1"'
```

## From an agent session

1. **A monitor on `device-watch watch`** for the whole session (in Claude Code, the Monitor
   tool on that command). Each line is a change — connected, wireless debugging, screen, lock —
   so the session learns the device came back without polling.
2. **`device-watch need adb --reason "install <what>"`** before an install over wireless adb.
   It returns at once when the device is there, so it costs nothing to call every time.
3. **`device-watch need screen --reason "<what to look at>"`** before asking the owner to look
   at the device, or before a `shot`. The reason is what the owner reads on the phone: say what
   and why in one short line.
4. **`device-watch shot FILE --package <the app>`** is the only screenshot. Never `screencap`,
   `uiautomator dump`, `input` or `am start` on someone's own phone without asking them first:
   a UI dump once captured a private chat.
5. Run long waits in the background: `need` blocks up to `timeout_seconds`.

A project keeps its own device values (adb path, device id, its app's package) out of its
repository and maps them to these variables in a small wrapper, run with
`uv run --project <checkout>/apps/device-watch device-watch …`.

## Another device or notifier

`device_watch.ports` declares `Device` (`probe`, `foreground`, `screenshot`, `asks`) and
`Notifier` (`reachable`, `send`) as protocols. A class with those methods is a backend; the
watchers in `device_watch.watchers` know neither adb nor KDE Connect.
