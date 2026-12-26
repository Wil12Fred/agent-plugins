/* Browser e2e for the sessions app's web build. Opt-in: `make ui-e2e`. */

import { writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { defineConfig } from "@playwright/test";

/** What the fake microphone hears, from the moment it opens: quiet, a spoken-loud tone, then quiet
 * long enough to end a turn. Voice mode measures its floor in the quiet, hears the tone as speech
 * and the quiet after it as the end of the turn; a voice note takes it as any recording. */
function fakeVoice(path: string): string {
  const rate = 16_000;
  const parts: [number, number][] = [[0.8, 0], [1.2, 0.3], [6, 0]];
  const total = parts.reduce((sum, [seconds]) => sum + Math.round(seconds * rate), 0);
  const data = Buffer.alloc(44 + total * 2);
  data.write("RIFF", 0);
  data.writeUInt32LE(36 + total * 2, 4);
  data.write("WAVEfmt ", 8);
  data.writeUInt32LE(16, 16);
  data.writeUInt16LE(1, 20);
  data.writeUInt16LE(1, 22);
  data.writeUInt32LE(rate, 24);
  data.writeUInt32LE(rate * 2, 28);
  data.writeUInt16LE(2, 32);
  data.writeUInt16LE(16, 34);
  data.write("data", 36);
  data.writeUInt32LE(total * 2, 40);
  let at = 0;
  for (const [seconds, loud] of parts) {
    for (let i = 0; i < Math.round(seconds * rate); i++, at++) {
      // A whisper of noise in the quiet: a real room is never digital silence.
      const sample = loud ? loud * Math.sin((2 * Math.PI * 440 * at) / rate) : (Math.random() - 0.5) * 0.001;
      data.writeInt16LE(Math.round(sample * 32767), 44 + at * 2);
    }
  }
  writeFileSync(path, data);
  return path;
}

const VOICE = fakeVoice(join(process.env.E2E_WORKDIR || tmpdir(), "sessions-e2e-voice.wav"));

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  workers: 1,
  fullyParallel: false,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  outputDir: process.env.E2E_ARTIFACTS || "test-results",
  use: {
    browserName: "chromium",
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    // A microphone that says one turn each time it opens, allowed without asking.
    launchOptions: { args: ["--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--use-file-for-fake-audio-capture=${VOICE}%noloop`] },
    trace: "retain-on-failure",
  },
});
