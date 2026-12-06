# WAF custom rules and rate limiting rules: facts

## Evaluation order

1. IP Access rules
2. Firewall rules (deprecated)
3. Custom rules
4. Rate limiting rules
5. Managed Rules

A terminating action stops evaluation for the request; a non-terminating one (Log) does not.

## Custom rules

- An expression in the Rules language plus an action; phase `http_request_firewall_custom`;
  evaluated in order.
- Actions: Block and Managed Challenge are the usual ones; Skip; Log (Enterprise only).
- Rules per zone: Free 5, Pro 20, Business 100, Enterprise 1,000. Regex: Business and
  Enterprise. Account-level custom rulesets: Enterprise.
- Skip can exempt matching requests from rate limiting rules, Managed Rules, Super Bot Fight
  Mode and other products; it cannot skip Bot Fight Mode.

## Rate limiting rules

- Parts: matching expression, characteristics (the counting key, e.g. IP), period, requests per
  period, mitigation timeout, action. The action holds for the whole timeout (Enterprise may
  throttle instead).
- Business and above may set a separate counting expression, which can use the response code
  and headers.
- Counting is approximate; counters can lag a few seconds and let extra requests through.

| Plan | Rules | Period | Timeout | Keys |
|---|---|---|---|---|
| Free | 1 | 10 s | 10 s | IP |
| Pro | 2 | up to 1 min | up to 1 h | IP |
| Business | 5 | up to 10 min | up to 1 day | IP, IP with NAT support |
| Enterprise | 100 | up to 65,535 s | up to 1 day (longer through API) | more |

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/waf/concepts/>
- <https://developers.cloudflare.com/waf/custom-rules/>
- <https://developers.cloudflare.com/waf/custom-rules/skip/>
- <https://developers.cloudflare.com/waf/rate-limiting-rules/>
