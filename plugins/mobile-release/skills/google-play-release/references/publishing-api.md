# Google Play Developer API (publishing): facts

## Setup

1. A Google Cloud project; enable *Google Play Developer API*.
2. Create a service account in that project.
3. Play Console → *Users and permissions* → *Invite new users* → the service account's email →
   grant permissions.

Linking the developer account to a Cloud project is no longer needed. OAuth clients are limited
to the permissions of the user they act for. A transferred app gets a new developer ID.

Scope for publishing calls: `https://www.googleapis.com/auth/androidpublisher`.

## Edits

- `edits.insert` creates an edit, a copy of the app's current state; changes go through
  `edits.bundles`, `edits.apks`, `edits.tracks`, `edits.listings`, `edits.details`,
  `edits.images`, `edits.testers`, `edits.deobfuscationfiles`, `edits.countryavailability`…
- `edits.commit` applies everything at once and can take hours to take effect; an invalid edit
  throws and has no effect.
- One open edit per user; a new one invalidates the existing one. A commit, or a change in the
  Play Console, invalidates all other edits for the app.
- `edits.commit?changesNotSentForReview=true`: changes are not reviewed until explicitly sent
  for review from the Play Console, and join other changes not yet sent.

## Bundle upload

- `POST https://androidpublisher.googleapis.com/upload/androidpublisher/v3/applications/{packageName}/edits/{editId}/bundles`
- `ackBundleInstallationWarning` is deprecated and no longer needed; `deviceTierConfigId`
  optional.
- Returns a `Bundle`. Google suggests raising the client HTTP timeout to 2 minutes.

## Tracks

| Track | Name |
|---|---|
| Production | `production` |
| Open testing | `beta` |
| Alpha | `alpha` |
| Internal testing | `qa` |
| Closed testing | custom name created in the Console |
| Form factors | `automotive:`, `wear:`, `tv:`, `android_xr:`, `google_play_games_pc:` + track |

| `status` | Meaning |
|---|---|
| `draft` | inspect and roll out later |
| `inProgress` | staged rollout to `userFraction` of users |
| `halted` | no new users; resume with `inProgress` |
| `completed` | 100 % |

```json
{ "releases": [{ "versionCodes": ["99"], "userFraction": 0.05, "status": "inProgress" }] }
```

- Increase, halt and complete each need a new edit and a commit.
- A `completed` release can be halted if an earlier completed release exists; users fall back to
  it. Not possible for a serving fallback release or when the fallback has blocking policy
  issues.

## Other resources in the v3 reference

`applications.dataSafety` (writes the Data safety declaration: body `safetyLabels`, the CSV
contents; no read method), `appsigning`, `generatedapks`, `internalappsharingartifacts`,
`reviews`, `users`, `grants`, monetization and purchases.

## versionCode

- Positive integer; Google Play's maximum is 2100000000.
- A `versionCode` already used cannot be uploaded again; each release should use a greater value.
- `versionName` is the only version users see.

## Sources (read on 2026-12-06)

- <https://developers.google.com/android-publisher>
- <https://developers.google.com/android-publisher/getting_started>
- <https://developers.google.com/android-publisher/edits>
- <https://developers.google.com/android-publisher/tracks>
- <https://developers.google.com/android-publisher/api-ref/rest>
- <https://developers.google.com/android-publisher/api-ref/rest/v3/edits/commit>
- <https://developers.google.com/android-publisher/api-ref/rest/v3/edits.bundles/upload>
- <https://developers.google.com/android-publisher/api-ref/rest/v3/applications/dataSafety>
- <https://developer.android.com/studio/publish/versioning>
