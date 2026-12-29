/* Voice mode's bar: it takes the composer's place while the person talks.
 *
 * - a state line with a text mark and its words (● listening, ◌ waiting, ▶ speaking, ⏸ paused), never
 *   colour alone; it wraps rather than being cut, and takes the focus when the bar opens;
 * - a level of five plain bars, hidden from screen readers, on its own line;
 * - Done while the person is heard; the words to check, with Say it again, Add to it and Send (the
 *   focus goes to Send, not the field: a phone's keyboard would cover the bar); Stop while the answer
 *   is read;
 * - hands-free, nothing to press between turns; Mute (the microphone off; an answer being read goes on
 *   to its end) and Unmute; On hold, by the app (the screen left, 2 minutes with nothing heard,
 *   another sound), with Resume; End (voice mode off, back to the composer); "Check before sending",
 *   wrapping;
 * - a failure in the danger colour, with what to do; refused, the microphone offers the phone's
 *   settings. What a screen reader is told is the loop's (`announcedFor` and the failures).
 * Its words are the app's (`VoiceTexts`), its colours the chat's (`ChatTheme`). */

import { useEffect, useRef, type ComponentRef, type ReactNode, type Ref, type RefObject } from "react";
import { AccessibilityInfo, findNodeHandle, Linking, Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { Icon, type IconName } from "../Icon";
import { SPACE, useChatColors, useChatStyles, type ChatColors } from "../theme";
import { meterShare, stateLine } from "./logic";
import { BARGE_BY_VOICE, type Voice } from "./use-voice";

export type VoiceBarProps = {
  voice: Voice;
  /** Who answers: a name. */
  who: string;
  /** Voice mode off: the composer comes back, with the words being checked in it. */
  onEnd: (draft: string) => void;
  /** While the answer is awaited, what the screen already shows of it, in the place of the state line. */
  waiting?: ReactNode;
  /** Before each control's name, when the screen has more than one bar. */
  namePrefix?: string;
};

export function VoiceBar({ voice, who, onEnd, waiting, namePrefix = "" }: VoiceBarProps) {
  const styles = useChatStyles(makeStyles);
  const { state, loop, check, setCheck, texts, options } = voice;
  const controls = texts.controls;
  const line = useRef<ComponentRef<typeof Text>>(null);
  const send = useRef<ComponentRef<typeof View>>(null);
  // Over an ear's line the loop says whether speaking over the answer stops it; else the web's microphone does.
  const said = stateLine(state.phase, who, texts, state.talkOver ?? BARGE_BY_VOICE, state.paused, state.muted);
  const muted = (state.phase === "paused" && state.paused === "muted") || state.muted;
  const listening = state.phase === "listening" || state.phase === "hearing";

  useEffect(() => {
    const timer = setTimeout(() => moveFocus(line), 0);
    return () => clearTimeout(timer);
  }, []);
  // The control pressed may be gone (Send, Stop, Mute): the bar keeps the focus, and on the web it
  // is scrolled into view, so Stop is on the screen while the answer is read.
  const bar = useRef<ComponentRef<typeof View>>(null);
  useEffect(() => {
    if (Platform.OS !== "web") return undefined;
    const timer = setTimeout(() => {
      const page = (globalThis as { document?: Document }).document;
      const box = bar.current as unknown as HTMLElement | null;
      if (!page || !box) return;
      if (!page.activeElement || page.activeElement === page.body) moveFocus(bar);
      if (state.phase === "speaking" && (options.scrollIntoView ?? true)) box.scrollIntoView?.({ block: "nearest" });
    }, 0);
    return () => clearTimeout(timer);
  }, [state.phase]);
  useEffect(() => {
    if (state.phase !== "checking") return undefined;
    const timer = setTimeout(() => moveFocus(send), 0);
    return () => clearTimeout(timer);
  }, [state.phase]);

  const end = () => onEnd(loop.takeDraft());
  const named = (one: { label: string; name: string }) => ({ label: one.label, name: `${namePrefix}${one.name}` });

  return (
    <View ref={bar} style={styles.bar} accessibilityLabel={`${namePrefix}${controls.bar}`}>
      {state.phase === "sending" && waiting ? (
        waiting
      ) : (
        <Text ref={line} style={styles.state}>
          <Text style={styles.mark} accessibilityElementsHidden importantForAccessibility="no">{`${said.mark} `}</Text>
          {said.words}
        </Text>
      )}
      {listening ? <Level level={state.level} /> : null}
      {state.failure ? (
        <Text accessibilityLiveRegion="polite" style={styles.failure}>
          {state.failure}
        </Text>
      ) : null}
      {state.denied && Platform.OS !== "web" ? <VoiceButton ghost {...named(controls.openSettings)} onPress={() => void Linking.openSettings()} /> : null}
      {state.phase === "checking" ? (
        <>
          <Draft value={state.draft} onChangeText={(text) => loop.setDraft(text)} name={`${namePrefix}${controls.draft}`} />
          <View style={styles.row}>
            <VoiceButton ghost {...named(controls.again)} onPress={() => loop.again()} />
            <VoiceButton ghost {...named(controls.addTo)} onPress={() => loop.addTo()} />
            <VoiceButton {...named(controls.send)} focusRef={send} disabled={!state.draft.trim()} onPress={() => loop.sendChecked()} />
          </View>
        </>
      ) : null}
      {state.phase === "showing" ? <Text style={styles.heard}>{`“${state.draft}”`}</Text> : null}
      <View style={styles.row}>
        {state.phase === "hearing" ? <VoiceButton {...named(controls.done)} onPress={() => loop.done()} /> : null}
        {state.phase === "speaking" ? <VoiceButton icon="stop" {...named(controls.stop(who))} onPress={() => loop.stop()} /> : null}
        {muted ? <VoiceButton icon="mic" ghost={state.phase !== "paused"} {...named(controls.unmute)} onPress={() => loop.resume()} /> : null}
        {state.phase === "paused" && !muted ? <VoiceButton {...named(controls.resume)} onPress={() => loop.resume()} /> : null}
        {(options.showHearRest ?? true) && (state.phase === "listening" || state.phase === "paused") && state.reading?.stopped && state.reading.heard < state.reading.sentences.length ? (
          <VoiceButton ghost {...named(controls.hearRest(who))} onPress={() => loop.hearRest()} />
        ) : null}
        {state.phase !== "paused" && state.phase !== "checking" && !muted ? <VoiceButton icon="micOff" ghost {...named(controls.mute)} onPress={() => loop.pause("muted")} /> : null}
        <VoiceButton icon="close" ghost {...named(controls.end)} onPress={end} />
        <VoiceCheck {...named(controls.check)} checked={check} onChange={setCheck} />
      </View>
    </View>
  );
}

/** Five plain bars: the app hears something. Not for a screen reader. */
function Level({ level }: { level: number | undefined }) {
  const styles = useChatStyles(makeStyles);
  const share = meterShare(level);
  return (
    <View style={styles.level} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {[0.15, 0.35, 0.55, 0.75, 0.9].map((step, index) => (
        <View key={index} style={[styles.levelBar, { height: 6 + index * 4 }, share >= step && styles.levelOn]} />
      ))}
    </View>
  );
}

/** A 48 dp button: filled in the accent colour, or a ghost with a border; an icon before its word. */
function VoiceButton({ label, name, onPress, disabled, ghost, focusRef, icon }: { label: string; name: string; onPress: () => void; disabled?: boolean; ghost?: boolean; focusRef?: Ref<ComponentRef<typeof View>>; icon?: IconName }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  return (
    <Pressable
      ref={focusRef}
      accessibilityRole="button"
      accessibilityLabel={name || label}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.button, ghost && styles.ghost, disabled && styles.disabled, pressed && styles.pressed]}
    >
      <View style={styles.buttonLine}>
        {icon ? <Icon name={icon} size={20} color={ghost ? colors.text : colors.onAccent} /> : null}
        <Text style={[styles.buttonText, ghost && styles.ghostText]}>{label}</Text>
      </View>
    </Pressable>
  );
}

