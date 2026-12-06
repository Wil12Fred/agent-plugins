# mobile-release

5 skills about shipping a mobile app to the App Store and Google Play, written from public
documentation only. Each `SKILL.md` holds the decisions and traps; `references/` holds the facts,
every page ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `app-store-connect-release` | App Store Connect API keys and JWTs, what the API covers and what it does not, TestFlight internal against external testing, review submissions, phased release, App Privacy, team roles |
| `ios-build-and-upload` | archive and export on macOS, the upload paths (Xcode, Transporter, `altool`, the API), `altool` against `notarytool`, fastlane `pilot` and `deliver` with an API key, dSYMs and Dart symbols for crash reporting |
| `google-play-release` | the Google Play Developer API with a service account, the edits workflow, track names, staged rollout with `userFraction`, `versionCode`, Play App Signing, what stays in the Play Console |
| `firebase-apns-key` | creating an APNs authentication key, uploading it to Firebase Cloud Messaging, key against certificate, environments and key scope |
| `flutter-toolchain-pinning` | which Flutter SDK a project builds with, what the `environment: flutter:` constraint enforces, running an SDK that is not on `PATH`, `flutter build ipa` / `appbundle`, obfuscation and symbols |

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). Only documented APIs and procedures are described:
nothing here drives a store console through a browser session. A vendor changes its pages without
notice: a reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
