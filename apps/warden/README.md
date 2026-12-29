# warden

One machine's shared services, shared checkouts and heavy jobs, coordinated between the coding
agent sessions that share it.

Several sessions on one machine broke each other in three ways, each time without anyone doing
anything wrong in their own terms:

- **Restarts out of step.** Two sessions restarted related services at different moments, so an
  API and the chat channel in front of it ran different versions and every request answered
  `schema_mismatch`.
- **A pull under a build.** A session fast-forwarded a shared checkout while a long build was
  reading it; the build died with an `ImportError` from a half-old, half-new tree.
- **Heavy suites at once.** Several full test suites started together (load 21 on 24 cores, 8 GB
  free), while at other times the machine sat idle.

`warden` gives each of those one place to ask: leases on checkouts and services, restarts of
related services together and in order, and a fair queue for heavy jobs that waits for the
machine to have room.

**It is cooperative.** warden cannot stop a session that does not ask it: a `git pull` run
without `warden sync`, or `systemctl --user restart` typed by hand, goes through as before.
It works to the degree every session uses it.

```bash
warden lease <checkout> --for "build 12" -- make build       # a build: shared, many at once
warden sync <checkout> --for "session 7" --confirm-prod-write  # waits for builds, pulls, restarts
warden restart <group> --for "session 7" --confirm-prod-write  # every member, in order, healthy
warden run --for "session 7" -- make test                    # a heavy suite, when its turn comes
warden port --for "session 7" --count 2                      # spare ports for a test instance
warden --json status                                         # who holds what, and what is stale
```

## Commands

`--json` is a root option (`warden --json status`): one envelope on stdout. Every command that
holds or asks for something takes `--for "<who>"`, which is what a waiting session is told.

