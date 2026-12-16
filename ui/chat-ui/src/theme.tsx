/* The colours and letters of what is drawn here. Each app gives its own palette once, at its
 * root, and may nest another (a message on the accent colour). One object per scheme, never a
 * new one at each render: style sheets are kept by it. */

import { createContext, useContext, type ReactNode } from "react";
import { Platform } from "react-native";

export type ChatColors = {
  /** Words, and words that matter less. */
  text: string;
  muted: string;
  /** A message, and what is sunk into it: code, a table's head. */
  card: string;
  sunken: string;
  border: string;
  accent: string;
  onAccent: string;
  danger: string;
  /** What the person wrote. */
  mine: string;
  onMine: string;
};

const PLAIN: ChatColors = { text: "#16181c", muted: "#5f6670", card: "#ffffff", sunken: "#f1f3f6", border: "#dde1e6", accent: "#1a63d6", onAccent: "#ffffff", danger: "#c5221f", mine: "#1a63d6", onMine: "#ffffff" };

const Colours = createContext<ChatColors>(PLAIN);

export function ChatTheme({ colors, children }: { colors: ChatColors; children: ReactNode }) {
  return <Colours.Provider value={colors}>{children}</Colours.Provider>;
}

export function useChatColors(): ChatColors {
  return useContext(Colours);
}

const built = new WeakMap<object, WeakMap<ChatColors, unknown>>();

/** A component's style sheet, built once for each palette. */
export function useChatStyles<T>(make: (c: ChatColors) => T): T {
  const colors = useContext(Colours);
  let sheets = built.get(make);
  if (!sheets) built.set(make, (sheets = new WeakMap()));
  let sheet = sheets.get(colors) as T | undefined;
  if (!sheet) sheets.set(colors, (sheet = make(colors)));
  return sheet as T;
}

export const MONO = Platform.select({ ios: "Menlo", android: "monospace", default: "ui-monospace, Menlo, Consolas, monospace" });
export const SERIF = Platform.select({ ios: "Georgia", android: "serif", default: "'STIX Two Math', 'Cambria Math', Georgia, 'Times New Roman', serif" });
