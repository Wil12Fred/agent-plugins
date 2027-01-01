/* Talking to packages/sessions-api. Streaming uses XMLHttpRequest progress events, which
 * the web and React Native both have (fetch has no readable body on React Native). */

import { uploadFile, type FileDoor } from "chat-ui/src/upload";
import { openStream, SseDecoder, type XhrLike } from "chat-ui/src/stream";
import type { VoiceApi } from "chat-ui/src/voice";

import { type PlanLimit } from "./limits";
import { withStops, type Model, type SessionEvent } from "./logic";

export type Connection = { base: string; token: string };
export type ApiError = { code: string; message: string };

const TIMEOUT_MS = 8000;
/** Starting an open machine session may cross a slow local Wi-Fi/mDNS hop. */
const SEND_TIMEOUT_MS = 30_000;
/** The machine's sessions are read from their transcripts: the server gives up at 60 s. */
const MACHINE_TIMEOUT_MS = 70_000;
/** Typed into the session and read back: the server gives up at 90 s. */
const ANSWER_TIMEOUT_MS = 100_000;
/** No byte for this long, pings included, means the answer is lost. */
const IDLE_MS = 180_000;

export function normalizeBase(typed: string): string {
  const trimmed = typed.trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  return /^[a-z]+:\/\//i.test(trimmed) ? trimmed : `http://${trimmed}`;
}

function headers(connection: Connection): Record<string, string> {
  return { Authorization: `Bearer ${connection.token}`, "Content-Type": "application/json" };
}

function errorOf(status: number, payload: unknown): ApiError {
  if (status === 401) return { code: "unauthorized", message: "The token is wrong." };
  const said = (payload as { error?: { code?: string; message?: string } } | null)?.error;
  if (said?.message) return { code: said.code || `http_${status}`, message: said.message };
  return { code: `http_${status}`, message: `The server answered ${status}.` };
}

async function call<T>(connection: Connection, method: string, path: string, timeoutMs = TIMEOUT_MS, body?: unknown): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let answer: Response;
  try {
    answer = await fetch(connection.base + path, { method, headers: headers(connection), body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal });
  } catch {
    throw { code: "network", message: `Could not reach ${connection.base}.` } satisfies ApiError;
  } finally {
    clearTimeout(timer);
  }
  let payload: unknown = null;
  try {
    payload = await answer.json();
  } catch {
    /* not JSON */
  }
  if (!answer.ok) throw errorOf(answer.status, payload);
  return payload as T;
}

export function listModels(connection: Connection): Promise<{ models: Model[]; default: string }> {
  return call(connection, "GET", "/v1/models");
}

/** The parts an answer is read aloud in; each is heard from {@link spokenSource}. A cold voice
 * takes some seconds to start, so the first is asked as soon as these are known. */
export function speechParts(connection: Connection, text: string): Promise<{ parts: { id: string; text: string; lang: string }[] }> {
  return call(connection, "POST", "/v1/speech", TIMEOUT_MS, { text });
}

/** Where a part's sound is, with what lets the player in. */
export function spokenSource(connection: Connection, id: string): { uri: string; headers: Record<string, string> } {
  return { uri: `${connection.base}/v1/speech/${id}`, headers: { Authorization: `Bearer ${connection.token}` } };
}

/** How a spoken turn may take, from the phone to its words. */
const HEAR_TIMEOUT_MS = 120_000;

/** Voice mode's calls: a turn heard by the server's transcriber (`POST /v1/hear`, nothing of it
 * kept), and an answer read aloud by the server's voice, part by part. */
export function voiceApiOf(connection: Connection, make: () => XMLHttpRequest = () => new XMLHttpRequest()): VoiceApi {
  return {
    hear: (clip) =>
      new Promise((resolve, reject) => {
        const one = make();
        one.onload = () => {
          let payload: unknown = null;
          try {
            payload = JSON.parse(one.responseText || "null");
          } catch {
            /* not JSON */
          }
          const text = (payload as { text?: unknown } | null)?.text;
          if (one.status !== 200) return reject(errorOf(one.status, payload));
          // Silence is no failure: the loop listens again.
          if (typeof text !== "string" || !text.trim()) return reject({ code: "nothing_heard", message: "Nothing was heard." });
          resolve({ text: text.trim() });
        };
        one.onerror = () => reject({ code: "offline", message: "The server was not reached." });
        one.ontimeout = () => reject({ code: "timeout", message: "Hearing it took too long." });
        one.open("POST", `${connection.base}/v1/hear`);
        one.timeout = HEAR_TIMEOUT_MS;
        one.setRequestHeader("Authorization", `Bearer ${connection.token}`);
        one.setRequestHeader("Content-Type", clip.type || "audio/mp4");
        // A phone's file goes by its address, never read into memory here.
        one.send(clip.body ?? ({ uri: clip.uri, name: "turn", type: clip.type } as unknown as Blob));
      }),
    parts: async (sentence) => (await speechParts(connection, sentence)).parts.map((part) => part.id),
    source: (id) => spokenSource(connection, id),
  };
}

