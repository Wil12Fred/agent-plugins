/* Voice mode's bar on a screen: the hook with a fake microphone (expo-audio's, mocked) and a fake
 * server; its words are the app's; End gives back the words being checked. */

import { act } from "react";
import { createRoot, type Root, type TestInstance } from "test-renderer";

const mockMic = { level: -70 };
jest.mock("expo-audio", () => ({
  setAudioModeAsync: jest.fn(async () => {}),
  RecordingPresets: { HIGH_QUALITY: {} },
  requestRecordingPermissionsAsync: jest.fn(async () => ({ granted: true })),
  getRecordingPermissionsAsync: jest.fn(async () => ({ granted: true })),
  useAudioRecorder: () => ({ prepareToRecordAsync: async () => {}, record: () => {}, stop: async () => {}, uri: "file:///turn.m4a", getStatus: () => ({ metering: mockMic.level }) }),
  useAudioPlayer: () => ({ play: jest.fn(), pause: jest.fn(), addListener: () => ({ remove: () => {} }) }),
  useAudioPlayerStatus: () => ({ isLoaded: false, didJustFinish: false }),
  createAudioPlayer: () => ({ play: jest.fn(), pause: jest.fn(), replace: jest.fn(), remove: jest.fn(), addListener: () => ({ remove: () => {} }) }),
}));
jest.mock("expo-image", () => ({ Image: () => null }));

import { VOICE_ENGLISH, type VoiceTexts } from "../logic";
import type { VoiceApi } from "../loop";
import { useVoice } from "../use-voice";
import { VoiceBar } from "../VoiceBar";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const TEXTS: VoiceTexts = { ...VOICE_ENGLISH, line: { ...VOICE_ENGLISH.line, listening: "Listening — go on" } };
const api: VoiceApi = {
  hear: jest.fn(async () => ({ text: "Hmm" })),
  parts: jest.fn(async (sentence: string) => [sentence]),
  source: (id: string) => ({ uri: id }),
};
const said: string[] = [];
let ended: string | null = null;

let root: Root;
beforeEach(() => {
  jest.useFakeTimers();
  root = createRoot();
  mockMic.level = -70;
  said.length = 0;
  ended = null;
});
afterEach(async () => {
  await act(async () => root.unmount());
  jest.useRealTimers();
});

const labelled = (label: string) => root.container.queryAll((node: TestInstance) => node.props.accessibilityLabel === label, { matchDeepestOnly: true });
const words = () =>
  root.container
    .queryAll((node: TestInstance) => node.type === "Text")
    .map((node: TestInstance) => node.children.filter((child) => typeof child === "string").join(""))
    .join(" ");
async function press(label: string) {
  let fiber = labelled(label)[0].unstable_fiber;
  while (fiber && typeof fiber.memoizedProps?.onPress !== "function") fiber = fiber.return;
  await act(async () => fiber!.memoizedProps.onPress());
}
async function tick(ms: number) {
  for (let left = ms; left > 0; left -= 100) await act(async () => void jest.advanceTimersByTime(100));
}

it("listens with the app's words, holds a word for checking, and End gives it back", async () => {
  let voice: { loop: { on: () => void } } | null = null;
  function Starting() {
    const one = useVoice({ api, options: { endSilenceMs: 1200 }, texts: TEXTS, send: async () => {}, announce: (text) => said.push(text) });
    voice = one;
    return <VoiceBar voice={one} who="Sam" onEnd={(draft) => (ended = draft)} />;
  }
  await act(async () => root.render(<Starting />));
  await act(async () => voice!.loop.on());
  await tick(100);
  expect(labelled("Voice mode")).toHaveLength(1);
  expect(words()).toContain("Listening — go on");
  expect(said).toEqual(["Listening"]);
  // One word ("Hmm") is always checked.
  await tick(400);
  mockMic.level = -25;
  await tick(1000);
  mockMic.level = -70;
  await tick(1400);
  expect(words()).toContain("Check what you said, then send it");
  expect(labelled("Send what you said")).toHaveLength(1);
  await press("End voice mode and type");
  expect(ended).toBe("Hmm");
});
