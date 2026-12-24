/* The list follows what the server hears, without being read again. */

import { patched } from "../logic";

const row = (sid: string, status = "idle") => ({ sid, engine: "claude", status, title: sid });

it("puts a changed row where it was, a new one first, and takes a gone one out", () => {
  const rows = [row("a"), row("b")];
  expect(patched(rows, { change: "status", sid: "b", engine: "claude", row: row("b", "busy") })).toEqual([row("a"), row("b", "busy")]);
  expect(patched(rows, { change: "opened", sid: "c", engine: "claude", row: row("c") })).toEqual([row("c"), row("a"), row("b")]);
  expect(patched(rows, { change: "changed", sid: "a", engine: "claude", row: null })).toEqual([row("b")]);
  // The control: another engine's session of the same id is another.
  expect(patched(rows, { change: "message", sid: "a", engine: "codex", row: { ...row("a"), engine: "codex" } })).toHaveLength(3);
});

it("asks for the list again when changes may have been missed", () => {
  expect(patched([row("a")], { change: "resync" })).toBeNull();
});
