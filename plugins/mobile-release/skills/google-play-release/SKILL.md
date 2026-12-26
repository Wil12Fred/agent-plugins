---
name: google-play-release
description: >
  Use when automating or debugging a Google Play release — the Google Play Developer API
  (androidpublisher v3) with a service account, the edits workflow (insert, upload a bundle,
  assign a track, commit), an edit that was invalidated, track names, a staged rollout with
  `userFraction` and how to halt it, a rejected `versionCode`, Play App Signing and the upload key
  against the app signing key, or which declarations stay in the Play Console. Do not use for the
  App Store (use app-store-connect-release), for building the Flutter bundle (use
  flutter-toolchain-pinning), for in-app purchases and subscriptions, or for one app's package
  name and tester lists.
---

# Google Play release

Lines marked **[ours]** are engineering advice, not Google's statement. Only the documented
Google Play Developer API and the Play Console are covered.

## Access

Enable the Google Play Developer API in a Google Cloud project, create a **service account**,
then invite its email in Play Console *Users and permissions* and grant permissions there. No
account linking is needed any more. [ours] Grant *Release apps to testing tracks* first and add
*Release to production…* only when the pipeline really promotes to production.

## The edits workflow

```
POST   .../applications/{pkg}/edits                          → editId
POST   upload/.../applications/{pkg}/edits/{editId}/bundles  → versionCode
PUT    .../edits/{editId}/tracks/{track}                     releases[]
POST   .../edits/{editId}:commit
```

- Nothing is live until **commit**; an invalid edit fails at commit and changes nothing.
- **One open edit per user.** A new edit invalidates yours; anyone committing, or any change in
  the Play Console, invalidates every other open edit. [ours] Create, use and commit an edit in
  one run; never keep one open across jobs, and do not run two release jobs for one app at once.
- `changesNotSentForReview=true` on commit keeps the changes out of review until someone sends
  them from the Play Console.
- [ours] Raise the client's HTTP timeout for the bundle upload; Google suggests 2 minutes.

## Tracks and staged rollout

- Track names: `production`, `beta` (open testing), `alpha`, **`qa` (internal testing)**, closed
  tracks by their custom name; form factors prefix them (`wear:production`).
- Release `status`: `draft`, `inProgress` (staged, with `userFraction`, e.g. `0.05`), `halted`,
  `completed`. Raise the fraction, halt or complete with a new edit each time.
- Halting stops new users; users who already updated keep the version. Staged rollout applies
  to updates, not to the first release.
- Internal testing: up to 100 testers. [ours] Personal accounts created after 13 November 2023
  need a closed test with at least 12 testers opted in for 14 consecutive days before production
  access; plan it before the launch date, not on it.

## versionCode

Positive integer, at most 2100000000, strictly increasing; a code already uploaded is refused.
[ours] Derive it from CI, the same way as the iOS build number.

## Signing

You sign with the **upload key**; Google signs what users install with the **app signing key**.
A lost upload key is reset from *Play app signing → Request upload key reset*, not lost forever.
[ours] Services that check a certificate fingerprint (OAuth clients, API key restrictions) need
the **app signing** key's SHA-1/SHA-256 from that page, not the upload key's: a mismatch breaks
only the Play-installed build.

## What stays in the Play Console

The API has a `dataSafety` method that **writes** the Data safety form from its CSV (no read).
The v3 resource list has nothing for the other App content declarations (content rating, target
audience, ads, policy declarations): those are Console work. [ours] Keep the CSV in the repository as the source of truth, since an import
overwrites what is in the form.

Endpoints, statuses and rules: [`references/publishing-api.md`](references/publishing-api.md).
Signing, testing and Console facts: [`references/signing-and-console.md`](references/signing-and-console.md).

## Further reading

Book `software-engineering`, section `14.3.4` (releasing mobile apps through stores: tracks, review, staged rollout, store-managed signing), through any `books` server. Not needed to follow this skill.
