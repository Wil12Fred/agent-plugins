---
name: firebase-apns-key
description: >
  Use when iOS push through Firebase Cloud Messaging needs its Apple credential — creating an APNs
  authentication key (`.p8`) in Certificates, Identifiers & Profiles, uploading it with its key ID
  to the Firebase project, choosing a key over a per-app TLS certificate, a key that works in one
  environment and not the other, rotating a compromised key, or iOS pushes failing while Android
  ones arrive. Do not use for App Store Connect API keys (a different `.p8`, see
  app-store-connect-release), for sending messages or the FCM HTTP API, for Android
  notifications, or for one project's Firebase layout.
---

# APNs key for Firebase Cloud Messaging

Lines marked **[ours]** are engineering advice, not Apple's or Google's statement.

## Two different `.p8` files

An **APNs key** (Certificates, Identifiers & Profiles → *Keys*, APNs enabled) is not an **App
Store Connect API key** (App Store Connect → *Users and Access → Integrations*). Both download
once as `AuthKey_<KEYID>.p8`. [ours] Name the stored secret after its purpose; swapping them
fails as an opaque auth error on either side.

## Create the key

- Role: **Account Holder or Admin**. *Keys → +*, name it, tick *Apple Push Notification service*,
  *Configure*: choose the environment and **Team Scoped** (any app of the team) or **Topic
  Specific** (chosen bundle IDs).
- Download once; Apple does not keep it. Note the 10-character **key ID**; the **team ID** is the
  team's 10-character identifier.
- Apple's capability page: one key for many apps, works in development and production, does not
  expire, can be revoked. The newer APNs page adds that a team-scoped key is restricted to
  Sandbox or Production, at most two per environment. [ours] Read which environment the key was
  configured for before blaming the app: a sandbox-only key fails for TestFlight and App Store
  builds, which use production.

## Upload to Firebase

Firebase console → project *Settings* → *Cloud Messaging* → Apple app configuration → *APNs
authentication key* → upload the `.p8`, enter the key ID. A development
key, a production key or both; at least one. [ours] One team-scoped key serves every iOS app of
the team in that Firebase project; upload it once per app entry there.

## Key against certificate

A TLS certificate is per app (`.p12`), generated once for each app; a key covers many apps of the
team and does not expire. [ours] Use the key; keep certificates only where a provider cannot
take a key.

## Rotating

Create a new key, upload it to Firebase, confirm delivery, then revoke the old one. [ours] Revoking
first is an outage for every app that uses it.

## In the app

Push Notifications capability in Xcode. With FCM's method swizzling off
(`FirebaseAppDelegateProxyEnabled = NO`) or in SwiftUI, set `Messaging.messaging().apnsToken`
yourself in the registration callback, or the FCM token never maps to the device.

Facts and limits: [`references/apns-keys.md`](references/apns-keys.md).
