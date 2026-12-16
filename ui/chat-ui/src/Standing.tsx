/* Under a conversation's name, the same in every chat of both apps: the model, where it is at work
 * and how it stands; at the right what it has used of what the model can hold, and as a line. The
 * parts are named, and not a text, so that no screen says them in another order. */

import { StyleSheet, Text, View } from "react-native";

import { Meter } from "./Meter";
import { Pulse } from "./Pulse";
import { useChatStyles, type ChatColors } from "./theme";
import { contextGauge } from "./usage";

export type StandingProps = {
  model: string;
  /** The project it works in. Left out where a control beside the name already says it. */
  place?: string;
  /** "idle", "busy", "closed", "offline", "archived". */
  state: string;
  tokens?: number | null;
  window?: number | null;
};

export function Standing({ model, place, state, tokens, window }: StandingProps) {
  const gauge = contextGauge(tokens, window);
  const styles = useChatStyles(makeStyles);
  return (
    <View style={styles.standing}>
      <View style={styles.line}>
        {/* Two texts: a long model or project is cut, and how it stands never is. */}
        <View style={styles.state} accessible accessibilityLabel={[model, place, state].filter(Boolean).join(" · ")}>
          {state === "busy" ? <Pulse /> : null}
          <Text style={[styles.text, styles.cut, state === "busy" && styles.after]} numberOfLines={1}>
            {[model, place].filter(Boolean).join(" · ")}
          </Text>
          <Text style={styles.text}>{model || place ? ` · ${state}` : state}</Text>
        </View>
        {gauge ? (
          <Text style={styles.text} accessibilityLabel={gauge.words}>
            {gauge.text.replace(" tokens", "")}
          </Text>
        ) : null}
      </View>
      {gauge ? <Meter gauge={gauge} /> : null}
    </View>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    standing: { gap: 6 },
    line: { flexDirection: "row", gap: 10 },
    state: { flex: 1, flexDirection: "row", alignItems: "center" },
    cut: { flexShrink: 1 },
    after: { marginLeft: 8 },
    text: { color: c.muted, fontSize: 14 },
  });
