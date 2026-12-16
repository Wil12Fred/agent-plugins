/* What the app keeps on the phone: the server and its token, in the keystore, and whether the lights
 * move. What
 * was said is kept by the programs that said it. The web build resolves `store.web.ts`. */

import * as SecureStore from "expo-secure-store";

import type { Connection } from "./api";

const CONNECTION = "sessions.connection";
const MOVING = "sessions.moving";

export async function readConnection(): Promise<Connection | null> {
  try {
    const raw = await SecureStore.getItemAsync(CONNECTION);
    return raw ? (JSON.parse(raw) as Connection) : null;
  } catch {
    return null;
  }
}

export async function saveConnection(connection: Connection): Promise<void> {
  await SecureStore.setItemAsync(CONNECTION, JSON.stringify(connection));
}

/** Whether the lights of what is at work move: they do until somebody says no. */
export async function readMoving(): Promise<boolean> {
  return (await SecureStore.getItemAsync(MOVING).catch(() => null)) !== "off";
}

export async function saveMoving(on: boolean): Promise<void> {
  await SecureStore.setItemAsync(MOVING, on ? "on" : "off").catch(() => undefined);
}
