# Comparing two systems

Further reading (not a step), through any `books` server: book `software-engineering`, section `12.5.3` (differential testing).

For a migration or a rewrite: the old system says what "right" was, and is sometimes wrong.

## Run

- **The same case runs on both without changes.** If it needs an `if` for one side, what differs is
  already a finding.
- Start from the same state on both, made by the case.
- Observe the same on both: the answer, the rows, the messages sent. An equal answer over different
  rows is a difference.
- Take out what is bound to differ, generated ids and times, by a short written list. Every entry
  hides something: "ignore the `updated_at` column" also hides that it was never written.
- Run both halves of a pair close together, on the same side of a change of day.

## Verdicts

| Verdict | Means |
|---|---|
| equal | both ran, and nothing differs but the listed exceptions |
| different on purpose | it is in the list of accepted differences, with its reason and who accepted it |
| different, unexplained | the only one that needs work, and it blocks |
| skipped | one side or both did not run. Both skipped is **not** equal |
| inconclusive | the setup failed on one side |

- **Repeat every difference before classifying it.** Several vanish; those were the setup.
- **Both fail alike**: the expectation is wrong, or it is an old defect. Not a regression; decide, and
  write down, whether the new one must copy it.
- An accepted difference names one case and one field. "Formatting differs" accepts the next defect
  too.

## Controls

- Positive: a case known to differ on purpose must be reported as different. If the comparison says
  equal, it compares nothing.
- Negative: the old system against itself must give no difference. If it does, what differs is noise,
  and the list of exceptions is not finished.

## Evidence

Beside the [usual](evidence.md): the commit of **each** side, the requests and answers of every case,
the exceptions and accepted differences as files, and the total defined beside the total compared.
