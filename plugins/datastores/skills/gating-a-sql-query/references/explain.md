# EXPLAIN and EXPLAIN ANALYZE (MySQL 8.0)

## Statements

- `EXPLAIN` works with `SELECT`, `DELETE`, `INSERT`, `REPLACE`, `UPDATE`, and from 8.0.19
  `TABLE`. Formats: `TRADITIONAL` (default), `JSON`, and from 8.0.16 `TREE` (the only one
  showing hash joins). From 8.0.32 `explain_format` sets the default; `FORMAT=` overrides it.
- `EXPLAIN ANALYZE` **runs the statement** and reports, per iterator: estimated cost,
  estimated rows, time to first row, time in the iterator including children (ms, an
  average per loop when there are several loops), actual rows, number of loops.
  It accepts `SELECT`, multi-table `UPDATE` and `DELETE`, and from 8.0.19 `TABLE`.
  Output is always `TREE`; `FORMAT=TRADITIONAL` or `JSON` is an error. From 8.0.20
  `KILL QUERY` or CTRL-C stops it.

Shape of a line: `-> Index range scan on t using PRIMARY (cost=1.26 rows=5) (actual time=0.012..0.014 rows=5 loops=1)`.

## Columns of the traditional output

| Column | Meaning |
|---|---|
| `type` | Join type, best to worst: `system`, `const` (at most one row, via all parts of a primary/unique key), `eq_ref` (one row per row of the previous table), `ref` (all rows with a matching non-unique key value), `range` (index range: `BETWEEN`, `IN()`, `<`, `>`), `index` (full scan of the index tree), `ALL` (full table scan; the manual calls it usually very bad) |
| `possible_keys` | Indexes that could be used; `NULL` means none is relevant |
| `key` | Index actually chosen; `NULL` means none. May name a covering index absent from `possible_keys` |
| `rows` | Rows MySQL estimates it must examine; an estimate for InnoDB |
| `filtered` | Estimated percentage of those rows that survive the table condition; `rows × filtered` go on to the next table |
| `Extra` | `Using filesort` (extra sorting pass), `Using temporary` (temporary table, often `GROUP BY`/`ORDER BY` on different columns), `Using where`, `Using index` (covering: read from the index only) |

The product of `rows` across a join is a rough measure of the work.

## Bounding execution

- Hint `MAX_EXECUTION_TIME(N)`: milliseconds, whole statement, `SELECT` only, placed after
  the first `SELECT`. Ignored in stored programs. `N = 0` or absent: the variable applies.
- Variable `max_execution_time`: global and session, milliseconds, default `0` (off), for
  read-only `SELECT`; ignored inside stored programs.

## Sources (read on 2026-12-06)

- <https://dev.mysql.com/doc/refman/8.0/en/explain.html>
- <https://dev.mysql.com/doc/refman/8.0/en/explain-output.html>
- <https://dev.mysql.com/doc/refman/8.0/en/optimizer-hints.html>
- <https://dev.mysql.com/doc/refman/8.0/en/server-system-variables.html>
