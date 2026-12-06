# Helm render commands and what they cover

## `helm template`

- Renders locally. Values normally looked up in-cluster are **faked**, and none of the
  server-side checks of chart validity (such as whether an API is supported) run.
- `-s, --show-only`: render only the named templates.
- `-f, --values` (repeatable), `--set` (repeatable): for both, the **right-most wins**.
- `-a, --api-versions` and `--kube-version` set `.Capabilities` for the render.
- `--is-upgrade` sets `.Release.IsUpgrade` instead of `.Release.IsInstall`.
- `--output-dir` writes files instead of stdout; `--include-crds`; `--skip-tests`.
- `--dry-run` client (default) or server; server needs cluster connectivity.
- `--debug` is verbose output.

## `helm install` / `upgrade --dry-run`

- `--dry-run=client` simulates without contacting the cluster.
- `--dry-run=server` simulates on the server and needs connectivity.

## `lookup`

- Helm is not supposed to contact the API server during `helm template` or
  `install|upgrade --dry-run`; when no object is found, `lookup` returns an empty value. Use
  `--dry-run=server` to exercise `lookup` against a cluster.

## `helm get manifest`

- Fetches the generated manifest of a named release; `--revision` picks an older one.

## `helm diff`

- Not in the core command list (`completion … version`). Helm's own community page lists
  *Helm Diff* under **Helm Plugins**: "Preview `helm upgrade` as a coloured diff".

## CronJob fields worth reading in the render

- `.spec.schedule` is cron syntax. Without `.spec.timeZone` the kube-controller-manager
  interprets it in **its local time zone**; `timeZone: "Etc/UTC"` pins it.
- `CRON_TZ` / `TZ` inside the schedule are not supported and fail validation.
- `startingDeadlineSeconds` unset means no deadline; `concurrencyPolicy` is `Allow` by
  default.
- Editing a CronJob affects **new** Jobs only; running Jobs are not updated.

## Sources (read on 2026-12-06)

- <https://helm.sh/docs/helm/helm_template/>
- <https://helm.sh/docs/helm/helm_install/>
- <https://helm.sh/docs/helm/helm_get_manifest/>
- <https://helm.sh/docs/helm/helm/>
- <https://helm.sh/docs/chart_template_guide/functions_and_pipelines/>
- <https://helm.sh/docs/community/related/>
- <https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/>
