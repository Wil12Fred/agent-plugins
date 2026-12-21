/* The day over the first message said in it, in the middle of the conversation. */

import { useEffect, useState } from "react";
import { AppState, StyleSheet, Text } from "react-native";

import { useChatStyles, type ChatColors } from "./theme";
import { dayWords, toMidnight } from "./times";

/** Draws itself again when the day changes: "Today" left on the screen overnight is yesterday. */
function useToday(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const look = () => setNow((was) => (was.toDateString() === new Date().toDateString() ? was : new Date()));
    // A second late: a timer may ring a little early.
    const timer = setTimeout(() => setNow(new Date()), toMidnight() + 1000);
    // A phone asleep rings none.
    const back = AppState.addEventListener("change", (state) => state === "active" && look());
    return () => {
      clearTimeout(timer);
      back.remove();
    };
  }, [now]);
  return now;
}

export function Day({ at }: { at: string }) {
  const styles = useChatStyles(makeStyles);
  const words = dayWords(at, useToday());
  return words ? (
    <Text style={styles.day} accessibilityRole="header" accessibilityLabel={words.label} testID="day">
      {words.text}
    </Text>
  ) : null;
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    day: { color: c.muted, fontSize: 13, lineHeight: 18, fontWeight: "600", textAlign: "center", paddingVertical: 6 },
  });
