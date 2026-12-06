# sql_mode and strict mode (MySQL 8.0)

- **Default in 8.0:** `ONLY_FULL_GROUP_BY, STRICT_TRANS_TABLES, NO_ZERO_IN_DATE,
  NO_ZERO_DATE, ERROR_FOR_DIVISION_BY_ZERO, NO_ENGINE_SUBSTITUTION`.
- **Check it:** `SELECT @@GLOBAL.sql_mode;` and `SELECT @@SESSION.sql_mode;` — a session
  may set its own.
- **Strict mode** (`STRICT_TRANS_TABLES` or `STRICT_ALL_TABLES`): an invalid or missing
  value in `INSERT`/`UPDATE` on a transactional table is an error; the statement is
  aborted and rolled back.
- **Strict mode off:** the value is adjusted and a warning issued. Inserting `'abc'` into
  an integer column stores `0` (warning 1366); in strict mode the same insert fails with
  error 1366.
- **Out of range:** non-strict clips to the nearest endpoint — `256` stores `127` in
  `TINYINT` and `255` in `TINYINT UNSIGNED`, with an "Out of range value" warning; strict
  mode fails with error 1264 and stores nothing. Fixed- and floating-point columns clip to
  the range implied by precision and scale.
- **Read statements:** for `SELECT` and other statements that change no data, an invalid
  value is a warning even in strict mode.
- **Non-transactional tables, multi-row insert, bad value in row 2+:** `STRICT_ALL_TABLES`
  errors and stops, leaving earlier rows written; `STRICT_TRANS_TABLES` adjusts the value,
  warns and continues.
- [ours] Read `SHOW WARNINGS` (or the driver's warning count) after writes in a
  non-strict session; a warning there is a wrong row.

## Sources (read on 2026-12-06)

- <https://dev.mysql.com/doc/refman/8.0/en/sql-mode.html>
- <https://dev.mysql.com/doc/refman/8.0/en/out-of-range-and-overflow.html>
