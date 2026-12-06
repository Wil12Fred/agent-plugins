# GraphQL Analytics API: facts

## Request

- `https://api.cloudflare.com/client/v4/graphql`, JSON body with `query` and `variables`,
  header `Authorization: Bearer <API_TOKEN>`.
- Token: *Account → Account Analytics → Read*.
- Shape: `viewer { zones(filter: { zoneTag: $zoneTag }) { <node>(filter: …, limit: N,
  orderBy: [...]) { … } } }`. Accounts: `accounts(filter: { accountTag: … })`.

## Nodes

- No suffix: raw rows (`firewallEventsAdaptive`).
- `Groups`: aggregates (`httpRequestsAdaptiveGroups`, `firewallEventsAdaptiveGroups`), with
  `count`, `sum { … }`, `avg { … }`, `uniq { uniques }` and `dimensions { … }` (e.g.
  `datetimeMinute`, `datetimeHour`, `clientRequestPath`).
- `Adaptive`: adaptive sampling. Small volumes are not sampled; larger ones at a lower rate, and
  the API returns estimates (5,000 sampled events at 10% report as 50,000). The rate cannot be
  set; raw data is in Logs.

Examples from the docs:

- `httpRequestsAdaptiveGroups` filtered by `datetime_geq`, `datetime_lt`,
  `clientRequestHTTPHost`, `requestSource: "eyeball"`; `dimensions { datetimeHour }`,
  `sum { visits edgeResponseBytes }`.
- Top paths: `dimensions { clientRequestPath }`, `count`, `orderBy:
  [sum_edgeResponseBytes_DESC]`.
- `firewallEventsAdaptive(filter: {datetime_geq, datetime_leq}, limit: 10, orderBy:
  [datetime_DESC]) { action clientAsn clientCountryName clientIP clientRequestPath
  clientRequestQuery datetime source userAgent }`.

## Filters

- Scalar suffixes: `_gt`, `_lt`, `_geq`, `_leq`, `_neq`, `_in`; strings `_like` with `%`; arrays
  `_has`, `_hasall`, `_hasany`.
- Combine with `AND: [ … ]` and `OR: [ … ]`. Zone and account filters take no compound filters.
- Time filters match the event's start time.

## Limits

- Up to 10 zones per zone-scoped query, 1 account per account-scoped query.
- 300 queries per 5-minute window per user by default; account-based limiting can be opted into.
- Per node, depending on the zone or account: query the `settings` node.

```graphql
viewer { zones(filter: { zoneTag: $zoneTag }) { settings {
  httpRequestsAdaptiveGroups { enabled maxDuration maxNumberOfFields maxPageSize notOlderThan availableFields }
} } }
```

  `notOlderThan` is seconds back; `maxDuration` the widest range (the docs' example, 259200,
  is three days); `maxPageSize` rows; `maxNumberOfFields` fields; `availableFields` the
  fields this requester may use.
- Adaptive datasets keep at least 31 days on every plan. `firewallEventsAdaptiveGroups` needs
  a Pro, Business or Enterprise zone (or an Enterprise account).

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/analytics/graphql-api/getting-started/querying-basics/>
- <https://developers.cloudflare.com/analytics/graphql-api/getting-started/authentication/api-token-auth/>
- <https://developers.cloudflare.com/analytics/graphql-api/features/data-sets/>
- <https://developers.cloudflare.com/analytics/graphql-api/features/filtering/>
- <https://developers.cloudflare.com/analytics/graphql-api/features/discovery/settings/>
- <https://developers.cloudflare.com/analytics/graphql-api/limits/>
- <https://developers.cloudflare.com/analytics/graphql-api/sampling/>
- <https://developers.cloudflare.com/analytics/graphql-api/tutorials/end-customer-analytics/>
- <https://developers.cloudflare.com/analytics/graphql-api/tutorials/querying-firewall-events/>
