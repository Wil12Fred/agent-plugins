# JIRA Cloud issue search API

## Current endpoint

`GET /rest/api/3/search/jql` (`POST` with the same fields in a JSON body when the JQL is
too long for a URL).

| Parameter | Meaning |
|---|---|
| `jql` | must be bounded; `ORDER BY` at most 7 fields |
| `nextPageToken` | omit for the first page; then the value from the previous response |
| `maxResults` | default 50; fewer may come back when many fields are requested; most per page when asking for `id` or `key` only |
| `fields` | comma list; **default `id`**; `*all`, `*navigable`, `-name` to exclude |
| `expand` | comma string: `renderedFields`, `names`, `schema`, `transitions`, `operations`, `editmeta`, `changelog`, `versionedRepresentations` |
| `properties` | up to 5 issue properties |
| `fieldsByKeys` | reference fields by key |
| `reconcileIssues` | up to 50 issue ids that must reflect recent writes; keep the same list on every page |
| `includeArchivedProjects` | default false |

Response: `issues`, `nextPageToken` (absent or null on the last page; expires after
7 days), `isLast`, `names`, `schema`. **No `total`.** For a count:
`POST /rest/api/3/search/approximate-count` (bounded JQL, an estimate).

Recent updates may not be visible immediately. Issues appear only where the caller has
*Browse projects* (and issue-level security, if set). 400 invalid search; 401 bad
credentials.

## The old endpoint

`GET`/`POST /rest/api/3/search` (with `startAt` and `total`) is marked deprecated and
"currently being removed" in the reference.

## [ours]

- Loop: request, collect, stop when `nextPageToken` is missing. Never compute pages from
  a count.
- Ask for the fields you will read; the default `id` is rarely what a person wanted.

## Sources (read on 2026-12-06)

- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/
- https://developer.atlassian.com/cloud/jira/platform/swagger-v3.v3.json
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/
