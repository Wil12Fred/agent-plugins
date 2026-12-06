---
name: helm-render-verification
description: >
  Use when checking what a Helm chart change will actually deploy — confirming a CronJob
  schedule, an environment variable, a resource request or an annotation after editing
  values — or when someone offers a `helm template` or `--dry-run` output as proof that a
  release is safe. Gives the commands that render one object, how to read it, and what a
  render cannot prove. Do not use for writing a chart from scratch, for kubectl access to a
  cluster (use kubectl-access-to-gke), or for one project's chart layout and values — that
  is its own repository.
---

# Helm: verify the rendered object, not the values file

Lines marked **[ours]** are engineering advice, not Helm's or Kubernetes' statement.

**A values file is an input; the rendered manifest is the claim.** A key can be misspelt,
shadowed by a later `-f` or `--set` (the right-most wins), unused by any template, or
transformed on the way. Only the rendered object says what the API server will receive.

## Render one object

```bash
helm template my-release ./chart -f values.yaml -f values-prod.yaml \
  --show-only templates/cronjob.yaml
```

Then read the **field**, not the file: `.spec.schedule` and `.spec.timeZone` of the
CronJob, `env` of the exact container, `resources.requests`. [ours] Pipe through `yq` or
`grep -n` on the field and paste that line as evidence, with the command that produced it.

## What a render does not prove

- **Cluster state.** `helm template` fakes in-cluster lookups and runs no server-side
  validity check; `lookup` returns empty when nothing is found, and Helm does not contact
  the API server during `template` or a client dry-run. A chart that reads an existing
  Secret renders differently from the real install.
- **Admission.** Webhooks, policies, quotas and the schema the server enforces run only on
  `--dry-run=server` (needs cluster access) or a real apply.
- **Runtime.** A rendered CronJob schedule says nothing about the time zone the controller
  used when `timeZone` is unset (the kube-controller-manager's local zone), or about Jobs
  already running — a CronJob change applies to new Jobs only.
- **The difference from what is deployed.** Compare with `helm get manifest my-release`.
  `helm diff` is a **community plugin**, not a core command; do not assume it is installed.

## [ours] Order of checks

1. `helm template … --show-only` — the object and field you changed.
2. `helm get manifest` (current) vs the render — the whole diff, not just your field.
3. `helm install|upgrade --dry-run=server` where you have access — admission and schema.
4. After the release: read the live object with `kubectl get -o yaml`.

## References

- [`references/render-commands.md`](references/render-commands.md) — `template`,
  `install --dry-run`, `get manifest`, values precedence, `lookup`, CronJob time zones,
  the plugin status of `helm diff`.
