/* The one palette both apps paint with, by meaning, light and dark: StudyTutor's (STUDY-0140), the
 * superset of `ChatColors`. An app adds only what is its own on top (StudyTutor its mastery bands and
 * navigation theme; Sessions its engines' edges) and hands the whole object to `ChatTheme`.
 *
 * Light is StudyTutor's light, value for value. Dark is for reading at night: a near-black ground
 * rather than pure black, text a little below white so it does not glare, and colours lifted until
 * every pair in CONTRAST_PAIRS clears WCAG AA in both (`__tests__/palette.test.ts` computes them; each
 * app runs them again on its own palette with its own pairs added). Pure: no React, no React Native,
 * so logic and tests can import it by its path, `chat-ui/src/palette`. */

import type { ChatColors } from "./theme";

export type Scheme = "light" | "dark";
/** What the person picks in Settings; "system" follows the phone. */
export type ThemeChoice = "system" | Scheme;
export const THEME_CHOICES: readonly ThemeChoice[] = ["system", "light", "dark"];
export const DEFAULT_THEME_CHOICE: ThemeChoice = "system";
export const THEME_LABELS: Record<ThemeChoice, string> = { system: "System", light: "Light", dark: "Dark" };

export type Palette = ChatColors & {
  scheme: Scheme;
  /** The screen behind everything. */
  background: string;
  /** Cards on the background: feedback, rows, the header and tab bar. `card` is the same colour. */
  surface: string;
  /** A box set into a card: the structure box, code blocks, table heads. */
  surfaceAlt: string;
  textMuted: string;
  /** Secondary lines that are a step stronger than muted. */
  textSoft: string;
  textSofter: string;
  /** Behind a picture: light in both schemes, because pictures are drawn in black outline, often on
   * a transparent ground. */
  paper: string;
  /** Lighter rule: bar tracks, outline rows. */
  borderSoft: string;
  /** Filled controls and their text; `accent` and `onAccent` are the same colours. */
  primary: string;
  primaryText: string;
  link: string;
  good: string;
  goodStrong: string;
  /** `danger` is the same colour. */
  bad: string;
  badStrong: string;
  /** Tints behind something graded or confirmed (right) and refused (wrong). Text, words and icons
   * in good/bad sit on them. */
  goodBg: string;
  badBg: string;
  /** `warn` is a stroke or an edge (3:1); words that warn are `warnText`, on any ground here. */
  warn: string;
  warnBg: string;
  warnText: string;
  /** A side note in a warn box. */
  noteText: string;
  /** A neutral line (offline when nothing is wrong); also the neutral progress bar. */
  info: string;
  infoBg: string;
  /** `sunken` is `codeBg`: set into a card. In light it is 1.01:1 against the ground, so it never sits
   * on the ground itself. */
  codeBg: string;
  codeText: string;
  /** Long prose: muted and rule, a shade apart from the rest. `muted` is `proseMuted`. */
  proseMuted: string;
  proseRule: string;
  structureBg: string;
  transcriptBg: string;
  meaningBg: string;
  meaningBorder: string;
  meaningText: string;
  meaningAnswerBg: string;
  meaningTranslation: string;
  meaningNote: string;
  /** Behind a modal or a sheet: dims the screen under it. */
  overlay: string;
  /** A reader's side strokes: an exercise card (not `link`, it is no link; not `primary`) and a
   * knowledge card (teal, apart from the teaching kinds' strokes and from `good`). */
  blockExercise: string;
  blockFact: string;
  translatedText: string;
  translatedRule: string;
  /** A row that is chosen, behind `text`. */
  selectedBg: string;
  /** The sentence being read aloud, and its text: the same in both themes, since no light text can
   * sit on a highlight that stands 3:1 off a dark surface. */
  speakingBg: string;
  speakingText: string;
  tabActive: string;
  tabInactive: string;
  placeholder: string;
};

