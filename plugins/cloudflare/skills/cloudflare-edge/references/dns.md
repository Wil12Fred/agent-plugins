# DNS records: facts

## List a zone's records

`GET https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records`, token with *DNS Read*
or *DNS Write*.

| Query parameter | Meaning |
|---|---|
| `name` | record name; variants match `exact`, `contains`, `startswith`, `endswith` |
| `type` | `A`, `AAAA`, `CNAME`, `MX`, … |
| `content` | record content, same match variants |
| `proxied` | boolean |
| `match` | `all` (AND) or `any` (OR) across filters |
| `page`, `per_page` | offset pagination |

## Proxied and DNS-only

- Proxied: answers are Cloudflare anycast IPs; HTTP(S) passes through Cloudflare. Required for
  origin DDoS protection, caching, WAF and other rules, and HTTP analytics.
- DNS-only: answers are the origin address; only DNS analytics.
- Only `A`, `AAAA` and `CNAME` can be proxied.
- Proxied TTL: *Auto*, 300 seconds, not editable.

## CNAME flattening

- Returns the final address of the CNAME chain instead of the CNAME.
- Apex CNAME: flattened by default on all plans.
- Proxied records: always flattened (they answer with Cloudflare IPs).
- Flatten all CNAMEs (`flatten_all_cnames`) or one record (`flatten_cname`, tag
  `cf-flatten-cname`): paid plans only; per-record is not offered at the apex, on proxied
  records, or while flatten-all is on.
- Flattening can break domain verification that looks for the CNAME.
- A chain whose target has no A/AAAA returns an empty answer (NODATA).

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/api/resources/dns/subresources/records/methods/list/>
- <https://developers.cloudflare.com/dns/manage-dns-records/reference/proxied-dns-records/>
- <https://developers.cloudflare.com/dns/cname-flattening/>
- <https://developers.cloudflare.com/dns/cname-flattening/set-up-cname-flattening/>
