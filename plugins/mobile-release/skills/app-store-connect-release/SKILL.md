---
name: app-store-connect-release
description: >
  Use when automating or debugging an App Store release through App Store Connect — creating an
  API key and signing its JWT, a 401 or 403 from the App Store Connect API, deciding what the API
  can do and what still needs the web UI (App Privacy), TestFlight internal against external
  testing and TestFlight App Review, submitting a version for App Review, phased release, or which
  team role a person or a key needs. Do not use for building, signing or uploading the binary
  (use ios-build-and-upload), for push notification keys (use firebase-apns-key), for Google
  Play, or for how one team names its apps and groups.
---

# App Store Connect release

Lines marked **[ours]** are engineering advice, not Apple's statement. Only the documented App
Store Connect API and the documented web UI are covered; nothing here drives the web UI through
a browser session.

## API key and token

- A **team key** reaches all apps with the role chosen when it is generated; an **individual
  key** carries one user's access and cannot use Provisioning, Sales and Finance or `notarytool`.
  Only an Admin generates team keys. The `.p8` downloads **once**; Apple keeps no copy.
- JWT: `ES256`, header `kid` = key ID, payload `iss` = issuer ID (team keys; individual keys use
  `sub: "user"` instead), `aud: "appstoreconnect-v1"`, `iat`, `exp`. More than 20 minutes of
  lifetime is rejected for most requests.
- [ours] A 401 is almost always the token (clock skew, lifetime over 20 minutes, wrong `iss`, a
  key signed with another `.p8`); a 403 is the key's **role**. Fix the right one.
- [ours] For CI use a team key with the narrowest role that works (App Manager for TestFlight
  and submissions); keep the `.p8` in the CI secret store, never in the repository.

## What the API covers, and what it does not

The API covers apps and metadata, builds and build uploads, TestFlight groups, testers and
TestFlight App Review submissions, review submissions for the App Store, phased releases and
release requests, users, provisioning. **App Privacy** (the data-collection answers) appears
nowhere in the API reference: it is answered and published in the web UI, by Account Holder,
Admin or App Manager. [ours] Plan a human step for it on a new app or when an SDK changes what
the app collects; a pipeline cannot do it.

## TestFlight

- **Internal**: App Store Connect users with access to the app, up to 100 per group, no review.
  A build uploaded as *TestFlight Internal Only* can only go to internal groups.
- **External**: up to 10,000 per app, by email or public link; each build added to an external
  group goes to **TestFlight App Review** (first build of a version gets a full review), one build
  per version in review at a time, six submissions per 24 hours. An internal group must exist
  first. Managing external groups needs Account Holder, Admin or App Manager.
- Builds expire for testers after 90 days.

## App Review and release

- One app-version submission per platform under review at a time; items (in-app purchases,
  events…) may ride along or go alone.
- [ours] Most rejections are avoidable before submitting: crashes on the current OS, broken or
  missing support and privacy-policy links, placeholder content, missing sign-in for review,
  purpose strings that do not explain the access. Read Apple's list of common issues and the
  guidelines themselves (links in the reference); do not paraphrase them into a checklist that
  goes stale.
- Phased release: 7 days, 1-2-5-10-20-50-100 %, only users with automatic updates; pausable for
  30 days in total; anyone can still download manually. Release to all users at any time.

## Roles

Account Holder alone signs agreements and requests API access. Uploading builds: Account Holder,
Admin, App Manager, Developer. Phased release, external testers, App Privacy: Account Holder,
Admin, App Manager. [ours] A Developer key can upload but not distribute; fastlane says so too.

Facts, role per task, endpoints: [`references/api-and-roles.md`](references/api-and-roles.md).
TestFlight and review details: [`references/testflight-and-review.md`](references/testflight-and-review.md).

## Further reading

Book `software-engineering`, section `14.3.4` (releasing mobile apps through stores: tracks, review, phased release, store-managed signing), through any `books` server. Not needed to follow this skill.
