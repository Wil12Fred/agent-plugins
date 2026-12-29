# Topology spread and pod anti-affinity: the facts that decide a Pending pod

Further reading (not a step): book `devops-foundations`, section `16.3.1` (spreading replicas:
the fields, hard and soft rules, worked examples), through any `books` server
(`book_section_get`). Everything needed to diagnose and fix is below.

## topologySpreadConstraints

- `whenUnsatisfiable: DoNotSchedule` is the **default**, and it leaves the pod Pending;
  `ScheduleAnyway` only prefers nodes that reduce skew.
- `maxSkew` (> 0) is measured against the **global minimum** across eligible domains.
- `minDomains` (only with `DoNotSchedule`): while fewer eligible domains exist, the global
  minimum is treated as 0. Unset behaves as 1.
- A node **without** the `topologyKey` label is bypassed: the workload's pods are never
  placed there.
- Nothing rebalances after pods are removed (the docs point to the Descheduler).
- Domains come from **existing nodes**: a node pool scaled to zero is a zone the scheduler
  does not know about.
- A pod whose labels do not match its own constraint's selector is not counted.

## Pod affinity and anti-affinity

- Rules match the **labels of pods already running** in a topology domain, not node labels.
- `required…` filters nodes and can leave the pod Pending; `preferred…` adds a `weight`
  (1–100) to the score and never blocks. A running pod is never moved later.
- `topologyKey: kubernetes.io/hostname` with a required rule means "at most one per node".
  Every node must carry the key consistently; its value is provider-specific and not
  guaranteed to equal the node name.
- The admission controller `LimitPodHardAntiAffinityTopology` can restrict required
  anti-affinity to `kubernetes.io/hostname`.
- Upstream does not recommend inter-pod affinity above several hundred nodes.

## Sources (read on 2026-12-06)

- <https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/>
- <https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/>
