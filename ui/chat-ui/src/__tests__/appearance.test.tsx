/* The theme choice (StudyTutor's Theme setting, STUDY-0140, now shared): read from where the app
 * keeps it, applied at once, kept on change, following the phone on System; chat-ui's own parts get
 * the same palette, and a style sheet is built once per palette. */

import { act } from "react";
import * as ReactNative from "react-native";
import { createRoot, type Root } from "test-renderer";

import { createTheme, type ThemeState } from "../appearance";
import { DARK, LIGHT, type Palette } from "../palette";
import { useChatColors, type ChatColors } from "../theme";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Own = Palette & { edge: string };
const OWN: Record<"light" | "dark", Own> = { light: { ...LIGHT, edge: "#000000" }, dark: { ...DARK, edge: "#ffffff" } };
const store = { read: jest.fn(async (): Promise<unknown> => null), keep: jest.fn(async () => {}) };
const kept = createTheme(OWN, store);
const unkept = createTheme(OWN);

let seen: ThemeState<Own>;
let chat: ChatColors;
let sheet: { edge: string };
const makeSheet = jest.fn((c: Own) => ({ edge: c.edge }));
function Probe({ theme }: { theme: typeof kept }) {
  seen = theme.useTheme();
  chat = useChatColors();
  sheet = theme.useStyles(makeSheet);
  return null;
}

let root: Root;
let system: "light" | "dark" | null;
beforeEach(() => {
  system = "light";
  jest.spyOn(ReactNative, "useColorScheme").mockImplementation(() => system);
  store.read.mockReset().mockResolvedValue(null);
  store.keep.mockReset().mockResolvedValue(undefined);
  root = createRoot();
});
afterEach(async () => {
  await act(async () => root.unmount());
  jest.restoreAllMocks();
});

async function mount(theme = kept) {
  await act(async () => {
    root.render(
      <theme.ThemeProvider>
        <Probe theme={theme} />
      </theme.ThemeProvider>,
    );
  });
}

it("starts on System and follows the phone, both ways, with chat-ui's parts on the same palette", async () => {
  await mount();
  expect(seen.choice).toBe("system");
  expect(seen.c).toBe(OWN.light);
  expect(chat).toBe(OWN.light);
  system = "dark";
  await mount();
  expect(seen.scheme).toBe("dark");
  expect(chat).toBe(OWN.dark);
  expect(sheet.edge).toBe("#ffffff");
});

it("reads the kept choice, and ignores one it does not know", async () => {
  store.read.mockResolvedValue("dark");
  await mount();
  expect(seen.c).toBe(OWN.dark);
  await act(async () => root.unmount());
  root = createRoot();
  store.read.mockResolvedValue("sepia");
  await mount();
  expect(seen.choice).toBe("system");
});

it("applies a new choice at once and keeps it", async () => {
  await mount();
  await act(async () => seen.setChoice("dark"));
  expect(seen.c).toBe(OWN.dark);
  expect(store.keep).toHaveBeenLastCalledWith("dark");
  await act(async () => seen.setChoice("system"));
  expect(seen.c).toBe(OWN.light);
  expect(store.keep).toHaveBeenLastCalledWith("system");
});

it("survives a store that fails, and works with none", async () => {
  store.read.mockRejectedValue(new Error("locked"));
  store.keep.mockRejectedValue(new Error("locked"));
  await mount();
  await act(async () => seen.setChoice("dark"));
  expect(seen.c).toBe(OWN.dark);
  await mount(unkept);
  await act(async () => seen.setChoice("dark"));
  expect(seen.c).toBe(OWN.dark);
});

it("builds a style sheet once for each palette", async () => {
  makeSheet.mockClear();
  await mount(createTheme(OWN));
  await act(async () => seen.setChoice("dark"));
  await act(async () => seen.setChoice("light"));
  await act(async () => seen.setChoice("dark"));
  expect(makeSheet).toHaveBeenCalledTimes(2);
});

it("is light outside a provider", async () => {
  await act(async () => root.render(<Probe theme={kept} />));
  expect(seen.c).toBe(OWN.light);
});