/** How much of each plan limit is used, as last read on the server, and the server's clock. */
/** The server asks Claude Code, which takes some 4 s and may take 30 when the machine is busy. */
const LIMITS_TIMEOUT_MS = 40_000;

export function planLimits(connection: Connection): Promise<{ limits: PlanLimit[]; now: number }> {
  return call(connection, "GET", "/v1/limits", LIMITS_TIMEOUT_MS);
}

export function forgetChat(connection: Connection, key: string): Promise<unknown> {
  return call(connection, "DELETE", `/v1/chats/${encodeURIComponent(key)}`);
}

/** A session on the machine: Claude Code or Codex, whoever started it. */
export type MachineSession = {
  engine: string;
  sid: string;
  short: string;
  name: string | null;
  status: string;
  title: string | null;
  project: string | null;
  model: string | null;
  /** How hard it thought in its last answer, when its program says. */
  effort?: string | null;
  /** What the model holds after its last answer, and the most it can; null: not known. */
  context_tokens?: number | null;
  context_window?: number | null;
  updated_at: number | null;
  parent: string | null;
  /** The sessions it opened, as the app nests them; an opener-unknown child is kept in the complete list. */
  opened?: MachineSession[];
  /** It runs in a terminal on the server. */
  open?: boolean;
  /** What the session manager lets be done to it; absent: an older one, which does not say. */
  can?: string[];
  /** The application it works for, as its worker declares; empty: started on the server by hand. */
  app?: string | null;
  /** What it needs of a person; null: nothing that is known; absent: its program cannot tell. */
  needs?: Needs | null;
  /** It is a chat that only talks: where it is written to, and what answers. */
  chat?: { key: string; model: string } | null;
  /** The last step of a busy one, in a few words. */
  doing?: string | null;
  /** Its subagents and background commands that go on; null or absent: none, or not known. */
  running?: { agents: number; commands: number } | null;
};
/** A session waits for a person. `open`: what it asks is on its screen, and a message would answer
 * that; not so when it only ended its turn asking. `text` is often empty: then it is seen there. */
export type Needs = { kind: string; text: string; since: number | null; open: boolean; /** The questions it asks, when they can be answered from here. */ form?: Form | null; /** The call it asks permission for, when that can be answered from here. */ permission?: Permission | null };
/** `id`: the call's; an answer for another one is refused. `text`: what it would do, in a line. */
export type Permission = { id: string; tool: string; text: string };
/** `other: false`: a menu the program draws itself, read off its screen, which brings its own rows and
 * takes no words of one's own. */
export type FormQuestion = { header?: string; question: string; multi: boolean; options: { label: string; description?: string }[]; other?: boolean };
/** `id`: an answer to another one is refused. */
export type Form = { id: string; questions: FormQuestion[] };
/** One for each question, in order: the options chosen, by their place, and one's own words. */
export type FormAnswer = { choices: number[]; text: string };
/** One thing a session did in its newest turn: a tool it ran, or words it said. */
export type Step = { kind: "tool" | "text"; name?: string; text: string; state: "running" | "done" | "failed" | "stopped"; at?: string };
export type Activity = { running: boolean; since: string; steps: Step[]; held?: Held; needs?: Needs | null; mode?: Mode | null };
/** What an open session may do without asking, and what it can be put in; absent: it cannot tell. */
export type Mode = { now: string; offered: string[]; /** Why it cannot be changed from here, when nothing is offered. */ why?: string };
/** The same as the list says, but as it is now. */
export type Held = { model?: string; effort?: string; tokens: number | null; window: number | null };
/** `agent`: another session's words, written to this one, by who `from` says; `notice`: something that
 * happened to one. */
/** `images`: pictures the person's message carried, sent from somewhere else (a terminal, the web). */
export type Said = { role: string; content: string; at?: string; from?: string; images?: number; interrupted?: boolean; files?: string[] };

