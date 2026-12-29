# Reading evidence during and after an incident

Further reading (not a step), through any `books` server: book `software-engineering`, section `17.3.3` (declaring an incident and reading the evidence).

Rewritten from Google's SRE book chapters on troubleshooting and on managing incidents.
**[ours]** marks this plugin's additions.

## Priorities while it is live

- Stop the damage, restore service, and **preserve the evidence** for the root-cause analysis.
- Mitigation comes before diagnosis: shift traffic, shed load, disable a subsystem. Save logs
  and state along the way.
- Declare an incident early rather than hours later. The book's criteria: a second team is
  needed, customers can see it, or it is unsolved after about an hour of focused work.
- Roles stay separate: one person commands, only the operations group changes the system, one
  person communicates, one plans. The commander keeps a **live incident document** — key facts
  at the top — that is kept for the postmortem. Handing over command is explicit and announced.
- [ours] That live document is the first source for the timeline; time-stamp entries as you
  write them.

## The troubleshooting loop

A hypothesis loop: report → triage → examine → diagnose → test and treat, repeated.

- A good problem report states expected behaviour, actual behaviour and how to reproduce.
- Examine each component with metrics, logs and traces; structured logs and endpoints that
  expose current state help most.
- Diagnose by dividing the system and bisecting. Ask what it is doing, where its resources go,
  and why. Ask **what changed**: a working system tends to stay working until something
  changes, so changes in every layer should be logged where they can be correlated.
- Test so that the result can rule a hypothesis in or out, and keep notes of each step. In
  production a probable cause is often all that can be shown; say so.

## Traps

- Looking at irrelevant symptoms or misreading a metric.
- Favouring an improbable cause, or assuming last time's cause is this time's.
- Treating a correlation as a cause. Large systems produce many coincidences, and two things
  can share a cause without one causing the other. The book's case study nearly blamed a
  spurious correlation; the real change was in the kind of work arriving, not in the code.
- [ours] Joining sources on time alone. Join on an id that crosses systems, and confirm with a
  control: a case without the suspected cause, in the same window, that did not fail.
- [ours] Reading "up" as "serving". Liveness and readiness say a process answers a probe, not
  that users got correct responses.

## Negative results

Negative results are worth keeping: they rule options out and, once published, stop others
repeating the same dead end. [ours] Write each ruled-out hypothesis in the timeline, with the
test that excluded it, so nobody re-tests it and the postmortem shows how the cause was
narrowed.

## Sources (read on 2026-12-06)

- <https://sre.google/sre-book/effective-troubleshooting/>
- <https://sre.google/sre-book/managing-incidents/>
