---
name: cloudflare-edge
description: >
  Use when working on what sits between a client and an origin behind Cloudflare — listing or
  changing a zone's DNS records through the API, deciding proxied against DNS-only, a CNAME
  at the apex, Authenticated Origin Pulls (zone-level or per-hostname) and why the origin
  refuses direct requests, WAF custom rules, skip rules and rate limiting rules, or reaching a
  host through Cloudflare Tunnel and SSH via `cloudflared access ssh`. Do not use for Pages
  deployments, for reading request logs or analytics during an incident, for registrar or
  Zero Trust device policy, or for one project's zone layout.
---

# Cloudflare edge

Lines marked **[ours]** are engineering advice, not Cloudflare's statement.

## DNS: what the record decides

- **Proxied** A/AAAA/CNAME records answer with Cloudflare anycast IPs; **DNS-only** ones answer
  with the origin. Only proxied traffic gets the WAF, caching, rules and HTTP analytics. Other
  types (MX, TXT, …) are always DNS-only. A proxied record's TTL is fixed at 300 s.
- [ours] Before anything else in an edge investigation, list the record:
  `GET /zones/{zone_id}/dns_records?name=app.example.com` (token with *DNS Read*). A rule
  that "does not fire" on a DNS-only host is not broken; the traffic never reaches it.
- A CNAME at the apex is flattened by default on every plan; proxied records are always
  flattened. Flattening other CNAMEs (all, or per record) is a paid-plan setting, and it can
  break third-party verification that expects to see the CNAME.
- A flattened chain ending in no A/AAAA answers empty (NODATA). [ours] That is a dangling
  target, not slow propagation.

Endpoint parameters and flattening details: [`references/dns.md`](references/dns.md).

## Authenticated Origin Pulls

The origin checks a client certificate that Cloudflare presents, so only Cloudflare's proxied
requests are served. Three independent levels: **global** (a Cloudflare certificate shared by
all customers: proves "from Cloudflare", not "from my account"), **zone-level** and
**per-hostname** (your own uploaded leaf certificate). For one hostname, per-hostname beats
zone-level beats global. Needs SSL mode Full or Full (strict); not compatible with Tunnel.

- **A request straight to the origin IP fails** once the origin enforces the certificate; the
  docs give that as the test. [ours] So `curl https://<origin-ip>` failing is the expected
  result, not an outage: test through the proxied hostname.
- Roll out in order: upload the cert, install the CA on the origin with verification
  **optional**, turn AOP on, confirm proxied traffic, then make verification **required**.
  Requiring first takes the site down.
- [ours] Per-hostname certificates expire; Cloudflare can alert 30 and 14 days before. Turn the
  alert on.

Setup steps and API paths: [`references/origin-pulls.md`](references/origin-pulls.md).

## WAF custom and rate limiting rules

Order: IP Access rules → custom rules → rate limiting rules → Managed Rules. A terminating
action (Block, challenge) ends evaluation; Log does not.

- **Skip** in a custom rule exempts matching traffic from rate limiting, Managed Rules, Super
  Bot Fight Mode and others, but not from the Free-plan Bot Fight Mode. [ours] Scope a skip as
  narrowly as a block: an over-broad skip is an open door.
- Rate limiting counts are approximate and lag a few seconds; it is not a precise quota. The
  period, timeout and counting keys allowed grow with the plan (Free: one rule, 10 s, by IP).
- Log action is Enterprise only.

Plan limits: [`references/waf.md`](references/waf.md).

## Tunnel and SSH through Access

`cloudflared` connects **outbound**, so the origin can drop all inbound traffic. The hostname
is a CNAME to `<UUID>.cfargotunnel.com`, which only serves records in the same account; with
the tunnel down, visitors get error 1016. Prefer remotely-managed tunnels; locally-managed ones
are for development or legacy setups.

Client side of SSH, with `cloudflared` installed:

```
Host ssh.example.com
  ProxyCommand /usr/local/bin/cloudflared access ssh --hostname %h
```

`ssh user@ssh.example.com` opens a browser for the identity provider. [ours] The binary path
differs by OS and install method; a wrong path fails as a generic SSH connection error.

Tunnel facts: [`references/tunnel.md`](references/tunnel.md).

## Further reading

Book `computer-networks`, sections `20.3.3` (a reverse-proxy CDN and a CNAME at the apex) and `20.3.4` (locking the origin to the CDN), through any `books` server. Not needed to follow this skill.
