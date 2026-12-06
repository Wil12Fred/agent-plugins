# Authenticated Origin Pulls: facts

## Levels

| Level | Certificate | Applies to |
|---|---|---|
| Global | Cloudflare's, shared across accounts | all proxied traffic of the zone |
| Zone-level | your leaf certificate | all proxied traffic of the zone |
| Per-hostname | your leaf certificate | proxied traffic to the associated hostname |

- Precedence for a hostname: per-hostname, then zone-level, then global.
- Works with SSL/TLS mode Full or Full (strict); not with Off or Flexible; not compatible with
  Cloudflare Tunnel.
- FIPS needs your own certificate. Zone-level and per-hostname accept ML-DSA certificates.

## Zone-level setup

1. Create a CA and a leaf certificate; upload the **leaf** and its key (dashboard:
   *Origin Server → Authenticated Origin Pulls → Zone-level*). Uploading a root CA fails.
   Cloudflare does not supply a zone-level certificate.
2. Install the CA on the origin.
3. Accept client certificates without requiring them: NGINX `ssl_client_certificate <ca>` with
   `ssl_verify_client optional;`, Apache `SSLCACertificateFile`. Log the verification result.
4. Turn zone-level AOP on (separate from the global toggle).
5. When proxied traffic verifies, require it: NGINX `ssl_verify_client on;`, Apache
   `SSLVerifyClient require`.

Test: send a request to the origin IP directly; with enforcement on it should fail certificate
validation.

## Per-hostname setup

- Upload: `POST /zones/{zone_id}/origin_tls_client_auth/hostnames/certificates` with
  `certificate`, `private_key`, `bundle_method`; keep the returned `id`.
- Associate the hostname with that certificate id (at upload or later, through the
  "enable or disable a hostname for client authentication" endpoint), then follow the same
  optional-then-required origin steps.
- The global certificate cannot be used per hostname. For OpenSSL leaves set
  `basicConstraints=CA:FALSE`.
- Expiry notifications can be sent 30 and 14 days before.

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/>
- <https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/set-up/zone-level/>
- <https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/set-up/per-hostname/>
