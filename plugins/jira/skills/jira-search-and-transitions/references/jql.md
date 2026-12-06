# JQL basics

- A clause is **field operator value**: `project = PROJ`, `status IN ("To Do", "In Progress")`,
  `priority >= Medium`.
- **Keywords** join clauses (`AND`, `OR`, `NOT`) or change the result (`ORDER BY … ASC|DESC`).
- **Functions** are a name with parentheses: `assignee = currentUser()`.
- **Precedence:** without parentheses, evaluation is left to right. Use parentheses to
  group, and to apply `NOT` to a group.
- **Quoting:** wrap values containing spaces or special characters in single or double
  quotes. Some characters need two backslashes inside a text search: `summary ~ "\\(text"`.
- Non-alphanumeric characters (`+ . , * / % ^ $ # @ [ ]`) are mostly not indexed and are
  ignored in text search; email addresses and URLs are the exception.
- **Reserved words** (`and`, `or`, `not`, `empty`, `null`, `order`, `by`, `in`, `is`,
  `user`, `date`, `select`, `update`, and many more) must be quoted to be used as values.
- **Text search** uses `~` (contains) on summary, description, environment, comments and
  free-text custom fields.
- **Bounded vs unbounded:** a bounded query has at least one restriction (`project = PROJ
  order by key`); an empty query or one with only `ORDER BY` is unbounded. The search API
  requires bounded queries, and accepts at most 7 fields in `ORDER BY`.

## [ours]

- Build JQL with the values quoted, always: a status or a component with a space breaks
  an unquoted query.
- `ORDER BY` a unique field (`key`, `created`) when paging, so pages do not shift.

## Sources (read on 2026-12-06)

- https://support.atlassian.com/jira-software-cloud/docs/what-is-advanced-search-in-jira-cloud/
- https://support.atlassian.com/jira-software-cloud/docs/use-advanced-search-with-jira-query-language-jql/
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/
