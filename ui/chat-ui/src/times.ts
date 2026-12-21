/* When something was said, in words. The names are English, as the rest of what is drawn here, and
 * written by hand: engines differ in what `Intl` puts between the hour and "PM", and at midnight.
 * Only whether the day has 12 or 24 hours is the device's, by its language and region. */

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** A time under a message, and how a screen reader says it. */
export type SaidAt = { text: string; label: string };

/** A message's own time; null when it has none, or one that is no date. */
function dateOf(at: string | null | undefined): Date | null {
  const date = at ? new Date(at) : null;
  return date && !Number.isNaN(date.getTime()) ? date : null;
}

/** Whether the device writes 13:00 rather than 1:00 PM. */
export function hasDayOf24(): boolean {
  try {
    return new Date(2020, 0, 1, 13).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", numberingSystem: "latn" }).includes("13");
  } catch {
    // The one that cannot be misread.
    return true;
  }
}

const SAID = { mine: "Sent", theirs: "Answered", from: "Received" };

let of24: boolean | undefined;

/** "2:05 PM" or "14:05"; undefined when it is not known. */
export function saidAt(at: string | null | undefined, whose: "mine" | "theirs" | "from", day24: boolean = (of24 ??= hasDayOf24())): SaidAt | undefined {
  const date = dateOf(at);
  if (!date) return undefined;
  const hour = date.getHours();
  const minute = String(date.getMinutes()).padStart(2, "0");
  const text = day24 ? `${String(hour).padStart(2, "0")}:${minute}` : `${hour % 12 || 12}:${minute} ${hour < 12 ? "AM" : "PM"}`;
  return { text, label: `${SAID[whose]} ${text}` };
}

/** Days of the calendar between two moments: from 23:59 to 00:01 is one, whatever the hours. */
function daysBetween(from: Date, to: Date): number {
  // In UTC every day has 24 hours; where the clocks change, one does not.
  const number = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86_400_000;
  return number(to) - number(from);
}

/** A day over its messages, and its whole date for a screen reader. */
export function dayWords(at: string | null | undefined, now: Date = new Date()): SaidAt | undefined {
  const date = dateOf(at);
  if (!date) return undefined;
  const ago = daysBetween(date, now);
  const [day, month] = [DAYS[date.getDay()], MONTHS[date.getMonth()]];
  const sameYear = date.getFullYear() === now.getFullYear();
  const year = sameYear ? "" : `, ${date.getFullYear()}`;
  const short = `${month.slice(0, 3)} ${date.getDate()}`;
  const text = ago === 0 ? "Today" : ago === 1 ? "Yesterday" : ago > 1 && ago < 7 ? day : sameYear ? `${day.slice(0, 3)}, ${short}` : `${short}${year}`;
  const whole = `${day}, ${month} ${date.getDate()}${year}`;
  return { text, label: ago === 0 || ago === 1 ? `${text}, ${whole}` : whole };
}

/** Whether a day begins with something said `at`, after `before`: what has no time is passed over. */
export function beginsDay(before: { at?: string | null }[], at: string | null | undefined): boolean {
  const date = dateOf(at);
  if (!date) return false;
  for (let n = before.length - 1; n >= 0; n -= 1) {
    const last = dateOf(before[n].at);
    if (last) return daysBetween(last, date) !== 0;
  }
  return true;
}

/** Milliseconds to the next local midnight. */
export function toMidnight(now: Date = new Date()): number {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime() - now.getTime();
}
