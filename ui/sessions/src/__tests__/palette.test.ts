/* The app paints chat-ui's palette, the one StudyTutor paints too: its accent and ground are the
 * same, every shared pair still passes with the app's own colours on top, and so do the engines'
 * edges. */

jest.mock("react-native-keyboard-controller", () => ({ KeyboardAvoidingView: "KeyboardAvoidingView" }));
jest.mock("expo-audio", () => ({ setAudioModeAsync: jest.fn(), useAudioPlayer: jest.fn(), useAudioPlayerStatus: jest.fn() }));

import { CONTRAST_PAIRS, DARK, LIGHT, failingPairs } from "chat-ui/src/palette";

import { OWN_PAIRS, PALETTES } from "../palette";

it.each(["light", "dark"] as const)("%s: every pair clears its WCAG minimum", (scheme) => {
  expect(failingPairs(PALETTES[scheme], [...CONTRAST_PAIRS, ...OWN_PAIRS])).toEqual([]);
});

it("is the shared palette, with only the engines' edges added", () => {
  for (const [scheme, base] of [["light", LIGHT], ["dark", DARK]] as const) {
    const { claude, codex, ...rest } = PALETTES[scheme];
    expect(rest).toEqual(base);
    expect([claude, codex]).toHaveLength(2);
  }
});

it("draws what the person wrote in solid accent, with onAccent text", () => {
  expect([PALETTES.light.mine, PALETTES.light.onMine]).toEqual([PALETTES.light.accent, PALETTES.light.onAccent]);
});
