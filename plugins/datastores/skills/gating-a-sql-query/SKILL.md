---
name: gating-a-sql-query
description: >
  Use when a MySQL 8 query is about to ship or is under review and someone must decide
  whether it is fast enough and safe to run — reading EXPLAIN or EXPLAIN ANALYZE, finding
  why an index is not used (a function or JSON path on the column, a string column compared
  with a number), bounding a measurement with MAX_EXECUTION_TIME, or checking whether
  sql_mode turns bad input into an error or into a silently adjusted row. Do not use for
  changing a table's schema (see online-schema-change), for other database engines, or
  for one project's own query budget — that is the project's own documentation.
---

# Gating a SQL query (MySQL 8)

Lines marked **[ours]** are engineering advice, not the MySQL manual's statement.

## Order of work

1. **Plain `EXPLAIN` first.** It reports the plan for `SELECT`, `DELETE`, `INSERT`,
   `REPLACE`, `UPDATE` (and `TABLE`). Read `type`, `key`, `rows`, `filtered`, `Extra`.
2. **`EXPLAIN ANALYZE` only on a read.** It *runs* the statement and reports measured
   time, rows and loops per iterator. It accepts `SELECT`, `TABLE` and multi-table
   `UPDATE`/`DELETE`. [ours] Never point it at a write on shared data; if you must
   measure a write, do it on a copy.
3. **Bound the measurement.** `SELECT /*+ MAX_EXECUTION_TIME(2000) */ ...` (milliseconds)
   or the session variable `max_execution_time`. Both apply to read-only `SELECT` only;
   a write has no such limit. From 8.0.20 a running `EXPLAIN ANALYZE` can be stopped with
   `KILL QUERY`.

## What blocks the gate [ours, thresholds are yours to set]

- `type = ALL` on a table that will grow, or `key = NULL`.
- `rows` × `filtered`/100 far above the rows actually returned.
- `Using filesort` or `Using temporary` on a hot path.
- In `EXPLAIN ANALYZE`: estimated `rows` far from actual `rows`, or `loops` large on an
  inner iterator (time is *per loop*: multiply).

## Why the index is not used

- **An expression on the column.** The optimizer uses an index for an expression only when
  a generated column or functional index holds *exactly* that expression with the same
  result type (`1 + f1` does not match `f1 + 1`). [ours] So `WHERE DATE(created_at) = ...`
  or `WHERE doc->>'$.status' = ...` cannot use a plain index on the column. Fixes: rewrite
  as a range on the bare column, or index the expression (generated column + index, or a
  functional key part `INDEX ((expr))`). JSON needs care with types and collation:
  [`references/indexes-and-conversion.md`](references/indexes-and-conversion.md).
- **A string column compared with a number.** `WHERE code = 1` on a `VARCHAR` cannot use
  the index: many strings convert to `1`. Worse, `WHERE code = 0` can match every
  non-numeric row, **even in strict mode**. Quote the literal; bind parameters as strings.
- **Different character sets** on the two sides of a join between string columns.

## Strict mode decides whether bad input fails

With `STRICT_TRANS_TABLES` (in the 8.0 default) an invalid or out-of-range value in an
`INSERT`/`UPDATE` on InnoDB is an **error**. Without strict mode it is **adjusted with a
warning**: `'abc'` into an `INT` stores `0`, `256` into a `TINYINT` stores `127`. The
statement succeeds; the wrong row is written. `SELECT` only warns, strict or not.

Check before trusting an error to protect you: `SELECT @@SESSION.sql_mode;` — the session
can differ from `@@GLOBAL.sql_mode`. [ours] A driver or connection pool that sets
`sql_mode` on connect changes this silently; check from the application's own connection.

## Further reading

Book `databases`, sections `12.1` (reading `EXPLAIN` and `EXPLAIN ANALYZE`), `11.4`
(conditions an index can use, type mismatches) and `7.3.2` (how strictly types are
enforced, MySQL strict mode), through any `books` server (`book_section_get`). Not needed to
follow this skill.

## References

- [`references/explain.md`](references/explain.md) — `EXPLAIN` columns, `EXPLAIN ANALYZE`
  output, statement support and timeouts.
- [`references/indexes-and-conversion.md`](references/indexes-and-conversion.md) —
  generated-column and functional indexes, JSON, implicit conversion.
- [`references/sql-mode.md`](references/sql-mode.md) — strict mode, adjusted values,
  checking the mode.
