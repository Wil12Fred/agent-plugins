# TestFlight, App Review and release: facts

## TestFlight

- Internal testers: App Store Connect users with access to the app; up to 100 per internal group.
  A user who does not appear in the picker needs a different role.
- External testers: up to 10,000 per app. Create an internal group before an external one.
- Builds marked *TestFlight Internal Only* (from Xcode or Xcode Cloud) go to internal groups only.
- Every build added to an external group is submitted to TestFlight App Review and cannot be
  distributed until approved. The first build of a version gets a full review; later builds of
  the same version might not. One build per version in review at a time; up to six submissions
  per 24 hours. A rejected build shows *Rejected*; details under *App Review*.
- Test information: feedback email, contact information, *What to Test* per build (localizable).
- *Automatically notify testers* notifies on approval; otherwise *Notify Testers* per build.
- Public link: *Open to Anyone* or *Filter by Criteria* (device and OS), optional tester limit
  1–10,000; people who join by link show as anonymous.
- A build can be tested for 90 days; it can be expired earlier.
- Managed Apple Accounts in reserved domains cannot test builds.

## App Review submissions

- A submission holds an app version and/or items (in-app purchases, subscriptions, in-app events,
  custom product pages, product page optimization tests, asset packs, Game Center components).
  Items without a version are reviewed with the platform's latest version.
- One app-version submission per platform under review at a time; up to two submissions per
  platform (one with a version, one with items only). Different platforms cannot share one.
- Submissions can be made through the API (review submissions).

## Common rejection causes Apple lists

Crashes and bugs (2.1), broken links and missing support or privacy-policy link (2.1, 5.1),
placeholder content (2.1), incomplete review information (2.1), privacy policy gaps (5.1), unclear
purpose strings (5.1.1), inaccurate screenshots (2.3), web wrappers and minimal apps (4.2),
near-identical apps (4.3), copycats (4.1), misleading metadata (2.3), regulated services
submitted by the wrong entity (3, 5.1.1).

Preparing: a working demo account when features need sign-in; notes for special setup or
hardware; attachments for authorizations; current contact information.

[ours] Link to the guidelines in a pull request or a runbook rather than copying them: they
change and the copy does not.

## Phased release

| Day | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| Users | 1% | 2% | 5% | 10% | 20% | 50% | 100% |

- Only users with automatic updates; anyone can download manually.
- Pause for up to 30 days in total, any number of times; resuming continues where it stopped.
- Release to all users at any time once *Ready for Distribution*.
- Removing the app from sale (including a lapsed membership) ends the phased release for that
  version.
- Role: Account Holder, Admin or App Manager. Also manageable through the API.

## Sources (read on 2026-12-06)

- <https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview>
- <https://developer.apple.com/help/app-store-connect/test-a-beta-version/add-internal-testers>
- <https://developer.apple.com/help/app-store-connect/test-a-beta-version/invite-external-testers>
- <https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-for-review>
- <https://developer.apple.com/help/app-store-connect/update-your-app/release-a-version-update-in-phases>
- <https://developer.apple.com/distribute/app-review/>
- <https://developer.apple.com/app-store/review/guidelines/>
