---
name: reconstructing-an-incident
description: >
  Use after, or late in, a production incident to establish what happened and write the
  postmortem: gathering evidence in order (logs, metrics, deploys, data), correlating
  events by request, job or order id across sources, building a timestamped timeline,
  separating the trigger from the root cause and the contributing factors, quantifying
  impact against a baseline, and splitting remediation by owner — blamelessly. Do not use
  for the first minutes of an outage, when mitigation comes before analysis (follow the
  team's incident process), for a vendor's specific log or analytics API (the vendor
  plugins), or for judging whether one piece of evidence is sound
  (`agent-toolkit:verifying-a-claim`).
---

# Reconstructing an incident

Postmortem structure, triggers and blamelessness come from the SRE book:
[`references/postmortem.md`](references/postmortem.md). How to read evidence without
fooling yourself: [`references/evidence.md`](references/evidence.md). Unmarked lines below
point at those; **[ours]** is this plugin's method.

## Mitigation first, reconstruction second

While users are affected, the priorities are to stop the damage, restore service and
**preserve evidence**. Reconstruction starts when service is back, but the evidence it needs
(logs that rotate, pods that get replaced, rows that get fixed by hand) must be saved during
mitigation. [ours] The first act of reconstruction is to copy anything with a retention
window.

## Evidence, in this order [ours]

1. **Logs** — application and edge, for the window plus a margin before it. Exact queries
   saved with the result.
2. **Metrics** — error rate, latency, saturation, traffic, for the window **and a baseline**
   (same weekday and hour of a normal week).
3. **Deploys and config changes** — every change in every layer in the window: code, config,
   feature flags, infrastructure, dependencies, third-party status. What touched it last is the
   cheapest lead.
4. **Data** — read-only queries on the rows the incident touched: what state they are in now,
   what state they should be in.

Each source answers a different question; none replaces another. A deploy at 14:02 and errors at
14:05 is a correlation; the log line showing the new code path failing is the evidence.

## Correlate by id [ours]

Pick the identifier that crosses systems — request id, trace id, order or job id — and follow
**one** failing case end to end through every source. Then check that the pattern holds for a
sample, and that a successful case in the same window differs where you think it does. Time
alone is a weak join: clocks skew and busy systems produce coincidences.

## Alive is not serving [ours]

A process that is up, a pod that is Ready, a health check that returns 200: none proves users
were served. Measure serving by what users received (successful responses, completed jobs,
orders confirmed) against the baseline. An outage that every liveness signal calls healthy is one no alert
on liveness will ever page for.

## Trigger, root cause, contributing factors

- **Trigger**: the event that set it off (a deploy, a traffic spike, a manual re-run).
- **Root cause**: the condition in the system that let the trigger do harm (a non-idempotent
  operation without a guard).
- **Contributing factors**: what made it worse or slower to see (no alert, misleading
  dashboard, unclear runbook).

A person is never the root cause; the system that let a reasonable action cause harm is.

## Impact against a baseline

Count what was lost, not only how long: failed requests, affected users or orders, money, data
rows, with the baseline subtracted. Give a range when data is uncertain; an estimate with its
error bars beats "impact unknown". [ours] State the query behind every number.

## Remediation split by owner

Each action item: what, type (prevent / mitigate / process), one owner, a tracked ticket
(`PROJ-456`), a priority, a checkable end state. [ours] Split by owning team, and keep the items
the investigating team cannot do as requests to the owner, not as items it pretends to own.

## Before calling the cause found

Read `agent-toolkit:verifying-a-claim`: an empty search, a green check or a matching timestamp
proves less than it seems. [ours] The reconstruction is done when one failing case is followed
end to end, the mechanism explains every symptom in the timeline, and a case without the cause
is shown not to fail.
