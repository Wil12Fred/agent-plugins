---
name: online-schema-change
description: >
  Use when planning, writing or reviewing an ALTER TABLE on a live MySQL 8 InnoDB table —
  choosing ALGORITHM=INSTANT, INPLACE or COPY and LOCK=NONE or SHARED, predicting whether
  the change rebuilds the table, or avoiding the metadata-lock pile-up where one long
  transaction stalls the ALTER and every query behind it. Do not use for gating a query's
  performance (see gating-a-sql-query), for other engines or databases, for external
  online-migration tools, or for one project's migration process — that is the project's
  own documentation.
---

# Online schema change (MySQL 8 InnoDB)

Lines marked **[ours]** are engineering advice, not the MySQL manual's statement.

## Always state the algorithm and lock

Without `ALGORITHM`, MySQL picks `INSTANT`, else `INPLACE`, else `COPY` — silently. With
it, the statement **fails** instead of falling back. Same for `LOCK=NONE`/`SHARED`.
[ours] So write the weakest acceptable pair and let the error tell you:

```sql
ALTER TABLE orders ADD COLUMN note VARCHAR(200), ALGORITHM=INSTANT;
ALTER TABLE orders ADD INDEX idx_status (status), ALGORITHM=INPLACE, LOCK=NONE;
```

| Algorithm | What happens | Concurrent DML |
|---|---|---|
| `INSTANT` | metadata only, data untouched | yes |
| `INPLACE` | no row-by-row copy, but may rebuild in place | typically yes |
| `COPY` | new table, rows copied | **no** |

## Will it be instant?

Instant (8.0): add a column (any position from 8.0.29), drop a column (8.0.29), rename a
column (8.0.28), set/drop a default, add `ENUM`/`SET` members at the end without changing
storage size, add/drop a `VIRTUAL` column.

**Not instant** when the table has a **`FULLTEXT` index**, uses `ROW_FORMAT=COMPRESSED`,
is temporary or in the data-dictionary tablespace; when the same statement includes a
non-instant action; after **64 row versions** (instant add/drop each count; a rebuild
resets; check `TOTAL_ROW_VERSIONS` in `INFORMATION_SCHEMA.INNODB_TABLES`); or when the
column count would exceed 1022.

Rebuilds or copies: changing a column's data type (**COPY only**), `NULL`/`NOT NULL`,
reordering columns, adding/dropping a primary key, `ROW_FORMAT`, a charset change that
changes encoding, `OPTIMIZE TABLE`, `FORCE`, adding a `STORED` generated column (COPY).
A secondary index is `INPLACE` without rebuild and allows DML; the first `FULLTEXT` index
rebuilds the table (unless it has `FTS_DOC_ID`) and blocks DML. Detail:
[`references/online-ddl.md`](references/online-ddl.md).

## The metadata-lock queue

Even `INSTANT` needs a brief **exclusive metadata lock**. It must wait for every open
transaction that has touched the table — including an idle one that only ran a
`SELECT` and never committed. While it waits, **every later query on the table queues
behind it**. A two-second change becomes an outage.

Before running [ours]:

1. Look for old transactions: `SELECT trx_mysql_thread_id, trx_started, trx_state, trx_query
   FROM INFORMATION_SCHEMA.INNODB_TRX ORDER BY trx_started;`
2. Cap the wait for this session: `SET SESSION lock_wait_timeout = 5;` (seconds; the
   default is 31536000, one year). On timeout, retry later instead of waiting.
3. Watch `SHOW FULL PROCESSLIST` for "Waiting for table metadata lock", or
   `performance_schema.metadata_locks` for who holds what.

Detail: [`references/metadata-locks.md`](references/metadata-locks.md).

## Further reading

Book `databases`, sections `16.1` (online DDL: the three algorithms, which change uses which,
`ALGORITHM` and `LOCK` as safety checks) and `15.3` (metadata locks and the pile-up behind a
waiting `ALTER`), through any `books` server (`book_section_get`). Not needed to follow this
skill.

## References

- [`references/online-ddl.md`](references/online-ddl.md) — algorithms, lock clause,
  instant limits, operations that rebuild.
- [`references/metadata-locks.md`](references/metadata-locks.md) — DDL phases, the waiting
  queue, `lock_wait_timeout`, finding long transactions.
