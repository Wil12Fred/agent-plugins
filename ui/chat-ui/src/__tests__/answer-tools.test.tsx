/* Copy and Play under an answer, with the optional words, names and statuses an app may ask for
 * (StudyTutor's STUDY-0228 review): without them the row is what it was. */

import { act } from "react";
import { StyleSheet } from "react-native";
import { createRoot, type Root, type TestInstance } from "test-renderer";

jest.mock("expo-clipboard", () => ({ setStringAsync: jest.fn(async () => true) }));
jest.mock("expo-audio", () => ({
  setAudioModeAsync: jest.fn(async () => {}),
  useAudioPlayer: () => ({ play: jest.fn(), pause: jest.fn(), addListener: () => ({ remove: () => {} }) }),
  useAudioPlayerStatus: () => ({ isLoaded: false, didJustFinish: false }),
}));
jest.mock("expo-image", () => ({ Image: () => null }));

import { AnswerTools } from "../AnswerTools";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
beforeEach(() => {
  jest.useFakeTimers();
  root = createRoot();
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
    .filter(Boolean);
async function press(label: string) {
  let fiber = labelled(label)[0].unstable_fiber;
  while (fiber && typeof fiber.memoizedProps?.onPress !== "function") fiber = fiber.return;
  await act(async () => fiber!.memoizedProps.onPress());
}
const source = (id: string) => ({ uri: `http://x/${id}` });
const colourOf = (said: string) =>
  StyleSheet.flatten(root.container.queryAll((node: TestInstance) => node.type === "Text" && node.children.includes(said))[0].props.style).color;
let quiet = "";

it("draws only marks by default, with the labels it always had", async () => {
  await act(async () => root.render(<AnswerTools text="Hi." listen={{ parts: async () => [], source }} />));
  expect(labelled("Copy the answer")).toHaveLength(1);
  expect(labelled("Read the answer aloud")).toHaveLength(1);
  expect(words()).toEqual([]);
});

it("writes each mark's word, and names the answer, when asked", async () => {
  await act(async () => root.render(<AnswerTools text="Hi." words about="the answer of 10:42" listen={{ parts: async () => [], source }} />));
  expect(labelled("Copy the answer of 10:42")).toHaveLength(1);
  expect(labelled("Read the answer of 10:42 aloud")).toHaveLength(1);
  expect(words()).toEqual(["Copy", "Read aloud"]);
});

it("tells onStatus what it shows, and nothing to read is not a failure", async () => {
  const told: string[] = [];
  await act(async () => root.render(<AnswerTools text="```x```" onStatus={(said) => told.push(said)} listen={{ parts: async () => [], source }} />));
  await press("Copy the answer");
  await press("Read the answer aloud");
  expect(told).toEqual(["Copied", "There is nothing in it to read aloud."]);
  quiet = colourOf("There is nothing in it to read aloud.");
  expect(quiet).toBeTruthy();
});

it("a failure's own message is told, and a long wait says so in words", async () => {
  const told: string[] = [];
  let reject: (why: Error) => void = () => {};
  const parts = () => new Promise<{ id: string }[]>((_, no) => (reject = no));
  await act(async () => root.render(<AnswerTools text="Hi." onStatus={(said) => told.push(said)} listen={{ parts, source }} />));
  await press("Read the answer aloud");
  expect(words()).toEqual([]);
  await act(async () => jest.advanceTimersByTime(3100));
  expect(words()).toEqual(["Preparing the voice…"]);
  await act(async () => reject(new Error("This server has no voice.")));
  expect(told).toEqual(["This server has no voice."]);
  expect(words()).toEqual(["This server has no voice."]);
  expect(colourOf("This server has no voice.")).not.toEqual(quiet);
});
