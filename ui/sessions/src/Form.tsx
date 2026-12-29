/* What a session asks with a form: its questions, each with its options and room for one's own
 * words, answered all at once. It stands over the composer, where a message would go. */

import { Icon, useChatColors, useChatStyles, type ChatColors } from "chat-ui";
import { useEffect, useRef, useState, type ComponentRef } from "react";
import { Keyboard, Pressable, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View } from "react-native";

import type { Form, FormAnswer } from "./api";
import { formAnswers, picked, type Draft } from "./logic";

/** What the session takes as own words: this many characters, on one line. What is seen is what is sent. */
const MOST_WORDS = 1000;
const NONE: Draft = { choices: [], other: false, text: "" };

/** Give it the form's id as `key`: another form starts with nothing chosen. */
export function FormView({ form, sending, problem, onSend }: { form: Form; sending: boolean; problem: string; onSend: (answers: FormAnswer[]) => void }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const { height } = useWindowDimensions();
  // Where the keyboard is there is no room: without this it covered Send, and what was being written.
  const [keyboard, setKeyboard] = useState(0);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const places = useRef<{ question: number; field: number }[]>([]);
  const writing = useRef<number | null>(null);
  useEffect(() => {
    const shown = Keyboard.addListener("keyboardDidShow", (event) => setKeyboard(event.endCoordinates.height));
    const hidden = Keyboard.addListener("keyboardDidHide", () => setKeyboard(0));
    return () => {
      shown.remove();
      hidden.remove();
    };
  }, []);
  const toField = () => {
    const place = writing.current === null ? undefined : places.current[writing.current];
    if (place) scroll.current?.scrollTo({ y: Math.max(0, place.question + place.field - 64), animated: false });
  };
  const placed = (at: number, what: { question?: number; field?: number }) => {
    const was = places.current[at];
    places.current[at] = { question: what.question ?? was?.question ?? 0, field: what.field ?? was?.field ?? 0 };
  };
  const [drafts, setDrafts] = useState<Draft[]>(() => form.questions.map(() => NONE));
  const change = (at: number, next: Draft) => setDrafts((now) => now.map((one, i) => (i === at ? next : one)));
  const answers = formAnswers(form, drafts);
  const left = form.questions.length - drafts.filter((one, at) => formAnswers({ ...form, questions: [form.questions[at]] }, [one])).length;
  return (
    <View style={styles.box}>
      <ScrollView ref={scroll} style={{ maxHeight: (height - keyboard) * (keyboard ? 0.36 : 0.45) }} onLayout={() => keyboard > 0 && toField()} contentContainerStyle={styles.questions} keyboardShouldPersistTaps="handled">
        {form.questions.map((question, at) => {
          const draft = drafts[at];
          const role = question.multi ? "checkbox" : "radio";
          const option = (name: string, about: string, on: boolean, press: () => void) => (
            <Pressable key={name} style={[styles.option, on && styles.on]} onPress={press} disabled={sending} accessibilityRole={role} accessibilityLabel={[name, about].filter(Boolean).join(". ")} accessibilityState={{ checked: on, disabled: sending }} aria-checked={on}>
              <View style={styles.mark}>
                <Icon name={question.multi ? (on ? "boxChecked" : "box") : on ? "radioOn" : "radio"} size={22} color={colors.accent} />
              </View>
              <View style={styles.words}>
                <Text style={styles.name}>{name}</Text>
                {about ? <Text style={styles.about}>{about}</Text> : null}
              </View>
            </Pressable>
          );
          return (
            <View key={at} style={styles.question} onLayout={(event) => placed(at, { question: event.nativeEvent.layout.y })} role={question.multi ? "group" : "radiogroup"} accessibilityLabel={question.question}>
              {question.header ? <Text style={styles.about}>{question.header}</Text> : null}
              <Text style={styles.asked} accessibilityRole="header">
                {question.question}
              </Text>
              {question.multi ? <Text style={styles.about}>Choose one or more.</Text> : null}
              {question.options.map((one, index) => option(one.label, one.description || "", draft.choices.includes(index), () => change(at, picked(question, draft, index))))}
              {question.other === false ? null : option("Other", "", draft.other, () => change(at, picked(question, draft, "other")))}
              {draft.other ? (
                <TextInput
                  style={styles.field}
                  onLayout={(event) => {
                    placed(at, { field: event.nativeEvent.layout.y });
                    if (writing.current === at) toField();
                  }}
                  onFocus={() => {
                    writing.current = at;
                    toField();
                  }}
                  onBlur={() => {
                    if (writing.current === at) writing.current = null;
                  }}
                  value={draft.text} onChangeText={(text) => change(at, { ...draft, text: text.replace(/[\r\n]+/g, " ") })} maxLength={MOST_WORDS} editable={!sending} multiline autoFocus accessibilityLabel={`Your own answer: ${question.question}`} placeholder="Your own answer" placeholderTextColor={styles.about.color} />
              ) : null}
            </View>
          );
        })}
      </ScrollView>
      {problem ? (
        <Text style={styles.problem} accessibilityLiveRegion="polite">
          {problem}
        </Text>
      ) : null}
      <View style={styles.foot}>
        <Text style={[styles.about, styles.words]}>{left ? `${left} to answer` : ""}</Text>
        <Pressable style={[styles.send, (!answers || sending) && styles.off]} disabled={!answers || sending} onPress={() => answers && onSend(answers)} accessibilityRole="button" accessibilityLabel="Send the answer" accessibilityState={{ disabled: !answers || sending, busy: sending }}>
          <Text style={styles.sendText}>{sending ? "Sending…" : "Send"}</Text>
        </Pressable>
      </View>
    </View>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    box: { gap: 8 },
    questions: { gap: 18, paddingVertical: 4 },
    question: { gap: 6 },
    asked: { color: c.text, fontSize: 16, lineHeight: 22, fontWeight: "600" },
    option: { flexDirection: "row", gap: 10, minHeight: 48, padding: 10, borderWidth: 1, borderColor: c.border, borderRadius: 10 },
    on: { borderColor: c.accent, backgroundColor: c.sunken },
    mark: { width: 22, height: 22 },
    words: { flex: 1 },
    name: { color: c.text, fontSize: 16, lineHeight: 22 },
    about: { color: c.muted, fontSize: 14 },
    // Its edge in `muted`: `border` was 1.31:1 (light) and 1.25:1 (dark), and a field's edge needs 3:1 (WCAG 1.4.11).
    field: { backgroundColor: c.card, color: c.text, borderColor: c.muted, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16, maxHeight: 120 },
    problem: { color: c.danger, fontSize: 14 },
    foot: { flexDirection: "row", alignItems: "center", gap: 10 },
    send: { minHeight: 48, justifyContent: "center", paddingHorizontal: 20, borderRadius: 10, backgroundColor: c.accent },
    sendText: { color: c.onAccent, fontSize: 16, fontWeight: "700" },
    off: { opacity: 0.5 },
  });
