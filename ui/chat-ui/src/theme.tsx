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

/** The steps every space is made of: a padding, a gap, a margin. A size is content plus these, never a
 * height written by hand; a figure that is none of them is a sum of them, said where it is. */
export const SPACE = { xxs: 2, xs: 4, s: 8, m: 12, l: 16, xl: 24 } as const;
/** Corners. One inside another is the outer one less the padding between them. */
export const RADIUS = { s: 8, m: 12, pill: 999 } as const;
/** What a finger needs: `min` drawn, or `compact` drawn with `hitSlop` making up the rest. */
export const TOUCH = { min: 48, compact: 36 } as const;
/** `hitSlop` that makes a compact target a whole one. */
export const COMPACT_SLOP = (TOUCH.min - TOUCH.compact) / 2;
/** Letter size and line height of text inside a sized control, where the height adds up from them. */
export const LINE = {
  caption: { fontSize: 11, lineHeight: 13 },
  label: { fontSize: 13, lineHeight: 16 },
  figure: { fontSize: 15, lineHeight: 17 },
  body: { fontSize: 14, lineHeight: 20 },
} as const;
/** Type roles used by shared screen chrome and other named text styles. */
export const TYPE = {
  title: { fontSize: 20, lineHeight: 26, fontWeight: "700" as const },
  heading: { fontSize: 17, lineHeight: 22, fontWeight: "600" as const },
  body: { fontSize: 16, lineHeight: 22 },
  detail: { fontSize: 14, lineHeight: 20 },
  small: { fontSize: 12, lineHeight: 16 },
} as const;
/** The app bar's minimum height: a 48-point touch target plus one 8-point space step. */
export const APP_BAR_HEIGHT = TOUCH.min + SPACE.s;
/** Android adds room above and below a text beyond its line height, unevenly: in a sized control the
 * text sits low. Nothing elsewhere. */
export const TIGHT_TEXT = { includeFontPadding: false, textAlignVertical: "center", textAlign: "center" } as const;
/** How large the user's letters may make a text in a sized control: past it, it is cut, not grown. */
export const MOST_SCALE = 1.3;

export const MONO = Platform.select({ ios: "Menlo", android: "monospace", default: "ui-monospace, Menlo, Consolas, monospace" });
export const SERIF = Platform.select({ ios: "Georgia", android: "serif", default: "'STIX Two Math', 'Cambria Math', Georgia, 'Times New Roman', serif" });
