# Events and parameters

| Event | Parameters |
|---|---|
| `ViewContent` | content_ids, content_type, contents, currency, value |
| `AddToCart` | content_ids, content_type, contents, currency, value |
| `InitiateCheckout` | content_ids, contents, currency, num_items, value |
| `AddPaymentInfo` | content_ids, contents, currency, value |
| **`Purchase`** | content_ids, content_type, contents, num_items, **currency and value required** |
| `CompleteRegistration` | currency, value, status |
| `Lead` | currency, value |
| `StartTrial`, `Subscribe` | currency, predicted_ltv, value |
| `Search` | content_ids, content_type, contents, currency, search_string, value |

Others: `AddToWishlist`, `Contact`, `CustomizeProduct`, `Donate`, `FindLocation`, `Schedule`,
`SubmitApplication`.

- `content_type` is `product` or `product_group`, matching the ids. `contents` items need `id` and
  `quantity`. Advantage+ catalogue ads additionally require `contents` (or `content_ids`, except on
  `AddToCart`).
- Deduplication: name and id must both match; the window is 48 hours from the first event with that
  id, and it generally works when the browser event arrives first. The alternative is matching
  `fbp` or `external_id`: there, a server event is compared with a browser event already received.
- For an image pixel the id parameter is `eid`.
- The pages read do not describe single-page navigation or a pixel ID format. The digits-only rule
  in the skill is an input-hygiene rule, not a Meta statement.

## Sources (read on 2026-12-03)

- <https://developers.facebook.com/docs/meta-pixel/reference>
- <https://developers.facebook.com/docs/meta-pixel/get-started>
- <https://developers.facebook.com/docs/meta-pixel/advanced>
- <https://developers.facebook.com/docs/meta-pixel/implementation/gdpr>
- <https://developers.facebook.com/docs/marketing-api/conversions-api/deduplicate-pixel-and-server-events>
