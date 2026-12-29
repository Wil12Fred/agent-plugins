/* One message: what the person wrote, on their side, or an answer, with its formatting; and the
 * steps of an answer that is still being worked on. */

import { useState, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, View, type StyleProp, type ViewProps, type ViewStyle } from "react-native";

import { AnswerTools, type Listening } from "./AnswerTools";
import { folded } from "./fold";
import { Icon, type IconName } from "./Icon";
import { useHold } from "./hold";
import { Markdown } from "./Markdown";
import { Dots } from "./Pulse";
import { MediaList } from "./Media";
import { type Media } from "./media-types";
import { useChatColors, useChatStyles, type ChatColors } from "./theme";
import { type SaidAt } from "./times";

export function Bubble({ mine = false, wide = false, style, children, ...rest }: { mine?: boolean; wide?: boolean; style?: StyleProp<ViewStyle>; children: ReactNode } & ViewProps) {
  const styles = useChatStyles(makeStyles);
  return (
    <View style={[styles.bubble, mine ? styles.mine : styles.theirs, wide && styles.wide, style]} {...rest}>
      {children}
    </View>
  );
}

/** When it was said: the last line of a bubble, after what went with it; under an answer, at its
 * start, where the eye ends reading it. */
function Time({ time, mine = false }: { time: SaidAt; mine?: boolean }) {
  const styles = useChatStyles(makeStyles);
  return (
    <Text style={[styles.time, mine ? styles.mineTime : styles.theirTime]} accessibilityLabel={time.label} testID="time">
      {time.text}
    </Text>
  );
}

/** What the person wrote, as they wrote it: no formatting is read into it. */
export function Mine({ text, label, time, children }: { text: string; label?: string; time?: SaidAt; children?: ReactNode }) {
  const styles = useChatStyles(makeStyles);
  return (
    <Bubble mine accessible={label ? true : undefined} accessibilityLabel={label && time ? `${label}. ${time.label}` : label}>
      {text ? (
        <Text style={styles.mineText} selectable>
          {text}
        </Text>
      ) : null}
      {children}
      {time ? <Time time={time} mine /> : null}
    </Bubble>
  );
}

/** An answer, and under its words the pictures and recordings that are part of it. It is no
 * bubble: it takes the whole width, as a page does, and only what the person wrote is held in
 * one. Lists, code, tables and pictures have room so, and a long answer reads as text. */
export function Theirs({ text, media = [], time, tools = false, listen }: { text: string; media?: Media[]; time?: SaidAt; tools?: boolean; listen?: Listening }) {
  const styles = useChatStyles(makeStyles);
  return (
    <View style={styles.answer} testID="answer">
      {text ? <Markdown text={text} /> : null}
      <MediaList media={media} under={text !== ""} />
      {time ? <Time time={time} /> : null}
      {tools && text ? <AnswerTools text={text} listen={listen} /> : null}
    </View>
  );
}

/** What another agent wrote to this one: neither the person's words nor an answer, so its first line
 * says whose it is. A long one shows its beginning until it is opened; whether it is, `open`, is kept
 * by the screen, whose list may draw it anew. It is not folded back: from its end, the reader would
 * lose the place. */
export function From({ name, text, time, open = false, onOpen }: { name?: string; text: string; time?: SaidAt; open?: boolean; onOpen?: () => void }) {
  const styles = useChatStyles(makeStyles);
  const hold = useHold();
  const start = open || !onOpen ? null : folded(text);
  const who = name || "another session";
  return (
    <Bubble style={styles.from} testID="from">
      <Text style={styles.sender} numberOfLines={2} accessibilityLabel={`Message from ${who}`}>
        {`From ${who}`}
      </Text>
      <Markdown text={start ?? text} />
      {start !== null ? (
        <Pressable
          style={styles.all}
          accessibilityRole="button"
          accessibilityLabel={`Show all of the message from ${who}`}
          onPress={() => {
            hold();
            onOpen?.();
          }}
        >
          <Text style={styles.allText}>Show all</Text>
        </Pressable>
      ) : null}
      {time ? <Time time={time} /> : null}
    </Bubble>
  );
}

/** Something that happened, said by nobody: one line in the middle. */
export function Notice({ text, time }: { text: string; time?: SaidAt }) {
  const styles = useChatStyles(makeStyles);
  return (
    <Text style={styles.notice} numberOfLines={2} testID="notice">
      {time ? `${text} · ${time.text}` : text}
    </Text>
  );
}

export type StepState = "running" | "done" | "failed" | "stopped";
/** One thing done on the way to an answer: `words` it said, or something it did. */
export type StepView = { key: string; text: string; words?: boolean; state: StepState };

