# The postmortem: when, what it holds, how it is written

Further reading (not a step), through any `books` server: book `software-engineering`, section `17.4`
(postmortems).

Rewritten from Google's SRE book and workbook. **[ours]** marks this plugin's additions.

## What it is, and when to write one

A postmortem is the written record of an incident: its impact, what was done to mitigate or
resolve it, its root causes, and the follow-up actions that stop it recurring. It is a learning
exercise, not a punishment.

Teams agree the triggers **before** incidents happen. The book's examples:

- user-visible downtime or degradation beyond a threshold;
- any data loss;
- on-call intervention (a rollback, rerouting traffic);
- resolution time beyond a threshold;
- a monitoring failure (the incident was found by a person, not an alert).

Any stakeholder may also ask for one.

## Blameless

A blameless postmortem looks for the contributing causes without blaming a person or a team,
and assumes everyone acted in good faith on the information they had. Systems and processes are
fixed; people cannot be. Blame makes people hide problems, which hides risk.

## Structure

The book's example postmortem, in order:

1. Date, authors, **status**
2. **Summary**
3. **Impact**
4. **Root causes**
5. **Trigger**
6. **Resolution**
7. **Detection**
8. **Action items** — columns: action, type (`prevent`, `mitigate`, `process`), owner, tracking
   bug; each marked done or to do
9. **Lessons learned** — what went well, what went wrong, where we got lucky
10. **Timeline**
11. Supporting information

### The timeline

- One date header and the time zone stated once (the example uses UTC).
- One bullet per event, starting with a 24-hour time.
- Milestones in capitals so they stand out: OUTAGE BEGINS, INCIDENT BEGINS, OUTAGE MITIGATED,
  OUTAGE ENDS, INCIDENT ENDS. In the example the incident ends only after a period of normal
  performance.
- [ours] Each bullet names its source (log query, dashboard, deploy record, chat message) so it
  can be checked.

## What separates a good one from a bad one

- **Context**: define jargon; the readers are wider than the team.
- **Language**: about system gaps, never about who was careless.
- **Trigger and root cause apart**: e.g. a manual re-run as the trigger, a non-idempotent
  operation without a safety check as the root cause.
- **Impact quantified**: requests lost, share of traffic, latency, effort spent, with error bars
  when uncertain; a reasoned estimate beats none.
- **Action items**: one owner each, real priorities, prevention as well as mitigation, a
  measurable end state, each tracked. Changing automation is more reliable than training people.
  A postmortem without follow-up action is no better than none.
- **Prompt**: circulated within days, not months; memories fade and speculation fills gaps.
- **Shared** widely, and stored where others can find it; never with information that
  identifies end users.
- **Reviewed** before it is final: data collected, impact assessed, root cause deep enough, action
  plan appropriate.

## Sources (read on 2026-12-06)

- <https://sre.google/sre-book/postmortem-culture/>
- <https://sre.google/sre-book/example-postmortem/>
- <https://sre.google/workbook/postmortem-culture/>
