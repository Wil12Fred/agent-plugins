# Online DDL and metadata locks (MySQL 8.0)

## Phases

1. Initialization: a shared upgradeable metadata lock.
2. Execution: an exclusive metadata lock, if needed, only briefly during preparation.
3. Commit: the lock is upgraded to exclusive; once granted it is held briefly.

## The queue

- Online DDL may have to wait for concurrent transactions holding metadata locks on the
  table to commit or roll back — transactions started before or during the DDL.
- A long-running or **inactive** transaction can make the DDL time out waiting.
- A **pending** exclusive metadata lock **blocks subsequent transactions on the table**.

The manual's example: session 1 `START TRANSACTION; SELECT * FROM t1;` and stays open;
session 2 runs `ALTER TABLE t1 ADD COLUMN x INT, ALGORITHM=INPLACE, LOCK=NONE;` and waits;
session 3 `SELECT * FROM t1;` is blocked behind session 2. `SHOW FULL PROCESSLIST` shows both
waiting for a table metadata lock; `performance_schema.metadata_locks` shows the dependency.

## lock_wait_timeout

- Seconds to wait for a metadata lock. Global and session; default `31536000`
  (one year); range 1 to 31536000; settable by `SET_VAR` hint.
- Applies to every statement using metadata locks: DML and DDL on tables, views, stored
  routines, `LOCK TABLES`, `FLUSH TABLES WITH READ LOCK`, `HANDLER`.
- It is not `innodb_lock_wait_timeout`, which governs row locks. [ours]
- [ours] Set it low in the session that runs the `ALTER`, not globally.

## Finding the blocker

`INFORMATION_SCHEMA.INNODB_TRX` lists open InnoDB transactions: `TRX_STARTED`,
`TRX_STATE` (`RUNNING`, `LOCK WAIT`, `ROLLING BACK`, `COMMITTING`), `TRX_MYSQL_THREAD_ID`
(joins `PROCESSLIST.ID`), `TRX_QUERY` (the statement now executing — `NULL` for an idle
transaction, so [ours] an old `TRX_STARTED` with no query is the classic culprit).

## Sources (read on 2026-12-06)

- <https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-performance.html>
- <https://dev.mysql.com/doc/refman/8.0/en/server-system-variables.html>
- <https://dev.mysql.com/doc/refman/8.0/en/information-schema-innodb-trx-table.html>
