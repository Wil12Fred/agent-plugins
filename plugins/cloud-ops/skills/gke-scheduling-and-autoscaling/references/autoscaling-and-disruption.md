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

## PodDisruptionBudgets and the HPA

Further reading (not a step): book `devops-foundations`, sections `16.3.2` (voluntary and
involuntary disruptions, what a PDB limits) and `16.3.3` (what the autoscalers read, the HPA's
default behaviour), through any `books` server (`book_section_get`).

- A PDB is checked by the **Eviction API only**: drains, node upgrades, autoscaler scale-down.
  Node failures are not prevented but count against the budget; a direct delete bypasses it;
  a Deployment or StatefulSet rollout counts against it but is not limited by it.
- A pod matched by more than one PDB cannot be evicted. `minAvailable` equal to the replica
  count (or `maxUnavailable: 0`) requires zero voluntary evictions: a drain of a node running
  one of those pods never completes.
- HPA: `desiredReplicas = ceil(currentReplicas × currentMetric / desiredMetric)`; a
  `Utilization` target is a percentage of **requests**, and a container with no request for
  that resource means no action on that metric.
- HPA defaults: 15 s loop, 10 % tolerance; scale-up has no stabilisation window and may add
  100 % or 4 pods per 15 s, whichever is more; scale-down waits 300 s.
- CPU from pods still starting is ignored for 5 min unless the pod is Ready: use a startup or
  readiness probe that passes only after the start-up spike.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/cluster-autoscaler>
- <https://kubernetes.io/docs/concepts/workloads/pods/disruptions/>
- <https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/>
- <https://kubernetes.io/docs/tasks/run-application/configure-pdb/> (read on 2026-12-25)
