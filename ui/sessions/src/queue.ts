/* What was written to a session while it worked, or while the message before it was still on its
 * way: held here, in order, and given to the session one at a time once it is idle. The server takes
 * one message at a time; and a message typed into a terminal at work would be answered after the
 * work anyway, or in the middle of it, which is not what was asked. In memory only, as drafts are.
 *
 * It goes on while the person is on another screen: the runner lives with the app, not the chat. */

import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";

import { sendState, sendToSession, watchSession, type Activity, type Connection, type Extra } from "./api";

export type Queued = {
  id: string;
  text: string;
  /** The ids of files already on the server, and the names they are shown by. */
  files: string[];
  names: string[];
  extra: Omit<Extra, "files">;
  /** "waiting": in line; "sending": being given now; "failed": not taken, and why. */
  state: "waiting" | "sending" | "failed";
  /** To be given into the work under way, not after it: "Send now". */
  now?: boolean;
  why?: string;
};

type Line = { items: Queued[]; paused: boolean };

const lines = new Map<string, Line>();
const heard = new Set<() => void>();
/** Sessions whose screen is giving them a message itself, and waits for its answer. */
const busyHere = new Set<string>();
/** When the screen last let go of one: the session may not say at once that it works on it. */
const letGo = new Map<string, number>();
let version = 0;
let made = 0;

function changed(): void {
  version += 1;
  for (const one of heard) one();
}

function lineOf(sid: string): Line {
  return lines.get(sid) ?? { items: [], paused: false };
}

function put(sid: string, line: Line): void {
  if (line.items.length) lines.set(sid, line);
  else lines.delete(sid);
  changed();
}

export function queuedOf(sid: string): Queued[] {
  return lineOf(sid).items;
}

export function pausedOf(sid: string): boolean {
  return lineOf(sid).paused && lineOf(sid).items.length > 0;
}

export function enqueue(sid: string, item: Omit<Queued, "id" | "state">): void {
  const line = lineOf(sid);
  put(sid, { ...line, items: [...line.items, { ...item, id: `q${++made}`, state: "waiting" }] });
}

/** Taken out of the line, to be written again or dropped; what it was is given back. */
export function unqueue(sid: string, id: string): Queued | undefined {
  const line = lineOf(sid);
  const found = line.items.find((one) => one.id === id);
  if (!found || found.state === "sending") return undefined;
  put(sid, { ...line, items: line.items.filter((one) => one.id !== id) });
  return found;
}

/** First in line, and the line goes on: "send now" once the work is stopped, or a retry. */
export function first(sid: string, id: string): void {
  const line = lineOf(sid);
  const found = line.items.find((one) => one.id === id);
  if (!found || found.state === "sending") return;
  const again = { ...found, state: "waiting" as const, why: undefined };
  put(sid, { paused: false, items: [again, ...line.items.filter((one) => one.id !== id)] });
}

/** First in line and given into the work under way, which goes on: Claude Code takes it at its next
 * step, Codex into the turn (both measured on 2026-12-24, typed with Enter while at work). */
export function intoWork(sid: string, id: string): void {
  const line = lineOf(sid);
  const found = line.items.find((one) => one.id === id);
  if (!found || found.state === "sending") return;
  const again = { ...found, state: "waiting" as const, why: undefined, now: true };
  put(sid, { paused: false, items: [again, ...line.items.filter((one) => one.id !== id)] });
}
/** Stopped by hand: whoever stopped it may want to think again, so nothing more goes by itself. */
export function pause(sid: string, paused: boolean): void {
  const line = lineOf(sid);
  if (line.items.length) put(sid, { ...line, paused });
}

function mark(sid: string, id: string, state: Queued["state"], why?: string): void {
  const line = lineOf(sid);
  put(sid, { ...line, items: line.items.map((one) => (one.id === id ? { ...one, state, why } : one)) });
}

/** Another server's sessions are others. */
export function forgetQueues(): void {
  lines.clear();
  changed();
}

/** The screen gives a message itself while this is true: the line waits for it. */
export function holdFor(sid: string, held: boolean): void {
  if (held) busyHere.add(sid);
  else if (busyHere.delete(sid)) letGo.set(sid, Date.now());
  changed();
}

/** What may be given now, if anything: the first in line, when nothing else is on its way, the line
 * is not paused nor stuck on one that failed, the session is known to be idle, and nothing it asks
 * is open on its screen (`asking`). */
