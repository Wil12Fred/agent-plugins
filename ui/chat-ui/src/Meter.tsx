/* A thin bar of how much of its context a conversation has used. */

import { StyleSheet, View } from "react-native";

import { useChatStyles, type ChatColors } from "./theme";
import type { ContextGauge } from "./usage";

export function Meter({ gauge }: { gauge: ContextGauge }) {
  const styles = useChatStyles(makeStyles);
  if (gauge.share === null) return null;
  const percent = Math.round(gauge.share * 100);
  return (
    <View style={styles.track} accessible accessibilityRole="progressbar" accessibilityLabel="Context used" accessibilityValue={{ min: 0, max: 100, now: percent, text: gauge.words }} aria-valuetext={gauge.words}>
      {/* At least a sliver, so that a new conversation's is seen to be a meter. */}
      <View style={[styles.fill, gauge.level !== "ok" && styles.high, { width: `${Math.max(percent, 1)}%` }]} />
    </View>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    track: { height: 3, borderRadius: 2, backgroundColor: c.border, overflow: "hidden" },
    fill: { height: 3, borderRadius: 2, backgroundColor: c.accent },
    high: { backgroundColor: c.danger },
  });
