# Play App Signing, testing and the Console: facts

## Play App Signing

- **Upload key**: yours; signs the bundle you upload. RSA, 2048 bits or more.
- **App signing key**: held by Google; signs the APKs delivered to devices. New apps are enrolled
  by default. The default key can be changed before a release reaches open testing or
  production; after that, a key upgrade is the path.
- Lost or compromised upload key: create a new one, export its certificate to PEM with
  `keytool`, then *Play app signing → Upload key certificate → Request upload key reset*.
  Configuring Play App Signing requires admin permission.
- Fingerprints (SHA-1, SHA-256) of the app signing key are on the *Play app signing* page, for
  registering with API providers.
- Flutter's Android guide: create the upload keystore with
  `keytool -genkey -v -keystore ~/upload-keystore.jks -keyalg RSA -keysize 2048 -validity 10000 -alias upload`,
  reference it from `android/key.properties`, keep both out of source control.

## Testing tracks

- Internal testing: up to 100 chosen testers.
- Closed testing: a limited set of chosen testers. Open testing: anyone can join from the store
  listing.
- Personal developer accounts created after 13 November 2023: a closed test with at least 12
  testers opted in continuously for at least 14 days before applying for production; days must be
  consecutive for a tester to count.

## Staged rollout (Console)

- Reaches a percentage of users; the percentage does not rise on its own.
- Halting: no additional users get the version; users who have it keep it. Resume reaches the
  same set of users.
- Available on production and test tracks; country targeting for production only; updates only,
  not first publication. Users are not told.

## Data safety

- Required for apps on closed, open or production tracks; apps only on internal testing are
  exempt. Apps that collect nothing still fill it and link a privacy policy.
- Play Console → *App content* → *Data safety*. Export or import a CSV; **importing overwrites**
  the answers in the form. The API's `applications.dataSafety` writes the same CSV.
- It covers data collected by SDKs in the app; update it when data practices change.

## Permissions for releases

Release-related permissions in *Users and permissions*: *Release to production, exclude devices,
and use Play App Signing*; *Release apps to testing tracks*; *Manage testing tracks and edit
tester lists*; *Manage store presence*; *Manage policy declarations*.

## Sources (read on 2026-12-06)

- <https://support.google.com/googleplay/android-developer/answer/9842756?hl=en>
- <https://support.google.com/googleplay/android-developer/answer/9859348?hl=en>
- <https://support.google.com/googleplay/android-developer/answer/14151465?hl=en>
- <https://support.google.com/googleplay/android-developer/answer/6346149?hl=en>
- <https://support.google.com/googleplay/android-developer/answer/10787469?hl=en>
- <https://support.google.com/googleplay/android-developer/answer/9844686?hl=en>
- <https://docs.flutter.dev/deployment/android>
