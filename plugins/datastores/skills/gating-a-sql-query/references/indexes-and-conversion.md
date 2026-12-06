# Indexes on expressions, JSON, and implicit conversion (MySQL 8.0)

## When an expression can use an index

- The optimizer can use an index on a **generated column** when `WHERE`, `ORDER BY` or
  `GROUP BY` contains an expression matching the column definition — the query need not
  name the column. Operators: `=`, `<`, `<=`, `>`, `>=`, `BETWEEN`, `IN()`.
- The match must be exact, with the same result type: `1 + f1` does not match `f1 + 1`.
  A generated column that is only a reference to another column is never considered.
  `BETWEEN` and `IN()` are not yet supported for comparisons involving JSON values.
- [ours] Consequently an index on the bare column does not serve `WHERE f(col) ...`;
  confirm with `EXPLAIN` (`key`).

## Two ways to index an expression

- **Generated column + index.** InnoDB supports secondary indexes on `VIRTUAL` generated
  columns; values are materialized in the index and computed on every write. Adding or
  dropping such an index is in place.
- **Functional key part** (8.0.13+): `CREATE INDEX idx ON t ((col1 + col2));` — note the
  double parentheses. Implemented as a hidden virtual generated column (counts toward the
  column limit). Not allowed in a primary key, foreign key, `SPATIAL` or `FULLTEXT` index.
  The query must use the same expression.

## JSON

- A `JSON` column cannot be indexed directly; index a generated column that extracts the
  value, e.g. `g INT AS (doc->"$.id"), INDEX (g)`.
- `->` returns JSON (strings stay quoted); `->>` is `JSON_UNQUOTE(JSON_EXTRACT(...))`.
  For string comparisons define the column with `JSON_UNQUOTE()`: then both
  `JSON_EXTRACT(doc,'$.k') = 'x'` and the unquoted form match it; without it only the first
  does, because quote removal does not happen on index lookups.
- `INDEX ((doc->>'$.k'))` fails: the result is `LONGTEXT`. Use
  `CAST(doc->>'$.k' AS CHAR(n))`, and mind the collation: `CAST()` yields the server
  default collation, `JSON_UNQUOTE()` yields `utf8mb4_bin`. Either add
  `COLLATE utf8mb4_bin` in the index (then `WHERE doc->>'$.k' = ...` matches) or repeat the
  full `CAST(...)` in the query.
- From 8.0.21 `JSON_VALUE()` can also be used to index JSON.

## Implicit conversion

- A string compared with a number is compared as floating point. A string converts by its
  leading numeric part: `'x6'` becomes `0`, so `0 = 'x6'` is true.
- For a string column compared with a number, MySQL **cannot use an index** on the column:
  `'1'`, `' 1'`, `'1a'` all convert to `1`.
- `WHERE str_col = 0` can return every row whose value is non-numeric, **even in strict
  mode**; `WHERE str_col = '0'` does not.
- Comparing non-binary string columns of different character sets (e.g. `utf8mb4` with
  `latin1`) precludes index use. Columns of the same type and size compare best.

## Sources (read on 2026-12-06)

- <https://dev.mysql.com/doc/refman/8.0/en/generated-column-index-optimizations.html>
- <https://dev.mysql.com/doc/refman/8.0/en/create-table-secondary-indexes.html>
- <https://dev.mysql.com/doc/refman/8.0/en/create-index.html>
- <https://dev.mysql.com/doc/refman/8.0/en/type-conversion.html>
- <https://dev.mysql.com/doc/refman/8.0/en/mysql-indexes.html>
