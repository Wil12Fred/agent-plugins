---
name: cloudflare-logs-and-analytics
description: >
  Use when reading what Cloudflare saw at the edge — querying the GraphQL Analytics API
  (httpRequestsAdaptiveGroups, firewallEventsAdaptive and other datasets), a query refused for
  its time range, field count or page size, numbers that do not add up because of sampling,
  choosing between GraphQL, Log Explorer and Logpush, or reconstructing the requests to one
  host and path during an incident window. Do not use for changing WAF, DNS or deploy
  configuration, for logs of the origin itself, or for one project's dashboards and alerts.
---

# Cloudflare logs and analytics

Lines marked **[ours]** are engineering advice, not Cloudflare's statement.

## Pick the source

| Need | Use | Catch |
|---|---|---|
| Counts and top-N over a window | GraphQL `httpRequestsAdaptiveGroups` | sampled estimates |
| Individual security events | GraphQL `firewallEventsAdaptive` | per-zone limits on range and page |
| Individual HTTP requests, by SQL | Log Explorer (`http_requests`) | contract add-on; stores only from the day a dataset is enabled |
| Every request, in your own storage | Logpush | sends only from now on; a failed job loses that period |

[ours] Nothing here backfills. If the incident is today and neither Log Explorer nor Logpush was
on yesterday, GraphQL is what you have.

## GraphQL Analytics API

`POST https://api.cloudflare.com/client/v4/graphql`, `Authorization: Bearer <token>` (Account
Analytics *Read*). Root: `viewer { zones(filter: {zoneTag: $zoneTag}) { <dataset>(…) } }`.

- `…Groups` nodes aggregate (`count`, `sum`, `avg`, `uniq`, `dimensions`); nodes without the
  suffix return rows. `Adaptive` means **adaptively sampled**: results are estimates scaled up
  from a sample, and the rate falls as volume rises. [ours] Do not report a sampled count as
  exact, and compare windows with the same query rather than across datasets.
- **Every dataset has its own limits per zone**: how far back (`notOlderThan`), the widest range
  (`maxDuration`), fields per query, rows per page. Ask the `settings` node before writing the
  query; the example on the docs shows `firewallEventsAdaptive` at 3 days per query and 31 days
  back. A too-old range fails with "cannot request data older than …".
- `firewallEventsAdaptiveGroups` is not available to Free zones.
- 300 queries per 5 minutes per user by default, on top of the general API limits.

Filters, settings fields and limits: [`references/graphql.md`](references/graphql.md).

## One host and path during an incident [ours]

1. Fix the window in UTC, `datetime_geq` / `datetime_leq`, and check it against `maxDuration`;
   split a longer one.
2. Aggregate first: `httpRequestsAdaptiveGroups` filtered on `clientRequestHTTPHost` and
   `requestSource: "eyeball"`, grouped by minute and path; look at the shape before the rows.
3. Then rows: `firewallEventsAdaptive` in the same window for what the WAF did; Log Explorer
   SQL for individual requests, if the dataset was enabled before the incident.
4. A host with no data at all: check the record is proxied (`cloudflare-edge`) before
   concluding there was no traffic.

`cloudprobe cloudflare requests` (host and path) and `cloudprobe cloudflare sql` (read-only
Log Explorer SQL) in [`apps/cloudprobe`](../../../../apps/cloudprobe) do these reads without
writing anything.

Log Explorer and Logpush facts: [`references/logs.md`](references/logs.md).
