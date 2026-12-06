# Archive, export and upload: facts

## Requirements

- Xcode is required to build and release an iOS app, so a Mac.
- Minimum Xcode to **upload** an iOS app: 14 (Apple's upload page also lists the minimum Xcode to
  *build*, which moves with each release; check it there).

## Export

```sh
xcodebuild -exportArchive -archivePath "$ARCHIVE_PATH" \
  -exportOptionsPlist ExportOptions.plist -exportPath "$EXPORT_PATH"
```

- Export files: `ExportOptions.plist` (distribution method and signing options chosen; can be
  passed to `xcodebuild` as `-exportOptionsPlist`), `DistributionSummary.plist` (signing,
  provisioning, entitlements), `Packaging.log`.
- `xcodebuild -help` lists every valid key of the export options plist.
- Flutter: `flutter build ipa` writes `build/ios/archive/*.xcarchive` and `build/ios/ipa/*.ipa`;
  `--export-options-plist=<file>` reuses an Xcode-generated plist.

## Upload paths

| Path | Notes |
|---|---|
| Xcode | Organizer → *Validate App* → *Distribute App* |
| Transporter | Mac App Store app; shows progress, warnings, logs, history |
| `xcrun altool --upload-app` | `--validate-app` / `--upload-app -f <file> -t <platform>`; supports an API key (`--apiKey`, `--apiIssuer`, see `man altool`) |
| App Store Connect API | `POST /v1/buildUploads` creates a build upload; `GET`/`DELETE /v1/buildUploads/{id}`, `GET /v1/apps/{id}/buildUploads` |

- Example from Flutter's docs:
  `xcrun altool --upload-app --type ios -f build/ios/ipa/*.ipa --apiKey <key id> --apiIssuer <issuer id>`.
- Uploading requires Account Holder, Admin, App Manager or Developer.
- The bundle ID and version associate the build with the app record; the build string identifies
  the build. Each upload needs a unique build number. Apple processes the build and emails when
  done; the first upload creates the beta version.

## altool against notarytool

- "Starting November 1, 2023, the Apple notary service no longer accepts uploads from `altool`
  or Xcode 13 or earlier" — move to `notarytool` or Xcode 14+.
- Notarization is for **Developer ID** software distributed outside the Mac App Store; App Store
  distribution does not need it.
- `altool` remains a documented upload path on the App Store Connect upload page.

## Sources (read on 2026-12-06)

- <https://developer.apple.com/help/app-store-connect/manage-builds/upload-builds>
- <https://developer.apple.com/documentation/appstoreconnectapi/post-v1-builduploads>
- <https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution>
- <https://developer.apple.com/documentation/security/customizing-the-xcode-archive-process>
- <https://help.apple.com/xcode/mac/current/en.lproj/deva1f2ab5a2.html>
- <https://docs.flutter.dev/deployment/ios>
