/* Where a message is written. What an app can add to one (files, a voice note, a skill) comes in
 * as `actions` behind the + button: this knows how they are shown, and no native module. */

import { useEffect, useRef, useState, type ComponentRef } from "react";
import { ActivityIndicator, Keyboard, Modal, PixelRatio, Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { Icon, type IconName } from "./Icon";
import { COMPACT_SLOP, SPACE, TOUCH, useChatColors, useChatStyles, type ChatColors } from "./theme";

/** Something that goes with the message. */
export type Attached = { key: string; name: string; note?: string; state: "sending" | "ready" | "failed" };
/** `detail`: how it is now, under its name. `apart`: a line over it, where another kind begins. */
export type ComposerAction = { label: string; icon: IconName; detail?: string; apart?: boolean; disabled?: boolean; onPress: () => void };
/** A voice note being recorded: sent as it is, ended and kept beside the message, or thrown away. */
export type Recording = { seconds: number; onStop: () => void; onSend: () => void; onCancel: () => void };

export type ComposerProps = {
  value: string;
  onChange: (text: string) => void;
  /** With what the field holds at that moment: the last letters may not have been drawn yet. */
  onSend: (text: string) => void;
  /** While an answer is on its way, Stop takes Send's place. */
  onStop?: () => void;
  /** What is written meanwhile waits its turn: with something to send, Send is there and not Stop. */
  queues?: boolean;
  /** The field is named by this, for a screen reader. */
  label: string;
  placeholder?: string;
  sendLabel?: string;
  sendName?: string;
  stopName?: string;
  editable?: boolean;
  /** Send is off although there is something to send. */
  blocked?: boolean;
  maxLength?: number;
  attached?: Attached[];
  onRemove?: (key: string) => void;
  /** Shown on one that could not be sent: it is sent again. */
  onRetry?: (key: string) => void;
  actions?: ComposerAction[];
  /** Start a voice note: its button stands beside Send. Absent, there is none. */
  onRecord?: () => void;
  /** Which model answers, shown while one writes. Without `onPress` it cannot be changed now. */
  model?: { label: string; /** Said after it, quieter: how hard it thinks. */ detail?: string; onPress?: () => void };
  /** Stays open with nothing written: a screen that is only for writing. */
  roomy?: boolean;
  recording?: Recording | null;
  /** Voice mode's way in: its mark in a disc beside the card, at its right, level with the card's own
   * buttons; not while the field is being written in. Absent, there is none. */
  talk?: {
    onPress: () => void;
    name?: string;
    disabled?: boolean;
    /** Voice mode is being started: the card says these words, its dots going from one to three,
     * instead of the field, and the disc is Cancel (`onCancel`) in place of the voice mark. */
    starting?: string;
    onCancel?: () => void;
    cancelName?: string;
  };
};

/** How often the starting line's dots move on. */
const DOTS_MS = 500;

function useDots(on: boolean): string {
  const [count, setCount] = useState(1);
  useEffect(() => {
    if (!on) return undefined;
    setCount(1);
    const tick = setInterval(() => setCount((now) => (now % 3) + 1), DOTS_MS);
    return () => clearInterval(tick);
  }, [on]);
  return ".".repeat(count);
}

export function Composer({ value, onChange, onSend, onStop: stop, queues = false, label, placeholder, sendLabel = "Send", sendName, stopName, editable = true, blocked = false, maxLength, attached = [], onRemove, onRetry, actions = [], onRecord, model, roomy = false, recording, talk }: ComposerProps) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const [adding, setAdding] = useState(false);
  const latest = useRef(value);
  latest.current = value;
  // While one writes, the text has the whole width and the buttons stand under it. The field keeps
  // its place in the tree, and only its margins change: moved, it would lose the keyboard.
  const field = useRef<ComponentRef<typeof TextInput>>(null);
  const [focused, setFocused] = useState(false);
  const wide = roomy || focused || value !== "";
  useEffect(() => {
    // Android's Back puts the keyboard away and leaves the field focused.
    const hidden = Keyboard.addListener("keyboardDidHide", () => field.current?.blur());
    return () => hidden.remove();
  }, []);
  const waiting = attached.some((one) => one.state === "sending");
  const something = value.trim() !== "" || attached.some((one) => one.state === "ready");
  const onStop = queues && something ? undefined : stop;
  const records = onRecord && (queues || !onStop);
  const besides = records ? 2 : 1;
  const off = blocked || !something || waiting || Boolean(recording);
  const starting = talk?.starting ? talk.starting : "";
  const dots = useDots(Boolean(starting));
  return (
    <View style={styles.composer}>
      {attached.length ? (
        <View style={styles.chips} accessibilityLabel="Attached">
          {attached.map((one) => (
            <View key={one.key} style={[styles.chip, one.state === "failed" && styles.chipFailed]}>
              {one.state === "sending" ? <ActivityIndicator size="small" /> : null}
              <View style={styles.chipWords}>
                <Text style={styles.chipName} numberOfLines={1}>
                  {one.name}
                </Text>
                {one.note ? (
                  <Text style={one.state === "failed" ? styles.failed : styles.note} numberOfLines={2}>
                    {one.note}
                  </Text>
                ) : null}
              </View>
              {onRetry && one.state === "failed" ? (
                <Pressable onPress={() => onRetry(one.key)} hitSlop={12} accessibilityRole="button" accessibilityLabel={`Send ${one.name} again`}>
                  <Text style={styles.retry}>Retry</Text>
                </Pressable>
              ) : null}
              {onRemove ? (
                <Pressable style={styles.remove} onPress={() => onRemove(one.key)} hitSlop={COMPACT_SLOP} accessibilityRole="button" accessibilityLabel={`Remove ${one.name}`}>
                  <Icon name="close" size={CHIP_MARK} color={colors.muted} />
                </Pressable>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}
      {/* The card, and voice mode's disc beside it; always in this row, so the field keeps its place. */}
      <View style={styles.row}>
      {starting ? (
        <View style={[styles.card, styles.grow, styles.line, styles.starting]} accessible accessibilityLabel={`${starting}…`}>
          {/* Said once, by its label: the moving dots are for the eye alone, never announced. */}
          <Text style={styles.startingText} numberOfLines={1} accessible={false} importantForAccessibility="no-hide-descendants" aria-hidden>
            {starting}
            {/* The dots have a place of their own: the words do not move as they change. */}
            <Text>{dots}</Text>
            <Text style={styles.hidden}>{".".repeat(3 - dots.length)}</Text>
          </Text>
        </View>
      ) : recording ? (
        <View style={[styles.card, styles.grow, styles.line]}>
          <View style={styles.dot} />
          <Text style={styles.recording} accessibilityLiveRegion="polite">{`Recording ${clock(recording.seconds)}`}</Text>
          <Pressable style={styles.plain} onPress={recording.onCancel} accessibilityRole="button" accessibilityLabel="Cancel the recording">
            <Text style={styles.plainText}>Cancel</Text>
          </Pressable>
          <Pressable style={styles.add} onPress={recording.onStop} hitSlop={4} accessibilityRole="button" accessibilityLabel="Stop the recording">
            <View style={[styles.square, styles.squareEnds]} />
          </Pressable>
          <Pressable style={styles.button} onPress={recording.onSend} accessibilityRole="button" accessibilityLabel="Send the recording">
            <SendIcon />
          </Pressable>
        </View>
      ) : (
        <View style={[styles.card, styles.grow, focused && styles.cardFocused, wide && styles.over]}>
          <TextInput
            ref={field}
            style={[styles.field, wide ? styles.fieldWide : { marginLeft: actions.length ? BESIDE + 10 : 8, marginRight: BESIDE * besides + 4 }]}
            value={value}
            onChangeText={(next) => {
              latest.current = next;
              onChange(next);
            }}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            // The placeholder is drawn over the field on one line, cut at its end ("Ask about Engl…"):
            // a field's own wraps on a phone, and its second line is cut by the field's height.
            accessibilityHint={value === "" ? placeholder : undefined}
            multiline
            maxLength={maxLength}
            editable={editable}
            autoCapitalize="sentences"
            accessibilityLabel={label}
          />
          {placeholder && value === "" ? (
            <Text
              style={[styles.placeholder, wide ? styles.placeholderWide : { left: (actions.length ? BESIDE + 10 : 8) + 6, right: BESIDE * besides + 4 + 6 }]}
              numberOfLines={1}
              ellipsizeMode="tail"
              pointerEvents="none"
              accessible={false}
              importantForAccessibility="no"
              aria-hidden
            >
              {placeholder}
            </Text>
          ) : null}
          <View style={[styles.left, wide && { right: BESIDE * besides + 10 }]} pointerEvents="box-none" {...KEEPS_FOCUS}>
            {actions.length ? (
              <Pressable style={[styles.add, !editable && styles.off]} disabled={!editable} onPress={() => setAdding(true)} hitSlop={6} accessibilityRole="button" accessibilityLabel="Attach">
                <Text style={styles.addText}>+</Text>
              </Pressable>
            ) : null}
            {model && wide ? (
              <Pressable style={[styles.model, !model.onPress && styles.modelFixed]} disabled={!model.onPress || !editable} onPress={model.onPress} accessibilityRole="button" accessibilityLabel={`Model: ${model.label}${model.detail ? `, ${model.detail}` : ""}`} accessibilityState={{ disabled: !model.onPress || !editable }}>
                <Text style={[styles.modelText, !model.onPress && styles.modelTextFixed]} numberOfLines={1}>
                  {model.label}
                  {model.detail ? <Text style={styles.modelTextFixed}>{`  ${model.detail}`}</Text> : null}
                </Text>
              </Pressable>
            ) : null}
          </View>
          <View style={styles.right} {...KEEPS_FOCUS}>
            {records ? (
              <Pressable style={[styles.add, !editable && styles.off]} disabled={!editable} onPress={onRecord} hitSlop={6} accessibilityRole="button" accessibilityLabel="Record a voice note">
                <Icon name="mic" size={22} color={colors.accent} />
              </Pressable>
            ) : null}
            {onStop ? (
              <Pressable style={[styles.button, styles.stop]} onPress={onStop} accessibilityRole="button" accessibilityLabel={stopName ?? "Stop"}>
                <View style={styles.square} />
              </Pressable>
            ) : (
              <Pressable style={[styles.button, off && styles.off]} disabled={off} onPress={() => onSend(latest.current)} hitSlop={6} accessibilityRole="button" accessibilityLabel={sendName ?? sendLabel} accessibilityState={{ disabled: off }}>
                <SendIcon />
              </Pressable>
            )}
          </View>
        </View>
      )}
      {/* Gone while one writes (the keyboard up): the field has the whole width then. */}
      {talk && starting ? (
        <Pressable
          style={[styles.add, styles.talk]}
          disabled={!talk.onCancel}
          onPress={talk.onCancel}
          hitSlop={6}
          accessibilityRole="button"
          accessibilityLabel={talk.cancelName ?? "Cancel voice mode"}
        >
          <Icon name="close" size={22} color={colors.accent} />
        </Pressable>
      ) : talk && !focused ? (
        <Pressable
          style={[styles.add, styles.talk, (talk.disabled || !editable) && styles.off]}
          disabled={talk.disabled || !editable}
          onPress={talk.onPress}
          hitSlop={6}
          accessibilityRole="button"
          accessibilityLabel={talk.name ?? "Talk instead of typing"}
          accessibilityState={{ disabled: Boolean(talk.disabled || !editable) }}
        >
          <Icon name="voice" size={22} color={colors.accent} />
        </Pressable>
      ) : null}
      </View>
      <Modal visible={adding} transparent animationType="none" onRequestClose={() => setAdding(false)}>
        <Pressable style={styles.shade} onPress={() => setAdding(false)} accessibilityLabel="Close">
          <View style={styles.sheet} accessibilityRole="menu">
            {actions.map((action) => (
              <Pressable
                key={action.label}
                style={[styles.choice, action.apart && styles.apart, action.disabled && styles.off]}
                disabled={action.disabled}
                accessibilityRole="menuitem"
                accessibilityLabel={action.detail ? `${action.label}, ${action.detail}` : action.label}
                accessibilityState={{ disabled: Boolean(action.disabled) }}
                onPress={() => {
                  // Out of the way first: what follows opens something of its own.
                  setAdding(false);
                  action.onPress();
                }}
              >
                <Icon name={action.icon} />
                <View style={styles.chipWords}>
                  <Text style={styles.choiceText}>{action.label}</Text>
                  {action.detail ? <Text style={styles.note}>{action.detail}</Text> : null}
                </View>
              </Pressable>
            ))}
          </View>
        </Pressable>
      </Modal>
    </View>
  );
}

/* Drawn, so that it looks the same on every phone: a letter such as 🎤 is each maker's own. The
 * microphone is the Icon's; the plane is drawn here until the Icon has one. */

/** A paper plane. */
function SendIcon() {
  const styles = useChatStyles(makeStyles);
  return (
    <View style={styles.plane}>
      <View style={styles.wing} />
      <View style={[styles.wing, styles.wingLow]} />
    </View>
  );
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

/** A button, and what is left between it and the card's edge. */
const SIZE = 36;
const EDGE = 10;

/** A button and the gap after it: what the field leaves free on a side with one. */
const BESIDE = 44;

/** A chip's remove mark, the 18 it was drawn at. Its button is padded out to `TOUCH.compact` around it,
 * with `COMPACT_SLOP` beyond on a phone (a browser has no `hitSlop`, so there the 36 is the target, over
 * WCAG 2.5.8's 24), and takes the padding back in margins: the chip is drawn as large as before. */
const CHIP_MARK = SPACE.l + SPACE.xxs;
const CHIP_MARK_PAD = (TOUCH.compact - CHIP_MARK) / 2;

/** In a browser a press takes the focus from the field first: it would close, and the button would
 * be gone before the press ended. A phone leaves the focus where it is. */
const KEEPS_FOCUS = Platform.OS === "web" ? ({ onMouseDown: (event: { preventDefault: () => void }) => event.preventDefault() } as object) : {};

const GROWS = Platform.OS === "web" ? ({ fieldSizing: "content" } as object) : {};

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    composer: { gap: 8, padding: 10 },
    row: { flexDirection: "row", alignItems: "flex-end", gap: 8 },
    grow: { flex: 1, minWidth: 0 },
    // Level with the card's buttons: as far from the row's foot as they are from the card's.
    talk: { marginBottom: EDGE + 1 },
    // As tall as the field it stands in for, so the row does not move when voice mode starts.
    starting: { minHeight: Math.max(54, Math.ceil(24 * PixelRatio.getFontScale()) + 30) + 2, paddingLeft: 20 },
    startingText: { flex: 1, color: c.muted, fontSize: 16, lineHeight: 24 },
    hidden: { opacity: 0 },
    // Where the field's own text starts: its margin and padding, on one line at its first line.
    placeholder: { position: "absolute", top: 15, color: c.muted, fontSize: 16, lineHeight: 24 },
    placeholderWide: { left: 16, right: 16, top: 14, lineHeight: 23 },
    card: { backgroundColor: c.card, borderColor: c.border, borderWidth: 1, borderRadius: 28 },
    cardFocused: { borderColor: c.muted },
    line: { flexDirection: "row", alignItems: "center", gap: 8, padding: EDGE, paddingLeft: 18 },
    over: { paddingBottom: EDGE + SIZE },
    left: { position: "absolute", left: EDGE, bottom: EDGE, flexDirection: "row", alignItems: "center", gap: 8 },
    right: { position: "absolute", right: EDGE, bottom: EDGE, flexDirection: "row", gap: 8 },
    // The card is what is seen: the field has no edge of its own, in a browser's focus either.
    field: { height: Math.max(54, Math.ceil(24 * PixelRatio.getFontScale()) + 30), color: c.text, backgroundColor: "transparent", borderWidth: 0, outlineWidth: 0, includeFontPadding: false, paddingHorizontal: 6, paddingVertical: 15, fontSize: 16, lineHeight: 24, textAlignVertical: "center" },
    // "auto", not undefined: a phone keeps the last height it was given, and the text would scroll
    // behind one line. A browser's field only follows its text when told to.
    fieldWide: { height: "auto", ...GROWS, maxHeight: 240, paddingHorizontal: 16, paddingTop: 14, paddingBottom: 10, fontSize: 16, lineHeight: 23, textAlignVertical: "top" },
    button: { width: SIZE, height: SIZE, borderRadius: SIZE / 2, backgroundColor: c.accent, justifyContent: "center", alignItems: "center" },
    model: { flexShrink: 1, height: SIZE, borderRadius: SIZE / 2, backgroundColor: c.sunken, paddingHorizontal: 14, justifyContent: "center" },
    modelFixed: { backgroundColor: "transparent", paddingHorizontal: 4 },
    modelText: { color: c.text, fontSize: 14, fontWeight: "500" },
    modelTextFixed: { color: c.muted, fontWeight: "400" },
    square: { width: 14, height: 14, borderRadius: 2, backgroundColor: c.onAccent },
    squareEnds: { backgroundColor: c.danger },
    // Two triangles that meet at the nose, with the fold between them.
    plane: { width: 20, height: 20, justifyContent: "center", gap: 2, marginLeft: 3 },
    wing: { width: 0, height: 0, borderLeftWidth: 20, borderLeftColor: "transparent", borderBottomWidth: 9, borderBottomColor: c.onAccent, transform: [{ scaleX: -1 }] },
    wingLow: { borderBottomWidth: 0, borderTopWidth: 9, borderTopColor: c.onAccent },
    stop: { backgroundColor: c.danger },
    off: { opacity: 0.5 },
    add: { width: SIZE, height: SIZE, borderRadius: SIZE / 2, backgroundColor: c.sunken, alignItems: "center", justifyContent: "center" },
    addText: { color: c.accent, fontSize: 22, lineHeight: 26 },
    chips: { gap: 6 },
    chip: { flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: c.card, borderColor: c.border, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8 },
    chipFailed: { borderColor: c.danger },
    chipWords: { flex: 1 },
    remove: { padding: CHIP_MARK_PAD, margin: -CHIP_MARK_PAD },
    chipName: { color: c.text, fontSize: 14, fontWeight: "600" },
    note: { color: c.muted, fontSize: 13 },
    failed: { color: c.danger, fontSize: 13 },
    retry: { color: c.accent, fontSize: 16, fontWeight: "600" },
    dot: { width: 12, height: 12, borderRadius: 6, backgroundColor: c.danger, alignSelf: "center" },
    recording: { flex: 1, color: c.text, fontSize: 16, alignSelf: "center" },
    plain: { minHeight: SIZE, justifyContent: "center", paddingHorizontal: 10 },
    plainText: { color: c.accent, fontSize: 16, fontWeight: "600" },
    shade: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.35)" },
    sheet: { backgroundColor: c.card, borderTopLeftRadius: 16, borderTopRightRadius: 16, paddingVertical: 10, paddingBottom: 28 },
    choice: { flexDirection: "row", alignItems: "center", gap: 16, minHeight: 52, paddingHorizontal: 22, paddingVertical: 12 },
    apart: { borderTopWidth: 1, borderTopColor: c.border },
    choiceText: { color: c.text, fontSize: 16 },
  });
