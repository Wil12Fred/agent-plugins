---
name: proving-a-test
description: >
  Use when writing a test, a test plan or an end-to-end run, or when asked what evidence a change
  needs — defining each case with a positive and a negative control, proving the test by breaking
  the rule on purpose, giving every case a verdict, telling a fault of the code from one of the
  expectation or of the setup, and leaving evidence somebody else can check. Includes crash and
  load tests and comparing a migrated system with the old one. Do not use for judging a result
  already reported (`verifying-a-claim`), or for a gate on accumulated debt
  (`measuring-technical-debt`).
---

# Proving a test

A test is a claim: *if this rule breaks, I go red*. Until it has gone red for that reason, nobody
knows whether it is true. The work has four parts: define, prove, judge, leave evidence.

A project's own testing rules come first. This is what holds in any of them.

---

## 1. Define the case before the code

Write this down for each case. A case that cannot fill it in is not ready to be run.

| Field | What it says |
|---|---|
| id and priority | stable: the report, the script and the next run use the same one |
| rule | the one sentence that must hold, from the requirement and not from the code |
| before | every precondition, made by the case or checked by it; never "there should be some data" |
| steps | which of them write, and where |
| observed | the answer **and** what it left behind: rows, messages, files, calls made |
| cleanup | how what it wrote is removed, files and processes included, and the query that then returns 0 |

Then look at the list as a whole:

- **A positive control**: something known to be there, which the test must find. Without it, "found
  nothing" and "cannot find anything" look the same.
- **A negative control**: something that must be refused, or left alone, and is.
- **A documented guarantee is a case.** "Retried on conflict" in the documentation is not evidence;
  one such sentence was read by several people and was false.
- The edges of the rule: none, one, many, twice, at the same time, half-way and interrupted.

Choose the lowest level that can break. A rule of one function needs no browser; a promise between
two services is not tested by either alone. **Simulate the peer, never the part under test**: a
mocked lock proves what the author believes about locks. Use the real store, disposable.

## 2. Prove that the test can fail

1. **Run it** and see it pass.
2. **Break the rule on purpose**, one thing only, in the code and not in the test.
3. **See it fail, for that reason.** Read the message: red for a typo proves nothing.
4. **Put it back** and see it pass; the diff is empty again.
5. **Run it a second time.** One pass may be luck, above all with time or concurrency in it.

Measured once: a concurrency test passed 32 of 32. With the lock broken on purpose it passed 28 of
32, with 13,258 overlaps. Without that run, 32 of 32 said nothing; and since the broken version still
passed most cases, fewer repetitions could have missed it.

A test nobody could make fail is deleted or rewritten. It costs time and gives confidence it has not
earned.

## 3. Give every case a verdict

**First, what ran is what was asked for.** Compare the count selected with the count defined. A
misspelt filter selected 0 cases; another run skipped 109 and exited 0. Make both an error.

| Verdict | Means |
|---|---|
| passed | it ran, and what was observed is what was expected |
| failed | it ran, and it is not |
| skipped | it did not run; the reason is written |
| inconclusive | it ran and cannot say: the setup broke, the observation is missing |

Skipped and inconclusive are never added to passed, and "skipped on both sides" is not "equal".

**Then, whose fault each failure is, before telling anybody.** Repeat it first: some disappear.

| It is | Signs | What follows |
|---|---|---|
| the code | it repeats; the rule is the requirement's | a defect, with the case as its reproduction |
| the expectation | the old version fails the same way; the rule was read off the code | correct the case, or record an old defect; it is no regression |
| the infrastructure | a node went away, a tunnel hung, another project's database did not answer | run it again and record both runs; **never a pass** |

Something in a failed list may not be a loss: 26 tasks were moved there during a restart because they
had waited too long, and all 26 completed. Follow the identifiers before calling it lost.

## 4. Leave evidence

Somebody who was not there must be able to check it and to run it again. Use the
[template](references/evidence.md). What is most often missing:

- the **commit and environment** it ran against, and when;
- the result **per case**, not a count, and the total **defined**, not only the total run;
- **what was not checked**, and why;
- cleanup proven by a query that returns 0;
- the script, where the repository keeps scripts, and its output as text.

**Every number comes from a file in the evidence.** "A few seconds" was 30 when it was measured.

**Look for secrets before saving output.** A failing assertion printed a whole settings object,
tokens included. Give such objects a representation that hides them; do not count on the test never
failing.

---

## 5. Leave the machine as it was

Remove what the run left outside the repository in the same turn it ends, also when it failed or was
interrupted. `/tmp` is often memory (`findmnt /tmp` says `tmpfs`): what stays there fills RAM and then
swap, and nobody else knows whether it can go. Measured once: 9.5 GiB, mostly clones, builds and test
databases of finished sessions.

1. **Keep first** what is evidence or is still needed: move it out of `/tmp`.
2. **Stop what you started**, by its process id: servers, emulators, build daemons.
3. **Delete what you made**: copied databases, builds, clones, recordings, downloads. Remove a git
   worktree with `git worktree remove`, not by deleting its directory.
4. **Look again**: `du -sh` of the scratch directory, and no process of yours left.

Only what this session made, by its exact path. Never a wildcard over `/tmp`, and never another
session's directory: it may be in use. Something kept on purpose is named in the final report, with its
path, size and reason.

---

## Read when it applies

- [Crash, load and long runs](references/crash-and-load.md): killing a process at chosen points, one
  invariant under load, resuming, and a watcher that also speaks when nothing happens.
- [Comparing two systems](references/comparing-two-systems.md): a migrated one against the old.
- [Evidence template](references/evidence.md).

## Before you say that it is tested

1. Which rule does each case hold, and where is it written?
2. When did each one last fail, and for what?
3. How many were defined, selected, run, passed, skipped?
4. Did every failure get a cause, and was it repeated?
5. Is what it wrote gone, in the store and in `/tmp`? Which query or listing says so?
6. Could somebody else run it from what I leave?

Then read `verifying-a-claim`: it is the list of ways that all of this can still be green and wrong.
