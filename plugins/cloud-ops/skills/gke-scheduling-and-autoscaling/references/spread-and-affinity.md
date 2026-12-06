# Topology spread and pod anti-affinity

## topologySpreadConstraints

- `maxSkew` is required and must be greater than zero. With `DoNotSchedule` it is the
  largest allowed difference between the matching pods in a domain and the **global
  minimum** across eligible domains. With `ScheduleAnyway` the scheduler only prefers
  domains that reduce skew.
- `topologyKey` is a node label key; nodes sharing its value form one domain. A node
  **without** the key is bypassed: pods of that workload are not placed there.
- `whenUnsatisfiable`: `DoNotSchedule` (the default) refuses to schedule; `ScheduleAnyway`
  schedules while favouring nodes that minimise skew.
- `minDomains` (optional, only with `DoNotSchedule`): while fewer eligible domains exist
  than this number, the global minimum is treated as 0. Unset behaves as 1.
- Known limitations:
  - Removing pods can leave the spread unbalanced; nothing rebalances by itself (the docs
    point to the Descheduler).
  - Domains are discovered from **existing nodes**. A node pool scaled to zero is a zone
    the scheduler does not know about, which the docs flag as a problem in autoscaled
    clusters.
  - A pod whose labels do not match its own constraint's selector is not counted.

## Pod affinity and anti-affinity

- Rules are about the labels of pods already running in a topology domain, not node labels.
- `requiredDuringSchedulingIgnoredDuringExecution`: the scheduler only places the pod where
  the rule holds; otherwise it stays Pending. `preferred…` adds a `weight` (1–100) to a
  node's score and never blocks.
- `IgnoredDuringExecution`: a running pod is not moved when the situation changes later.
- `topologyKey: kubernetes.io/hostname` makes the domain one node: "at most one per node"
  when required. Every node must carry the key consistently.
- The admission controller `LimitPodHardAntiAffinityTopology` can restrict required
  anti-affinity to `kubernetes.io/hostname`.
- Inter-pod affinity costs a lot of scheduler work; upstream does not recommend it above
  several hundred nodes.
- The value of `kubernetes.io/hostname` is provider-specific and not guaranteed to equal the
  node name.

## Sources (read on 2026-12-06)

- <https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/>
- <https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/>
