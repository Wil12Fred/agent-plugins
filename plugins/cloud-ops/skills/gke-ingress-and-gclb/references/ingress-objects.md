# GKE Ingress: objects, BackendConfig, FrontendConfig

## What the controller creates

- `kubernetes.io/ingress.class: "gce"` → external Application Load Balancer;
  `"gce-internal"` → internal. The annotation is deprecated upstream but GKE still uses it.
- Created: forwarding rule and IP, target HTTP proxy (and HTTPS proxy when TLS is set), URL
  map, a backend service per unique Service name and port, health checks, firewall rules,
  NEGs.
- Container-native load balancing (NEGs of type `GCE_VM_IP_PORT`, traffic straight to pod
  IPs) is on by default for VPC-native clusters without Shared VPC or GKE Network Policy.
- Manual changes to the generated load balancer are overwritten on resource changes,
  periodic syncs and cluster upgrades.
- Limits: frontends only on ports 80 and 443; several Ingress objects cannot share one load
  balancer; Certificate Manager certificates are not supported; single-stack IPv6 is not
  supported. The page says to turn off mutual TLS on the application, as it is not supported
  for external Application Load Balancers.
- GKE Ingress is in maintenance mode; the Gateway API is recommended.

## Health checks

- The readiness probe is used as the health check only if the pods exist when the Ingress
  is created; with zero replicas the default check applies.
- Changing the readiness probe later does not change the health check.
- BackendConfig `healthCheck`: `checkIntervalSec` (default 5), `timeoutSec` (≤ interval),
  `healthyThreshold` / `unhealthyThreshold` (default 2), `type` HTTP, HTTPS or HTTP2 (no
  gRPC), `requestPath` (default `/`), `port`.

## BackendConfig (`cloud.google.com/v1`)

- Attach on the **Service**: `cloud.google.com/backend-config: '{"default": "my-backendconfig"}'`
  or per port, `'{"ports": {"80": "my-backendconfig"}}'`.
- `timeoutSec`: backend service timeout; **30 s when unset**. The load-balancing overview
  adds that Google does not guarantee the TCP connection stays open for the whole timeout.
- `connectionDraining.drainingTimeoutSec`: 0–3600; 0 (default) disables draining.
- Ignored when the Service port is not used by any Ingress. One BackendConfig per Service
  and port. IAP and Cloud CDN cannot be enabled in the same BackendConfig.

## FrontendConfig (`networking.gke.io/v1beta1`)

- Attach on the **Ingress**: `networking.gke.io/v1beta1.FrontendConfig: "my-frontendconfig"`.
  External Ingress only.
- `redirectToHttps.enabled: true`; `responseCodeName` defaults to `MOVED_PERMANENTLY_DEFAULT`
  (301); others are 302, 303, 307, 308. Needs the Ingress to serve both HTTP and HTTPS.
- `sslPolicy`: name of an SSL policy in the same project as the cluster.

## Example (fictitious names)

```yaml
apiVersion: cloud.google.com/v1
kind: BackendConfig
metadata: {name: api-backend}
spec:
  timeoutSec: 120
  connectionDraining: {drainingTimeoutSec: 30}
  healthCheck: {type: HTTP, requestPath: /healthz, port: 8080}
---
apiVersion: networking.gke.io/v1beta1
kind: FrontendConfig
metadata: {name: web-frontend}
spec:
  redirectToHttps: {enabled: true}
  sslPolicy: my-ssl-policy
```

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/ingress>
- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/ingress-xlb>
- <https://docs.cloud.google.com/kubernetes-engine/docs/how-to/ingress-configuration>
- <https://docs.cloud.google.com/load-balancing/docs/https>
