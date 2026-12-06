# APNs keys and Firebase Cloud Messaging: facts

## Creating the key (Apple Developer account)

1. Certificates, Identifiers & Profiles → *Keys* → **+**.
2. Key name; tick the services; for APNs click *Configure*.
3. Choose the environment configuration and key type: **Team Scoped** or **Topic Specific** (then
   pick the topics).
4. Confirm; optionally *Download*; *Done*.

- Required role: Account Holder or Admin.
- The key downloads as a `.p8`. It is not saved in the account and cannot be downloaded again; a
  disabled *Download* button means it already was.

## Behaviour

- "The signing key doesn't expire, but can be revoked." One APNs signing key can authenticate
  tokens for multiple apps. (Capability page.)
- Team-scoped keys: notifications to any topic of the team, restricted to Sandbox or Production;
  at most two keys per environment. Topic-specific keys: specific topics in one environment; up to
  200 keys per environment, 400 topics per key. (APNs token page.)
- Compromised key: create a new key, move to it, then revoke the old one.
- Provider tokens (for servers talking to APNs directly; FCM does this for you): JWT `ES256`,
  header `kid` = key ID, claims `iss` = team ID and `iat`; refresh no more than once every 20
  minutes and at least once every 60; a token older than one hour is rejected.

## TLS certificates (the alternative)

- One client TLS certificate per app; works for development and production; exported with its
  private key as `.p12`. Role: Account Holder or Admin. Generating one enables push for that App
  ID.

## Firebase side

- Firebase console → *Settings* → *Cloud Messaging* tab → Apple (iOS) app configuration →
  *APNs authentication key* → upload; add the key ID from the Apple Developer account.
- Development key, production key, or both; at least one is required.
- FCM swizzles methods to map the APNs token to the FCM registration token. With
  `FirebaseAppDelegateProxyEnabled = NO`, or in SwiftUI apps, set `apnsToken` on `Messaging`
  explicitly. Unity on iOS: do not disable swizzling.

## Sources (read on 2026-12-06)

- <https://developer.apple.com/help/account/keys/create-a-private-key>
- <https://developer.apple.com/help/account/capabilities/communicate-with-apns-using-authentication-tokens>
- <https://developer.apple.com/help/account/capabilities/communicate-with-apns-using-a-tls-certificate>
- <https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns>
- <https://firebase.google.com/docs/cloud-messaging/ios/certs>
- <https://firebase.google.com/docs/cloud-messaging/ios/client>
