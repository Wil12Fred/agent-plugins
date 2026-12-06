# S3 origin: default root object and origin access control

## Default root object

- Returned for a request to the **root URL** only. Give a file name (`index.html`) or a
  path (`folder/index.html`), **without** a leading slash — a leading slash can produce
  403 Access Denied.
- A request for a subdirectory (`/install/`) does **not** get the default root object, even
  if `install/index.html` exists, unless the root object itself was set to that path.
- An S3 bucket configured as a website returns its index document for subdirectories too.
- Without a default root object, the root request goes to the origin; from S3 that can be a
  listing of the bucket (when permissions allow) or 403.
- An invalid name returns `400 InvalidDefaultRootObject`, cached for 10 seconds by default.
- Invalidate the root object by its path like any other file.

## Origin access control (OAC)

- Recommended over the legacy origin access identity (OAI). OAC supports every Region,
  SSE-KMS, and `PUT`/`DELETE` to S3; OAI does not, or needs workarounds.
- Requires a **regular bucket origin**; a bucket configured as a website endpoint must be a
  custom origin and cannot use OAC or OAI.
- Object Ownership must be *Bucket owner enforced* (the default) or *Bucket owner preferred*
  if ACLs are needed.
- Bucket policy: principal `{"Service": "cloudfront.amazonaws.com"}`, action `s3:GetObject`,
  resource `arn:aws:s3:::BUCKET/*`, condition `StringEquals` `AWS:SourceArn` =
  `arn:aws:cloudfront::ACCOUNT:distribution/ID`.
- SSE-KMS: add a key-policy statement for the same principal and condition.
- Signing behaviour `always` (recommended) signs every origin request; `never` needs a
  public bucket.
- Migration: allow both OAI and OAC in the bucket policy, switch the distribution, then
  remove the OAI statement after it is deployed.

## Sources (read on 2026-12-06)

- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/DefaultRootObject.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html>
- <https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/invalidation-specifying-objects.html>
