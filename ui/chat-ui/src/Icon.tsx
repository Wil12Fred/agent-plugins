/* The flat symbols of a menu: lines of one thickness in the text's own colour, the same on every
 * phone. An emoji is each maker's own, and coloured. They are drawn from these few strokes: no
 * picture and no icon font is carried. */

import { Image } from "expo-image";
import { View } from "react-native";

import { useChatColors } from "./theme";

const STROKES = {
  camera: '<path d="M4 8h3l1.5-2.5h7L17 8h3a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 20 19H4a1.5 1.5 0 0 1-1.5-1.5v-8A1.5 1.5 0 0 1 4 8z"/><circle cx="12" cy="13.2" r="3.3"/>',
  photo: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="15.5" cy="8.5" r="1.8"/><path d="M3.5 17.5l5-5.5 8 8.5"/>',
  file: '<path d="M13.5 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.5z"/><path d="M13.5 3v5.5H19"/>',
  skill: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M14 8l-4 8"/>',
  connectors: '<rect x="3" y="9" width="6" height="6" rx="1"/><rect x="3" y="15" width="6" height="6" rx="1"/><rect x="9" y="15" width="6" height="6" rx="1"/><rect x="14.5" y="3.5" width="6" height="6" rx="1"/>',
  permission: '<path d="M3.5 6v12l8-6z"/><path d="M12.5 6v12l8-6z"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  down: '<path d="M6 9.5l6 6 6-6"/>',
  copy: '<rect x="8.5" y="8.5" width="12" height="12" rx="2"/><path d="M15.5 8.5V5.5a2 2 0 0 0-2-2h-8a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h3"/>',
  copied: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  play: '<path d="M7.5 4.8v14.4a.8.8 0 0 0 1.2.7l11.3-7.2a.8.8 0 0 0 0-1.4L8.7 4.1a.8.8 0 0 0-1.2.7z"/>',
  voice: '<path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  gauge: '<path d="M4 16a8 8 0 0 1 16 0"/><path d="M12 16l4-5"/><circle cx="12" cy="16" r="1"/>',
  gaugeFull: '<path d="M4 16a8 8 0 0 1 16 0"/><path d="M12 16l6.5-2"/><circle cx="12" cy="16" r="1"/><path d="M12 20.5v.01"/>',
  more: '<circle cx="12" cy="5" r="0.9"/><circle cx="12" cy="12" r="0.9"/><circle cx="12" cy="19" r="0.9"/>',
};

export type IconName = keyof typeof STROKES;

const made = new Map<string, string>();

function drawn(name: IconName, color: string): string {
  const key = `${name} ${color}`;
  let uri = made.get(key);
  if (!uri) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${STROKES[name]}</svg>`;
    made.set(key, (uri = `data:image/svg+xml;base64,${btoa(svg)}`));
  }
  return uri;
}

/** Beside its word, and silent: the word is what a screen reader says. It is in the text's colour
 * unless another is given, such as the accent of a button. */
export function Icon({ name, size = 24, color }: { name: IconName; size?: number; color?: string }) {
  const { text } = useChatColors();
  // Hidden in a box of its own size: on the web expo-image draws an <img> without the empty alt, which a
  // screen reader then reads by its address (axe image-alt, StudyTutor's STUDY-0228 web check).
  return (
    <View style={{ width: size, height: size }} aria-hidden importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
      <Image source={{ uri: drawn(name, color ?? text) }} style={{ width: size, height: size }} contentFit="contain" cachePolicy="memory" accessible={false} alt="" testID={`icon-${name}`} />
    </View>
  );
}
