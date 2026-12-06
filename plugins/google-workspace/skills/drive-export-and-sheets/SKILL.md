---
name: drive-export-and-sheets
description: >
  Use when getting a file out of Google Drive with the API — exporting a Google Sheet, Doc or
  Slides deck to xlsx, csv, pdf or docx, downloading an uploaded binary file, a file on a
  shared drive that returns 404 or is missing from a list, an export that fails for size, a
  private Sheet whose export URL returns a sign-in page, or reading one tab of a Sheet as rows.
  Do not use for writing, uploading or sharing files, for choosing the OAuth client (see
  google-oauth-scopes-for-reading), for Gmail attachments (see gmail-attachments), or for
  which spreadsheet one project keeps its data in.
---

# Drive export and Sheets values

Lines marked **[ours]** are engineering advice, not Google's statement.

## Export or download: the MIME type decides

Read `mimeType` first (`files.get?fields=id,name,mimeType,size`).

- `application/vnd.google-apps.*` (Docs, Sheets, Slides) has no bytes of its own:
  **`files.export?mimeType=…`**. `alt=media` does not work on it.
- Anything else (an uploaded `.xlsx`, a PDF, an image) is a blob:
  **`files.get?alt=media`**. `files.export` is for Workspace documents only.
- [ours] An uploaded `.xlsx` and a native Sheet look the same in the Drive UI. Branch on
  `mimeType`, as `gpull drive download` does.

## The export limits

- **Exported content is limited to 10 MB.** For more, `files.download` (a long-running
  operation, valid 24 hours) also handles Workspace exports and states no size limit; the
  `exportLinks` field gives browser export links.
- **CSV and TSV export only the first sheet.** There is no documented parameter on
  `files.export` to pick a tab. [ours] Export `xlsx` when you need every tab, which is
  `gpull`'s default.
- Range requests (partial download) do not work on exports.

## One tab as rows: use the Sheets API

`GET https://sheets.googleapis.com/v4/spreadsheets/{id}/values/{range}` with the range as the
tab name, quoted if it has spaces or punctuation: `'Q3 Orders'` (whole tab) or
`'Q3 Orders'!A1:F500`.

- It accepts `spreadsheets.readonly`, which is **sensitive**, where every Drive read scope
  is restricted. [ours] If values are all you need, this is the lighter scope.
- Values come back `FORMATTED_VALUE` by default (what the cell shows, as strings). Use
  `UNFORMATTED_VALUE` for numbers, `FORMULA` for formulas; dates are serial numbers unless
  `dateTimeRenderOption=FORMATTED_STRING`.
- **Empty trailing rows and columns are omitted**, so rows can have different lengths. [ours]
  Pad to the header width before writing CSV.
- A range with no tab name means the first tab. The tab title can change; the `gid` in the URL
  is the stable sheet id. [ours] Map `gid` to the current title with `spreadsheets.get` and
  `fields=sheets.properties(sheetId,title)`, then read by title.
- `values.batchGet` reads several ranges in one request. Limits: 300 reads per minute per
  project, 60 per user; 180 s timeout; 2 MB payload recommended.
- [ours] This is the documented way to get one tab. The browser export URL with `gid` is not a
  documented API; do not build on it.

## Private files and shared drives

- [ours] A private file fetched without a valid Bearer token comes back as an HTML sign-in
  page, often with a status a naive client saves to disk as a "corrupt" xlsx. Check the status
  and `Content-Type` before writing.
- Pass **`supportsAllDrives=true`** on `files.get` (and `files.list`,
  `includeItemsFromAllDrives=true` too) or shared-drive items are left out. [ours] Always send
  it; it is harmless for My Drive. `files.export` documents no such parameter.
- Check `capabilities.canDownload`: owners and organizers can restrict downloads. Files flagged
  as abusive download only for the owner with `acknowledgeAbuse=true`.

## Scopes

`files.export`, `files.get?alt=media` and `files.download` need `drive.readonly` (restricted)
or `drive` / `drive.file`; `drive.metadata.readonly` is not enough for content. `drive.file`
covers only files opened with the app or picked through the Picker. Classifications:
`google-oauth-scopes-for-reading`.

Facts with their sources: [`references/drive-files.md`](references/drive-files.md) and
[`references/sheets-values.md`](references/sheets-values.md).
