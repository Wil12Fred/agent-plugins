/* What the app decides by itself: no screen, no network. Jest holds it. */

export type Role = "user" | "assistant";
export type Message = { role: Role; content: string };
/** A chat that only talks, as it is opened. `key` is where it is written to, `model` what answers;
 * `sid` the session it is kept as, none before the first answer. */
export type Chat = { key: string; title: string; model: string; sid?: string; tokens?: number | null; window?: number | null };
export type Model = {
  id: string;
  label: string;
  engine: string;
  available: boolean;
  reason?: string | null;
  context_window?: number | null;
};

/** A new chat's key: a new key is a new session in the channel. */
export function newKey(now: number = Date.now(), random: () => number = Math.random): string {
  const tail = Math.floor(random() * 0xffffffff).toString(36);
  return `chat-${now.toString(36)}-${tail}`;
}

/** A chat's title: its first message, on one line, cut. */
export function titleOf(text: string, most = 48): string {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > most ? `${line.slice(0, most - 1)}…` : line || "New chat";
}

/** The reply in an answer: the `reply` of the object, or the text as it came. */
export function replyOf(output: unknown, text = ""): string {
  if (output && typeof output === "object" && typeof (output as { reply?: unknown }).reply === "string") {
    return (output as { reply: string }).reply;
  }
  return text;
}

/** The models offered first: the available ones, the default at the top. */
export function orderedModels(models: Model[], fallback: string): Model[] {
  const rank = (model: Model) => (model.id === fallback ? 0 : model.available ? 1 : 2);
  return [...models].sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label));
}

/** A short name for a model in a list: its label, else its id without the engine. */
export function modelName(id: string, models: Model[]): string {
  return models.find((model) => model.id === id)?.label || id.split(":").slice(1).join(":") || id;
}

/** The last folder of a project path: what tells sessions apart at a glance. */
export function projectName(path: string | null | undefined): string {
  if (!path) return "";
  const parts = path.replace(/\/+$/, "").split("/");
  return parts[parts.length - 1] || path;
}

/** "now", "5 min", "3 h", "2 d": how long ago, from seconds since the epoch. */
export function ago(seconds: number | null | undefined, now: number = Date.now()): string {
  if (!seconds) return "";
  const minutes = Math.max(0, Math.floor((now / 1000 - seconds) / 60));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 60 * 24) return `${Math.floor(minutes / 60)} h`;
  return `${Math.floor(minutes / 60 / 24)} d`;
}

