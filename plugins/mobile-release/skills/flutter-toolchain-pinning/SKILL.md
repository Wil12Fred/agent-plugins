---
name: flutter-toolchain-pinning
description: >
  Use when a Flutter project must build with a known Flutter SDK — a release that builds on one
  machine and not on CI, choosing or enforcing an SDK version per project, what the
  `environment: flutter:` constraint in `pubspec.yaml` really checks, running an SDK that is not
  on `PATH`, `flutter build appbundle` / `flutter build ipa` with `--build-name` and
  `--build-number`, or `--obfuscate --split-debug-info` and keeping the symbols. Do not use for
  uploading the result (use ios-build-and-upload or google-play-release), for Dart package
  version resolution in general, or for one project's CI images.
---

# Flutter toolchain pinning

Lines marked **[ours]** are engineering advice, not the Flutter team's statement.

## What the pubspec constraint does — and does not

```yaml
environment:
  sdk: ^3.5.0
  flutter: ">=3.24.0"
```

The Flutter SDK **only enforces the lower bound** of `flutter:`. An upper bound or an exact
version there pins nothing: a newer SDK still resolves. [ours] Treat it as a floor, and pin the
exact SDK elsewhere.

## Pinning the exact SDK

Flutter's docs give two ways to get a specific version: download it from the SDK archive, or
`git checkout <version>` inside the SDK's git directory (`flutter doctor --verbose` shows where
it is). They describe no per-project pin.

- [ours] Record the exact version in the repository (a one-line file such as
  `.flutter-version`) and have CI and a check script compare it with `flutter --version`; fail
  the build on a mismatch instead of building with whatever is installed.
- [ours] Third-party version managers (FVM and similar) automate exactly this. They are not part
  of Flutter's documentation; vet one before adopting it (see the repository's
  `vetting-third-party-tooling` skill).
- [ours] `flutter upgrade` and `flutter channel` change the shared SDK for every project on the
  machine. Do not run them inside a release pipeline.

## Running an SDK that is not on PATH

Call the binary by path: `/opt/flutter-3.24.0/bin/flutter build appbundle`. The docs do the same
(`./flutter/bin/flutter --version`). [ours] Use the same absolute path for every `flutter` and
`dart` call in the job — `dart` from another SDK silently builds against a different Dart.

## Release builds

- `flutter build appbundle` → `build/app/outputs/bundle/release/app.aab`.
- `flutter build ipa` (macOS, Xcode) → `build/ios/archive/*.xcarchive` and `build/ios/ipa/*.ipa`.
- `version: 1.2.3+45` in `pubspec.yaml` is name + build number; `--build-name` and
  `--build-number` override them (Android `versionName`/`versionCode`, iOS
  `CFBundleShortVersionString`/`CFBundleVersion`). [ours] Pass `--build-number` from CI so both
  stores get an increasing number without editing the pubspec.

## Obfuscation and symbols

`--obfuscate --split-debug-info=<dir>` on release builds (`appbundle`, `apk`, `ipa`, `ios`, …;
not web). It renames symbols; it is not protection for secrets. Code that depends on type names
(`runtimeType.toString()`) breaks. `flutter symbolize -i <trace> -d <file>.symbols` reads a
trace. [ours] Archive `<dir>` per release and upload it to the crash reporter; it cannot be
rebuilt later.

Facts and commands: [`references/flutter-sdk.md`](references/flutter-sdk.md).
