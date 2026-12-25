/* What is shown of a plan's limits: the open session's engine, its week, or its 5 hours once those
 * are nearly gone; never a window that has reset since it was read, and a reading as old as it is.
 * Decided with a UI/UX review (2026-12-25): "used", never "left"; no 0 for what is not known; the
 * level said in words and the icon's shape, not by colour alone. */

export type PlanLimit = { sensor: string; engine: string; window: string; percent: number | null; resets_at: number | null; at: number; state: string };

export type Level = "normal" | "warning" | "critical" | "unknown";

export type LimitShown = { window: string; text: string; level: Level; stale: boolean; label: string };

/** At or over this of the 5 hours, those are shown in place of the week: they stop a task. */
export const FIVE_HOURS_FIRST = 90;
const STALE_SECONDS: Record<string, number> = { "5h": 30 * 60, week: 6 * 3600 };

const ENGINE: Record<string, string> = { claude: "Claude", codex: "Codex" };
const WINDOW: Record<string, string> = { "5h": "5-hour", week: "weekly" };

export function levelOf(percent: number): Level {
  return percent >= FIVE_HOURS_FIRST ? "critical" : percent >= 70 ? "warning" : "normal";
}

/** It reset since it was read: by the server, or since, by the clock. */
export function hasReset(limit: PlanLimit, now: number): boolean {
  return limit.state === "reset" || limit.percent === null || (limit.resets_at !== null && limit.resets_at <= now);
}

export function isStale(limit: PlanLimit, now: number): boolean {
  return now - limit.at > (STALE_SECONDS[limit.window] ?? STALE_SECONDS.week);
}

/** "2 d 4 h", "2 h 10 min", "5 min": to the minute. */
export function span(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return hours % 24 ? `${Math.floor(hours / 24)} d ${hours % 24} h` : `${Math.floor(hours / 24)} d`;
}

/** Said of one window, in the panel and to a screen reader. */
export function limitWords(limit: PlanLimit, now: number): { name: string; used: string; when: string } {
  const name = `${ENGINE[limit.engine] ?? limit.engine} · ${WINDOW[limit.window] ?? limit.window}`;
  if (hasReset(limit, now)) return { name, used: "Reset since it was read", when: "A new reading comes with its next answer." };
  const resets = limit.resets_at !== null ? `Resets in ${span(limit.resets_at - now)}. ` : "";
  return { name, used: `${Math.round(limit.percent as number)}% used`, when: `${resets}As of ${span(now - limit.at)} ago.` };
}

/** What the bar of a chat shows for its engine, or `null` when nothing of it was ever read. */
export function shownFor(limits: PlanLimit[], engine: string, now: number): LimitShown | null {
  const of = limits.filter((one) => one.engine === engine);
  const week = of.find((one) => one.window === "week");
  const five = of.find((one) => one.window === "5h");
  const fiveFirst = five && !hasReset(five, now) && (five.percent as number) >= FIVE_HOURS_FIRST;
  const limit = fiveFirst ? five : week ?? five;
  if (!limit) return null;
  const engineName = ENGINE[engine] ?? engine;
  const windowName = WINDOW[limit.window] ?? limit.window;
  const short = limit.window === "week" ? "wk" : "5h";
  if (hasReset(limit, now)) return { window: limit.window, text: `— ${short}`, level: "unknown", stale: false, label: `${engineName} ${windowName} limit: reset, waiting for a new reading. Double-tap for details.` };
  const percent = Math.round(limit.percent as number);
  const level = levelOf(percent);
  const stale = isStale(limit, now);
  const { when } = limitWords(limit, now);
  return {
    window: limit.window,
    text: `${percent}% ${short}`,
    level,
    stale,
    label: `${engineName} ${windowName} limit: ${percent} percent used, ${level}${stale ? ", stale" : ""}. ${when} Double-tap for details.`,
  };
}

/** The panel's order: the open engine first, then the other; in each, the week, then 5 hours. */
export function ordered(limits: PlanLimit[], engine: string): PlanLimit[] {
  const rank = (one: PlanLimit) => (one.engine === engine ? 0 : 2) + (one.window === "week" ? 0 : 1);
  return [...limits].sort((a, b) => rank(a) - rank(b));
}