/** The ten `ChatColors` from the palette's own names: one value under two names, never two values.
 * What the person wrote is solid accent with onAccent text (the owner's choice, 2026-12-27). */
type Aliased = "muted" | "card" | "sunken" | "accent" | "onAccent" | "danger" | "mine" | "onMine";
function withChat(p: Omit<Palette, Aliased>): Palette {
  return {
    ...p,
    muted: p.proseMuted,
    card: p.surface,
    sunken: p.codeBg,
    accent: p.primary,
    onAccent: p.primaryText,
    danger: p.bad,
    mine: p.primary,
    onMine: p.primaryText,
  };
}

export const LIGHT: Palette = withChat({
  scheme: "light",
  background: "#f2f2f2",
  surface: "#ffffff",
  surfaceAlt: "#f3f6fb",
  text: "#1d2430",
  textMuted: "#5c6675",
  textSoft: "#374151",
  textSofter: "#4b5563",
  border: "#d9dee6",
  paper: "#ffffff",
  borderSoft: "#e4e8ee",
  primary: "#2456c9",
  primaryText: "#ffffff",
  link: "#1d4ed8",
  good: "#1f7a3d",
  goodStrong: "#166534",
  bad: "#b3261e",
  badStrong: "#991b1b",
  goodBg: "#e8f5ec",
  badBg: "#fdeceb",
  warn: "#b45309",
  warnBg: "#fff7ed",
  warnText: "#92400e",
  noteText: "#57534e",
  info: "#3d5a80",
  infoBg: "#eef2f7",
  codeBg: "#eef1f5",
  codeText: "#1d2430",
  proseMuted: "#5b6472",
  proseRule: "#d6dbe3",
  structureBg: "#f3f6fb",
  transcriptBg: "#f5f3ff",
  meaningBg: "#f0f7f1",
  meaningBorder: "#2e7d32",
  meaningText: "#1c1917",
  meaningAnswerBg: "#d7ecd9",
  meaningTranslation: "#292524",
  meaningNote: "#57534e",
  overlay: "rgba(0, 0, 0, 0.45)",
  blockExercise: "#7c3aed",
  blockFact: "#0f766e",
  translatedText: "#3f4d5a",
  translatedRule: "#9db4c0",
  selectedBg: "#eef3fc",
  speakingBg: "#b8892a",
  speakingText: "#1d2430",
  tabActive: "#1d4ed8",
  tabInactive: "#4b5563",
  placeholder: "#5c6675",
});

export const DARK: Palette = withChat({
  scheme: "dark",
  background: "#121212",
  surface: "#1e1f22",
  surfaceAlt: "#25282d",
  text: "#e4e6ea",
  textMuted: "#a7afba",
  textSoft: "#ccd1d8",
  textSofter: "#b6bdc7",
  border: "#3a3f47",
  paper: "#ffffff",
  borderSoft: "#2f333a",
  primary: "#8ab4f8",
  primaryText: "#0b1a33",
  link: "#8ab4f8",
  good: "#6fcf8f",
  goodStrong: "#7dd99b",
  bad: "#f4978e",
  badStrong: "#f7a8a0",
  goodBg: "#173022",
  badBg: "#3b1f1d",
  warn: "#e8a05a",
  warnBg: "#2a2017",
  warnText: "#f3b77a",
  noteText: "#c2b8ae",
  info: "#7fa3cf",
  infoBg: "#1a2230",
  codeBg: "#2b2f36",
  codeText: "#e4e6ea",
  proseMuted: "#a7afba",
  proseRule: "#3a3f47",
  structureBg: "#25282d",
  transcriptBg: "#24223a",
  meaningBg: "#16261b",
  meaningBorder: "#5fb36b",
  meaningText: "#e6ede7",
  meaningAnswerBg: "#2d5236",
  meaningTranslation: "#d3dcd5",
  meaningNote: "#a9b7ac",
  overlay: "rgba(0, 0, 0, 0.65)",
  blockExercise: "#c4a5f5",
  blockFact: "#4fb3a9",
  translatedText: "#b7c3ce",
  translatedRule: "#5d7887",
  selectedBg: "#1c2a45",
  speakingBg: "#b8892a",
  speakingText: "#1d2430",
  tabActive: "#8ab4f8",
  tabInactive: "#a7afba",
  placeholder: "#a7afba",
});