export function nextToSend(line: Line, running: boolean | undefined, heldHere: boolean, asking = false): Queued | null {
  const head = line.items[0];
  // A prompt on its screen (a permission, a question) would take the message as its answer.
  if (!head || line.paused || heldHere || asking) return null;
  if (running !== false && !(head.now && running === true)) return null;
  return head.state === "waiting" ? head : null;
}

/** How a card in the list says it: "2 queued", "1 not sent", or nothing. */
export function queueLine(sid: string): { text: string; failed: boolean } | null {
  const items = queuedOf(sid);
  if (!items.length) return null;
  const failed = items.filter((one) => one.state === "failed").length;
  return failed ? { text: `${failed} not sent`, failed: true } : { text: `${items.length} queued`, failed: false };
}

export function useQueue(sid: string): { items: Queued[]; paused: boolean } {
  useSyncExternalStore(subscribe, () => version);
  return { items: queuedOf(sid), paused: pausedOf(sid) };
}

/** Changes whenever any line does: for the list. */
export function useQueuesVersion(): number {
  return useSyncExternalStore(subscribe, () => version);
}

function subscribe(listener: () => void): () => void {
  heard.add(listener);
  return () => heard.delete(listener);
}

/** After a message is taken, the session may not say at once that it works: a little patience
 * keeps the next from being typed into it meanwhile. */
const SETTLE_MS = 6000;
const LOOK_MS = 3000;

/** Gives each session its line, while the app is open. One watch for each session that has one. */
export function useQueueRunner(connection: Connection | null): void {
  const watching = useRef(new Map<string, { stop: () => void; activity: Activity | null; sending: boolean; quietUntil: number }>());
  const version = useQueuesVersion();

  const tick = useCallback(
    async (sid: string) => {
      const one = watching.current.get(sid);
      if (!connection || !one || one.sending || Date.now() < Math.max(one.quietUntil, (letGo.get(sid) ?? 0) + SETTLE_MS)) return;
      const next = nextToSend(lineOf(sid), one.activity?.running, busyHere.has(sid), Boolean(one.activity?.needs?.open));
      if (!next) return;
      one.sending = true;
      mark(sid, next.id, "sending");
      try {
        // Something else may be on its way to it, from another phone: it waits its turn.
        if ((await sendState(connection, sid)).state === "sending") {
          mark(sid, next.id, "waiting");
          return;
        }
        await sendToSession(connection, sid, next.text, { ...next.extra, ...(next.files.length ? { files: next.files } : {}) });
        for (;;) {
          await new Promise((resolve) => setTimeout(resolve, LOOK_MS));
          const state = await sendState(connection, sid);
          if (state.state === "sending") continue;
          if (state.state === "failed") mark(sid, next.id, "failed", state.result || "it was not taken");
          else dropSent(sid, next.id);
          break;
        }
      } catch (error) {
        mark(sid, next.id, "failed", (error as { message?: string }).message || "the server did not answer");
      } finally {
        one.sending = false;
        one.quietUntil = Date.now() + SETTLE_MS;
      }
    },
    [connection],
  );

  useEffect(() => {
    const now = watching.current;
    const wanted = new Set(connection ? [...lines.keys()] : []);
    for (const [sid, one] of now) {
      if (!wanted.has(sid) && !one.sending) {
        one.stop();
        now.delete(sid);
      }
    }
    for (const sid of wanted) {
      if (now.has(sid) || !connection) continue;
      const one = { stop: () => {}, activity: null as Activity | null, sending: false, quietUntil: 0 };
      now.set(sid, one);
      one.stop = watchSession(connection, sid, (activity) => {
        one.activity = activity;
        void tick(sid);
      });
    }
    for (const sid of wanted) void tick(sid);
  }, [connection, version, tick]);

  useEffect(() => {
    const timer = setInterval(() => {
      for (const sid of watching.current.keys()) void tick(sid);
    }, LOOK_MS);
    const now = watching.current;
    return () => {
      clearInterval(timer);
      for (const one of now.values()) one.stop();
      now.clear();
    };
  }, [tick]);
}

/** Taken by the session: out of the line, whatever state it was marked in. */
function dropSent(sid: string, id: string): void {
  const line = lineOf(sid);
  put(sid, { ...line, items: line.items.filter((one) => one.id !== id) });
}
