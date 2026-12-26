/* The app's colours: the shared package's names, and the screen behind everything. One object
 * per scheme, never a new one: what is drawn from it is kept. */

import { type ChatColors } from "chat-ui";
import { useColorScheme } from "react-native";

/** `warn`: a limit nearly used; readable on `bg` and on `card` (4.5:1 and more). `claude` and
 * `codex`: the edge of each engine's box in the list, Claude's brick red and ChatGPT's black or white. */
export type Palette = ChatColors & { bg: string; warn: string; claude: string; codex: string };

const DARK: Palette = { bg: "#111316", card: "#1d2025", sunken: "#111316", text: "#eceef1", muted: "#9aa1ab", accent: "#8ab4f8", onAccent: "#0b1a33", border: "#2c3138", danger: "#f28b82", mine: "#8ab4f8", onMine: "#0b1a33", warn: "#f2c062", claude: "#d97757", codex: "#ffffff" };
const LIGHT: Palette = { bg: "#f6f7f9", card: "#ffffff", sunken: "#f6f7f9", text: "#16181c", muted: "#5f6670", accent: "#1a63d6", onAccent: "#ffffff", border: "#dde1e6", danger: "#c5221f", mine: "#1a63d6", onMine: "#ffffff", warn: "#8a5a00", claude: "#c15f3c", codex: "#000000" };

export function usePalette(): Palette {
  return useColorScheme() === "dark" ? DARK : LIGHT;
}
