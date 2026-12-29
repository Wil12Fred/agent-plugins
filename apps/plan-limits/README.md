# plan-limits

How much of each plan limit Claude Code and Codex have used: the window of 5 hours and the week.
Each is asked of its program when it is asked for here, and nothing is kept: no file, no database.

```bash
plan-limits list                 # claude.week    1.0%   read 0 min ago
plan-limits --json list          # every window: sensor, percent, resets_at, at, state
plan-limits sensor claude.week   # 1      (the number alone: a system monitor's command sensor)
```

| Sensor | Read from |
|---|---|
| `claude.5h`, `claude.week` | `claude -p /usage --output-format json --no-session-persistence`, run in a folder made and removed for it: no request to the model, no session saved, about 3.5 s. Its text says `Current week (all models): 1% used · … · resets Dec 30, 1am (America/Lima)`. The week's line is measured; the 5 h one is read from a `Current session:` line, not yet seen |
| `codex.5h`, `codex.week` | the last `rate_limits` of the newest rollouts under `$CODEX_HOME/sessions` (`~/.codex`): `primary` (300 minutes) and `secondary` (10080) |

`PLAN_LIMITS_CLAUDE` names the `claude` program when it is not the one on `PATH`. Claude Code not
there, or not signed in, is no Claude limits rather than a 0: `--bare` is not used because it does
not sign in. Claude's are as of now; Codex's are as old as its last answer.

`at` says when a reading was made. A window whose
`resets_at` has passed began again at a use not known: it is `state: reset` with no percent,
never its old one. `sensor` prints nothing and exits 4 for a window not read or reset, so that a
monitor shows it unknown: 0 would read as all of it left. An unknown sensor exits 7.

Tests: 5 (`make check`).
