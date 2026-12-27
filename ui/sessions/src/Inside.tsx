/* What runs inside a conversation - the sessions it opened, its subagents, the commands it left in
 * the background - looked at over the chat and closed again: only what runs now, from the line over
 * the chat, or the finished ones too, from its menu. Nothing can be written to from here. */

import { Icon, LINE, SPACE, Theirs, useChatColors, useChatStyles, type ChatColors, type IconName } from "chat-ui";
import { useEffect, useRef, useState, type ComponentRef } from "react";
import { ActivityIndicator, FlatList, Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { lookInside, type Connection, type Inside, type Looked, type MachineSession } from "./api";
import { ago, sessionActive, sessionHeading, stepLine } from "./logic";
import { Panel } from "./Panels";

const LOOK_MS = 3000;
/** Drawn as chat-ui's steps are, not the text marks ▸ ✓ ✗ –, which change with the font. */
const MARK: Record<string, IconName> = { running: "running", done: "check", failed: "fail", stopped: "dash" };

/** A state's icon, in the danger colour when it failed; nothing for a state it has no icon of. */
function Mark({ state, size }: { state: string; size: number }) {
  const colors = useChatColors();
  const name: IconName | undefined = state === "needs" ? "hand" : MARK[state];
  return name ? <Icon name={name} size={size} color={state === "failed" ? colors.danger : colors.text} /> : null;
}
const KIND: Record<Inside["kind"], string> = { agent: "Subagent", command: "Command" };

type Entry = { key: string; title: string; under: string; mark: string; open: () => void };

export function InsidePanel({ connection, sid, all, rows, sessions, problem, onSession, onClose }: {
  connection: Connection;
  sid: string;
  /** The finished ones too. */
  all: boolean;
  /** null: not read yet. */
  rows: Inside[] | null;
  sessions: MachineSession[];
  problem: string;
  onSession: (session: MachineSession) => void;
  onClose: () => void;
}) {
  const styles = useChatStyles(makeStyles);
  const [looking, setLooking] = useState<Inside | null>(null);
  if (looking) return <Look connection={connection} sid={sid} one={looking} onBack={() => setLooking(null)} onClose={onClose} />;
  const entries: Entry[] = [
    ...sessions.filter((one) => all || sessionActive(one)).map((one) => ({
      key: one.sid,
      title: sessionHeading(one).heading,
      under: ["Session", one.needs ? "needs you" : one.status, ago(one.updated_at)].filter(Boolean).join(" · "),
      mark: one.needs ? "needs" : one.status === "busy" ? "running" : "done",
      open: () => onSession(one),
    })),
    ...(rows || []).filter((one) => all || one.state === "running").map((one) => ({
      key: one.id,
      title: one.name,
      under: [KIND[one.kind], one.state, ago(one.at)].filter(Boolean).join(" · "),
      mark: one.state,
      open: () => setLooking(one),
    })),
  ];
  return (
    <Panel title={all ? "Agents and commands" : "Running now"} onClose={onClose}>
      {problem ? <Text style={styles.problem}>{problem}</Text> : !rows ? <ActivityIndicator style={styles.wait} /> : null}
      <FlatList
        data={entries}
        keyExtractor={(one) => one.key}
        ListEmptyComponent={rows ? <Text style={styles.note}>{all ? "No sessions, subagents or commands." : "Nothing is running now. What finished is in the menu, under Agents and commands."}</Text> : undefined}
        renderItem={({ item }) => (
          <Pressable style={styles.row} onPress={item.open} accessibilityRole="button" accessibilityLabel={`${item.title}, ${item.under}`}>
            <View style={styles.mark}>
              <Mark state={item.mark} size={LINE.body.lineHeight} />
            </View>
            <View style={styles.words}>
              <Text style={styles.name} numberOfLines={2}>
                {item.title}
              </Text>
              <Text style={styles.note} numberOfLines={1}>
                {item.under}
              </Text>
            </View>
          </Pressable>
        )}
      />
    </Panel>
  );
}

/** One of them, read again while it runs. */
function Look({ connection, sid, one, onBack, onClose }: { connection: Connection; sid: string; one: Inside; onBack: () => void; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const [now, setNow] = useState<Looked | null>(null);
  const [problem, setProblem] = useState("");
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  /** Whoever scrolled up is reading: what arrives does not pull them down. */
  const atEnd = useRef(true);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      let again = true;
      try {
        const found = await lookInside(connection, sid, one.id);
        if (!live) return;
        setNow(found);
        setProblem("");
        again = found.state === "running";
      } catch (error) {
        if (!live) return;
        setProblem((error as { message?: string }).message || "Could not look at it.");
      }
      if (again) timer = setTimeout(look, LOOK_MS);
    };
    void look();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [connection, sid, one.id]);
  const state = now?.state || one.state;
  return (
    <Panel title={KIND[one.kind]} onClose={onClose} onBack={onBack}>
      <Text style={styles.name} numberOfLines={3}>
        {one.name}
      </Text>
      <View style={styles.marked}>
        <Mark state={state} size={LINE.body.lineHeight - SPACE.xxs} />
        <Text style={styles.note}>{state}</Text>
      </View>
      {one.kind === "command" && one.about && one.about !== one.name ? (
        <Text style={[styles.note, styles.mono]} numberOfLines={3}>
          {one.about}
        </Text>
      ) : null}
      {problem ? <Text style={styles.problem}>{problem}</Text> : !now ? <ActivityIndicator style={styles.wait} /> : null}
      {now ? (
        <ScrollView
          ref={scroll}
          style={styles.look}
          contentContainerStyle={styles.steps}
          scrollEventThrottle={100}
          onScroll={({ nativeEvent: at }) => {
            atEnd.current = at.contentOffset.y + at.layoutMeasurement.height >= at.contentSize.height - 40;
          }}
          onContentSizeChange={() => atEnd.current && scroll.current?.scrollToEnd({ animated: false })}
        >
          {now.steps ? (
            now.steps.length ? (
              now.steps.map((step, index) =>
                step.kind === "text" ? (
                  <Theirs key={`${step.at}-${index}`} text={step.text} />
                ) : (
                  <View key={`${step.at}-${index}`} style={styles.marked} accessible accessibilityLabel={`${stepLine(step)}, ${step.state}`}>
                    <Mark state={step.state} size={LINE.body.lineHeight - SPACE.xxs} />
                    <Text style={[styles.note, { flexShrink: 1 }]}>{stepLine(step)}</Text>
                  </View>
                ),
              )
            ) : (
              <Text style={styles.note}>It has done nothing yet.</Text>
            )
          ) : (
            <Text style={[styles.output, styles.mono]} selectable>
              {now.output?.trim() || "No output."}
            </Text>
          )}
        </ScrollView>
      ) : null}
    </Panel>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    row: { flexDirection: "row", gap: 10, minHeight: 52, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: c.border },
    mark: { width: 24, alignItems: "center", paddingTop: SPACE.xxs },
    marked: { flexDirection: "row", alignItems: "center", gap: SPACE.xs },
    words: { flex: 1, gap: 2 },
    name: { color: c.text, fontSize: 16, fontWeight: "600" },
    note: { color: c.muted, fontSize: 14 },
    problem: { color: c.danger, fontSize: 14 },
    wait: { marginVertical: 20 },
    look: { flexGrow: 0, flexShrink: 1 },
    steps: { gap: 8, paddingBottom: 8 },
    output: { color: c.text, fontSize: 13, lineHeight: 18, backgroundColor: c.sunken, borderRadius: 8, padding: 10 },
    mono: { fontFamily: Platform.select({ ios: "Menlo", default: "monospace" }) },
  });
