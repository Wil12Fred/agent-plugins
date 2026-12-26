# Crash, load and long runs

Further reading (not a step), through any `books` server: book `software-engineering`, section `12.5.4` (crash points and invariants under load).

## Crash at a chosen point

Killing a process at random times finds little and repeats badly. Stop the **real** code at a named
point, kill it there, start it again, and assert.

For work that has an effect and is then acknowledged, the points that matter are the gaps:

| Point | What a crash there must leave |
|---|---|
| before the effect | nothing done; after the restart it is done once, or it is refused and parked so that the caller can ask again |
| after the effect, before the reply | done; the retry does not do it twice |
| after the reply, before the acknowledgement | done and answered; the redelivery changes nothing |

Run again or park is the design's choice, and both are valid; twice never is. The test asserts the one
the design promises, so find out which it is before writing the case.

- Kill with `SIGKILL`. A polite signal runs the cleanup that a power cut does not.
- The pause is a hook the test turns on, off by default and impossible to turn on in production.
- The peer may be simulated. The component, its store and its queue are real and disposable.
- Assert what remains, not what was logged.

## Load with one invariant

1. Choose **one** sentence that must never be false: "never two holders of the same turn".
2. Have something independent record what is needed to check it, with times.
3. Run the load, with kills at intervals.
4. Check the invariant over the whole record, not over a sample.
5. Break the rule on purpose and run it again: the count of violations must move.

Report violations and completed work together. No violation in a run that did nothing is no result.

## A long run

- **Wait for a process by its id.** A script waiting with `pgrep -f <text>` finds itself when the text
  is on its own command line; that cost two hours once.
- **A connection can hang without closing.** Give the tunnel or session a health check that restarts
  it, and repeat the case that was under way.
- **Resume from results, not from files.** "The file exists" is also true of a case cut half-way; ask
  whether it holds a valid, final result. A half-done case once counted as finished because it had a
  verdict.
- **A watcher speaks when nothing happens too**: no new case in N minutes is news. One that reports only
  failures is silent when the run has died.
- **Plan what depends on the clock.** Two halves of a comparison on either side of midnight UTC differ
  for that reason alone.
