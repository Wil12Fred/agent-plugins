# Flutter SDK versions and release builds: facts

## The `flutter` constraint in pubspec.yaml

```yaml
environment:
  sdk: ^3.2.0
  flutter: ">=3.22.0"
```

- A Flutter SDK constraint is satisfied only when pub runs inside the `flutter` executable.
- "The Flutter SDK only enforces the lower bound of the flutter constraint."
- A published package with a Flutter constraint needs a Dart SDK constraint of at least 1.19.0.

## Getting a specific SDK version

- SDK archive: past releases per channel (stable, beta, main) and OS, with version, Git ref,
  Dart version; install by the manual instructions.
- Switch an existing SDK: find its directory (`flutter doctor --verbose`), `cd` there,
  `git checkout <Flutter version>`.
- `main` has no bundles: `git clone -b main https://github.com/flutter/flutter.git` then
  `./flutter/bin/flutter --version`.
- Channels: `stable` (recommended for production, about every three months), `beta` (monthly),
  `main` (contributors). `flutter channel`, `flutter upgrade` act on the SDK in use.
- Flutter's install and upgrade pages mention no per-project pin and no version manager.

## Builds

| Command | Output |
|---|---|
| `flutter build appbundle` | `build/app/outputs/bundle/release/app.aab` |
| `flutter build ipa` | `build/ios/archive/*.xcarchive`, `build/ios/ipa/*.ipa` |

- `pubspec.yaml` `version: 1.0.0+1`: name `1.0.0`, build number `1`.
- `--build-name` → Android `versionName`, iOS `CFBundleShortVersionString`; `--build-number` →
  Android `versionCode`, iOS `CFBundleVersion`. Each iOS upload needs a unique build number.
- `flutter build ipa --export-method ad-hoc|development|enterprise`,
  `--export-options-plist=<file>`. iOS needs macOS and Xcode.
- Android release signing: an upload keystore referenced from `android/key.properties`; Flutter
  signs all release builds.

## Obfuscation

- Release builds only. Targets: `aar`, `apk`, `appbundle`, `ios`, `ios-framework`, `ipa`,
  `linux`, `macos`, `macos-framework`, `windows`. Web is minified instead.
- `flutter build <target> --obfuscate --split-debug-info=/<symbols-directory>`; Windows x64
  writes a PDB instead of a SYMBOLS file.
- Obfuscation map: add `--extra-gen-snapshot-options=--save-obfuscation-map=/<file>`.
- `flutter symbolize -i <stack-trace-file> -d <symbols-file>` (no PDB support).
- Back up the symbols file; it is needed to de-obfuscate traces.
- Breaks code that relies on class, function or library names; enum names are not obfuscated.
- It is not encryption and does not protect secrets stored in the app.

## Sources (read on 2026-12-06)

- <https://dart.dev/tools/pub/pubspec>
- <https://docs.flutter.dev/install/archive>
- <https://docs.flutter.dev/install/upgrade>
- <https://docs.flutter.dev/deployment/android>
- <https://docs.flutter.dev/deployment/ios>
- <https://docs.flutter.dev/deployment/obfuscate>