/** A choice that is on or off: the Icon's box, ticked or not, and its word. A 48 dp row. */
function VoiceCheck({ label, name, checked, onChange }: { label: string; name: string; checked: boolean; onChange: (next: boolean) => void }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel={name || label}
      accessibilityState={{ checked }}
      // The web reads the state from aria-checked, which accessibilityState does not set there.
      aria-checked={checked}
      onPress={() => onChange(!checked)}
      style={({ pressed }) => [styles.check, pressed && styles.pressed]}
    >
      <Icon name={checked ? "boxChecked" : "box"} color={colors.accent} />
      <Text style={styles.checkLabel}>{label}</Text>
    </Pressable>
  );
}

function Draft({ value, onChangeText, name }: { value: string; onChangeText: (text: string) => void; name: string }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  return (
    <TextInput
      value={value}
      onChangeText={onChangeText}
      multiline
      autoCapitalize="sentences"
      accessibilityLabel={name}
      placeholderTextColor={colors.muted}
      selectionColor={colors.accent}
      cursorColor={colors.accent}
      style={styles.draft}
    />
  );
}

/** A screen reader's focus to an element: after a control that had focus goes away, the focus is put
 * somewhere on purpose instead of falling to the top of the screen. */
function moveFocus(ref: RefObject<unknown>): void {
  const target = ref.current as { focus?: () => void } | null;
  if (!target) return;
  if (Platform.OS === "web") {
    // A line of text is not focusable on the web until it is told it may be.
    const element = target as { hasAttribute?: (name: string) => boolean; setAttribute?: (name: string, value: string) => void };
    if (element.setAttribute && element.hasAttribute && !element.hasAttribute("tabindex")) element.setAttribute("tabindex", "-1");
    target.focus?.();
    return;
  }
  try {
    const node = findNodeHandle(target as Parameters<typeof findNodeHandle>[0]);
    if (node) AccessibilityInfo.setAccessibilityFocus?.(node);
  } catch {
    /* not on a screen any more */
  }
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    bar: { gap: 8, padding: 12, borderWidth: 1, borderColor: c.border, borderRadius: 12, backgroundColor: c.card },
    state: { color: c.text, fontSize: 16, fontWeight: "600" },
    mark: { color: c.text },
    heard: { color: c.muted, fontSize: 15 },
    failure: { fontSize: 15, color: c.danger },
    draft: { minHeight: 64, borderWidth: 1, borderColor: c.border, borderRadius: 8, padding: 10, fontSize: 16, color: c.text, textAlignVertical: "top" },
    row: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 },
    level: { flexDirection: "row", alignItems: "flex-end", gap: 4, height: 24 },
    levelBar: { width: 8, borderRadius: 2, backgroundColor: c.border },
    levelOn: { backgroundColor: c.accent },
    button: { minHeight: 48, justifyContent: "center", backgroundColor: c.accent, paddingVertical: 10, paddingHorizontal: 14, borderRadius: 8, alignSelf: "flex-start" },
    ghost: { backgroundColor: "transparent", borderWidth: 1, borderColor: c.border },
    disabled: { opacity: 0.55 },
    pressed: { opacity: 0.8 },
    buttonText: { color: c.onAccent, fontSize: 15, fontWeight: "600" },
    ghostText: { color: c.text, fontWeight: "500" },
    check: { minHeight: 48, flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 4, alignSelf: "flex-start", flexShrink: 1, maxWidth: "100%" },
    buttonLine: { flexDirection: "row", alignItems: "center", gap: SPACE.s },
    checkLabel: { fontSize: 15, color: c.text, flexShrink: 1 },
  });
