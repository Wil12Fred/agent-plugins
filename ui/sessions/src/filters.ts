/* Every session in one list - started by hand, by this app, by any other - and what it can be narrowed by. Three questions, each with several answers at once: whose it is, in which project,
 * with which agent. Within one question any answer will do; across questions all must hold. */

import { projectName, sessionHeading, writtenOf } from "./logic";

export type Question = "origin" | "project" | "agent";
export const QUESTIONS: { id: Question; label: string }[] = [
  { id: "origin", label: "From" },
  { id: "project", label: "Project" },
  { id: "agent", label: "Agent" },
];
export type Filters = Record<Question, string[]>;
export const ALL: Filters = { origin: [], project: [], agent: [] };

/** Which sessions are looked at. The closed ones are most of them, and are asked for; the archived
 * come from another, slower read. */
export type Shown = "active" | "closed" | "all" | "archived";
export const SHOWN: { id: Shown; label: string }[] = [
  { id: "active", label: "Active" },
  { id: "closed", label: "Closed" },
  { id: "all", label: "Active and closed" },
  { id: "archived", label: "Archived" },
];

/** How a session stands, in a word. A chat that only talks has no program to close between two
 * messages: it is as ready as any. */
export function statusOf(session: { status: string; chat?: object | null }): string {
  return session.chat && session.status === "closed" ? "idle" : session.status;
}

/** A parent field is the engine's proof that this is a subsession, even when its opener is absent. */
export function isSubsession<S extends Session>(row: Row<S>): boolean {
  return Boolean(row.session.parent);
}

/** Whether a row belongs to Active. A subsession is only inside its opener or in the complete list. */
export function isActive<S extends Session>(row: Row<S>): boolean {
  return !isSubsession(row) && statusOf(row.session) !== "closed";
}

/** Closed counts contain sessions, not orphaned subsessions kept for search and the complete list. */
export function isClosed<S extends Session>(row: Row<S>): boolean {
  return !isSubsession(row) && statusOf(row.session) === "closed";
}

type Session = { sid: string; short: string; engine: string; name?: string | null; title?: string | null; project: string | null; model: string | null; status: string; app?: string | null; updated_at: number | null; parent?: string | null; needs?: object | null; chat?: object | null; orphaned?: boolean };

/** A row of the list. `project` is its whole path, "" when it works in none. */
export type Row<S> = { key: string; heading: string; under: string; origin: string; project: string; agent: string; at: number; session: S };

/** Who answers. A local model's conversation is kept as a Claude session, and is none. */
export function agentOf(engine: string, model: string | null | undefined): string {
  if (engine === "codex") return "Codex";
  if (engine === "claude") return !model || /claude|opus|sonnet|haiku|fable/i.test(model) ? "Claude" : "Local model";
  return "Local model";
}

/** What an app sends along for the model is not what was asked. */
export function askedOf(title: string | null | undefined): string {
  const asked = (title || "").replace(/\s*Context \(JSON[\s\S]*$/, "").trim();
  if (/^<subagent_notification>/.test(asked)) return "A subagent's task";
  // A title is on one line: what went with the message begins where a line did.
  const wrote = writtenOf(asked.replace(/ ?(Attached (?:by the user|files, on this computer):) - /, "\n\n$1\n- ").trimStart());
  return wrote.text.trim() || (wrote.files.length ? `Attached: ${wrote.files.join(", ")}` : asked);
}

/** The sessions as rows: the ones that wait for a person first, then the newest. Whose each is, its worker declares (`app`): no application is
 * known here, and whatever is said is an answer to choose. "" is one started by hand. */
export function rowsOf<S extends Session>(sessions: S[]): Row<S>[] {
  return sessions
    .map((one) => {
      const origin = one.app || "";
      const { heading, under } = sessionHeading({ ...one, title: askedOf(one.title) });
      // An application's own folder is no project of anybody's.
      const parentNote = one.orphaned && one.parent ? `Opened by another session (${one.parent.slice(0, 8)})` : "";
      return { key: `${one.engine}:${one.sid}`, heading, under: [under, parentNote].filter(Boolean).join(" · "), origin, project: !origin ? one.project || "" : "", agent: agentOf(one.engine, one.model), at: one.updated_at || 0, session: one };
    })
    .sort((a, b) => Number(Boolean(b.session.needs)) - Number(Boolean(a.session.needs)) || b.at - a.at);
}

export function labelFor(question: Question, value: string): string {
  if (question === "origin") return value || "On the server";
  if (question === "project") return projectName(value) || "No project";
  return value;
}

export function passes<S>(row: Row<S>, filters: Filters, but?: Question): boolean {
  return QUESTIONS.every(({ id }) => id === but || !filters[id].length || filters[id].includes(row[id]));
}

export type Choice = { value: string; label: string; note: string; count: number };

/** The answers to a question, the most used first, with how many each would show given what the
 * other questions already leave out. A chosen one stays though it shows none, and so does one whose
 * sessions are not `listed` now, as the closed ones. */
export function choicesOf<S>(rows: Row<S>[], question: Question, filters: Filters, listed: Row<S>[] = rows): Choice[] {
  const counts = new Map<string, number>(filters[question].map((value) => [value, 0]));
  for (const row of rows) {
    if (!counts.has(row[question])) counts.set(row[question], 0);
  }
  for (const row of listed) if (passes(row, filters, question)) counts.set(row[question], (counts.get(row[question]) ?? 0) + 1);
  const labels = [...counts.keys()].map((value) => labelFor(question, value));
  return [...counts]
    .map(([value, count], index) => {
      const twin = labels.indexOf(labels[index]) !== labels.lastIndexOf(labels[index]);
      return { value, count, label: labels[index], note: twin ? value : "" };
    })
    .sort((a, b) => Number(!a.value && question === "project") - Number(!b.value && question === "project") || b.count - a.count || a.label.localeCompare(b.label));
}

export function toggled(filters: Filters, question: Question, value: string): Filters {
  const now = filters[question];
  return { ...filters, [question]: now.includes(value) ? now.filter((one) => one !== value) : [...now, value] };
}

export const howMany = (filters: Filters) => QUESTIONS.reduce((sum, { id }) => sum + filters[id].length, 0);
