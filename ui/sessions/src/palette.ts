/* The app's colours: chat-ui's palette, the one both apps paint with, and the app's own on top. One
 * object per scheme, never a new one: what is drawn from it is kept. */

import { DARK as BASE_DARK, LIGHT as BASE_LIGHT, paletteFor, type Palette as Base, type Scheme } from "chat-ui/src/palette";
import { useColorScheme } from "react-native";

/** `claude` and `codex`: the edge of each engine's box in the list, Claude's brick red and ChatGPT's
 * black or white. */
export type Palette = Base & { claude: string; codex: string };

export const PALETTES: Record<Scheme, Palette> = {
  light: { ...BASE_LIGHT, claude: "#c15f3c", codex: "#000000" },
  dark: { ...BASE_DARK, claude: "#d97757", codex: "#ffffff" },
};

/** The app's own pairs, on top of chat-ui's `CONTRAST_PAIRS`: each engine's edge is a UI part, 3:1. */
export const OWN_PAIRS: readonly [string, string, number][] = [
  ["claude", "card", 3],
  ["claude", "background", 3],
  ["codex", "card", 3],
  ["codex", "background", 3],
];

/** The phone's scheme: the app has no choice of its own yet. */
export function usePalette(): Palette {
  return paletteFor("system", useColorScheme(), PALETTES);
}
