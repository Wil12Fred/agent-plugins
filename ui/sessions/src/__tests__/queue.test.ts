/* What is written while a session works waits in line. */

import { enqueue, first, forgetQueues, nextToSend, pause, pausedOf, queueLine, queuedOf, unqueue } from "../queue";

const item = (text: string) => ({ text, files: [], names: [], extra: {} });
const line = (sid: string) => ({ items: queuedOf(sid), paused: pausedOf(sid) });

beforeEach(() => forgetQueues());

it("keeps the order they were written in, for that session only", () => {
  enqueue("s1", item("one"));
  enqueue("s1", item("two"));
  enqueue("s2", item("other"));
  expect(queuedOf("s1").map((q) => q.text)).toEqual(["one", "two"]);
  expect(queuedOf("s2").map((q) => q.text)).toEqual(["other"]);
  expect(queueLine("s1")).toEqual({ text: "2 queued", failed: false });
  expect(queueLine("s3")).toBeNull();
});

it("gives the first only once the session is known to be idle and nothing else of this phone is on its way", () => {
  enqueue("s1", item("one"));
  enqueue("s1", item("two"));
  // The control: idle, nothing held, not paused.
  expect(nextToSend(line("s1"), false, false)?.text).toBe("one");
  // At work, or not known yet: it waits. A failure of the previous one would be lost if it were sent over.
  expect(nextToSend(line("s1"), true, false)).toBeNull();
  expect(nextToSend(line("s1"), undefined, false)).toBeNull();
  // The screen gives a message itself and follows it.
  expect(nextToSend(line("s1"), false, true)).toBeNull();
  // It asks permission, or a question: typed in now, the message would be the answer (2026-12-24:
  // nothing could be queued then). It waits until that is answered.
  expect(nextToSend(line("s1"), false, false, true)).toBeNull();
});

it("waits when stopped by hand, and goes on when let go or when one is sent now", () => {
  enqueue("s1", item("one"));
  enqueue("s1", item("two"));
  pause("s1", true);
  expect(nextToSend(line("s1"), false, false)).toBeNull();
  // Sent now: first in line, and the line goes on.
  first("s1", queuedOf("s1")[1].id);
  expect(pausedOf("s1")).toBe(false);
  expect(nextToSend(line("s1"), false, false)?.text).toBe("two");
});

it("is taken back whole, and an empty line is no line: nothing is said of it in the list", () => {
  enqueue("s1", item("one"));
  const taken = unqueue("s1", queuedOf("s1")[0].id);
  expect(taken?.text).toBe("one");
  expect(queuedOf("s1")).toEqual([]);
  expect(queueLine("s1")).toBeNull();
  pause("s1", true);
  expect(pausedOf("s1")).toBe(false);
});
