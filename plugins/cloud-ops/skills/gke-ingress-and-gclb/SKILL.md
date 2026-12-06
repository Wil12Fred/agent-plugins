---
name: gke-ingress-and-gclb
description: >
  Use when a request through a GKE Ingress (class gce) fails at about 30 seconds, returns
  502 while pods look healthy, needs an HTTP-to-HTTPS redirect or an SSL policy, or when
  deciding where client mTLS or a TLS policy can be configured for a GKE-exposed service.
  Gives what the Ingress controller creates, which knob lives in BackendConfig, which in
  FrontendConfig, and which only on the load balancer itself. Do not use for internal
  service-to-service traffic or a service mesh, for scheduling or autoscaling (use
  gke-scheduling-and-autoscaling), or for one project's hostnames and certificates — that
  is its own configuration.
---

# GKE Ingress and the external Application Load Balancer

Lines marked **[ours]** are engineering advice, not Google's statement.

A GKE Ingress of class `gce` is a **description**; the controller turns it into a forwarding
rule, target proxy, URL map, one backend service per Service and port, health checks,
firewall rules and NEGs. **Anything you change on those by hand is overwritten** on the next
sync or upgrade. So every question is: which Kubernetes object carries this setting?

| Want | Where it lives |
|---|---|
| Backend timeout (default **30 s**), connection draining, custom health check, Cloud Armor, IAP, CDN | `BackendConfig`, referenced from the **Service** by `cloud.google.com/backend-config` |
| HTTP→HTTPS redirect, SSL policy (min TLS version, ciphers) | `FrontendConfig`, referenced from the **Ingress** by `networking.gke.io/v1beta1.FrontendConfig` |
| Client mTLS (trust config + server TLS policy on the HTTPS proxy) | **not** an Ingress object in the pages read; see below |

## Traps

- **A 30 s cut-off is the backend service timeout**, not the app. Raise `timeoutSec` in the
  BackendConfig of that Service's port. [ours] Prefer making the long call asynchronous;
  Google also does not guarantee the TCP connection stays open for the whole timeout.
- **A BackendConfig on a port no Ingress uses is ignored**, silently. Only one applies per
  Service and port.
- **The health check comes from the readiness probe only if pods existed when the Ingress
  was created**, and later probe edits are not picked up. [ours] When the probe path
  changed, set `healthCheck` in the BackendConfig explicitly rather than trusting inference.
- **The redirect needs both HTTP and HTTPS served** by the Ingress, and applies to the whole
  Ingress.
- **SSL policy is created outside GKE** and named in the FrontendConfig.

## Client mTLS

On the load balancer, mTLS is a Certificate Manager **trust config** referenced by a
**ServerTlsPolicy**, attached to the **target HTTPS proxy**. The GKE Ingress pages read here
expose no field for it, GKE Ingress does not support Certificate Manager certificates, and
the Ingress page tells you to turn mutual TLS off on the application behind an external
Application Load Balancer. A hand-attached policy on an Ingress-owned proxy is the kind of
manual change GKE overwrites. [ours] If clients must present certificates, plan for a load
balancer you own (or check the current GKE Gateway docs) rather than an Ingress, and read the
validated-certificate headers the load balancer can forward instead of re-terminating TLS
in the pod.

GKE Ingress is in maintenance mode; Google recommends the Gateway API for new work. Its
equivalents: `GCPBackendPolicy` (`timeoutSec`, default 30 s) and `GCPGatewayPolicy`
(`sslPolicy`).

## References

- [`references/ingress-objects.md`](references/ingress-objects.md) — what the controller
  creates, BackendConfig and FrontendConfig fields, health-check inference, limits.
- [`references/mtls-and-tls-policy.md`](references/mtls-and-tls-policy.md) — the
  load balancer's mTLS pieces, validation modes, forwarded headers, the Gateway policies.