| Command | What it does |
|---|---|
| `lease <resource> [--exclusive] --for W [--wait S] -- CMD…` | runs `CMD` holding a lease on `<resource>` (a checkout, a service, or any name), and returns its exit code. Shared by default (readers, such as a build); `--exclusive` for writers (a pull, an edit, a restart). While it waits it says who holds it and since when, every 30 s; `--wait S` gives up after S seconds, exit 75, naming the holder |
| `restart <service\|group> --for W [--only] [--wait S] [--force] [--dry-run] [--confirm-prod-write]` | restarts a service, or every member of a group in its order (see *Restarts*). A lone member of a group is refused, naming the group, unless `--only` |
| `sync <checkout> --for W [--wait S] [--force] [--dry-run] [--confirm-prod-write]` | holds the checkout exclusively, after the builds reading it; runs its `sync` commands; then restarts what it declares under `restart`, still holding it. A checkout that declares restarts is not synced without `--confirm-prod-write` |
| `run [--slots N] [--mem-gb G] [--gpu-mem-gb G] [--side NAME] --for W -- CMD…` | runs a heavy command when it is first in its side's queue, its slots are free and the machine has room (see *Heavy jobs*); returns its exit code |
| `port --for W [--count N] [--pid P]` | free TCP ports from `[ports] range`, bindable on loopback, held until process `P` (default: warden's parent, the calling shell) exits or `warden release` |
| `release <port>…` | gives ports back early |
| `scratch <name> --for W` | a private (0700) state directory under the runtime dir, for a test instance |
| `leases` | every lease held or waited for: resource, mode, state, who, pid, age, command |
| `status` | leases; the heavy queue and who runs; load, MemAvailable and /tmp free now; each service's unit state, health and staleness; each checkout's timer; ports and scratch dirs held; and a `stale` list |

Exit codes: the wrapped command's for `lease` and `run`; otherwise opscore's (2 config,
4 not found, 5 refused by the guard, 7 invalid), plus 75 (busy: a lease not had in time, a
service not idle, no free port) and 69 (a restart or sync step failed).

Under `--json`, `lease` and `run` send the wrapped command's stdout to stderr, so that stdout
holds the one envelope.

## Leases

`fcntl.flock` on files under `$XDG_RUNTIME_DIR/warden/leases/<resource>/`: a lease dies with
its process, so none goes stale, whatever kills the holder. The command a lease guards is
started with `PR_SET_PDEATHSIG`, so if `warden` itself is killed the command gets SIGTERM
instead of running on unguarded.

A waiting exclusive lease holds a gate that new shared leases pass through, so a stream of
builds cannot starve a pull: a build that arrives after a waiting pull goes after it.

Beside each lock, one record per holder or waiter says who, pid, since and command. The lock is
the truth and the record its caption: a record whose process is gone (pid and start time, since
pids are reused) is deleted when next read.

## Restarts

`warden restart` takes, **checkouts first, then services, each in name order**:

- a shared lease on each member's checkout, so no pull lands mid-restart and a restart waits
  for a pull under way;
- an exclusive lease on each member, so two sessions never restart it at once.

Then it waits until every member that declares `idle` is idle at the same moment (up to the
longest `idle_timeout`; past it, it refuses having restarted nothing, unless `--force`). Then,
member by member, in the group's order:

1. its `before` commands, in order (in `before_cwd`, else its checkout). One failing stops the
   restart there and reports the command and the tail of its output;
2. `systemctl --user restart <unit>`;
3. health: `GET <health>` until a 2xx, up to `health_timeout`. The member is reported
   *healthy*, *unhealthy* with its last 20 journal lines (`journalctl --user -u <unit> -n 20`),
   or *undeclared* when it has no health URL.

The first member that fails stops the group, so the members after it are not restarted out of
step with it; they are reported *not restarted*. Each restart writes a marker with the
checkout's HEAD, which `status` compares later.

`--dry-run` lists every step, leases and `before` commands included, and runs nothing.
Without `--dry-run` or `--confirm-prod-write` it refuses: restarting stops processes other
sessions talk to.

### The idle shape

A service declares how warden can tell it is between requests:

- a URL: `GET` answers JSON `{"idle": bool, "in_flight": int, "streams": int}`. Only HTTP 200
  with `"idle": true` is idle; anything else (another status, unparsable, no answer) is busy.
  `in_flight` and `streams` are shown to whoever waits;
- or a command: exit 0 is idle.

No `idle` declared: no wait.

## Checkout sync

`warden sync <checkout>` runs the checkout's `sync` commands, in its directory, holding it
exclusively. There is no default sync command: a checkout without one refuses. A build protects
itself with `warden lease <checkout> -- make build`; then a sync waits for it, and it waits for
a sync.

A checkout with a systemd `timer` that pulls on a schedule: status shows its next run, and the
timer's own command must wrap itself, or it pulls under builds as before:

```ini
ExecStart=warden lease <checkout> --exclusive --for "<checkout> timer" -- git pull --ff-only
```

## Heavy jobs

`warden run` takes a ticket in its side's queue and starts when:

1. it is the oldest live ticket of its side (first come, first served; a job that dies leaves
   the queue);
2. the 1-minute load ≤ `max_load`, MemAvailable ≥ max(`min_mem_gb`, `--mem-gb`), free space
   in `tmp` (default `/tmp`) ≥ `min_tmp_gb`, and, with `--gpu-mem-gb G`, at least G GiB free
   on one GPU (read with `nvidia-smi`; where it is missing, the job is refused naming it, so a
   guess never passes as a check);
3. `--slots N` of its side's slots are free.

Until then it says, every `interval` seconds, why it waits: which threshold, how many are
ahead, or who holds the slots. Each side (`--side NAME`, or `WARDEN_SIDE`) has its own slots:
`[heavy.sides] NAME = N`; a job with no side uses `[heavy] slots`. The thresholds are the
machine's, shared by every side.

The job runs under `nice -n <nice>` when `nice` is set, and in a `systemd-run --user --scope`
with `CPUWeight=` / `MemoryHigh=` when those are set and `systemd-run` exists; without it, it
says it runs without them. None of these has a default in code.

## Test instances: ports and scratch

Starting a second instance of a service is the session's job; warden only hands out what two
instances must not share:

```bash
port=$(warden port --for "session 7")            # held until this shell exits
state=$(warden scratch quill-trial --for "session 7")
QUILL_PORT=$port QUILL_STATE_DIR=$state ./run-server &   # its own env, its own state
```

## How a session should use it

- A build or anything that reads a shared checkout for long: `warden lease <checkout> -- …`.
- An update of a shared checkout: `warden sync <checkout>`, never a bare `git pull`.
- A restart of a declared service: `warden restart <service|group>`, never a bare `systemctl`.
- A full test suite, coverage run or other heavy job: `warden run -- …`.
- Before any of these, `warden status` says who holds what.

## Config

`~/.config/warden/config.toml` (`$XDG_CONFIG_HOME/warden/config.toml`), or the file
`WARDEN_CONFIG` names. Without it, every command that needs it refuses, naming both. An unknown
key anywhere is refused, naming it. Names are shared by checkouts, services and groups: one name
is one resource.

```toml
[[checkouts]]
name = "quill"                       # a resource name: letters, digits, . _ -
path = "/srv/quill"                  # absolute
sync = [["git", "pull", "--ff-only"]]  # run in order by `warden sync`; no default
restart = ["front"]                  # services or groups restarted after a sync (optional)
timer = "quill-pull.timer"           # a timer that syncs it: status shows its next run (optional)

[[services]]
name = "quill-api"
unit = "quill-api.service"           # the systemd user unit
checkout = "quill"                   # the checkout it runs from (optional)
health = "http://127.0.0.1:8080/health"  # 2xx is healthy (optional)
health_timeout = 60                  # seconds (default 60)
idle = "http://127.0.0.1:8080/idle"  # or a command: ["quill-ctl", "idle"] (optional)
idle_timeout = 60                    # seconds (default 60)
before = [["make", "migrate"]]       # run right before its restart (optional)
before_cwd = "quill"                 # a checkout name or an absolute path (default: its checkout)

[[services]]
name = "quill-chat"
unit = "quill-chat.service"
checkout = "quill"
health = "http://127.0.0.1:8081/health"

[[groups]]
name = "front"
services = ["quill-api", "quill-chat"]   # always restarted together, in this order

[heavy]
slots = 4            # for jobs with no side
max_load = 20        # 1-minute load average
min_mem_gb = 5       # MemAvailable, GiB
min_tmp_gb = 3       # free in `tmp`, GiB
tmp = "/tmp"         # default /tmp
nice = 10            # optional: no nice when unset
cpu_weight = 20      # optional: systemd scope CPUWeight=
memory_high = "8G"   # optional: systemd scope MemoryHigh=
interval = 15        # seconds between "waiting because" lines (default 15)

[heavy.sides]
north = 4
south = 2

[ports]
range = [47000, 47099]
```

## Where state is

`$XDG_RUNTIME_DIR/warden/` (a tmpfs of the user's, gone at logout), refused when unset: under a
shared `/tmp` anyone could hold the locks. `WARDEN_RUNTIME_DIR` moves warden's state alone, for
a trial apart from the machine's real leases; moving `XDG_RUNTIME_DIR` for that would also move
the user bus `systemctl --user` talks to.

## MCP

Served by `mcp-hub` at `/warden/mcp` (entry point `agent_plugins.mcp`: `warden`):
`warden_status`, `warden_leases`, `warden_restart` (refused without `confirm: true`;
`dry_run: true` rehearses) and `warden_port` (needs the `pid` that holds the ports: the hub's
own lives as long as the hub). `run` and `lease` are not tools: each wraps the lifetime of a
local command, and a tool call has none to wrap.

## Not done

- **An instance manager.** warden hands out ports and scratch dirs; starting, stopping and
  wiring a second instance is the session's.
- **Preemption.** A job holding slots or a lease is never stopped to let another in; a lease
  over an hour is only reported stale.
- **Cross-machine.** Everything is one machine's: flocks and a tmpfs.
- **Deadlock between overlapping syncs.** A sync holds its checkout and then takes shared leases
  on the other checkouts of the services it restarts; two syncs that restart each other's
  services could wait on each other. `--wait` bounds it.

## Tests

82: leases between real `warden lease` processes (shared with shared, exclusive against shared
both ways, a waiting writer holding off later readers, release when the holder is SIGKILLed and
its command killed with it, the exit code passed through, dead records pruned); restarts through
a fake runner (group order, before-commands then restart, a failing before-command or an
unhealthy member stopping the group with its journal lines, the lone-member refusal and its
`--only` control, the idle shape, idle timeout refused and forced, dry-run doing nothing, the
guard); sync waiting for a real build's lease and its control; heavy admission on each threshold
alone with the all-green control, FIFO, sides, GPU refusal, two real jobs on one slot; ports
never handed out twice and returned when the holder dies; status staleness by reflog and by
marker; the MCP guard; the config's refusals.