export const PALETTES: Record<Scheme, Palette> = { light: LIGHT, dark: DARK };

/** The scheme to paint: the person's choice, or the phone's when "system". A phone that reports
 * nothing (null, "unspecified") is light. */
export function resolveScheme(choice: ThemeChoice | string | null | undefined, system: string | null | undefined): Scheme {
  if (choice === "light" || choice === "dark") return choice;
  return system === "dark" ? "dark" : "light";
}

/** The palette a choice paints, from these palettes or an app's own built on them. */
export function paletteFor<P extends Palette = Palette>(
  choice: ThemeChoice | string | null | undefined,
  system: string | null | undefined,
  palettes: Record<Scheme, P> = PALETTES as Record<Scheme, P>,
): P {
  return palettes[resolveScheme(choice, system)];
}

/** A stored choice, or the default when it is missing or not one we know. */
export function parseThemeChoice(raw: unknown): ThemeChoice {
  return THEME_CHOICES.includes(raw as ThemeChoice) ? (raw as ThemeChoice) : DEFAULT_THEME_CHOICE;
}

/** A colour of the palette by its name; an app's own names (`states.low`) are a dotted path. */
export type ColourName = Exclude<keyof Palette, "scheme">;

export function token(palette: object, ref: string): string {
  const value = ref.split(".").reduce<unknown>((at, key) => (at as Record<string, unknown> | undefined)?.[key], palette);
  if (typeof value !== "string") throw new Error(`no colour ${ref} in the palette`);
  return value;
}

/** Every foreground/background pair the apps draw from this palette, and the WCAG minimum it must
 * meet: 4.5 for text, 3 for large text and UI parts (bars, borders that carry meaning, a button
 * against the page). An app adds the pairs of its own colours. */
