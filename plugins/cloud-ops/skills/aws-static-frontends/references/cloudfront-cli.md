# CloudFront from the CLI

## Finding a distribution

- `aws cloudfront list-distributions` returns `DistributionList.Items[]` with `Id`, `ARN`,
  `Status` (e.g. `Deployed`), `DomainName` (`*.cloudfront.net`), `Aliases`
  (`Quantity`, `Items[]` — `Items` absent when `Quantity` is 0), `Origins.Items[].DomainName`,
  `Enabled`.
- Pagination is automatic; `--max-items` with `--starting-token` pages manually;
  `--page-size` only changes the size of each call. With `--output text` and `--query`,
  start the query at `DistributionList.Items`.
- `aws cloudfront get-distribution --id ID` adds `Distribution.DistributionConfig`
  (`Aliases`, `DefaultRootObject`, `Origins.Items[].OriginAccessControlId`) and a top-level
  `ETag`. `get-distribution-config` returns the config and ETag used for
  `update-distribution` (the ETag goes in as `IfMatch`).

## Invalidations

- `aws cloudfront create-invalidation --distribution-id ID --paths "/index.html" "/*"`;
  `--paths` and `--invalidation-batch` are mutually exclusive.
- The response has `Invalidation.Id` and `Status: InProgress`; `Completed` when done.
  Reusing a `CallerReference` with the same paths returns the earlier invalidation; with
  different paths it is an `InvalidationBatchAlreadyExists` error.
- `aws cloudfront wait invalidation-completed` polls every 20 s and fails after 30 checks.
- Paths: relative to the distribution; must begin with `/` in the API (the console lets you
  omit it); case-sensitive; `*` only as the last character, elsewhere it is literal; quote it
  in the CLI; maximum 4,000 characters; no `~`.
- Directories: invalidate both `/images` and `/images/` if you have not standardised.
- Forwarded query strings must be included, or use `/file.ext*`. Cookie and header
  variants are all invalidated together.
- Cost: the first 1,000 paths per month per account are free; a wildcard path counts as
  one, however many files it removes; each path in a request is counted.
- Versioned file names are recommended over invalidation for frequent updates: browsers and
  intermediate caches may keep an invalidated file until it expires there.

## Sources (read on 2026-12-06)

- <https://docs.aws.amazon.com/cli/latest/reference/cloudfront/list-distributions.html>
- <https://docs.aws.amazon.com/cli/latest/reference/cloudfront/get-distribution.html>
- <https://docs.aws.amazon.com/cli/latest/reference/cloudfront/create-invalidation.html>
- <https://docs.aws.amazon.com/cli/latest/reference/cloudfront/wait/invalidation-completed.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/Invalidation.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/invalidation-specifying-objects.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PayingForInvalidation.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html>
