---
name: ios-build-and-upload
description: >
  Use when producing and uploading an iOS build — archiving and exporting an `.ipa` with Xcode or
  `xcodebuild -exportArchive`, choosing an upload path (Xcode, Transporter, `xcrun altool`, the
  App Store Connect API), confusing `altool` with `notarytool`, fastlane `upload_to_testflight`
  (pilot) or `deliver` with an App Store Connect API key, a duplicate build number, or crash
  reports without symbols (dSYMs, Sentry `debug-files upload`, Flutter symbols with
  `sentry_dart_plugin`). Do not use for TestFlight groups, review or roles after the upload (use
  app-store-connect-release), for which Flutter SDK builds the app (use
  flutter-toolchain-pinning), for Android, or for one project's signing setup.
---

# iOS build and upload

Lines marked **[ours]** are engineering advice, not the vendor's statement.

## Where it can run

Building and archiving needs **Xcode, so macOS**. [ours] A Linux CI runner can hold the API key
and call the API, but it cannot produce the archive; split the pipeline accordingly.

## Archive, export, upload

```sh
xcodebuild -exportArchive -archivePath build/App.xcarchive \
  -exportOptionsPlist ExportOptions.plist -exportPath build/export
```

- `ExportOptions.plist` is written by Xcode's *Distribute App* step; reuse it. `xcodebuild -help`
  lists the valid keys.
- Upload paths Apple documents: Xcode, **Transporter** (Mac app), `xcrun altool --upload-app`,
  and the App Store Connect API (`POST /v1/buildUploads`). Role: Account Holder, Admin, App
  Manager or Developer.
- **`altool` is not dead for uploads.** The notary service stopped accepting `altool` on
  1 November 2023 — that is **notarization**, for Developer ID software outside the App Store.
  `notarytool` replaces it there and has nothing to do with App Store or TestFlight uploads.
- Each upload needs a build number not used before for that version. [ours] Derive it from the
  CI run number, never by hand.

## fastlane with an API key

- `app_store_connect_api_key(key_id:, issuer_id:, key_filepath:)` sets the key for later actions;
  or a JSON file (`key_id`, `issuer_id`, `key` = `.p8` contents) passed as `api_key_path`.
- `upload_to_testflight` (aliases `pilot`, `testflight`): `skip_waiting_for_build_processing`
  makes `distribute_external` do nothing; external distribution needs `groups`;
  `submit_beta_review` defaults to true. A Developer-role key uploads but cannot update testers.
- `deliver` (`upload_to_app_store`) pushes metadata from `fastlane/metadata`, screenshots and the
  binary; `submit_for_review`, `automatic_release`, `phased_release`.
- [ours] Use the API key path only. fastlane documents an Apple ID login as an alternative; this
  plugin does not cover it.

## Symbols for crash reports

- A crash without the matching **dSYM** is addresses. Set `DEBUG_INFORMATION_FORMAT` to *DWARF
  with dSYM File* (Xcode's default only for release) and upload the dSYMs of **the build that
  shipped**.
- Sentry's current CLI is `sentry` (v4); v3 was `sentry-cli`, and its `upload-dif`/`upload-dsym`
  became `sentry debug-files upload <path>`. `sentry debug-files check <file>` tells locally
  whether a file can symbolicate. fastlane: `sentry_debug_files_upload`.
- **Flutter**: the Dart code has its own symbols. Build with `--obfuscate --split-debug-info=<dir>`
  and upload that directory with `sentry_dart_plugin` (`dart run sentry_dart_plugin`).
  [ours] Keep the symbols directory per release as a build artifact: without it an obfuscated
  stack trace cannot be read, and it cannot be regenerated after the fact.

Commands and flags: [`references/upload-paths.md`](references/upload-paths.md).
fastlane and symbol upload: [`references/fastlane-and-symbols.md`](references/fastlane-and-symbols.md).
