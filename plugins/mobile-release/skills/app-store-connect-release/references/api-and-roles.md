# App Store Connect API and roles: facts

## Keys

| | Team key | Individual key |
|---|---|---|
| Access | all apps, limited by the role chosen | the associated user's apps and role |
| Who creates | a user with the Admin role (*Users and Access → Integrations → App Store Connect API → Team Keys*) | a user granted *Generate Individual API Keys* (own profile) |
| Limits | — | no Provisioning endpoints, no Sales and Finance, no `notarytool` |

- The private key (`.p8`) can be downloaded once; Apple does not keep a copy. The download link
  disappears after the first download.
- Keys are only for the App Store Connect API. Do not store them in a code repository or in
  client code; revoke a lost or compromised key at once.
- Only the Account Holder can request access to the App Store Connect API for the team.

## Token (JWT)

- Header: `alg: ES256`, `kid: <key id>`, `typ: JWT`.
- Payload, team key: `iss: <issuer id>`, `iat`, `exp`, `aud: appstoreconnect-v1`, optional
  `scope`. Individual key: `sub: user` instead of `iss`.
- Lifetime (`exp − iat`) over 20 minutes is rejected for most requests. Exception: up to six
  months when the token has a `scope` of GET requests only, on resources that allow it (Xcode
  Cloud, metrics and similar read resources).
- `scope`: list of `"METHOD /path?query"`; a request matching no entry is rejected. Without
  `scope` the token can do whatever the key's role allows.
- Reuse a token until it expires; Apple suggests about 20 minutes for long-running processes,
  regenerated periodically.
- Send as `Authorization: Bearer <token>` to `https://api.appstoreconnect.apple.com/v1/...`.

## What the API reference contains

Sections: App Store (apps and metadata, builds, build uploads, app encryption declarations,
review submissions and items, App Store version submissions, phased releases, release requests,
availability, customer reviews, in-app purchases), TestFlight (beta groups, beta testers,
invitations, public-link recruitment criteria, prerelease versions, beta app review details and
**beta app review submissions**, build beta notifications), Provisioning (bundle IDs,
certificates, devices, profiles), Xcode Cloud, Webhooks, Reporting, Users and Access.

- Review submissions: `POST /v1/reviewSubmissions`, `PATCH /v1/reviewSubmissions/{id}` to edit
  details or contents, `GET .../items`.
- Build uploads: `POST /v1/buildUploads` (see `ios-build-and-upload`).
- Phased releases are manageable through the API (App Store version phased releases).
- No resource for App Privacy (data collection) answers appears in the reference or its section
  overviews. [ours] Treat App Privacy as web-UI-only.

## App Privacy

- Answer and publish: Account Holder, Admin or App Manager. Privacy policy URL: those plus
  Marketing.
- Answers are per app, across platforms, and must include third-party code in the app.
- *Publish* makes them live on the product page (or when the page goes live). Privacy policy URL
  changes ship with the next app version.

## Roles

| Role | Apple's description |
|---|---|
| Account Holder | enrolled the team; only one who signs agreements, renews, requests API access, creates Developer ID certificates |
| Admin | secondary contact, most Account Holder responsibilities, all apps |
| App Manager | all aspects of an app: pricing, App Store information, development and delivery |
| Developer | development and delivery of an app |
| Marketing | marketing materials; privacy policy URL |
| Finance, Sales, Customer Support | reports and payments; sales and analytics; customer reviews |

Required role per task, as each help page states it:

| Task | Roles |
|---|---|
| Upload builds | Account Holder, Admin, App Manager, Developer |
| Manage internal TestFlight groups | Account Holder, Admin, App Manager, Developer, Marketing |
| Invite external testers | Account Holder, Admin, App Manager |
| Phased release | Account Holder, Admin, App Manager |
| App Privacy answers | Account Holder, Admin, App Manager |
| APNs and other keys in Certificates, Identifiers & Profiles | Account Holder, Admin |

The full per-role matrix is on Apple's *Roles and access* page. [ours] Read it in a browser: its
check marks do not survive text extraction, so do not trust a tool's summary of it.

## Sources (read on 2026-12-06)

- <https://developer.apple.com/documentation/appstoreconnectapi/creating-api-keys-for-app-store-connect-api>
- <https://developer.apple.com/documentation/appstoreconnectapi/generating-tokens-for-api-requests>
- <https://developer.apple.com/documentation/appstoreconnectapi>
- <https://developer.apple.com/documentation/appstoreconnectapi/app-store>
- <https://developer.apple.com/documentation/appstoreconnectapi/prerelease-versions-and-beta-testers>
- <https://developer.apple.com/documentation/appstoreconnectapi/review-submissions>
- <https://developer.apple.com/help/app-store-connect/manage-app-information/manage-app-privacy>
- <https://developer.apple.com/help/app-store-connect/reference/account-management/role-permissions>
- <https://developer.apple.com/help/account/access/roles>
- <https://developer.apple.com/help/app-store-connect/manage-builds/upload-builds>
- <https://developer.apple.com/help/account/keys/create-a-private-key>
