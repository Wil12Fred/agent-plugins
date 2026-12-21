/* When something was said, in words. Times are made in the machine's own zone, as they are read. */

import { beginsDay, dayWords, saidAt, toMidnight } from "../times";

const at = (...parts: [number, number, number, number?, number?]) => new Date(parts[0], parts[1] - 1, parts[2], parts[3] ?? 12, parts[4] ?? 0).toISOString();
// A Saturday.
const NOW = new Date(2026, 11, 19, 18, 30);
const day = (iso: string) => dayWords(iso, NOW)?.text;

it("the hour, in a day of 12 or of 24: noon and midnight too", () => {
  const said = (hour: number, day24: boolean) => saidAt(at(2026, 12, 19, hour, 5), "mine", day24)?.text;
  expect([0, 9, 12, 14].map((hour) => said(hour, false))).toEqual(["12:05 AM", "9:05 AM", "12:05 PM", "2:05 PM"]);
  expect([0, 9, 12, 14].map((hour) => said(hour, true))).toEqual(["00:05", "09:05", "12:05", "14:05"]);
});

it("a reader hears who said it", () => {
  expect(saidAt(at(2026, 12, 19, 14, 5), "mine", false)?.label).toBe("Sent 2:05 PM");
  expect(saidAt(at(2026, 12, 19, 14, 5), "theirs", false)?.label).toBe("Answered 2:05 PM");
  expect(saidAt(at(2026, 12, 19, 14, 5), "from", false)?.label).toBe("Received 2:05 PM");
});

it("a message with no time, or one that is no date, says none: never 'Invalid Date'", () => {
  for (const none of [undefined, null, "", "t1"]) {
    expect(saidAt(none, "mine")).toBeUndefined();
    expect(dayWords(none, NOW)).toBeUndefined();
    expect(beginsDay([], none)).toBe(false);
  }
});

it("a day is told by the calendar, not by 24 hours", () => {
  expect(day(at(2026, 12, 19, 0, 1))).toBe("Today");
  expect(day(at(2026, 12, 18, 23, 59))).toBe("Yesterday");
  expect(day(at(2026, 12, 17))).toBe("Thursday");
  expect(day(at(2026, 12, 13))).toBe("Sunday");
  // Seven days ago has today's name: the date instead.
  expect(day(at(2026, 12, 12))).toBe("Sat, Dec 12");
  expect(day(at(2025, 12, 9))).toBe("Dec 9, 2025");
  // A server whose clock is ahead.
  expect(day(at(2026, 12, 20))).toBe("Sun, Dec 20");
  expect(dayWords(at(2026, 1, 2), new Date(2026, 0, 3))?.text).toBe("Yesterday");
  expect(dayWords(at(2025, 12, 31), new Date(2026, 0, 1))?.text).toBe("Yesterday");
});

it("a reader hears the whole date", () => {
  expect(dayWords(at(2026, 12, 15), NOW)?.label).toBe("Tuesday, December 15");
  expect(dayWords(at(2026, 12, 19), NOW)?.label).toBe("Today, Saturday, December 19");
  expect(dayWords(at(2025, 12, 9), NOW)?.label).toBe("Tuesday, December 9, 2025");
});

it("a day begins at its first message, whatever has no time between", () => {
  const last = { at: at(2026, 12, 18, 23, 59) };
  expect(beginsDay([], last.at)).toBe(true);
  expect(beginsDay([last], at(2026, 12, 19, 0, 1))).toBe(true);
  expect(beginsDay([last, {}, { at: "" }], at(2026, 12, 19, 0, 1))).toBe(true);
  expect(beginsDay([{ at: at(2026, 12, 18, 0, 1) }, { at: "t1" }], last.at)).toBe(false);
});

it("midnight is the next one", () => {
  expect(toMidnight(new Date(2026, 11, 19, 23, 59))).toBe(60_000);
});

describe("where the clocks change", () => {
  it("a day of 23 or 25 hours is one day", () => {
    // New York, 2026: the zone of `make ui-check` is the machine's, so this holds in any.
    for (const [m, d] of [[3, 7], [3, 8], [10, 31], [11, 1]] as const) expect(dayWords(at(2026, m, d, 0, 30), new Date(2026, m - 1, d + 1, 23, 30))?.text).toBe("Yesterday");
  });
});
