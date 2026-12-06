# Log Explorer and Logpush: facts

## Products

- **Logpush**: pushes request and event logs to a storage, SIEM or log destination; no storage
  or search of its own.
- **Instant Logs**: HTTP request logs live, in the dashboard or CLI.
- **Logpull**: legacy REST API for request logs.
- **Log Explorer**: stores logs on Cloudflare (R2) and queries them in the dashboard or by API,
  with SQL. Marked legacy and being merged into *Observability → Logs*; existing datasets,
  subscription and API keep working.

## Log Explorer

- Availability: contract customers, added to the contract by the account team; up to two
  years of storage at an extra per-GB monthly price.
- Datasets must be added (*Manage datasets*, or `POST /zones/{zone_id}/logs/explorer/datasets`
  / `/accounts/{account_id}/logs/explorer/datasets` with `{"dataset": "<name>"}`) "to begin
  storing logs"; data takes a few minutes to appear.
- Zone datasets: `http_requests`, `firewall_events`, `dns_logs`, `nel_reports`,
  `page_shield_events`, `spectrum_events`, `zaraz_events`. Account datasets include
  `access_requests`, `audit_logs`, `gateway_http` and others.
- SQL: `/zones/{zone_id}/logs/explorer/query/sql` or `/accounts/{account_id}/…`, SQL in the
  `query` parameter, bearer token. The docs' zone example selects `clientRequestHost` with
  `WHERE RayID = '…' LIMIT 1`; the account example bounds `Date` and `CreatedAt`.

## Logpush

- Listed for Free, Pro, Business and Enterprise; limits differ (1,000 jobs per account below
  Enterprise). Some datasets need a paid Zero Trust or Workers plan.
- Datasets include `http_requests`, firewall events, Workers trace events, load balancing.
- Batches are pushed as soon as possible; the frequency cannot be changed, the batch size can
  (API).
- No backfill: while a job is disabled or failing, that period's logs are lost. The docs
  recommend health notifications.

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/logs/>
- <https://developers.cloudflare.com/logs/logpush/>
- <https://developers.cloudflare.com/logs/log-explorer/>
- <https://developers.cloudflare.com/log-explorer/>
- <https://developers.cloudflare.com/log-explorer/manage-datasets/>
- <https://developers.cloudflare.com/log-explorer/api/>
