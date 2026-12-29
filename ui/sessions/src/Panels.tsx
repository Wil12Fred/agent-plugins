/* What a session can be given besides words: a skill to call, the connectors its project loads,
 * the model it goes on with. Each a list over the screen. */

import { useChatStyles, type ChatColors } from "chat-ui";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ActivityIndicator, FlatList, Modal, Pressable, StyleSheet, Switch, Text, TextInput, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { ALL, choicesOf, howMany, passes, QUESTIONS, SHOWN, toggled, type Filters, type Question, type Row, type Shown } from "./filters";
import { hasReset, levelOf, limitWords, ordered, type PlanLimit } from "./limits";
import { connectorNote, effortWord, modeChoices, modeWords } from "./logic";
import { listConnectors, listSkills, switchConnector, type Connection, type Connector, type ModelChoice, type Skill } from "./api";

const said = (error: unknown, otherwise: string) => (error as { message?: string }).message || otherwise;

/** `onBack`: it was opened from another, which Back returns to; Close still closes both. */
export function Panel({ title, note, onClose, onBack, children }: { title: string; note?: string; onClose: () => void; onBack?: () => void; children: ReactNode }) {
  const styles = useChatStyles(makeStyles);
  const insets = useSafeAreaInsets();
  return (
    <Modal visible transparent animationType="none" onRequestClose={onBack || onClose}>
      <View style={styles.shade}>
        <Pressable style={styles.above} onPress={onClose} accessibilityLabel={`Close ${title}`} />
        <View style={[styles.panel, { paddingBottom: insets.bottom + 12 }]}>
          <View style={styles.head}>
            {onBack ? (
              <Pressable onPress={onBack} hitSlop={12} accessibilityRole="button" accessibilityLabel="All">
                <Text style={styles.link}>‹ All</Text>
              </Pressable>
            ) : null}
            <Text style={styles.title} accessibilityRole="header">
              {title}
            </Text>
            <Pressable onPress={onClose} hitSlop={12} accessibilityRole="button" accessibilityLabel="Close">
              <Text style={styles.link}>Close</Text>
            </Pressable>
          </View>
          {note ? <Text style={styles.note}>{note}</Text> : null}
          {children}
        </View>
      </View>
    </Modal>
  );
}

/** What the list is narrowed by: a tab for each question, several answers in each. It is applied
 * as it is chosen, so the list behind and the count say what it does. */
export function FiltersPanel<S>({ rows, listed, filters, onChange, shown, counts, count, onShown, onClose }: {
  rows: Row<S>[];
  /** Those of them that are looked at now. */
  listed: Row<S>[];
  filters: Filters;
  onChange: (filters: Filters) => void;
  shown: Shown;
  /** How many each would show; undefined: not read yet. */
  counts: Partial<Record<Shown, number>>;
  /** How many are listed as it is now; undefined while they are read. */
  count: number | undefined;
  onShown: (shown: Shown) => void;
  onClose: () => void;
}) {
  const styles = useChatStyles(makeStyles);
  const [tab, setTab] = useState<Question | "status">("origin");
  const question: Question = tab === "status" ? "origin" : tab;
  const choices = choicesOf(rows, question, filters, listed);
  const changed = howMany(filters) > 0 || shown !== "active";
  return (
    <Panel title="Filters" onClose={onClose}>
      <View style={styles.tabs} accessibilityRole="tablist">
        {QUESTIONS.map(({ id, label }) => {
          const on = filters[id].length;
          return (
            <Pressable key={id} style={[styles.tab, tab === id && styles.tabOn]} onPress={() => setTab(id)} accessibilityRole="tab" accessibilityLabel={on ? `${label}, ${on} chosen` : label} accessibilityState={{ selected: tab === id }} aria-selected={tab === id}>
              <Text style={[styles.tabText, tab === id && styles.tabTextOn]}>{on ? `${label} (${on})` : label}</Text>
            </Pressable>
          );
        })}
        <Pressable style={[styles.tab, tab === "status" && styles.tabOn]} onPress={() => setTab("status")} accessibilityRole="tab" accessibilityLabel="Status" accessibilityState={{ selected: tab === "status" }} aria-selected={tab === "status"}>
          <Text style={[styles.tabText, tab === "status" && styles.tabTextOn]}>Status</Text>
        </Pressable>
      </View>
      {tab === "status" ? (
        <View style={styles.choices} accessibilityRole="radiogroup" accessibilityLabel="Status">
          {SHOWN.map(({ id, label }) => (
            <Pressable key={id} style={styles.option} onPress={() => onShown(id)} accessibilityRole="radio" accessibilityState={{ checked: id === shown }} aria-checked={id === shown} accessibilityLabel={counts[id] === undefined ? label : `${label}, ${counts[id]}`}>
              <View style={[styles.box, styles.round, id === shown && styles.boxOn]}>{id === shown ? <View style={styles.dot} /> : null}</View>
              <Text style={[styles.optionText, styles.words]}>{label}</Text>
              <Text style={styles.note}>{counts[id] ?? ""}</Text>
            </Pressable>
          ))}
        </View>
      ) : (
      <FlatList
        data={choices}
        keyExtractor={(one) => one.value}
        style={styles.choices}
        renderItem={({ item }) => {
          const on = filters[question].includes(item.value);
          return (
            <Pressable style={styles.option} onPress={() => onChange(toggled(filters, question, item.value))} accessibilityRole="checkbox" accessibilityState={{ checked: on }} aria-checked={on} accessibilityLabel={`${item.label}, ${item.count}`}>
              <View style={[styles.box, on && styles.boxOn]}>{on ? <Text style={styles.tick}>✓</Text> : null}</View>
              <View style={{ flex: 1 }}>
                <Text style={[styles.optionText, !item.count && !on && styles.optionNone]} numberOfLines={1}>
                  {item.label}
                </Text>
                {item.note ? (
                  <Text style={styles.note} numberOfLines={1} ellipsizeMode="head">
                    {item.note}
                  </Text>
                ) : null}
              </View>
              <Text style={styles.note}>{item.count}</Text>
            </Pressable>
          );
        }}
      />
      )}
      <View style={styles.foot}>
        <Pressable
          onPress={() => {
            onChange(ALL);
            onShown("active");
          }}
          disabled={!changed}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityState={{ disabled: !changed }}
          style={!changed && { opacity: 0.4 }}
        >
          <Text style={styles.link}>Clear all</Text>
        </Pressable>
        <Pressable style={styles.done} onPress={onClose} accessibilityRole="button">
          <Text style={styles.doneText}>{count === undefined ? "Show archived" : `Show ${count}`}</Text>
        </Pressable>
      </View>
    </Panel>
  );
}

