# fastlane and crash symbols: facts

## App Store Connect API key in fastlane

- Action `app_store_connect_api_key`: `key_id`, `issuer_id`, `key_filepath`, optional `duration`
  (max 1200 s) and `in_house` (may be needed for match/sigh: the API cannot tell App Store from
  Enterprise teams). Calling it sets the lane context; later actions pick the key up.
- JSON file for `api_key_path`: required `key_id`, `issuer_id`, `key` (the `.p8` contents);
  optional `duration`, `in_house`.
- For tools without an action, fastlane recommends the `APP_STORE_CONNECT_API_KEY` environment
  variable over a command-line argument, which can show in logs and `ps`.
- Supported with an API key: `pilot`, `deliver`, `sigh`, `cert`, `match`, `download_dsyms`,
  `app_store_build_number`; `precheck` except in-app purchases. Not: `produce`, `pem`.
- A team key is recommended, and required for provisioning.

## upload_to_testflight (pilot)

| Option | Effect |
|---|---|
| `ipa` | build to upload |
| `skip_submission` | upload only, no distribution |
| `changelog` | *What to Test* |
| `skip_waiting_for_build_processing` | do not wait; `distribute_external` then has no effect |
| `distribute_external` + `groups` | external distribution (groups required) |
| `submit_beta_review` | default `true` |
| `uses_non_exempt_encryption` | export compliance when `ITSAppUsesNonExemptEncryption` is not in Info.plist |
| `notify_external_testers` | unset: App Store Connect default |

Updating build information and testers needs App Manager or Admin; Developer can upload only.

## upload_to_app_store (deliver)

- Uploads metadata, screenshots, App Preview videos and the binary.
- Layout: `fastlane/metadata/<locale>/*.txt` (`name.txt`, `description.txt`, `keywords.txt`…),
  non-localized files at the top, `review_information/`, a `default` folder;
  `fastlane/screenshots/<locale>/`.
- Options: `submit_for_review`, `automatic_release`, `phased_release`, `skip_metadata`,
  `skip_screenshots`, `force` (skip HTML preview), `run_precheck_before_submit` (default true),
  `submission_information`, `api_key_path`.

## dSYMs to Sentry

- `DEBUG_INFORMATION_FORMAT` = *DWARF with dSYM File*; Xcode defaults to it only for release.
- CLI v4 binary is `sentry` (npm package `sentry`); a v4 binary invoked as `sentry-cli` exits
  with a notice. v3's `upload-dif` / `upload-dsym` map to `debug-files upload`; `--wait-for`
  became `--wait=<seconds>`.
- `sentry debug-files upload <path>` scans folders and zips, skips files already uploaded.
  Flags: `--type dsym`, `--include-sources`, `--derived-data` (macOS), `--no-zips`,
  `--no-upload` (preview), `--wait[=<s>]` (on in CI), `--no-wait`.
- `sentry debug-files check <file>` is local and exits non-zero if the file cannot symbolicate.
- Auth: `SENTRY_AUTH_TOKEN` (organization token). Org and project: `--org`/`--project`, then
  `SENTRY_ORG`/`SENTRY_PROJECT`. On-prem: `SENTRY_URL`.
- Xcode Run Script phase: needs `ENABLE_USER_SCRIPT_SANDBOXING = NO` and the dSYM as an input file.
- fastlane: `sentry_debug_files_upload` (`auth_token`, `org_slug`, `project_slug`,
  `include_sources`, `path` defaulting to `DSYM_OUTPUT_PATH`).

## Flutter symbols to Sentry

- `sentry_dart_plugin` in `dev_dependencies`; config under `sentry:` in `pubspec.yaml` or
  `sentry.properties`: `project`, `org` (required), `upload_debug_symbols` (default true),
  `upload_sources`, `release` (default `name@version`), `dist` (default the build number after
  `+`), `symbols_path` (default `.`), `dart_symbol_map_path`.
- Precedence: environment, `--sentry-define`, `pubspec.yaml`, `sentry.properties`.
- Run after the build: `dart run sentry_dart_plugin` (or `flutter pub run sentry_dart_plugin`).
- Build: `flutter build <target> --obfuscate --split-debug-info=<dir>`, plus
  `--extra-gen-snapshot-options=--save-obfuscation-map=build/app/obfuscation.map.json` for
  readable obfuscated issue titles. `--split-debug-info` is required for source context on mobile
  and desktop.

## Sources (read on 2026-12-06)

- <https://docs.fastlane.tools/app-store-connect-api/>
- <https://docs.fastlane.tools/actions/upload_to_testflight/>
- <https://docs.fastlane.tools/actions/upload_to_app_store/>
- <https://docs.sentry.io/platforms/apple/dsym/>
- <https://docs.sentry.io/platforms/dart/guides/flutter/debug-symbols/dart-plugin/>
- <https://cli.sentry.dev/commands/debug-files/>
- <https://cli.sentry.dev/migrating-from-v3/>
