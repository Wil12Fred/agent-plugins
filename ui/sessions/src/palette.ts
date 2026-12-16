/* The app's colours: the shared package's names, and the screen behind everything. One object
 * per scheme, never a new one: what is drawn from it is kept. */

import { type ChatColors } from "chat-ui";
import { useColorScheme } from "react-native";

export type Palette = ChatColors & { bg: string };

const DARK: Palette = { bg: "#111316", card: "#1d2025", sunken: "#111316", text: "#eceef1", muted: "#9aa1ab", accent: "#8ab4f8", onAccent: "#0b1a33", border: "#2c3138", danger: "#f28b82", mine: "#8ab4f8", onMine: "#0b1a33" };
const LIGHT: Palette = { bg: "#f6f7f9", card: "#ffffff", sunken: "#f6f7f9", text: "#16181c", muted: "#5f6670", accent: "#1a63d6", onAccent: "#ffffff", border: "#dde1e6", danger: "#c5221f", mine: "#1a63d6", onMine: "#ffffff" };

export function usePalette(): Palette {
  return useColorScheme() === "dark" ? DARK : LIGHT;
}