/** A machine session matches a search when its title, project, name or id holds every word. */
export function matchesSearch(
  session: { title?: string | null; project?: string | null; name?: string | null; sid: string; engine: string },
  search: string,
): boolean {
  const haystack = [session.title, session.project, session.name, session.sid, session.engine].filter(Boolean).join(" ").toLowerCase();
  return search
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

/** Which actions a machine session offers: what its engine and its state allow. */
export function actionsFor(session: { engine: string; status: string; open?: boolean; can?: string[] }): ("compact" | "close" | "open" | "archive" | "unarchive" | "delete")[] {
  if (session.status === "archived") return ["unarchive", "delete"];
  const busy = session.status === "busy";
  // Only Claude compacts without its terminal; a session at work is left to finish.
  // The session of a worker that is kept running may not be closed from here.
  const closes = !busy && session.open === true && (session.can?.includes("close") ?? true);
  // A closed one goes on in a terminal on the server again: only Claude's sessions open there.
  const opens = session.engine === "claude" && session.status === "closed" && session.open !== true;
  return [...(opens ? (["open"] as const) : []), ...(session.engine === "claude" && !busy ? (["compact"] as const) : []), ...(closes ? (["close"] as const) : []), ...(busy ? [] : (["archive", "delete"] as const))];
}

/** What is said before a session is closed. Resumed, it does not keep its permission mode: measured
 * with Claude Code, one in Plan went on in the computer's default. `mode`: "" when not known. */
export function closingWords(title: string, mode: string, asks: boolean): string {
  return [
    `"${title}". Its program on the server ends. The conversation stays, and your next message resumes it.`,
    "Anything running inside it ends too.",
    ...(asks ? ["Its question is dropped."] : []),
    ...(mode ? [`Its permission is ${modeWords(mode).name} now; resumed, it goes on with the server's default one.`] : []),
  ].join(" ");
}

/** What Claude Code writes down when the person stops it: as if the person had said it. */
const STOPPED = /^\[Request interrupted by user( for tool use)?\]$/;

/** A history with each stop on what it stopped: Claude Code writes a stop down as a message of
 * the person's, which drawn as one is a bubble they never wrote. It goes, and what came before it
 * is marked `interrupted`, as the terminal shows it. A stop with nothing before it just goes. */
export function withStops<M extends { role: string; content: string; interrupted?: boolean }>(history: M[]): M[] {
  const kept: M[] = [];
  for (const one of history) {
    if (one.role !== "user" || !STOPPED.test(one.content.trim())) kept.push(one);
    else if (kept.length) kept[kept.length - 1] = { ...kept[kept.length - 1], interrupted: true };
  }
  return kept;
}

/** Where a history stood when something was sent: how many messages it had, and when the last one
 * was said. A long one is read by its newest 200, and its number then stays the same. */
export type Stood = { count: number; at: string };

export function standing(history: { at?: string }[]): Stood {
  return { count: history.length, at: history[history.length - 1]?.at || "" };
}

function since<M extends { at?: string }>(history: M[], stood: Stood): M[] {
  return stood.at && history.every((m) => m.at) ? history.filter((m) => (m.at || "") > stood.at) : history.slice(stood.count);
}

/** Whether a session's history holds an answer to what was sent when it stood there: something
 * new, ending with the assistant, whatever other agents wrote to it since. */
export function answered(history: { role: string; at?: string }[], stood: Stood): boolean {
  const said = since(history, stood).filter((m) => m.role === "user" || m.role === "assistant");
  return said[said.length - 1]?.role === "assistant";
}

/** What the session answered since it stood there: its messages after the last one of the person,
 * together, to be read aloud; "" while there is none. */
export function answerOf(history: { role: string; content: string; at?: string }[], stood: Stood): string {
  const said = since(history, stood).filter((m) => m.role === "user" || m.role === "assistant");
  const from = said.map((m) => m.role).lastIndexOf("user") + 1;
  return said.slice(from).filter((m) => m.role === "assistant").map((m) => m.content.trim()).filter(Boolean).join("\n\n");
}

const flat = (text: string) => text.replace(/\s+/g, " ").trim();

/** Whether what was sent is in the history already, and need not be drawn apart. It is typed into
 * the session, which may keep it on one line, and joins it to what its box already held: the same
 * words at the end are the same message. */
export function arrived(history: { role: string; content: string; at?: string }[], stood: Stood, sent: string): boolean {
  return since(history, stood).some((m) => {
    if (m.role !== "user") return false;
    const { text, files } = writtenOf(m.content);
    return flat(text).endsWith(flat(sent)) && (sent !== "" || files.length > 0);
  });
}

/** A step on one line: the tool and what it is about, or the words said. */
export function stepLine(step: { kind: string; name?: string; text: string }): string {
  if (step.kind === "text") return step.text;
  // `mcp__server__tool` is how a connected server's tool is named: its last part says enough.
  const name = (step.name || "").split("__").pop() || "Tool";
  return step.text ? `${name}: ${step.text}` : name;
}

/** The steps to show under a history: the newest ones, without the words already in it. */
export function stepsToShow<S extends { kind: string; text: string }>(steps: S[], history: { role: string; content: string }[], most = 8): { shown: S[]; earlier: number } {
  const said = history.filter((m) => m.role === "assistant").map((m) => m.content);
  const left = steps.filter((s) => s.kind !== "text" || !said.some((content) => content.includes(s.text.replace(/…$/, ""))));
  return { shown: left.slice(-most), earlier: Math.max(0, left.length - most) };
}

/** What a machine session is called: its own name when it has one, and under it what it began
 * with, which still tells apart two of the same name. */
export function sessionHeading(session: { name?: string | null; title?: string | null; short: string }): { heading: string; under: string } {
  const heading = session.name || session.title || session.short;
  return { heading, under: session.title && session.title !== heading ? session.title : "" };
}

/** The folders an engine trusts that match a search: every word somewhere in the path. */
export function foldersFor<F extends { path: string; engines: string[] }>(folders: F[], engine: string, search: string): F[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return folders.filter((f) => f.engines.includes(engine) && words.every((word) => f.path.toLowerCase().includes(word)));
}

const ATTACHED = "Attached files, on this computer:";
const IN_CHAT = "Attached by the user:";

/** A message as the person wrote it, and the names of what went with it: the session was also
 * told where each file is, which is nothing to read here. */
export function writtenOf(content: string): { text: string; files: string[] } {
  const chat = content.startsWith(IN_CHAT) ? 0 : content.indexOf(`\n\n${IN_CHAT}\n`);
  if (chat >= 0) return { text: content.slice(0, chat), files: givenTo(content.slice(chat)) };
  // After an empty line, or on the same one: a session may keep all of it on one line.
  const at = content.startsWith(ATTACHED) ? 0 : content.search(/\s+Attached files, on this computer:\s+- \//);
  if (at < 0) return { text: content, files: [] };
  const files = [...content.slice(at).matchAll(/(?:^|\s)- \/\S*\/(\S+) \(/g)].map((found) => found[1]);
  return files.length ? { text: content.slice(0, at), files } : { text: content, files: [] };
}

/** What went with a chat's message: its texts by name, a recording by what was said in it. */
function givenTo(list: string): string[] {
  const files: string[] = [];
  // What is inside a text file is between the marks, and may look like anything.
  for (const line of list.replace(/~~~~\n[\s\S]*?\n~~~~/g, "").split("\n")) {
    const said = /^ {2}What is said in it: (.*)/.exec(line);
    if (said && files.length) files[files.length - 1] = `“${said[1]}”`;
    const one = /^- (?:a (picture): @\S*\/(\S+)|(still frames of a video|a recording)\b|(\S+):$)/.exec(line);
    if (one) files.push(one[2] || one[4] || (one[3].startsWith("still") ? "video" : "recording"));
  }
  return files;
}

/** The sessions a person opened, each with the ones it `opened` in turn: those are seen inside it.
 * A known child never gets a list row of its own. A child whose opener is absent is kept as an
 * explicitly marked orphan so search and Active and closed can still find it. */
export function nested<S extends { sid: string; parent?: string | null; needs?: object | null }>(sessions: S[]): (S & { opened: S[]; orphaned?: boolean })[] {
  const known = new Map(sessions.map((one) => [one.sid, one]));
  const orphaned = (one: S): boolean => {
    if (!one.parent) return false;
    const seen = new Set([one.sid]);
    let up = known.get(one.parent);
    while (up) {
      if (seen.has(up.sid)) return true;
      seen.add(up.sid);
      up = up.parent ? known.get(up.parent) : undefined;
    }
    return Boolean(up) || !known.has(one.parent);
  };
  const children = (parent: string) => sessions.filter((child) => child.parent === parent && !orphaned(child));
  const build = (one: S): S & { opened: S[]; orphaned?: boolean } => {
    const opened = children(one.sid).map(build);
    const asks = !one.needs && opened.some((child) => child.needs);
    return { ...one, opened, ...(asks ? { needs: { kind: "inside", text: "", since: null, open: false } } : {}) };
  };
  return sessions.filter((one) => !one.parent || orphaned(one)).map((one) => ({ ...build(one), ...(one.parent ? { orphaned: true } : {}) }));
}

/** The session a link asks for: `sessions://<anything readable>?s=<id>`, which a notification
 * carries. null: the link asks for none. */
export function sessionInLink(link: string | null): string | null {
  return /^sessions:\/\/[^?#]*\?(?:[^#]*&)?s=([0-9A-Za-z-]{8,64})(?:[&#]|$)/.exec(link || "")?.[1] ?? null;
}

/** The session `sid` wherever it is: in the list, or inside the one that opened it. */
export function findNested<S extends { sid: string; opened?: S[] }>(sessions: S[], sid: string): S | null {
  for (const one of sessions) {
    const found = one.sid === sid ? one : findNested(one.opened || [], sid);
    if (found) return found;
  }
  return null;
}

/** Whether a session another one opened is under way: it works, or waits for a person. */
export function sessionActive(one: { status: string; needs?: unknown }): boolean {
  return one.status === "busy" || Boolean(one.needs);
}

/** What runs inside a chat now, in a line; "": nothing does. What finished is not counted. */
export function insideLine(opened: { status: string; needs?: unknown }[], rows: { kind: string; state: string }[]): string {
  const running = rows.filter((row) => row.state === "running");
  const some = (n: number, word: string) => (n ? [`${n} ${word}${n === 1 ? "" : "s"}`] : []);
  const parts = [...some(opened.filter(sessionActive).length, "session"), ...some(running.filter((row) => row.kind === "agent").length, "subagent"), ...some(running.filter((row) => row.kind === "command").length, "command")];
  return parts.length ? `Running: ${parts.join(" · ")}` : "";
}

/** The same line for a row of the list, from the counts the list gives. */
export function runningLine(opened: { status: string; needs?: unknown }[], running?: { agents: number; commands: number } | null): string {
  const rows = (kind: string, n: number) => Array.from({ length: Math.max(0, n || 0) }, () => ({ kind, state: "running" }));
  return insideLine(opened, [...rows("agent", running?.agents ?? 0), ...rows("command", running?.commands ?? 0)]);
}

/** What a session waits for, in words. */
export function needWords(kind: string): string {
  return kind === "permission" ? "Needs your approval" : kind === "answer" ? "Asks you something" : kind === "inside" ? "A session it opened needs you" : kind === "dialog" ? "A menu is open in its terminal" : "Waits for you";
}

/** The useful detail of a wait, including the call Codex puts outside `needs.text`. */
export function needDetail(needs: { kind: string; text?: string | null; permission?: { tool?: string | null; text?: string | null } | null }): string {
  if (needs.kind === "permission" && needs.permission) return [needs.permission.tool, needs.permission.text].filter(Boolean).join(": ");
  return needs.text || "";
}

/** A model's name for the person: its label, or its id when it is none of the list. */
export function labelOf(id: string, models: { id: string; label: string }[]): string {
  return models.find((one) => one.id === id)?.label || id;
}

/** A skill's call goes first: only there is it a call. One already there gives way to it. */
export function withSkill(text: string, call: string, known: string[]): string {
  const [first, ...rest] = text.trimStart().split(/(?<=^\S+)\s/);
  const written = known.includes(first) ? rest.join("") : text.trimStart();
  return `${call} ${written}`;
}

/** What a connector's row says. "Connected" alone read as "this session has it", and it is only
 * about the account: the switch is what a session loads. */
export function connectorNote(one: { on: boolean; status: string }): string {
  const status = one.status.replace(/^\W+/, "");
  if (/authentication/i.test(status)) return "Sign in needed in your Claude account";
  if (!/^connected$/i.test(status)) return status;
  return one.on ? "On for new sessions" : "Off here · account connected";
}

type Choice = { id: string; label: string; efforts?: string[] };

/** The offered model a session's own name stands for: "claude-opus-5-5" is what "opus" gives. */
export function offeredFor(name: string, models: Choice[]): Choice | undefined {
  return models.find((one) => one.id === name) || models.find((one) => name.startsWith(`claude-${one.id}-`));
}

/** A model in as few words as there is room for beside the buttons: "Opus 5.5", "Haiku". */
export function shortModel(name: string, models: Choice[]): string {
  const exact = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:\[|$)/.exec(name);
  if (exact) return `${exact[1][0].toUpperCase()}${exact[1].slice(1)} ${exact[2]}${exact[3] ? `.${exact[3]}` : ""}`;
  return labelOf(name, models).replace(/ \((latest|local GPU)\)$/, "");
}

/** As chat-ui's model panel says it (kept here too: this file loads no component). */
export function effortWord(effort: string): string {
  return effort === "xhigh" ? "Extra high" : effort ? effort[0].toUpperCase() + effort.slice(1) : "";
}

/** An answer to one question of a form, being made. */
export type Draft = { choices: number[]; other: boolean; text: string };

/** After pressing an option, or "Other": one at a time, unless the question takes several. What was
 * written is kept, in case it is chosen again. */
export function picked(question: { multi: boolean }, draft: Draft, pressed: number | "other"): Draft {
  if (!question.multi) return { ...draft, choices: pressed === "other" ? [] : [pressed], other: pressed === "other" };
  if (pressed === "other") return { ...draft, other: !draft.other };
  const on = draft.choices.includes(pressed);
  return { ...draft, choices: (on ? draft.choices.filter((one) => one !== pressed) : [...draft.choices, pressed]).sort((a, b) => a - b) };
}

/** What is sent for a form, or null while a question has no answer: "Other" without words is none. */
export function formAnswers(form: { questions: { multi: boolean }[] }, drafts: Draft[]): { choices: number[]; text: string }[] | null {
  const answers = form.questions.map((_, at) => {
    const { choices, other, text } = drafts[at];
    const own = other ? text.trim() : "";
    return (other && !own) || (!choices.length && !own) ? null : { choices, text: own };
  });
  return answers.every((one) => one !== null) ? (answers as { choices: number[]; text: string }[]) : null;
}

const MODES: Record<string, [string, string]> = {
  manual: ["Manual", "Asks before it edits a file or runs a command"],
  acceptEdits: ["Accept edits", "Edits files by itself; asks before other commands"],
  plan: ["Plan", "Reads and proposes a plan; changes nothing"],
  auto: ["Auto", "Works by itself; what looks risky is checked first"],
  dontAsk: ["Don't ask", "Refuses, without asking, what was not allowed beforehand"],
  bypassPermissions: ["Bypass permissions", "Does everything without asking"],
};
/** Those a session can be put in from here. The others belong to how it was started: they are shown,
 * and one that leaves them does not come back from here. */
const FROM_HERE = ["manual", "acceptEdits", "plan", "auto"];

/** What can be chosen of what a session offers, and whether the mode it is in would be lost. */
export function modeChoices(mode: { now: string; offered: string[] }): { choices: string[]; oneWay: boolean } {
  const choices = FROM_HERE.filter((one) => mode.offered.includes(one));
  return { choices, oneWay: !FROM_HERE.includes(mode.now) };
}

/** A permission mode in words: its name, and what the session does in it. One not known here keeps
 * the name its program gives it. */
export function modeWords(mode: string): { name: string; about: string } {
  const [name, about] = MODES[mode] ?? [mode, ""];
  return { name, about };
}

/** A change the server heard in the sessions: `resync` asks for the list again; any other carries
 * the session's row as the list gives it, `null` when it is no longer listed. */
export type SessionEvent = { change: string; sid?: string; engine?: string; row?: Record<string, unknown> | null };

/** The list with one event in it: the row put where it was, a new one first, a gone one taken
 * out. `null`: read the list again. The list's own order is kept by whoever draws it. */
export function patched<S extends { sid: string; engine: string }>(rows: S[], event: SessionEvent): S[] | null {
  if (event.change === "resync" || !event.sid) return null;
  const same = (one: S) => one.sid === event.sid && (!event.engine || one.engine === event.engine);
  if (!event.row) return rows.filter((one) => !same(one));
  const row = event.row as unknown as S;
  return rows.some(same) ? rows.map((one) => (same(one) ? row : one)) : [row, ...rows];
}
