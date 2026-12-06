# InnoDB online DDL (MySQL 8.0)

## ALGORITHM

- `COPY`: rows copied into a new table; concurrent DML not permitted.
- `INPLACE`: no table copy, may rebuild in place; brief exclusive metadata lock during
  preparation and execution; concurrent DML typically supported.
- `INSTANT` (8.0.12): modifies only data-dictionary metadata; brief exclusive metadata lock
  during execution; concurrent DML permitted.
- Omitted or `DEFAULT`: `INSTANT` if supported, else `INPLACE`, else `COPY`.
- Specified: the operation uses it or **fails with an error**; no fallback.
- `old_alter_table` forces `COPY` unless an explicit `ALGORITHM` other than `DEFAULT` is given.

## LOCK

- `NONE`: concurrent queries and DML; error if not supported.
- `SHARED`: concurrent queries, DML blocked; error if reads cannot be allowed.
- `DEFAULT` (or omitted): as much concurrency as the operation allows.
- `EXCLUSIVE`: blocks queries and DML.

## Instant operations

| Operation | Note |
|---|---|
| Add column | default since 8.0.12; any position since 8.0.29 (last only before) |
| Drop column | since 8.0.29 |
| Rename column | since 8.0.28; INPLACE only if referenced by another table's foreign key |
| Set / drop column default | metadata only |
| `ENUM`/`SET` members added at the end | if storage size unchanged; otherwise a copy |
| Add / drop `VIRTUAL` column | non-partitioned tables |

## Limits on instant add / drop column

- Cannot be combined in one statement with actions that do not support `INSTANT`.
- Not for tables with `ROW_FORMAT=COMPRESSED`, tables with a `FULLTEXT` index, tables in
  the data-dictionary tablespace, or temporary tables (which only support `COPY`).
- Row size is checked at instant add from 8.0.29 (error 4092).
- At most 1022 columns in the internal representation after the add (error 4158).
- 64 row versions per table; `TOTAL_ROW_VERSIONS` in `INFORMATION_SCHEMA.INNODB_TABLES`;
  a rebuild resets it; at the limit use `INPLACE` or `COPY`.
- A column used by a functional index cannot be dropped instantly.

## Operations that rebuild the table

- Column: drop (non-instant), reorder (`FIRST`/`AFTER`), change data type (`COPY` only),
  `NULL` ↔ `NOT NULL` (`INPLACE` with rebuild; `NOT NULL` needs strict mode and fails on
  existing NULLs), add `STORED` generated column (`COPY`), drop `STORED` generated column,
  add column with explicit `ALGORITHM=INPLACE`.
- Primary key: add (`INPLACE`, rebuild), drop without replacement (`COPY` only), drop and
  add in one statement (`INPLACE`, rebuild).
- Table: `ROW_FORMAT`, `KEY_BLOCK_SIZE`, character-set conversion that changes encoding,
  `OPTIMIZE TABLE`, `ALTER TABLE ... FORCE`, `ENGINE=InnoDB` null rebuild.

## Indexes

- Secondary index: `INPLACE`, no rebuild, reads and writes continue.
- `FULLTEXT`: `INPLACE`, no concurrent DML; the first one rebuilds unless the table has a
  user-defined `FTS_DOC_ID`; later ones do not rebuild.
- Changing the auto-increment value: `INPLACE`, in-memory only.

## Sources (read on 2026-12-06)

- <https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-operations.html>
- <https://dev.mysql.com/doc/refman/8.0/en/alter-table.html>
- <https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-performance.html>
