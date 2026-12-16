/* What moves while something is at work: a light that fades and comes back, and three dots that come
 * one after another. Both go beside a word that says the same, never in its place.
 *
 * One beat moves all of them, so that a list of several is one rhythm: 1.8 s, far under three flashes
 * a second. They are still where the system asks for less motion or the person turned them off here:
 * what moves over five seconds beside other content must have a way to stop it (WCAG 2.2.2). */

import { useEffect, useState, useSyncExternalStore } from "react";
import { AccessibilityInfo, Animated, Easing, Platform, StyleSheet, View } from "react-native";

import { useChatStyles, type ChatColors } from "./theme";

const BEAT_MS = 1800;
const beat = new Animated.Value(0);
/** A cosine, in eighths: from lit to a quarter and back. */
const EIGHTHS = [0, 1, 2, 3, 4, 5, 6, 7, 8];
const light = beat.interpolate({ inputRange: EIGHTHS.map((n) => n / 8), outputRange: EIGHTHS.map((n) => 0.625 + 0.375 * Math.cos((n * Math.PI) / 4)) });
/** There or not, with no fade: the first always is. */
const from = (third: number) => beat.interpolate({ inputRange: [0, third / 3 - 0.001, third / 3, 1], outputRange: [0, 0, 1, 1] });
const dots = [1, from(1), from(2)];

let holders = 0;
let running: Animated.CompositeAnimation | null = null;
function hold(): () => void {
  holders += 1;
  if (!running) {
    beat.setValue(0);
    running = Animated.loop(Animated.timing(beat, { toValue: 1, duration: BEAT_MS, easing: Easing.linear, useNativeDriver: Platform.OS !== "web" }));
    running.start();
  }
  return () => {
    holders -= 1;
    if (holders) return;
    running?.stop();
    running = null;
  };
}

let off = false;
const listening = new Set<() => void>();
/** The person's own switch, for every one of them at once. */
export function setMovingLights(on: boolean): void {
  off = !on;
  listening.forEach((tell) => tell());
}
export function useMovingLights(): boolean {
  return useSyncExternalStore(
    (tell) => {
      listening.add(tell);
      return () => listening.delete(tell);
    },
    () => !off,
    () => !off,
  );
}

/** Whether they move; while they do, the beat goes on. */
function useBeat(): boolean {
  const wanted = useMovingLights();
  const [less, setLess] = useState(true);
  useEffect(() => {
    let live = true;
    AccessibilityInfo.isReduceMotionEnabled().then((on) => live && setLess(on), () => undefined);
    const changed = AccessibilityInfo.addEventListener("reduceMotionChanged", setLess);
    return () => {
      live = false;
      changed.remove();
    };
  }, []);
  const moves = wanted && !less;
  useEffect(() => (moves ? hold() : undefined), [moves]);
  return moves;
}

const HIDDEN = { accessibilityElementsHidden: true, importantForAccessibility: "no-hide-descendants", "aria-hidden": true } as const;

// Moving and still are two views, by `key`: one that stopped half-way would stay half lit.
export function Pulse() {
  const styles = useChatStyles(makeStyles);
  const moves = useBeat();
  return moves ? <Animated.View key="moves" testID="pulse" style={[styles.light, { opacity: light }]} {...HIDDEN} /> : <View key="still" testID="pulse" style={styles.light} {...HIDDEN} />;
}

/** After a word. The three always take their room, so what follows them stays where it is. */
export function Dots() {
  const styles = useChatStyles(makeStyles);
  const moves = useBeat();
  return (
    <View key={moves ? "moves" : "still"} testID="dots" style={styles.dots} {...HIDDEN}>
      {dots.map((opacity, index) => (
        <Animated.Text key={index} style={[styles.dot, moves && { opacity }]}>
          .
        </Animated.Text>
      ))}
    </View>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    light: { width: 10, height: 10, borderRadius: 5, backgroundColor: c.accent },
    dots: { flexDirection: "row" },
    dot: { color: c.muted, fontSize: 14 },
  });
