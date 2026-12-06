# GKE log resources, structured logs and example filters

## Resource types and labels

| Type | Holds | Labels |
|---|---|---|
| `k8s_container` | workload stdout/stderr | `project_id, location, cluster_name, namespace_name, pod_name, container_name` |
| `k8s_pod` | pod events | `project_id, location, cluster_name, namespace_name, pod_name` |
| `k8s_node` | node events, node services | `project_id, location, cluster_name, node_name` |
| `k8s_cluster` | cluster logs, other events | `project_id, location, cluster_name` |

Also present: `gke_cluster`, `gke_nodepool`, `k8s_control_plane_component`.

- stdout → `projects/PROJECT_ID/logs/stdout`, stderr → `.../logs/stderr`.
- Kubernetes events → `projects/PROJECT_ID/logs/events`, with the resource type of the
  object they are about (pod → `k8s_pod`, node → `k8s_node`, otherwise `k8s_cluster`).
- Collected by default: system logs (system namespaces, kubelet, runtime, events) and
  workload logs; audit logs always. Control plane logs are opt-in.
- Without a `severity` key, stdout defaults to INFO and stderr to ERROR.
- Over-size entries: dropped when `jsonPayload`, truncated when `textPayload`. `stream` is a
  reserved key; duplicate JSON keys are not supported.

## Structured logs

The built-in agent parses **single-line** JSON on stdout/stderr into `jsonPayload`. These
top-level keys move to LogEntry fields: `severity`, `message`, `httpRequest`, `time` /
`timestamp`, `logging.googleapis.com/insertId`, `.../labels`, `.../operation`,
`.../sourceLocation`, `.../trace`, `.../spanId`, `.../trace_sampled`. Everything else stays in
`jsonPayload`.

## Example filters (fictitious names)

```
resource.type="k8s_container"
resource.labels.cluster_name="my-cluster"
resource.labels.namespace_name="default"
resource.labels.container_name="api"
log_id("stderr") AND severity>=ERROR
```

```
resource.type="k8s_pod" AND log_id("events") AND jsonPayload.reason="Evicted"
```

Other filters published in the query library:
`jsonPayload.source.component="default-scheduler"` (scheduler events),
`jsonPayload.reason="Preempted"`, `jsonPayload.source.component="cluster-autoscaler"`,
`jsonPayload.source.component="loadbalancer-controller"`,
`protoPayload.methodName="io.k8s.core.v1.pods.eviction.create"` (audit: evictions),
`labels."k8s-pod/app"="web"` (by pod label). [ours] The same `jsonPayload.reason` field takes
`FailedScheduling`, `Scheduled` or `Killing`.

## Kubernetes events

Events have a limited retention time and are best-effort, supplemental data; consumers should
not rely on a given reason's timing or continued existence. The kube-apiserver default
`--event-ttl` is one hour (GKE manages its control plane flags).

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/how-to/view-logs>
- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/about-logs>
- <https://docs.cloud.google.com/logging/docs/api/v2/resource-list>
- <https://docs.cloud.google.com/logging/docs/structured-logging>
- <https://docs.cloud.google.com/logging/docs/view/query-library>
- <https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/event-v1/>
- <https://kubernetes.io/docs/reference/command-line-tools-reference/kube-apiserver/>
