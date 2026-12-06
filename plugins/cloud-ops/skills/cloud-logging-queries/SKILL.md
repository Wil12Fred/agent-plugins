---
name: cloud-logging-queries
description: >
  Use when reading GKE logs in Cloud Logging — writing a Logging query for a container,
  pod or node, choosing between jsonPayload and textPayload, pulling entries with
  `gcloud logging read` over a precise window, counting lines per container over time, or
  finding Kubernetes events (Scheduled, Killing, FailedScheduling, Evicted) after the
  cluster has forgotten them. Gives the resource types and labels, the window and ordering
  rules, and the queries that silently match nothing. Do not use for Cloud Monitoring
  metrics or alerting policies, for logs outside Google Cloud, or for deciding what a
  particular service's log lines mean — that is its own code.
---

# Cloud Logging queries for GKE

Lines marked **[ours]** are engineering advice, not Google's statement.

## Pick the resource type first

| Looking for | `resource.type` | `log_id` |
|---|---|---|
| app stdout / stderr | `k8s_container` | `stdout` / `stderr` |
| pod events (Scheduled, Killing, FailedScheduling, Evicted) | `k8s_pod` | `events` |
| node events, kubelet, container runtime | `k8s_node` | `events`, `kubelet`, `container-runtime` |
| other events (autoscaler, Ingress controller) | `k8s_cluster` | `events` |

Labels: `k8s_container` has `project_id, location, cluster_name, namespace_name, pod_name,
container_name`; `k8s_pod` drops `container_name`; `k8s_node` has `node_name` instead.

## Traps

- **A comparison on a missing field fails silently.** A typo in `resource.labels.cluster_name`
  reads exactly like "no such logs". [ours] Before trusting an empty result, drop the most
  specific clause and confirm something matches.
- **The agent parses only single-line JSON into `jsonPayload`.** [ours] Expect anything
  else (plain text, pretty-printed JSON) in `textPayload`, and query both until you know
  which one the container writes. `severity`, `message`, `time` and
  a few `logging.googleapis.com/*` keys are lifted out of the JSON, so `jsonPayload.severity`
  is empty — query `severity`.
- **`:` is substring, `=` is equality, `=~` is an unanchored, case-sensitive regex.** The
  rest of the language is case-insensitive.
- **`--freshness` (default `1d`) is ignored once the filter has a `timestamp`**, and only
  works with the default `desc` order. [ours] For an incident, always write both
  `timestamp>=` and `timestamp<` in UTC (`Z`) and pass `--order=asc`.
- **`--limit` is unlimited by default.** [ours] Always pass one; check whether you got
  exactly that many — if so you truncated.
- **Events expire from the cluster** (upstream default one hour) and are best-effort. Cloud
  Logging keeps them as entries whose `jsonPayload` is the Event, so `jsonPayload.reason`
  filters by reason.
- **JSON keys are case-sensitive and a key with dots needs quotes**:
  `labels."k8s-pod/app"="web"`.

## Counting throughput per container [ours]

`gcloud logging read` returns entries, not counts. For a quick count, read with
`--format='value(timestamp,resource.labels.container_name)'` and bucket locally. For
anything over hours, use Log Analytics SQL (`TIMESTAMP_TRUNC` + `COUNT(*)` grouped by
`JSON_VALUE(resource.labels.container_name)`), which counts server-side. Either way, the
count is of **log lines**, not requests, unless every request logs exactly one line.

## References

- [`references/query-language.md`](references/query-language.md) — operators, precedence,
  timestamps, field paths, performance.
- [`references/gke-log-resources.md`](references/gke-log-resources.md) — resource types,
  labels, log names, structured-log fields, example filters.
- [`references/gcloud-logging-read.md`](references/gcloud-logging-read.md) — flags,
  windows, ordering, and the Log Analytics counting pattern.
