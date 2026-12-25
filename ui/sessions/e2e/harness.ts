/* The e2e harness: a scripted channel, the real sessions-api, and the exported
 * web build served statically. Opt-in (`make ui-e2e`). The token is made per run. */

import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { createServer as createNetServer } from "node:net";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";

export const APP = resolve(__dirname, "..");
const API_SRC = resolve(APP, "..", "..", "apps", "sessions-api", "src");
const PYTHON = process.env.PYTHON || "python3";

const FAKE = join(APP, "..", "..", "apps", "sessions-api", "tests", "fake_agent_sessions.py");
const callsPath = () => join(process.env.E2E_WORKDIR || tmpdir(), "sessions-e2e-commands.jsonl");
/** What the scripted channel was told, for the scripted session manager to list and read. */
const chatsPath = () => join(process.env.E2E_WORKDIR || tmpdir(), "sessions-e2e-chats.json");
/** The commands the session manager was given, newest last. */
export const commands = (): string[][] => readFileSync(callsPath(), "utf-8").trim().split("\n").map((line) => JSON.parse(line) as string[]);

export type State = { web: string; api: string; channel: string; token: string };

const statePath = () => join(process.env.E2E_WORKDIR || tmpdir(), "sessions-e2e-state.json");
export const readState = (): State => JSON.parse(readFileSync(statePath(), "utf-8")) as State;

async function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const probe = createNetServer();
    probe.once("error", fail);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => done(typeof address === "object" && address ? address.port : 0));
    });
  });
}

async function waitFor(url: string): Promise<void> {
  for (let tries = 0; tries < 100; tries += 1) {
    try {
      if ((await fetch(url)).status < 500) return;
    } catch {
      /* not up yet */
    }
    await new Promise((done) => setTimeout(done, 100));
  }
  throw new Error(`${url} never answered`);
}

const TYPES: Record<string, string> = { ".html": "text/html", ".js": "text/javascript", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".css": "text/css", ".ttf": "font/ttf" };

let children: ChildProcess[] = [];
let web: Server | null = null;

export async function start(): Promise<void> {
  writeFileSync(callsPath(), "");
  writeFileSync(chatsPath(), "{}");
  if (!existsSync(join(APP, "dist", "index.html")) || process.env.E2E_REBUILD) {
    const built = spawnSync(join(APP, "node_modules", ".bin", "expo"), ["export", "--platform", "web"], { cwd: APP, stdio: "inherit" });
    if (built.status !== 0) throw new Error("expo export failed");
  }
  const [channelPort, apiPort, webPort] = [await freePort(), await freePort(), await freePort()];
  const token = randomBytes(18).toString("base64url");
  const channel = `http://127.0.0.1:${channelPort}`;
  const api = `http://127.0.0.1:${apiPort}`;
  children.push(spawn(PYTHON, [join(__dirname, "fake_channel.py"), String(channelPort)], { stdio: "inherit", env: { ...process.env, FAKE_CHATS: chatsPath() } }));
  children.push(
    spawn(PYTHON, ["-m", "sessions_api.server", "--port", String(apiPort)], {
      cwd: API_SRC,
      stdio: ["ignore", "ignore", "ignore"],
      env: { ...process.env, PYTHONPATH: join(APP, "..", "..", "apps", "chat-files", "src"), FAKE_CHATS: chatsPath(), SESSIONS_API_TOKEN: token, SESSIONS_API_CHANNEL_URL: channel, SESSIONS_API_CHANNEL_KEY: "e2e-channel-key", FAKE_AGENT_SESSIONS_LIST_DELAY: "1.5", FAKE_AGENT_SESSIONS_STEP_DELAY: "3", FAKE_AGENT_SESSIONS_FORMATTED: "1", SESSIONS_API_FILES: join(process.env.E2E_WORKDIR || tmpdir(), "sessions-e2e-files"), SESSIONS_API_TRANSCRIBE_COMMAND: `${PYTHON} ${FAKE} transcribe`, SESSIONS_API_CONNECTORS_COMMAND: `${PYTHON} ${FAKE} connectors`, SESSIONS_API_SPEECH_COMMAND: `${PYTHON} ${FAKE} speak`, SESSIONS_API_LIMITS_COMMAND: `${PYTHON} ${FAKE} limits`, FAKE_AGENT_SESSIONS_CALLS: callsPath(), SESSIONS_API_SESSIONS_COMMAND: `${PYTHON} ${FAKE}` },
    }),
  );
  web = createServer((request, response) => {
    const path = decodeURIComponent((request.url || "/").split("?")[0]);
    let file = join(APP, "dist", path);
    if (!file.startsWith(join(APP, "dist")) || !existsSync(file) || path.endsWith("/")) file = join(APP, "dist", "index.html");
    response.writeHead(200, { "Content-Type": TYPES[extname(file)] || "application/octet-stream" });
    response.end(readFileSync(file));
  });
  await new Promise<void>((done) => web!.listen(webPort, "127.0.0.1", done));
  await waitFor(`${channel}/_calls`);
  await waitFor(`${api}/health`);
  writeFileSync(statePath(), JSON.stringify({ web: `http://127.0.0.1:${webPort}`, api, channel, token } satisfies State));
}

export async function stop(): Promise<void> {
  for (const child of children) child.kill();
  children = [];
  await new Promise<void>((done) => (web ? web.close(() => done()) : done()));
}

export async function calls(): Promise<Array<{ method: string; path: string; body?: Record<string, unknown> }>> {
  return (await fetch(`${readState().channel}/_calls`)).json();
}