export function listMachineSessions(connection: Connection, archived = false): Promise<{ sessions: MachineSession[] }> {
  return call(connection, "GET", archived ? "/v1/sessions?archived=1" : "/v1/sessions", MACHINE_TIMEOUT_MS);
}

export type SendState = { state: "none" | "sending" | "done" | "failed"; result: string; seconds?: number };

/** Start a message to a machine session: typed into it when it is open, resumed when not. */
export function sendToSession(connection: Connection, sid: string, text: string, extra: Extra = {}): Promise<SendState> {
  return call(connection, "POST", `/v1/sessions/${encodeURIComponent(sid)}/messages`, SEND_TIMEOUT_MS, { text, ...extra });
}

/** What may go with a message: the ids of files already sent, and the model to go on with. */
export type Extra = { files?: string[]; model?: string; effort?: string };

/** Another model or effort for an open session, typed into it. `open` false: it is closed and
 * nothing changed; they go with its next message. */
export function switchSession(connection: Connection, sid: string, to: { model?: string; effort?: string }): Promise<{ open: boolean; result: string }> {
  return call(connection, "PUT", `/v1/sessions/${encodeURIComponent(sid)}/model`, MACHINE_TIMEOUT_MS, to);
}

/** Where a file goes before its message does, and how it is taken back. */
export const filesOf = (connection: Connection): FileDoor => ({
  upload: (file) =>
    uploadFile(`${connection.base}/v1/files?name=${encodeURIComponent(file.name)}`, { Authorization: `Bearer ${connection.token}` }, file, (status, payload) => errorOf(status, payload).message),
  drop: (id) => dropFile(connection, id),
});

function dropFile(connection: Connection, id: string): Promise<unknown> {
  return call(connection, "DELETE", `/v1/files/${encodeURIComponent(id)}`);
}

/** Something a session can be asked for by name; `call` is what is written to ask for it. */
export type Skill = { name: string; description: string; call: string };

const place = (engine: string, cwd: string) => `engine=${encodeURIComponent(engine)}&cwd=${encodeURIComponent(cwd)}`;

export function listSkills(connection: Connection, engine: string, cwd: string): Promise<{ skills: Skill[] }> {
  return call(connection, "GET", `/v1/skills?${place(engine, cwd)}`, MACHINE_TIMEOUT_MS);
}

// chat-ui's, as its model panel takes it (2027-01-01).
export type { ModelChoice } from "chat-ui";
import type { ModelChoice } from "chat-ui";
/** What a session in a folder can run on, and what it gets when nobody chooses ("": its program
 * does not say). */
export type SessionModels = { default: string; default_effort?: string; models: ModelChoice[] };

export function sessionModels(connection: Connection, engine: string, cwd: string): Promise<SessionModels> {
  return call(connection, "GET", `/v1/session-models?${place(engine, cwd)}`, MACHINE_TIMEOUT_MS);
}

/** A service of the person's account, and whether sessions in a folder load it. */
export type Connector = { name: string; url: string; on: boolean; status: string; switchable: boolean };
/** The server asks each service whether it answers. */
const CONNECTORS_TIMEOUT_MS = 100_000;

export function listConnectors(connection: Connection, engine: string, cwd: string): Promise<{ connectors: Connector[] }> {
  return call(connection, "GET", `/v1/connectors?${place(engine, cwd)}`, CONNECTORS_TIMEOUT_MS);
}

export function switchConnector(connection: Connection, engine: string, cwd: string, url: string, on: boolean): Promise<unknown> {
  return call(connection, "PUT", `/v1/connectors?${place(engine, cwd)}`, CONNECTORS_TIMEOUT_MS, { url, on });
}

/** A folder Claude Code or Codex was told to trust: where a session may be started. */
export type Folder = { path: string; engines: string[] };

export function listFolders(connection: Connection): Promise<{ folders: Folder[] }> {
  return call(connection, "GET", "/v1/folders", MACHINE_TIMEOUT_MS);
}

export function startSession(connection: Connection, body: { engine: string; cwd: string; text: string } & Extra): Promise<{ id: string }> {
  return call(connection, "POST", "/v1/sessions", MACHINE_TIMEOUT_MS, body);
}

export function startState(connection: Connection, id: string): Promise<SendState & { sid?: string }> {
  return call(connection, "GET", `/v1/starts/${encodeURIComponent(id)}`);
}

/** Name a machine session, in Claude Code or Codex too. */
export function renameSession(connection: Connection, sid: string, name: string): Promise<{ name: string; result: string }> {
  return call(connection, "PUT", `/v1/sessions/${encodeURIComponent(sid)}/name`, MACHINE_TIMEOUT_MS, { name });
}

