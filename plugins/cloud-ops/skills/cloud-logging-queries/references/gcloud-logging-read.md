# `gcloud logging read` and counting

## Flags

- `--freshness` (default `1d`): entries no older than this. Works **only** with `desc` order
  and a filter **without** a timestamp.
- `--order` (default `desc`, newest first) or `asc`.
- `--limit` (default unlimited); applied after `--filter`, `--sort-by`, `--flatten`.
- `--format=json` (global flag) for machine-readable output.
- `--project`, or one of `--billing-account`, `--folder`, `--organization`.
- `--bucket`, `--location`, `--view` together, or `--resource-names`, to read a specific
  log view.

## Patterns (fictitious names)

```bash
# A fixed window, oldest first, capped
gcloud logging read '
  resource.type="k8s_container"
  resource.labels.cluster_name="my-cluster"
  resource.labels.container_name="api"
  timestamp>="2026-12-01T10:00:00Z" timestamp<"2026-12-01T10:30:00Z"' \
  --project=my-project --order=asc --limit=1000 --format=json

# The last two hours of errors (no timestamp in the filter, so --freshness applies)
gcloud logging read 'resource.type="k8s_container" severity>=ERROR' \
  --project=my-project --freshness=2h --limit=200
```

## Counting with Log Analytics

Tables are log views: `PROJECT_ID.LOCATION.BUCKET_ID.LOG_VIEW_ID`. `resource` is JSON, so
read subfields with `JSON_VALUE`.

```sql
SELECT
  TIMESTAMP_TRUNC(timestamp, MINUTE) AS minute,
  JSON_VALUE(resource.labels.container_name) AS container,
  COUNT(*) AS lines
FROM `my-project.global.my-bucket.my-view`
WHERE resource.type = "k8s_container"
GROUP BY minute, container
ORDER BY minute
```

The published examples truncate to `HOUR`. [ours] `MINUTE` is the same function at a finer
grain; use it for an incident window.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/sdk/gcloud/reference/logging/read>
- <https://docs.cloud.google.com/logging/docs/analyze/examples>
