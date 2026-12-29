---
name: gke-scheduling-and-autoscaling
description: >
  Use when pods on GKE stay Pending after a node is drained, upgraded or scaled down, when
  choosing between hard and soft topology spread or pod anti-affinity, when the cluster
  autoscaler removes nodes that look busy, when a PodDisruptionBudget did not prevent an
  outage, or when an HPA scales too late. Gives what each mechanism decides, what it reads
  (requests, not usage) and how they combine into an outage. Do not use for Ingress or
  load-balancer behaviour (use gke-ingress-and-gclb), for reading the logs of an incident
  (use cloud-logging-queries), or for one project's chosen replica counts — that is its
  own runbook.
---

# GKE scheduling and autoscaling: how node churn becomes an outage

Lines marked **[ours]** are engineering advice, not the vendor's statement.

## The four facts that decide most incidents

1. **Hard constraints leave a pod Pending; soft ones never do.** `whenUnsatisfiable:
   DoNotSchedule` and `requiredDuringScheduling…` anti-affinity filter nodes out;
   `ScheduleAnyway` and `preferred…` only score them.
2. **The cluster autoscaler reads pod requests, not usage.** A pod that asks for
   `cpu: 10m` and uses two cores makes its node look nearly empty, so the node is a
   scale-down candidate.
3. **A PDB only limits evictions.** It throttles a drain or an autoscaler scale-down; it
   does not stop a node failure, a direct `kubectl delete pod`, or a Deployment's own
   rolling update.
4. **The GKE cluster autoscaler does not support `DoNotSchedule` spread constraints**,
   and it balances zones only on scale-up. The docs suggest `ScheduleAnyway` instead.

## The chain [ours]

Requests understated → nodes look idle → autoscaler drains one → the evicted replica must
land in one zone (spread `DoNotSchedule`) on a node with no sibling (required hostname
anti-affinity) → no existing node qualifies and the autoscaler may not add one for that
constraint → Pending. Meanwhile the HPA, targeting a high utilisation of the same
understated requests, sees every pod "over" target or adds pods that cannot schedule either.

Break the chain at the cheapest link:

- Set `requests` close to observed steady usage. This is the input to both the
  autoscaler and the HPA.
- Prefer `ScheduleAnyway` and `preferred` anti-affinity unless co-location is genuinely
  worse than not running. Keep a hard rule only where you have measured that it can always
  be met with one node fewer.
- Give every multi-replica workload a PDB (`maxUnavailable: 1`), and remember it guards
  drains only.
- Keep the HPA target low enough that a scale-up finishes before saturation: the
  formula is proportional, so a 90 % target leaves 10 % headroom for the whole time it
  takes to schedule, pull and pass readiness.

## Before you change anything

- `kubectl describe pod` on the Pending pod: the scheduler's message names which filter
  failed (spread, anti-affinity, resources).
- Compare `requests` with actual usage before blaming the autoscaler.
- Check every pod matches its own spread `labelSelector`; one that does not is not counted.

## Further reading

Book `devops-foundations`, section `16.3` (placement and disruption under autoscaling),
through any `books` server. Not needed to follow this skill.

## References

- [`references/spread-and-affinity.md`](references/spread-and-affinity.md) — topology
  spread fields and limits, pod anti-affinity required vs preferred.
- [`references/autoscaling-and-disruption.md`](references/autoscaling-and-disruption.md)
  — cluster autoscaler decisions and blockers, PDB scope, HPA formula and defaults.