/** How the last message to a machine session went. */
export function sendState(connection: Connection, sid: string): Promise<SendState> {
  return call(connection, "GET", `/v1/sessions/${encodeURIComponent(sid)}/messages`);
}

export type SessionAction = "close" | "open" | "archive" | "unarchive" | "compact" | "delete";
/** The server allows a compaction 300 s: the model rewrites the whole conversation. */
const COMPACT_TIMEOUT_MS = 310_000;

/** One action on a machine session; the answer is the session manager's own words. */
export function actOn(connection: Connection, sid: string, action: SessionAction | "stop", close = false): Promise<{ result: string }> {
  const id = encodeURIComponent(sid);
  const first = close ? "?close=1" : "";
  return action === "delete"
    ? call(connection, "DELETE", `/v1/sessions/${id}${first}`, MACHINE_TIMEOUT_MS)
    : call(connection, "POST", `/v1/sessions/${id}/${action}${first}`, action === "compact" ? COMPACT_TIMEOUT_MS : MACHINE_TIMEOUT_MS);
}

/** Answer the form a session has open; refused, with why, when it is no longer that one. */
export function answerForm(connection: Connection, sid: string, id: string, answers: FormAnswer[]): Promise<{ result: string }> {
  return call(connection, "POST", `/v1/sessions/${encodeURIComponent(sid)}/answer`, ANSWER_TIMEOUT_MS, { id, answers });
}

/** Allow, this once, or refuse what an open session asks permission for. */
export function answerPermission(connection: Connection, sid: string, id: string, allow: boolean): Promise<{ allowed: boolean; result: string }> {
  return call(connection, "POST", `/v1/sessions/${encodeURIComponent(sid)}/permission`, ANSWER_TIMEOUT_MS, { id, allow });
}

/** Put an open session in another permission mode: the answer says the one it is in now. */
export function changeMode(connection: Connection, sid: string, mode: string): Promise<{ mode: string; result: string }> {
  return call(connection, "POST", `/v1/sessions/${encodeURIComponent(sid)}/mode`, MACHINE_TIMEOUT_MS, { mode });
}

/** Something that runs inside a session: a subagent, or a command left in the background. */
export type Inside = { id: string; kind: "agent" | "command"; name: string; about: string; state: Step["state"]; at: number };
/** One of them as it is now: what a subagent did, or the end of what a command printed. */
export type Looked = Inside & { steps?: Step[]; output?: string };

export function listInside(connection: Connection, sid: string): Promise<{ inside: Inside[] }> {
  return call(connection, "GET", `/v1/sessions/${encodeURIComponent(sid)}/inside`, MACHINE_TIMEOUT_MS);
}

export function lookInside(connection: Connection, sid: string, id: string): Promise<Looked> {
  return call(connection, "GET", `/v1/sessions/${encodeURIComponent(sid)}/inside/${encodeURIComponent(id)}`, MACHINE_TIMEOUT_MS);
}

/** What a session said, each stop drawn on what it stopped rather than as a message (`withStops`). */
export async function machineHistory(connection: Connection, sid: string): Promise<{ engine: string; sid: string; messages: Said[] }> {
  const history = await call<{ engine: string; sid: string; messages: Said[] }>(connection, "GET", `/v1/sessions/${encodeURIComponent(sid)}/history`, MACHINE_TIMEOUT_MS);
  return { ...history, messages: withStops(history.messages) };
}

/** The stream so far is kept whole by XMLHttpRequest: past this, start a new one. */
const WATCH_BYTES = 1_000_000;
const WATCH_AGAIN_MS = 3000;
/** The server pings every 10 s: this long without a byte, the connection is gone. */
const WATCH_IDLE_MS = 30_000;

/** Follow what a machine session is doing until the returned function is called; a broken
 * connection is made again. */
export function watchSession(connection: Connection, sid: string, onActivity: (activity: Activity) => void): () => void {
  return follow(connection, `/v1/sessions/${encodeURIComponent(sid)}/activity`, "activity", (data) => onActivity(data as Activity));
}

/** Follow every session as the server hears it change, until the returned function is called.
 * `onLive` says whether the stream is up: while it is not, the list is looked at by itself. */
export function watchSessions(connection: Connection, onEvent: (event: SessionEvent) => void, onLive: (live: boolean) => void = () => {}): () => void {
  return follow(connection, "/v1/sessions/events", "session", (data) => onEvent(data as SessionEvent), onLive);
}

