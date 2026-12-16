/* What the app keeps on the phone: the server and its token, in the keystore, and nothing else. What
 * was said is kept by the programs that said it. The web build resolves `store.web.ts`. */

import * as SecureStore from "expo-secure-store";

import type { Connection } from "./api";

const CONNECTION = "sessions.connection";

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
