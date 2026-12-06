# Sheets values: facts

## spreadsheets.values.get

- `GET https://sheets.googleapis.com/v4/spreadsheets/{spreadsheetId}/values/{range}`; empty
  request body; returns a `ValueRange`.
- `range`: A1 or R1C1 notation.
- `majorDimension`: `ROWS` (default) or `COLUMNS`.
- `valueRenderOption`: `FORMATTED_VALUE` (default), `UNFORMATTED_VALUE`, `FORMULA`.
- `dateTimeRenderOption`: `SERIAL_NUMBER` (default; days since 1899-12-30, time as the
  fraction) or `FORMATTED_STRING` (the cell's number format, locale-dependent); ignored when
  values are `FORMATTED_VALUE`.
- Scopes, any one: `spreadsheets.readonly`, `spreadsheets`, `drive.readonly`, `drive`,
  `drive.file`.
- Classes: `spreadsheets.readonly` and `spreadsheets` sensitive; `drive.readonly` restricted;
  `drive.file` non-sensitive.

## spreadsheets.get

- `GET https://sheets.googleapis.com/v4/spreadsheets/{spreadsheetId}`; returns a
  `Spreadsheet`. Grid data is not returned by default (`includeGridData`); a `fields` mask
  narrows the response.
- Same scopes as `values.get`.

## Reading behaviour

- Empty trailing rows and columns are omitted.
- A range without a sheet name (`A1:B2`) means the first sheet.
- `values.batchGet` reads several ranges in one call and returns a list of `ValueRange`.
- No explicit limit on the data returned; an error returns no data.

## IDs and A1 notation

- Spreadsheet id: in the URL between `/d/` and `/edit`; stable across renames.
- Sheet id (`gid=` in the URL): a stable integer per tab. The tab title can change.
- `Sheet1!A1:B2`, `Sheet1!A:A` (a column), `Sheet1!1:2` (rows), `Sheet1` (the whole tab).
- Quote names with spaces or special characters: `'My Custom Sheet'!A:A`,
  `'My Custom Sheet'`.

## Limits

- Reads: 300 per minute per project, 60 per minute per user per project.
- 2 MB payload recommended for speed (not a hard limit).
- Requests taking longer than 180 seconds time out.

## Sources (read on 2026-12-06)

- <https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get>
- <https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/get>
- <https://developers.google.com/workspace/sheets/api/reference/rest/v4/DateTimeRenderOption>
- <https://developers.google.com/workspace/sheets/api/guides/values>
- <https://developers.google.com/workspace/sheets/api/guides/concepts>
- <https://developers.google.com/workspace/sheets/api/limits>
- <https://developers.google.com/workspace/sheets/api/scopes>