/** One stream of Server-Sent Events, made again when it breaks; a new one gets what it missed when
 * the server still has it (`Last-Event-ID`). */
function follow(connection: Connection, path: string, name: string, onData: (data: unknown) => void, onLive: (live: boolean) => void = () => {}): () => void {
  let stopped = false;
  let xhr: XMLHttpRequest | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let last = "";
  const open = () => {
    if (stopped) return;
    const request = new XMLHttpRequest();
    xhr = request;
    const decoder = new SseDecoder();
    let seen = 0;
    let ended = false;
    const again = (wait: number) => {
      if (ended) return;
      ended = true;
      clearTimeout(timer);
      request.abort();
      if (wait) onLive(false);
      if (!stopped) timer = setTimeout(open, wait);
    };
    const touch = () => {
      clearTimeout(timer);
      timer = setTimeout(() => again(0), WATCH_IDLE_MS);
    };
    request.onprogress = () => {
      if (ended || stopped || request.status !== 200) return;
      touch();
      onLive(true);
      const all = request.responseText || "";
      const frames = decoder.push(all.slice(seen));
      seen = all.length;
      for (const frame of frames) {
        if (frame.id) last = frame.id;
        if (frame.event !== name) continue;
        try {
          onData(JSON.parse(frame.data));
        } catch {
          /* not JSON: the next change says it all again */
        }
      }
      if (seen > WATCH_BYTES) again(0);
    };
    request.onload = () => again(WATCH_AGAIN_MS);
    request.onerror = () => again(WATCH_AGAIN_MS);
    request.open("GET", `${connection.base}${path}`);
    for (const [key, value] of Object.entries(headers(connection))) request.setRequestHeader(key, value);
    request.setRequestHeader("Accept", "text/event-stream");
    if (last) request.setRequestHeader("Last-Event-ID", last);
    touch();
    request.send();
  };
  open();
  return () => {
    stopped = true;
    clearTimeout(timer);
    xhr?.abort();
  };
}

export type Listener = { onStage?: (stage: string) => void; onPartial?: (partial: unknown) => void };
/** The tokens the model holds after an answer, and the most it can. */
export type Used = { tokens: number | null; window: number | null };
export type Outcome = { ok: true; output: unknown; text: string; used?: Used; /** The session it is kept as on the server. */ sid?: string } | { ok: false; error: ApiError };

/** One message. Resolves once: with the answer, or with what went wrong. */
export function send(
  connection: Connection,
  key: string,
  body: { text: string; model: string; files?: string[] },
  listener: Listener = {},
): { result: Promise<Outcome>; abort: () => void } {
  let abort = () => {};
  let used: Used | undefined;
  let sid = "";
  const result = new Promise<Outcome>((resolve) => {
    const fail = (code: string, message: string) => resolve({ ok: false, error: { code, message } });
    const stream = openStream(
      new XMLHttpRequest() as unknown as XhrLike,
      { url: `${connection.base}/v1/chats/${encodeURIComponent(key)}/messages`, headers: headers(connection), body: JSON.stringify(body), idleMs: IDLE_MS },
      (frame) => {
        let data: Record<string, unknown>;
        try {
          data = JSON.parse(frame.data);
        } catch {
          return;
        }
        if (frame.event === "start") sid = String(data.session_id || "");
        else if (frame.event === "status") listener.onStage?.(String(data.stage || ""));
        else if (frame.event === "json.delta") listener.onPartial?.(data.partial);
        else if (frame.event === "usage") {
          const count = (value: unknown) => (typeof value === "number" && value > 0 ? value : null);
          used = { tokens: count(data.context_tokens), window: count(data.context_window) };
        } else if (frame.event === "done" || frame.event === "error") {
          stream.stop();
          if (frame.event === "done") resolve({ ok: true, output: data.output, text: String(data.text || ""), used, sid });
          else fail(String(data.code || "error"), String(data.message || "The answer failed."));
        }
      },
      (end) => {
        if (end.why === "answered") {
          let payload: unknown = null;
          try {
            payload = JSON.parse(end.body || "null");
          } catch {
            /* not JSON */
          }
          const error = errorOf(end.status, payload);
          return fail(error.code, error.message);
        }
        if (end.why === "silent") return fail("timeout", "No answer for three minutes.");
        if (end.why === "aborted") return fail("aborted", "Stopped.");
        if (end.why === "network") return fail("network", `Could not reach ${connection.base}.`);
        fail("stream_incomplete", "The answer stopped before it finished.");
      },
    );
    abort = stream.abort;
  });
  return { result, abort: () => abort() };
}