export const CONTRAST_PAIRS: readonly [ColourName, ColourName, number][] = [
  ["text", "background", 4.5],
  ["text", "surface", 4.5],
  ["text", "surfaceAlt", 4.5],
  ["text", "structureBg", 4.5],
  ["text", "transcriptBg", 4.5],
  ["text", "infoBg", 4.5],
  ["text", "warnBg", 4.5],
  ["text", "selectedBg", 4.5],
  // The sentence read aloud, marked on a bubble.
  ["speakingText", "speakingBg", 4.5],
  ["speakingBg", "surface", 3],
  ["codeText", "codeBg", 4.5],
  ["textMuted", "background", 4.5],
  ["textMuted", "surface", 4.5],
  ["textMuted", "structureBg", 4.5],
  ["textMuted", "transcriptBg", 4.5],
  ["textMuted", "meaningBg", 4.5],
  ["placeholder", "background", 4.5],
  ["textSoft", "background", 4.5],
  ["textSofter", "background", 4.5],
  ["proseMuted", "background", 4.5],
  ["good", "background", 4.5],
  ["good", "surface", 4.5],
  ["bad", "background", 4.5],
  ["bad", "surface", 4.5],
  ["goodStrong", "background", 4.5],
  ["badStrong", "background", 4.5],
  // A graded option row: its text, verdict word and badge.
  ["text", "goodBg", 4.5],
  ["text", "badBg", 4.5],
  ["good", "goodBg", 4.5],
  ["bad", "badBg", 4.5],
  ["textMuted", "goodBg", 4.5],
  ["textMuted", "badBg", 4.5],
  ["textMuted", "selectedBg", 4.5],
  // A feedback box's lines on each of its three grounds.
  ["textMuted", "infoBg", 4.5],
  ["link", "goodBg", 4.5],
  ["link", "badBg", 4.5],
  ["link", "infoBg", 4.5],
  ["info", "infoBg", 4.5],
  ["link", "background", 4.5],
  ["link", "surface", 4.5],
  ["link", "structureBg", 4.5],
  ["primaryText", "primary", 4.5],
  ["primary", "selectedBg", 4.5],
  ["warnText", "warnBg", 4.5],
  // Words that warn on the page and on a card (Sessions' limit nearly used).
  ["warnText", "background", 4.5],
  ["warnText", "surface", 4.5],
  ["noteText", "warnBg", 4.5],
  ["meaningText", "meaningBg", 4.5],
  ["meaningText", "meaningAnswerBg", 4.5],
  ["meaningTranslation", "meaningBg", 4.5],
  ["meaningTranslation", "transcriptBg", 4.5],
  ["meaningNote", "meaningBg", 4.5],
  ["translatedText", "background", 4.5],
  // A line's translation inside a chat bubble, before and after the verdict.
  ["translatedText", "surface", 4.5],
  ["translatedText", "selectedBg", 4.5],
  ["translatedText", "goodBg", 4.5],
  ["translatedText", "badBg", 4.5],
  // Letters shown in their boxes, which cannot be changed.
  ["textMuted", "surfaceAlt", 4.5],
  ["info", "background", 4.5],
  ["tabActive", "surface", 4.5],
  ["tabInactive", "surface", 4.5],
  ["link", "surfaceAlt", 4.5],
  // chat-ui's own ten: a message and what is sunk into it, and what the person wrote.
  ["text", "card", 4.5],
  ["muted", "card", 4.5],
  ["muted", "background", 4.5],
  ["text", "sunken", 4.5],
  ["muted", "sunken", 4.5],
  ["onAccent", "accent", 4.5],
  ["accent", "card", 4.5],
  ["accent", "background", 4.5],
  ["danger", "card", 4.5],
  ["danger", "background", 4.5],
  ["onMine", "mine", 4.5],
  ["mine", "background", 3],
  ["mine", "card", 3],
  // UI parts, 3:1.
  ["primary", "background", 3],
  ["info", "borderSoft", 3],
  ["meaningBorder", "meaningBg", 3],
  ["warn", "warnBg", 3],
  ["info", "infoBg", 3],
  // Drawn controls: a radio/checkbox outline, a filled one, and the tick or cross drawn in surface on
  // a verdict disc.
  ["textMuted", "surface", 3],
  ["primary", "surface", 3],
  ["surface", "good", 3],
  ["surface", "bad", 3],
  // A reader's side strokes, against the card and the page.
  ["info", "surface", 3],
  ["textSoft", "surface", 3],
  ["blockExercise", "surface", 3],
  ["warn", "surface", 3],
  ["blockExercise", "background", 3],
  ["blockFact", "surface", 3],
  ["blockFact", "background", 3],
];

/** Colours that carry no text or meaning of their own, so in no pair: borders and rules (decoration),
 * `paper` (behind a picture), `overlay` (dims the screen; what is on it is `surface`). */
export const DECORATIVE: readonly ColourName[] = ["paper", "overlay", "border", "borderSoft", "proseRule", "translatedRule", "surfaceAlt"];

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

/** WCAG 2.x relative luminance of a `#rrggbb` colour. */
export function luminance(hex: string): number {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!m) throw new Error(`not a #rrggbb colour: ${hex}`);
  const [r, g, b] = m.slice(1).map((part) => channel(parseInt(part, 16)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** The pairs of a palette that fall short, as `fg on bg: ratio < min`; none is a pass. */
export function failingPairs(palette: object, pairs: readonly (readonly [string, string, number])[]): string[] {
  return pairs.flatMap(([fg, bg, min]) => {
    const ratio = contrast(token(palette, fg), token(palette, bg));
    return ratio >= min ? [] : [`${fg} on ${bg}: ${ratio.toFixed(2)} < ${min}`];
  });
}
