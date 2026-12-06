# cloud-ops

6 skills about operating workloads on GKE and a static site on AWS, written from public
documentation only. Each `SKILL.md` holds the decisions and traps; `references/` holds the
facts, every page ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `gke-scheduling-and-autoscaling` | hard vs soft spread and anti-affinity, how the cluster autoscaler reads requests, what a PDB does not cover, HPA targets, why a replacement pod stays Pending |
| `gke-ingress-and-gclb` | what a GKE Ingress creates, the 30 s backend timeout, BackendConfig and FrontendConfig, health checks from readiness probes, where client mTLS sits |
| `cloud-logging-queries` | GKE resource types and labels, `jsonPayload` vs `textPayload`, `gcloud logging read` windows and order, counting per container, Kubernetes events |
| `helm-render-verification` | `helm template` and `--dry-run`, reading the rendered object, what a render cannot prove, `helm diff` being a plugin |
| `kubectl-access-to-gke` | `gke-gcloud-auth-plugin`, `get-credentials`, user login vs unattended identity, read-only RBAC |
| `aws-static-frontends` | finding a CloudFront distribution and its aliases, invalidations, default root object, origin access control |

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

The companion CLI is [`apps/cloudprobe`](../../apps/cloudprobe/README.md): read-only GKE
forensics (probe failures, metrics, tracing an id through logs) that refuses to run without
an explicit cluster and project.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
