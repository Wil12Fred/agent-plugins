---
name: kubectl-access-to-gke
description: >
  Use when kubectl cannot reach a GKE cluster (missing gke-gcloud-auth-plugin, wrong
  context, expired login), when setting up access for a script, CI job or agent that runs
  unattended, or when granting someone read-only access to a cluster. Gives the
  get-credentials flow, why a human login does not suit automation, and a least-privilege
  read-only RBAC shape. Do not use for EKS or AKS clusters, for in-cluster workloads
  calling Google APIs (that is Workload Identity Federation for GKE, a separate setup), or
  for one organisation's IAM layout — that is its own policy.
---

# kubectl access to GKE

Lines marked **[ours]** are engineering advice, not Google's or Kubernetes' statement.

## Getting a context

```bash
gke-gcloud-auth-plugin --version            # required by kubectl for GKE
gcloud container clusters get-credentials my-cluster \
  --location=us-central1 --project=my-project
kubectl config current-context
```

`get-credentials` writes a cluster, a user and a context into `~/.kube/config` and **makes
it current**. The token comes from the active gcloud account (or ADC) through the plugin.
`--dns-endpoint` / `--internal-ip` pick the endpoint. The caller needs
`container.clusters.get` (`roles/container.clusterViewer`), which **authenticates but
authorises nothing** inside the cluster.

[ours] Because it switches the current context, a script that runs `get-credentials` and
then `kubectl` against "the current context" can act on a different cluster than the
operator's shell expects. Pass `--context` explicitly.

## Why a login expires, and what to use unattended

- `gcloud auth login` is meant for humans in local development; Google says not to use it
  for automated workloads on remote systems. Administrators can also cap session length,
  after which gcloud asks to re-authenticate.
- Service account **keys** never expire until deleted and are a risk if mishandled; Google
  recommends attached service accounts or Workload Identity Federation instead.
- [ours] Order of preference for a job: an attached service account (runs on Google Cloud)
  → Workload Identity Federation (runs elsewhere) → impersonation from a human session →
  a key, last, rotated and scoped.

## Read-only access

IAM and RBAC are a union: either can grant, neither can deny. RBAC subjects for Google
identities use `kind: User` with the email (for IAM service accounts too) or `kind: Group`
(Google Groups for RBAC).

- Bind the built-in **`view`** ClusterRole with a **RoleBinding** per namespace. `view`
  excludes Secrets on purpose, and roles and bindings.
- `list` and `watch` on Secrets reveal their contents as surely as `get`.
- Creating pods, or anything that makes pods, implies access to every Secret and service
  account in the namespace. A "read-only" role never has `create` on workloads or
  `pods/exec`.
- Add `pods/log` explicitly if log reading is needed.
- No wildcards: they also grant resource types added later.

## References

- [`references/credentials.md`](references/credentials.md) — the auth plugin,
  get-credentials, gcloud sessions, keys and their alternatives.
- [`references/rbac.md`](references/rbac.md) — IAM and RBAC on GKE, `view`, Secrets,
  escalation paths, a read-only example.
