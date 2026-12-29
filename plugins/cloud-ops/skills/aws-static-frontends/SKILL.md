---
name: aws-static-frontends
description: >
  Use when working on a static site served from S3 through CloudFront — finding which
  distribution serves a domain, reading its aliases and origin, invalidating after a
  deploy, explaining a 403 or a bucket listing at the root or in a subdirectory, or
  locking the bucket to CloudFront with origin access control. Gives the CLI queries, the
  invalidation rules and cost, and the default-root-object trap. Do not use for server-side
  rendered apps, Lambda@Edge logic, DNS registrar setup, or one project's distribution ids
  and bucket names — those are its own configuration.
---

# S3 + CloudFront static sites

Lines marked **[ours]** are engineering advice, not AWS's statement.

## Which distribution serves this domain?

```bash
aws cloudfront list-distributions --query \
  "DistributionList.Items[?Aliases.Items && contains(Aliases.Items, 'www.example.com')].{Id:Id,Domain:DomainName,Origins:Origins.Items[].DomainName,Status:Status}"
aws cloudfront get-distribution --id EXAMPLEID \
  --query '{Domain:Distribution.DomainName,Status:Distribution.Status,Aliases:Distribution.DistributionConfig.Aliases,Root:Distribution.DistributionConfig.DefaultRootObject}'
```

`Aliases.Items` is **absent** when a distribution has no aliases, hence the guard. The CLI
paginates automatically; `--max-items` truncates. [ours] Resolve by alias, never by
"the one whose origin looks right" — two distributions can share a bucket.

## After a deploy

- Invalidate, or ship **versioned file names**. AWS recommends versioning for frequent
  updates: an invalidation does not reach browsers or proxies that already hold the file,
  and it costs money past the free allowance.
- The usual split [ours]: hashed asset names with long cache lifetimes, plus an
  invalidation of the entry points (`/index.html`, `/`) only.
- Paths are case-sensitive, start with `/`, and `*` is a wildcard **only at the end**;
  quote it in the shell (`"/*"`). `/*` counts as **one** path for billing; the first 1,000
  paths a month per account are free.
- Invalidations are asynchronous: wait with `aws cloudfront wait invalidation-completed`
  before declaring the deploy live.

## Default root object trap

`DefaultRootObject` (`index.html`, no leading slash) answers **only the root URL**. A
request for `/docs/` does not get `docs/index.html` — unlike an S3 website endpoint's index
document. Without a root object, the root request goes to the origin and can return a
bucket listing or 403. [ours] For subdirectory index pages, rewrite the URI at the edge or
deploy explicit paths; do not switch the origin to the website endpoint just for this.

## Origin access control

Use **OAC**, not the legacy OAI: the bucket policy allows `cloudfront.amazonaws.com`
`s3:GetObject` with `AWS:SourceArn` equal to the distribution's ARN. OAC works with a
**regular bucket origin only** — an S3 website endpoint is a custom origin and cannot use
OAC, so choosing the website endpoint for index documents means a public bucket. SSE-KMS
needs a KMS key-policy statement for the same principal.

## Further reading

Book `web-back-end`, section `16.1` (HTTP caching: freshness, validation, `Cache-Control`),
and book `computer-networks`, section `20.3.1` (surrogates and CDNs), through any `books`
server. Not needed to follow this skill.

## References

- [`references/cloudfront-cli.md`](references/cloudfront-cli.md) — list and get
  distributions, invalidation syntax, waiter, cost.
- [`references/s3-origin.md`](references/s3-origin.md) — default root object, OAC vs OAI,
  bucket and key policies.
