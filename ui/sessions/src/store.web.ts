/* The web build's copy of `store.ts`: the browser's localStorage. */

import type { Connection } from "./api";

const CONNECTION = "sessions.connection";

function read<T>(key: string): T | null {
  try {
    const raw = globalThis.localStorage?.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export async function readConnection(): Promise<Connection | null> {
  return read<Connection>(CONNECTION);
}

export async function saveConnection(connection: Connection): Promise<void> {
  globalThis.localStorage?.setItem(CONNECTION, JSON.stringify(connection));
}