export function SkillsPanel({ connection, engine, cwd, onPick, onClose }: { connection: Connection; engine: string; cwd: string; onPick: (skill: Skill, all: Skill[]) => void; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const [skills, setSkills] = useState<Skill[] | null>(null);
  const [search, setSearch] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    let live = true;
    listSkills(connection, engine, cwd).then(
      (found) => live && setSkills(found.skills),
      (error) => live && setProblem(said(error, "Could not read the skills.")),
    );
    return () => {
      live = false;
    };
  }, [connection, engine, cwd]);
  const wanted = search.trim().toLowerCase();
  const shown = (skills || []).filter((one) => `${one.name} ${one.description}`.toLowerCase().includes(wanted));
  return (
    <Panel title="Skills" onClose={onClose}>
      {skills && skills.length > 6 ? <TextInput style={styles.field} value={search} onChangeText={setSearch} placeholder="Search skills" placeholderTextColor={styles.note.color} autoCapitalize="none" accessibilityLabel="Search skills" /> : null}
      {problem ? <Text style={styles.problem}>{problem}</Text> : !skills ? <ActivityIndicator style={styles.wait} /> : null}
      <FlatList
        data={shown}
        keyExtractor={(one) => one.call}
        keyboardShouldPersistTaps="handled"
        ListEmptyComponent={skills ? <Text style={styles.note}>{wanted ? "Nothing matches." : "No skills here."}</Text> : undefined}
        renderItem={({ item }) => (
          <Pressable style={styles.row} onPress={() => onPick(item, skills || [])} accessibilityRole="button" accessibilityLabel={item.name}>
            <Text style={styles.name}>{item.call}</Text>
            {item.description ? (
              <Text style={styles.note} numberOfLines={3}>
                {item.description}
              </Text>
            ) : null}
          </Pressable>
        )}
      />
    </Panel>
  );
}

