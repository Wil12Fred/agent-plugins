# Events and parameters

| Event | Parameters |
|---|---|
| `ViewContent` | content_ids, content_type, contents, currency, value |
| `AddToCart` | content_ids, content_type, contents, currency, value |
| `InitiateCheckout` | content_ids, contents, currency, num_items, value |
| `AddPaymentInfo` | content_ids, contents, currency, value |
| **`Purchase`** | content_ids, content_type, contents, num_items, **currency and value required** |
| `CompleteRegistration` | currency, value (`status` is in the properties table only) |
| `Lead` | currency, value |
| `StartTrial`, `Subscribe` | currency, predicted_ltv, value |
| `Search` | content_ids, content_type, contents, currency, search_string, value |

Others: `AddToWishlist`, `Contact`, `CustomizeProduct`, `Donate`, `FindLocation`, `Schedule`,
`SubmitApplication`.

- `content_type` is `product` or `product_group`, matching the ids. `contents` items need `id` and
  `quantity`. For Advantage+ catalogue ads `AddToCart` requires `contents`; `Purchase`, `Search` and
  `ViewContent` require `contents` or `content_ids`. None is listed for the other events.
- Deduplication by event id (recommended): name and id must both match on the same pixel; the window
  is 48 hours from the first event with that id.
- Deduplication by `fbp` and/or `external_id`: a server event is compared with a browser event
  already received. Its stated limits: generally browser first only, and nothing discarded from a
  single source. The page lists these under this method only.
- For an image pixel the id parameter is `eid`.
- Single-page apps: the page's note that `disablePushState=true` stops `PageView` on history changes
  (not recommended) implies they go out by default. Other events are fired by your router code.
- The pages read give no pixel ID format. [ours] The digits-only rule is input hygiene.

## Sources (read on 2026-12-03)

- <https://developers.facebook.com/documentation/meta-pixel/reference>
- <https://developers.facebook.com/documentation/meta-pixel/get-started>
- <https://developers.facebook.com/documentation/meta-pixel/advanced>
- <https://developers.facebook.com/documentation/meta-pixel/implementation/gdpr>
- <https://developers.facebook.com/documentation/meta-pixel/implementation/tag_spa>
- <https://developers.facebook.com/documentation/ads-commerce/conversions-api/deduplicate-pixel-and-server-events>
