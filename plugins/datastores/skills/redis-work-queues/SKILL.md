---
name: redis-work-queues
description: >
  Use when building or reviewing a job or request queue on Redis lists — deciding between
  BLPOP and BLMOVE, acknowledging with LREM, recovering items stuck in a processing list,
  laying out keys with {hash tags} so multi-key commands work on a cluster, returning
  results through keys that expire, or replacing KEYS with SCAN. Do not use for Redis
  Streams consumer groups, Pub/Sub, caching or locking design, for other brokers, or for
  one project's queue names and workers — that is the project's own documentation.
---

# Redis work queues on lists

Lines marked **[ours]** are engineering advice, not Redis's statement.

## Pop is not receive

`RPUSH` + `BLPOP` loses work: the pop removes the element, so if the worker crashes or the
connection drops before it finishes, the item is gone. Use `BLMOVE` (Redis 6.2+;
`BRPOPLPUSH` is deprecated) to move the item atomically into a *processing* list, then
acknowledge with `LREM` when done:

```text
RPUSH {jobs}:todo  <job>                           # producer
BLMOVE {jobs}:todo {jobs}:doing LEFT RIGHT 5       # worker: take, 5 s timeout
... process ...
LREM {jobs}:doing 1 <job>                          # worker: ack
```

`BLMOVE` returns nil on timeout; `0` blocks forever. Inside `MULTI`/`EXEC` or a script it
does not block — it behaves like `LMOVE`.

## Recovery is your job

Redis only describes "an additional client" that watches the processing list and pushes
timed-out items back. It gives no timestamps. [ours]

- Make each job value unique (an id inside it), or `LREM` removes the wrong copy.
- Keep a per-item deadline elsewhere (e.g. a sorted set `{jobs}:deadline` scored by
  time); the reaper moves expired ids back to `todo` with `LMOVE` or a script.
- Delivery is therefore **at least once**: a slow worker and the reaper can both run a
  job. Make the job idempotent.
- One processing list per worker makes "whose items are stuck" answerable.

## Cluster: one slot or nothing

Every multi-key command — `LMOVE`, `BLMOVE`, `RPOPLPUSH`, `BLPOP` over several keys,
`RENAME`, `MSET` — and every key in a `MULTI`/`EXEC` or Lua script must hash to **one
slot**, or the command fails with `CROSSSLOT`. Put the shared part in braces:
`{jobs}:todo`, `{jobs}:doing`. Only the first `{...}` with something inside counts.
[ours] Everything under one tag lives on one node: that is the price.

## Replies and scans

- Return a result with `SET {jobs}:result:<id> <value> EX 300`: a plain `SET` discards any
  previous TTL, so always pass the expiry in the same command.
- `KEYS` is for debugging: O(N) over the whole database, and may ruin performance on a large one. Use `SCAN`
  with a cursor; it may return duplicates, may return empty pages (`MATCH` filters after
  retrieval), and is done only when the cursor is `0`. On a cluster, `KEYS`/`SCAN` cover
  only the node you are connected to. [ours] Better still, keep an index set and never scan.

Detail: [`references/lists-and-reliability.md`](references/lists-and-reliability.md),
[`references/cluster-keys-and-scan.md`](references/cluster-keys-and-scan.md).

## Further reading

Book `databases`, section `17.4` (a reliable work queue on lists, keys across a Redis Cluster, iterating keys with SCAN), through any `books` server. Not needed to follow this skill.

## References

- [`references/lists-and-reliability.md`](references/lists-and-reliability.md) — `LMOVE`,
  `BLMOVE`, `BLPOP`, `LREM`, the reliable-queue pattern, `SET` expiry.
- [`references/cluster-keys-and-scan.md`](references/cluster-keys-and-scan.md) — hash
  slots, hash tags, single-slot commands, `KEYS` and `SCAN`.
