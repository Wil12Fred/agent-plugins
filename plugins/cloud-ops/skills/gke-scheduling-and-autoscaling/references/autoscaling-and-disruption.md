# Cluster autoscaler, PodDisruptionBudgets and the HPA

## GKE cluster autoscaler

- **Scale-up** when pods cannot be scheduled on current nodes, up to the pool maximum.
- **Scale-down** when nodes are underutilised and all their pods could run on fewer nodes,
  down to the pool minimum.
- Both decisions use **resource requests, not actual utilisation**. The docs recommend
  requests on every workload.
- A node is not removed when a pod on it cannot move elsewhere, for example because of:
  affinity or anti-affinity rules; a pod with no controller; the pod annotation
  `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`; or a deletion that would exceed
  a PodDisruptionBudget. Local storage no longer blocks from control plane 1.22.
- Evictions on scale-down: lower-priority pods are waited on, then pods of priority
  1000000000 or more for up to 10 minutes; overall the node is force-terminated after one
  hour on 1.32.7-gke.1079000 or later, 10 minutes before that.
- **Zones are balanced only on scale-up.** Scale-down ignores the location policy and can
  leave nodes uneven across zones.
- Limitations listed: strict topology spread (`DoNotSchedule`) is not supported; local
  PersistentVolumes are not supported; pods with priority below -10 do not trigger
  scale-up; scale-up can fail on IP exhaustion.
- The `optimize-utilization` profile scales down more aggressively.

## PodDisruptionBudgets

- A PDB limits how many replicas are down at once from **voluntary** disruptions that go
  through the Eviction API (`kubectl drain`, node upgrades, autoscaler).
- Involuntary disruptions (hardware failure, kernel panic, node partition) are **not
  prevented**, but they count against the budget.
- Deleting a pod or Deployment directly bypasses the PDB.
- Pods replaced by a Deployment or StatefulSet rolling update count against the budget, but
  the rollout itself is not limited by it.
- A pod matched by more than one PDB cannot be evicted.

## HorizontalPodAutoscaler

- `desiredReplicas = ceil(currentReplicas × currentMetric / desiredMetric)`.
- A `Utilization` target is a percentage of the containers' **requests**. If a container in
  the pod has no request for that resource, the HPA takes no action on that metric.
- The control loop runs every 15 s by default; changes within the tolerance (10 % by
  default) are ignored.
- Default behaviour: scale-up has no stabilisation window and may add 100 % or 4 pods per
  15 s, whichever is more; scale-down uses a 300 s stabilisation window.
- CPU from pods still starting is ignored for an initialisation period (default 5 min)
  unless the pod is Ready; the docs suggest a startup or readiness probe that passes only
  after the start-up CPU spike.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/cluster-autoscaler>
- <https://kubernetes.io/docs/concepts/workloads/pods/disruptions/>
- <https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/>