export function ConnectorsPanel({ connection, engine, cwd, onClose }: { connection: Connection; engine: string; cwd: string; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const [rows, setRows] = useState<Connector[] | null>(null);
  const [changing, setChanging] = useState("");
  const [problem, setProblem] = useState("");
  const load = useCallback(() => {
    setProblem("");
    listConnectors(connection, engine, cwd).then(
      (found) => setRows(found.connectors),
      (error) => setProblem(said(error, "Could not read the connectors.")),
    );
  }, [connection, engine, cwd]);
  useEffect(load, [load]);

  const held = useRef(false);
  async function change(one: Connector, on: boolean) {
    if (held.current) return;
    held.current = true;
    setChanging(one.url);
    setProblem("");
    try {
      await switchConnector(connection, engine, cwd, one.url, on);
      setRows((now) => (now || []).map((row) => (row.url === one.url ? { ...row, on } : row)));
    } catch (error) {
      setProblem(said(error, "It was not changed."));
    } finally {
      held.current = false;
      setChanging("");
    }
  }

  const fixed = rows?.some((one) => !one.switchable);
  return (
    <Panel
      title="Connectors"
      note={fixed ? "What new Codex sessions in this folder load. It is changed on the server." : "For new sessions in this folder. One already open, or to be resumed, takes them when it starts again."}
      onClose={onClose}
    >
      {problem ? <Text style={styles.problem}>{problem}</Text> : null}
      {!rows && !problem ? (
        <View style={styles.wait}>
          <ActivityIndicator />
          <Text style={styles.note}>Asking each service…</Text>
        </View>
      ) : null}
      <FlatList
        data={rows || []}
        keyExtractor={(one) => one.url || one.name}
        ListEmptyComponent={rows ? <Text style={styles.note}>The account has none.</Text> : undefined}
        renderItem={({ item }) => (
          <View style={[styles.row, styles.beside]}>
            <View style={styles.words}>
              <Text style={styles.name}>{item.name}</Text>
              {connectorNote(item) ? <Text style={styles.note}>{connectorNote(item)}</Text> : null}
            </View>
            {item.switchable ? (
              <Switch value={item.on} disabled={changing !== ""} onValueChange={(on) => void change(item, on)} accessibilityLabel={item.name} />
            ) : (
              <Text style={styles.note}>{item.on ? "On" : "Off"}</Text>
            )}
          </View>
        )}
      />
    </Panel>
  );
}

export type ModelPanelProps = {
  models: ModelChoice[];
  /** What is meant by choosing none. */
  unchosen: string;
  chosen: string;
  note: string;
  onPick: (id: string) => void;
  /** Those of the model in use; none: it cannot be told how hard to think. */
  efforts?: string[];
  /** The one in use, when it is known. */
  effort?: string;
  onEffort?: (effort: string) => void;
  onClose: () => void;
};

export function ModelPanel({ models, unchosen, chosen, note, onPick, efforts = [], effort = "", onEffort, onClose }: ModelPanelProps) {
  const styles = useChatStyles(makeStyles);
  return (
    <Panel title="Model" note={note} onClose={onClose}>
      {efforts.length && onEffort ? (
        <View style={styles.efforts} accessibilityRole="radiogroup" accessibilityLabel="Effort">
          <Text style={styles.note}>Effort: how long it thinks</Text>
          <View style={styles.chips}>
            {efforts.map((one) => (
              <Pressable key={one} style={[styles.chip, one === effort && styles.chipOn]} onPress={() => onEffort(one)} accessibilityRole="radio" accessibilityState={{ checked: one === effort }} aria-checked={one === effort} accessibilityLabel={`${effortWord(one)} effort`}>
                <Text style={one === effort ? styles.chipTextOn : styles.chipText}>{effortWord(one)}</Text>
              </Pressable>
            ))}
          </View>
        </View>
      ) : null}
      <FlatList
        data={[...(unchosen ? [{ id: "", label: unchosen }] : []), ...models]}
        keyExtractor={(one) => one.id}
        renderItem={({ item }) => (
          <Pressable style={[styles.row, styles.beside]} onPress={() => onPick(item.id)} accessibilityRole="radio" accessibilityState={{ checked: item.id === chosen }} aria-checked={item.id === chosen} accessibilityLabel={item.label}>
            <Text style={[styles.name, styles.words]}>{item.label}</Text>
            {item.id === chosen ? <Text style={styles.link}>✓</Text> : null}
          </Pressable>
        )}
      />
    </Panel>
  );
}

/** What a session may do without asking. */
export function ModePanel({ now, offered, why = "", onPick, onClose }: { now: string; offered: string[]; why?: string; onPick: (mode: string) => void; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const { choices, oneWay } = modeChoices({ now, offered });
  return (
    <Panel title="Permission" note={!choices.length ? why.replace(/`/g, "") || "It cannot be changed from here." : oneWay ? `This session was started in ${modeWords(now).name}. Once changed, it cannot be put back in it from here.` : "It changes now, in this session only."} onClose={onClose}>
      <FlatList
        data={oneWay || !choices.length ? [now, ...choices] : choices}
        keyExtractor={(one) => one}
        renderItem={({ item }) => {
          const { name, about } = modeWords(item);
          return (
            <Pressable style={[styles.row, styles.beside]} onPress={() => (item === now ? onClose() : onPick(item))} accessibilityRole="radio" accessibilityState={{ checked: item === now }} aria-checked={item === now} accessibilityLabel={[name, about].filter(Boolean).join(". ")}>
              <View style={styles.words}>
                <Text style={styles.name}>{name}</Text>
                {about ? <Text style={styles.note}>{about}</Text> : null}
              </View>
              {item === now ? <Text style={styles.link}>✓</Text> : null}
            </Pressable>
          );
        }}
      />
    </Panel>
  );
}

/** Each window of each plan read, the chat's engine first: how much is used, when it resets, and
 * how old the reading is. No action: a reading cannot be asked for, it comes with an answer. */
export function LimitsPanel({ limits, now, engine, problem = "", warn, onClose }: { limits: PlanLimit[]; now: number; engine: string; problem?: string; warn: string; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const rows = ordered(limits, engine);
  return (
    <Panel title="Plan limits" note={problem || (rows.length ? "Claude Code's as of now; Codex's from its session logs, as it last answered." : "Nothing read yet: a session has to answer once.")} onClose={onClose}>
      {rows.map((one) => {
        const { name, used, when } = limitWords(one, now);
        const gone = hasReset(one, now);
        const level = gone ? "unknown" : levelOf(one.percent as number);
        const colour = level === "critical" ? styles.problem.color : level === "warning" ? warn : styles.link.color;
        return (
          <View key={one.sensor} style={styles.row} accessible accessibilityLabel={`${name}. ${used}. ${when}`} testID={`limit-${one.sensor}`}>
            <View style={[styles.beside, { justifyContent: "space-between" }]}>
              <Text style={styles.name}>{name}</Text>
              <Text style={[styles.name, level !== "normal" && level !== "unknown" ? { color: colour } : null]}>{used}</Text>
            </View>
            <View style={styles.track}>{gone ? null : <View style={[styles.used, { width: `${Math.min(100, Math.max(0, one.percent as number))}%`, backgroundColor: colour }]} />}</View>
            <Text style={styles.note}>{when}</Text>
          </View>
        );
      })}
    </Panel>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    track: { height: 6, borderRadius: 3, backgroundColor: c.border, overflow: "hidden", marginVertical: 4 },
    used: { height: 6 },
    shade: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.35)" },
    above: { flex: 1, minHeight: 80 },
    panel: { maxHeight: "80%", backgroundColor: c.card, borderTopLeftRadius: 16, borderTopRightRadius: 16, padding: 16, gap: 10 },
    head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
    title: { color: c.text, fontSize: 18, fontWeight: "700" },
    link: { color: c.accent, fontSize: 16, fontWeight: "600" },
    // Its edge in `muted`: `border` was 1.31:1 (light) and 1.25:1 (dark), and a field's edge needs 3:1 (WCAG 1.4.11).
    field: { backgroundColor: c.sunken, color: c.text, borderColor: c.muted, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
    row: { paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: c.border, gap: 3 },
    beside: { flexDirection: "row", alignItems: "center", gap: 12 },
    words: { flex: 1 },
    name: { color: c.text, fontSize: 16, fontWeight: "600" },
    note: { color: c.muted, fontSize: 14 },
    problem: { color: c.danger, fontSize: 14 },
    efforts: { gap: 8, paddingBottom: 4 },
    chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
    chip: { minHeight: 40, justifyContent: "center", paddingHorizontal: 14, borderRadius: 20, borderWidth: 1, borderColor: c.border },
    chipOn: { backgroundColor: c.accent, borderColor: c.accent },
    chipText: { color: c.text, fontSize: 15 },
    chipTextOn: { color: c.onAccent, fontSize: 15, fontWeight: "600" },
    tabs: { flexDirection: "row", flexWrap: "wrap", borderRadius: 10, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
    tab: { flexGrow: 1, paddingHorizontal: 10, minHeight: 48, alignItems: "center", justifyContent: "center", backgroundColor: c.sunken },
    tabOn: { backgroundColor: c.accent },
    tabText: { color: c.text, fontSize: 15, fontWeight: "600" },
    tabTextOn: { color: c.onAccent },
    // As tall whatever the question, so that the tabs do not move under the finger.
    choices: { height: 320 },
    round: { borderRadius: 12 },
    dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: c.onAccent },
    option: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 52, paddingVertical: 6 },
    optionText: { color: c.text, fontSize: 16 },
    optionNone: { color: c.muted },
    box: { width: 24, height: 24, borderRadius: 6, borderWidth: 2, borderColor: c.muted, alignItems: "center", justifyContent: "center" },
    boxOn: { backgroundColor: c.accent, borderColor: c.accent },
    tick: { color: c.onAccent, fontSize: 15, lineHeight: 18, fontWeight: "700" },
    foot: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", borderTopWidth: 1, borderTopColor: c.border, paddingTop: 12 },
    done: { minHeight: 48, justifyContent: "center", backgroundColor: c.accent, borderRadius: 10, paddingHorizontal: 22 },
    doneText: { color: c.onAccent, fontSize: 16, fontWeight: "700" },
    wait: { alignItems: "center", gap: 8, marginVertical: 20 },
  });