/** Drawn, not the text marks ▸ ✓ ✗ –: those change with the font, and a phone may draw them as emoji. */
const MARK: Record<StepState, IconName> = { running: "running", done: "check", failed: "fail", stopped: "dash" };

/** "Working… 12s": the word, the dots that move, and what comes after them. A reader is told the word
 * when it appears, and nothing at each second. */
function Line({ line }: { line: string }) {
  const styles = useChatStyles(makeStyles);
  const [, word, after] = /^(.*\S)…(.*)$/.exec(line) || [];
  if (!word) return <Text style={styles.muted}>{line}</Text>;
  return (
    <View style={styles.line} testID="working">
      <Text style={[styles.muted, styles.word]} accessibilityLiveRegion="polite">
        {word}
      </Text>
      <Dots />
      {after ? (
        <Text style={[styles.muted, styles.after]} importantForAccessibility="no" accessibilityElementsHidden aria-hidden>
          {after.trim()}
        </Text>
      ) : null}
    </View>
  );
}

/** The answer being worked on: a line that says so and its newest steps. With steps, the line
 * folds them away and brings them back, as a curtain: folded, only the newest is shown. */
export function Working({ line, steps = [], earlier = 0 }: { line: string; steps?: StepView[]; earlier?: number }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const [open, setOpen] = useState(true);
  const count = earlier + steps.length;
  const shown = open ? steps : steps.slice(-1);
  return (
    // Full width: a step's text takes what is left of its row, and a bubble as wide as its
    // content leaves it none on Android.
    <Bubble wide={steps.length > 0}>
      {steps.length ? (
        <Pressable
          style={styles.curtain}
          onPress={() => setOpen(!open)}
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          accessibilityLabel={open ? `Fold the ${count} steps` : `Show the ${count} steps`}
        >
          <View style={styles.rest}>
            <Line line={line} />
          </View>
          <Text style={styles.muted}>{count === 1 ? "1 step" : `${count} steps`}</Text>
          <View style={!open && styles.turned}>
            <Icon name="down" size={18} color={colors.muted} />
          </View>
        </Pressable>
      ) : (
        <Line line={line} />
      )}
      {open && earlier ? <Text style={styles.muted}>{`${earlier} earlier steps`}</Text> : null}
      {shown.map((step) => (
        <View key={step.key} style={styles.step} accessible accessibilityLabel={`${step.text}, ${step.state}`}>
          <View style={styles.mark}>
            <Icon name={MARK[step.state]} size={14} color={step.state === "failed" ? colors.danger : colors.muted} />
          </View>
          {step.words ? (
            <View style={styles.rest}>
              <Markdown text={step.text} />
            </View>
          ) : (
            <Text style={[styles.muted, styles.rest]} numberOfLines={2}>
              {step.text}
            </Text>
          )}
        </View>
      ))}
    </Bubble>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    bubble: { maxWidth: "88%", borderRadius: 14, paddingHorizontal: 14, paddingVertical: 10 },
    mine: { alignSelf: "flex-end", backgroundColor: c.mine },
    theirs: { alignSelf: "flex-start", backgroundColor: c.card, borderWidth: 1, borderColor: c.border },
    answer: { alignSelf: "stretch", paddingHorizontal: 4 },
    curtain: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 32 },
    turned: { transform: [{ rotate: "-90deg" }] },
    wide: { alignSelf: "stretch", maxWidth: "100%" },
    // Towards the person's side, for it is told to the session too, and wide: it may hold code.
    from: { alignSelf: "stretch", maxWidth: "100%", marginLeft: 24, borderColor: c.accent },
    sender: { color: c.accent, fontSize: 15, lineHeight: 20, fontWeight: "600", marginBottom: 4 },
    all: { alignSelf: "flex-start", minHeight: 48, minWidth: 48, justifyContent: "center" },
    allText: { color: c.accent, fontSize: 15, fontWeight: "600" },
    notice: { color: c.muted, fontSize: 13, lineHeight: 18, textAlign: "center", paddingHorizontal: 16 },
    mineText: { color: c.onMine, fontSize: 16, lineHeight: 22 },
    time: { alignSelf: "flex-end", color: c.muted, fontSize: 12, lineHeight: 16, marginTop: 4 },
    mineTime: { color: c.onMine },
    theirTime: { alignSelf: "flex-start" },
    muted: { color: c.muted, fontSize: 14 },
    line: { flexDirection: "row" },
    word: { flexShrink: 1 },
    after: { marginLeft: 6 },
    step: { flexDirection: "row", gap: 8, marginTop: 6 },
    mark: { width: 14, height: 20, justifyContent: "center" },
    rest: { flex: 1 },
  });
