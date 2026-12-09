# Watching a physical device an agent needs

Status: **implemented** in [`apps/device-watch`](../../apps/device-watch).

## The problem

An agent working on a mobile app sometimes needs the owner's **real** device: to install a
build over wireless adb, or to have the owner look at a screen. The device is usually not
ready — wireless debugging switches itself off, the screen locks, the phone is in another
room. Three things went wrong before this package existed, each in a project-local shell
script:

- **The agent waited silently.** Nothing told the owner that a session was blocked on the
  phone, so an install sat for an hour until somebody looked.
- **The agent nagged.** A watcher that pushed on every poll, or while the phone was already
  ready, trained the owner to ignore the pushes.
- **A screenshot captured something private.** A UI dump of the owner's phone once captured a
  private chat, because nothing checked which app was in front.

An emulator proves nothing about the owner's phone, so it is out of scope on purpose.

## What it does

One CLI, `device-watch`, four verbs:

| Verb | Changes | Answers |
|---|---|---|
| `status` | nothing | is the device connected, wireless debugging on, screen on, unlocked; is the notifier reachable |
| `need adb\|screen --reason TEXT` | pushes **only** when unmet | returns at once when met; otherwise one push saying what and why, polls, reminds, gives up |
| `watch` | nothing | one line per change of that state, for a long-running monitor |
| `shot FILE --package P` | writes FILE | a screenshot, **only** while P is the foreground app before and after the capture |

Plus `config show|example`, as every CLI here.

## Ports

Two small protocols, so a second device kind or a second notifier is one class:

- **Device** — `probe() -> State`, `foreground() -> str | None`, `screenshot() -> bytes`,
  and the sentence a push uses for each need. First backend: Android over `adb`.
- **Notifier** — `reachable() -> bool | None`, `send(text)`. First backends: KDE Connect
  (`kdeconnect-cli --ping-msg`), and `command`: any shell command, the message as `$1`,
  which covers ntfy, `notify-send`, a chat webhook, and the rest without code here.

Every external program runs through one injectable runner with a timeout. A device that
stops answering mid-command must not hang a monitor: adb waits forever on a stale
connection.

## Decisions

- **Never push when nothing is needed.** `need` probes first and returns before the notifier
  is touched. The control test asserts a ready device gets zero pushes.
- **One push, then a reminder per interval, then give up.** Defaults 600 s and 3600 s. Giving
  up has its own exit code (8, a timeout), distinct from a configuration error (2).
- **The notifier is not guessed.** Unset, `need` refuses and names `DEVICE_WATCH_NOTIFIER`.
  `none` is the explicit "wait without pushing". KDE Connect with no device id uses the one
  reachable device, and refuses when there are several.
- **The device is not guessed among several kinds.** `serial` is a glob over adb serials
  and mDNS instance names. Unset, the first non-emulator device adb lists is used, which is
  how a single phone shows up twice (by address and by mDNS name) without an error.
- **`shot` is strict.** No package configured or given: refused, before anything else. The
  foreground is read right before and right after the capture; if either differs, nothing is
  written and the bytes are discarded. The file is written only after the second check
  passes. "In front" means alone on the display, read from the task headers of
  `dumpsys activity activities`: one resumed activity, its task `mode=fullscreen`, no other
  task visible, no pinned task. `screencap` takes the whole display, so split screen, a
  freeform window or a translucent app would capture a second app — and a picture-in-picture
  window is *paused*, not resumed, so only its task header gives it away. The first version
  checked resumed lines only and missed it.
- **`shot` does not guard what is drawn over the app** without resuming an activity:
  heads-up notifications, the shade, system dialogs, other apps' overlays. The README says so
  where the command is documented.
- **"Unlocked" needs a positive signal.** Any known lock marker set to `true` is locked; a
  dump whose markers are all unknown is unknown, never unlocked.
- **A configured notifier is always named**, also when it cannot say whether its far end is
  up (`command`).
- **`watch` reports no foreground app.** Which app the owner is using is private; the stream
  carries connection, wireless debugging, screen and lock only.
- **Pushes are not "production writes".** They go behind `dry_run` (print instead of push),
  not behind `--confirm-prod-write`: an agent that must confirm every reminder would not
  send them.
- **`watch` streams.** With `--json` it writes JSON Lines, one object per change and no
  envelope: a stream that never ends cannot carry the single envelope the other commands
  emit. Without it, one human line per change, prefixed by the time.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done; for `need`, the device is ready |
| 2 | configuration or usage: a missing program, an unset notifier, a bad value |
| 4 | `shot`: the device or its screen is not available |
| 5 | `shot` refused: the package is not in front, before or after |
| 8 | `need` gave up after `timeout_seconds` |

## Done means

1. Every verb is tested against a fake adb and a fake notifier, as programs on disk run
   through the real runner, and as in-process fakes; no test touches a device.
2. The refusal cases of `shot` each have a control that captures.
3. `need` on a ready device never pushes; on an unready one pushes once, reminds, gives up.
4. A project replaces its own script with a thin wrapper and keeps its commands.
5. `make check` green; `namegate` clean.
