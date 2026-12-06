# Credentials for kubectl on GKE

## gke-gcloud-auth-plugin

- A client-go credential plugin that supplies tokens to kubectl and other clients; without
  it they stop working against GKE (required since the Kubernetes 1.26 timeframe).
- Install: `gcloud components install gke-gcloud-auth-plugin`, or the
  `google-cloud-cli-gke-gcloud-auth-plugin` package (apt, yum). Check with
  `gke-gcloud-auth-plugin --version`.

## `gcloud container clusters get-credentials`

- `gcloud container clusters get-credentials CLUSTER_NAME --location=LOCATION` (region for
  regional clusters, zone for zonal).
- Writes a cluster entry, a user entry and a context to `$HOME/.kube/config` and sets the
  current context.
- Credentials come from the `gcloud auth list` account, or ADC if configured.
- Endpoint: default is the cluster's canonical endpoint; `--internal-ip` or
  `--dns-endpoint` choose another. DNS-based entries omit `certificate-authority-data`.
- Needs `container.clusters.get`; the least-privileged role is `container.clusterViewer`.

## gcloud sessions and automation

- `gcloud auth login` stores user credentials for later commands and is meant for humans in
  local development. Do not use it for automated workloads on remote systems with
  persistent storage.
- Administrators can set how long users may use gcloud before re-authenticating; a session
  also ends when revoked.
- Workload Identity Federation is recommended for most workloads outside Google Cloud.
- Impersonation needs the Service Account Credentials API and Token Creator on the target.

## Service account keys

- Keys are a security risk if not managed carefully; choose a more secure alternative
  whenever possible (attached service accounts, Workload Identity Federation).
- Keys created in IAM have no expiry and stay valid until deleted.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/how-to/cluster-access-for-kubectl>
- <https://docs.cloud.google.com/docs/authentication/gcloud>
- <https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys>
