/* What is shown of a plan's limits: the open session's engine, its week, or its 5 hours once those
 * are nearly gone; never a window that has reset since it was read, and a reading as old as it is.
 * Decided with a UI/UX review (2026-12-25): "used", never "left"; no 0 for what is not known; the
 * level said in words and the icon's shape, not by colour alone. */

export type PlanLimit = { sensor: string; engine: string; window: string; percent: number | null; resets_at: number | null; at: number; state: string };

export type Level = "normal" | "warning" | "critical" | "unknown";

/** One window as the bar shows it. */
export type LimitPart = { window: string; text: string; level: Level; stale: boolean };

/** `text` is the parts joined; `level` the worst of them, which the icon takes. */
export type LimitShown = { window: string; text: string; level: Level; stale: boolean; label: string; parts: LimitPart[] };

/** At or over this of the 5 hours, those are shown in place of the week: they stop a task. */
export const FIVE_HOURS_FIRST = 90;
const STALE_SECONDS: Record<string, number> = { "5h": 30 * 60, week: 6 * 3600 };

/** Each engine by the name its box shows (its plan's), so that what is heard holds what is seen
 * (WCAG 2.5.3): Codex's plan is ChatGPT's. */
const ENGINE: Record<string, string> = { claude: "Claude", codex: "ChatGPT" };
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

const RANK: Record<Level, number> = { unknown: 0, normal: 1, warning: 2, critical: 3 };

function partOf(limit: PlanLimit, now: number): { part: LimitPart; said: string } {
  const short = limit.window === "week" ? "wk" : "5h";
  const windowName = WINDOW[limit.window] ?? limit.window;
  if (hasReset(limit, now)) return { part: { window: limit.window, text: `— ${short}`, level: "unknown", stale: false }, said: `${windowName} reset, waiting for a new reading` };
  const percent = Math.round(limit.percent as number);
  const level = levelOf(percent);
  const stale = isStale(limit, now);
  const resets = limit.resets_at !== null ? `, resets in ${span(limit.resets_at - now)}` : "";
  return { part: { window: limit.window, text: `${percent}% ${short}`, level, stale }, said: `${windowName} ${percent} percent used, ${level}${stale ? ", stale" : ""}${resets}` };
}

/** Engines whose bar shows the 5 hours beside the week. Claude Code's `/usage` gives only the week
 * on the plan measured: its bar keeps one window. Decided with a UI/UX review (2026-12-25): the week
 * first, then the 5 hours, always in that place; one that reset is a dash with its unit, never a 0. */
export const BOTH_WINDOWS = new Set(["codex"]);

/** What the bar of a chat shows for its engine, or `null` when nothing of it was ever read. */
export function shownFor(limits: PlanLimit[], engine: string, now: number): LimitShown | null {
  const of = limits.filter((one) => one.engine === engine);
  if (BOTH_WINDOWS.has(engine)) {
    const windows = ["week", "5h"].map((window) => of.find((one) => one.window === window)).filter((one): one is PlanLimit => !!one);
    if (!windows.length) return null;
    const read = windows.map((one) => partOf(one, now));
    const parts = read.map((one) => one.part);
    const level = parts.reduce<Level>((worst, one) => (RANK[one.level] > RANK[worst] ? one.level : worst), "unknown");
    return {
      window: parts.map((one) => one.window).join("+"),
      text: parts.map((one) => one.text).join(" · "),
      level,
      stale: parts.every((one) => one.stale),
      label: `${ENGINE[engine] ?? engine} limits: ${read.map((one) => one.said).join("; ")}. Double-tap for details.`,
      parts,
    };
  }
  const week = of.find((one) => one.window === "week");
  const five = of.find((one) => one.window === "5h");
  const fiveFirst = five && !hasReset(five, now) && (five.percent as number) >= FIVE_HOURS_FIRST;
  const limit = fiveFirst ? five : week ?? five;
  if (!limit) return null;
  const engineName = ENGINE[engine] ?? engine;
  const windowName = WINDOW[limit.window] ?? limit.window;
  const short = limit.window === "week" ? "wk" : "5h";
  if (hasReset(limit, now)) {
    const part: LimitPart = { window: limit.window, text: `— ${short}`, level: "unknown", stale: false };
    return { ...part, label: `${engineName} ${windowName} limit: reset, waiting for a new reading. Double-tap for details.`, parts: [part] };
  }
  const percent = Math.round(limit.percent as number);
  const level = levelOf(percent);
  const stale = isStale(limit, now);
  const { when } = limitWords(limit, now);
  const part: LimitPart = { window: limit.window, text: `${percent}% ${short}`, level, stale };
  return { ...part, label: `${engineName} ${windowName} limit: ${percent} percent used, ${level}${stale ? ", stale" : ""}. ${when} Double-tap for details.`, parts: [part] };
}

/** An engine's box in the list: one number, of the window that binds most (the most used of those
 * read), with the words the chat's bar says; a dash when every window reset. `null` when nothing of
 * the engine was ever read. */
export function boxFor(limits: PlanLimit[], engine: string, now: number): { figure: string; level: Level; stale: boolean; label: string } | null {
  const shown = shownFor(limits, engine, now);
  if (!shown) return null;
  const used = (part: LimitPart) => Number.parseInt(part.text, 10);
  const part = shown.parts.filter((one) => one.level !== "unknown").sort((a, b) => used(b) - used(a))[0];
  if (!part) return { figure: "—", level: "unknown", stale: false, label: shown.label };
  return { figure: `${used(part)}%`, level: part.level, stale: part.stale, label: shown.label };
}

/** The panel's order: the open engine first, then the other; in each, the week, then 5 hours. */
export function ordered(limits: PlanLimit[], engine: string): PlanLimit[] {
  const rank = (one: PlanLimit) => (one.engine === engine ? 0 : 2) + (one.window === "week" ? 0 : 1);
  return [...limits].sort((a, b) => rank(a) - rank(b));
}
