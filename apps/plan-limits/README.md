# plan-limits

How much of each plan limit Claude Code and Codex have used: the window of 5 hours and the week,
each as last seen by its program. Neither has a command that says it; each writes it somewhere as
it works, and this reads that.

```bash
plan-limits list                 # claude.week   45.0%   read 0 min ago
plan-limits --json list          # every window: sensor, percent, resets_at, at, state
plan-limits sensor claude.week   # 45     (the number alone: a system monitor's command sensor)
```

| Sensor | Read from |
|---|---|
| `claude.5h`, `claude.week` | `$XDG_STATE_HOME/plan-limits/claude.json` (`~/.local/state`), which the status line command keeps: Claude Code gives it `rate_limits.five_hour` and `.seven_day` on a plan that has them, once a session has answered |
| `codex.5h`, `codex.week` | the last `rate_limits` of the newest rollouts under `$CODEX_HOME/sessions` (`~/.codex`): `primary` (300 minutes) and `secondary` (10080) |

**Claude's needs the status line to keep it.** Nothing else is given it: no command of Claude
Code's answers it outside a session, and its account's credentials are not read here. Add to the
status line command, after it reads its input into `$input`:

```bash
limits_dir="${XDG_STATE_HOME:-$HOME/.local/state}/plan-limits"
if limits=$(printf '%s' "$input" | jq -ce 'select(.rate_limits != null) | {rate_limits, at: now}' 2>/dev/null); then
  mkdir -p "$limits_dir" && printf '%s\n' "$limits" > "$limits_dir/.claude.$$" && mv -f "$limits_dir/.claude.$$" "$limits_dir/claude.json"
fi
```

**A reading is as old as its last answer**, and `at` says when that was. A window whose
`resets_at` has passed began again at a use not known: it is `state: reset` with no percent,
never its old one. `sensor` prints nothing and exits 4 for a window not read or reset, so that a
monitor shows it unknown: 0 would read as all of it left. An unknown sensor exits 7.

Tests: 4 (`make check`).
