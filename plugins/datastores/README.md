# datastores

4 skills about datastores and messaging libraries, written from public documentation only.
Each `SKILL.md` holds the decisions and traps; `references/` holds the facts, every page
ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `gating-a-sql-query` | reading `EXPLAIN` and `EXPLAIN ANALYZE`, why an index is not used, bounding a measurement, what strict SQL mode changes |
| `online-schema-change` | `ALGORITHM` and `LOCK` for InnoDB `ALTER TABLE`, what is instant, what rebuilds, the metadata-lock queue |
| `redis-work-queues` | a list queue that survives a worker crash, hash tags and cluster slots, expiring reply keys, `KEYS` against `SCAN` |
| `zeromq-request-reply` | REQ/REP lockstep and the Lazy Pirate retry, `ZMQ_LINGER`, PUB/SUB slow joiner and high-water mark, DEALER/ROUTER |

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
