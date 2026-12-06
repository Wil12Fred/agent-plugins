# Drive files: download and export facts

Base: `https://www.googleapis.com/drive/v3`.

## Methods

| Method | Request | For | Scopes (any one) |
|---|---|---|---|
| `files.get` | `GET /files/{fileId}` | metadata; with `alt=media` the content of a blob file | `drive`, `drive.readonly`, `drive.file`, `drive.appdata`, `drive.metadata`, `drive.metadata.readonly`, `drive.photos.readonly`, `drive.meet.readonly` (content needs more than metadata scopes) |
| `files.export` | `GET /files/{fileId}/export?mimeType=…` | Google Docs, Sheets, Slides | `drive`, `drive.readonly`, `drive.file`, `drive.meet.readonly` |
| `files.download` | `POST /files/{fileId}/download` | blobs and Workspace exports, optional `revisionId`; returns an Operation valid 24 h | `drive`, `drive.readonly`, `drive.file` |

- `alt=media` works only for files stored in Drive; Docs, Sheets and Slides must be exported.
- `files.export` is limited to **10 MB** of exported content; its only parameters are
  `fileId` and `mimeType`.
- `files.download`: `mimeType` optional (the default may change); `revisionId` only for blobs,
  Docs and Sheets, otherwise `INVALID_ARGUMENT`. It is the only way to download Google Vids.
- `exportLinks` (Workspace documents) and `webContentLink` (blobs) are browser links.
- `Range: bytes=500-999` works for blob downloads, not for exports.
- Earlier revisions of a blob: `revisions.get` with `alt=media`, only for revisions kept forever.

## Who can download

- Check `capabilities.canDownload`. Owners (organizers on shared drives) can restrict
  downloads.
- `acknowledgeAbuse=true`: only with `alt=media`, only for the owner or the shared drive's
  organizer, for files flagged as malware or abusive.
- A metadata-only scope cannot read content.

## Export MIME types

| Source | Format | MIME type |
|---|---|---|
| Sheets | xlsx | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` |
| Sheets | ods | `application/vnd.oasis.opendocument.spreadsheet` |
| Sheets | csv (first sheet only) | `text/csv` |
| Sheets | tsv (first sheet only) | `text/tab-separated-values` |
| Sheets | pdf | `application/pdf` |
| Sheets | zipped HTML | `application/zip` |
| Docs | docx | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` |
| Docs | odt, rtf, pdf, txt, html | `application/vnd.oasis.opendocument.text`, `application/rtf`, `application/pdf`, `text/plain`, `text/html` |
| Docs | Markdown, EPUB, zipped HTML | `text/markdown`, `application/epub+zip`, `application/zip` |
| Slides | pptx | `application/vnd.openxmlformats-officedocument.presentationml.presentation` |
| Slides | odp, pdf, txt | `application/vnd.oasis.opendocument.presentation`, `application/pdf`, `text/plain` |

## Shared drives

- `supportsAllDrives=true` declares the app handles shared drives. Needed on v3 `files.get`,
  `files.list`, `files.create`, `files.update`, `files.copy`, `files.delete`, `changes.*` and
  `permissions.*`.
- `files.list`: without `supportsAllDrives` and `includeItemsFromAllDrives=true`, shared-drive
  items are not returned. `corpora` is `user` (default), `domain`, `drive` (needs `driveId`)
  or `allDrives`; Google prefers `user` or `drive` over `allDrives`.

## Sources (read on 2026-12-06)

- <https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get>
- <https://developers.google.com/workspace/drive/api/reference/rest/v3/files/export>
- <https://developers.google.com/workspace/drive/api/reference/rest/v3/files/download>
- <https://developers.google.com/workspace/drive/api/guides/manage-downloads>
- <https://developers.google.com/workspace/drive/api/guides/ref-export-formats>
- <https://developers.google.com/workspace/drive/api/guides/enable-shareddrives>
