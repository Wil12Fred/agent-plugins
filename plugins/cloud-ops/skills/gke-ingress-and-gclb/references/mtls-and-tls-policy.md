# mTLS and TLS policy on the external Application Load Balancer

Further reading (not a step), through any `books` server: book `computer-security`, section `14.2.3` (mutual TLS and client certificates).

## mTLS on the load balancer

All Application Load Balancers support mTLS: the load balancer asks the client for a
certificate during the handshake. On a global external Application Load Balancer:

1. **Trust config** (Certificate Manager, global): trust anchor (root), optional
   intermediates, optional allowlisted certificates.
2. **ServerTlsPolicy** (Network Security, `global`): its `mtlsPolicy` sets
   `clientValidationMode` and `clientValidationTrustConfig`.
3. **Attach** the policy to the **target HTTPS proxy** (`serverTlsPolicy` field).

Validation modes:

- `ALLOW_INVALID_OR_MISSING_CLIENT_CERT` — requests reach the backend even if validation
  fails or no certificate is sent.
- `REJECT_INVALID` — only requests with a certificate that validates reach the backend.
- `ALLOW_VALIDATION_RELAXATIONS` — validate with relaxations such as an expired leaf
  certificate or SHA-1.

The load balancer can forward the result to backends in custom request headers (for
example presence, chain verified, error, hash, serial number, SPIFFE ID, SANs, validity
dates); header names are yours to choose.

The mTLS page does not mention GKE Ingress or Gateway. The GKE Ingress page says GKE
Ingress does not support Certificate Manager certificates and that manual changes to the
generated load balancer are overwritten.

## SSL policy

- Ingress: `FrontendConfig.spec.sslPolicy`.
- Gateway: `GCPGatewayPolicy.spec.default.sslPolicy`; by default no SSL policy is attached.
  The page states that an SSL policy applies to the frontend TLS configuration, standard TLS
  and mTLS alike.

## Gateway API equivalents

- `GCPBackendPolicy`: `timeoutSec` (default 30 s), `connectionDraining`,
  `securityPolicy`, `iap`, `sessionAffinity`, `logging`, `maxRatePerEndpoint`.
- `GCPGatewayPolicy`: `sslPolicy`, `allowGlobalAccess`, `region`. No client-mTLS field is
  documented on that page.

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/load-balancing/docs/https/setting-up-mtls-global-ext-https>
- <https://docs.cloud.google.com/load-balancing/docs/https>
- <https://docs.cloud.google.com/kubernetes-engine/docs/concepts/ingress-xlb>
- <https://docs.cloud.google.com/kubernetes-engine/docs/how-to/configure-gateway-resources>
