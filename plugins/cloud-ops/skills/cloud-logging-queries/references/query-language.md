# Logging query language

- **Lines are ANDed.** Precedence: `NOT` (or `-`) highest, then `OR`, then `AND`; group mixed
  clauses with parentheses.
- **Case**: queries are case-insensitive except regular expressions and the logical
  operators — lowercase `and`, `or`, `not` are parsed as search terms.
- **Operators**: `=` `!=` equality; `>` `<` `>=` `<=` ordering (numbers, times); `:` "has"
  (substring, and slower than `=` on indexed fields); `=~` `!~` regular expression,
  case-sensitive and not anchored.
- **Existence**: `field:*`. A comparison on a field the entry lacks simply does not match.
- **Timestamps**: RFC 3339, e.g. `timestamp>="2026-12-01T10:00:00Z"`; a bare
  `YYYY-MM-DD` means midnight UTC.
- **Field paths**: dotted (`jsonPayload.status`); a component with special characters is
  double-quoted (`labels."compute.googleapis.com/resource_name"`). Map keys keep their case.
- **Global search** (a bare term) searches every field and is slow; prefer a field or the
  `SEARCH` function.
- **Performance**: give `resource.type`, an exact log name (`log_id("stdout")`, or a
  URL-encoded `logName`), and a time range; prefer `AND` to `OR`.
- **Length**: at most 20,000 characters, comments included.
- `NULL_VALUE` matches a JSON null.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/logging/docs/view/logging-query-language>
