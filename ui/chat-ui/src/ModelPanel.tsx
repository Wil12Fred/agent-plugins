/* Which model answers, and how long it thinks: a list over the screen, the same in every app that
 * talks to a model (the Sessions app and Study Tutor's tutor, owner 2027-01-01). Moved here from the
 * Sessions app's own panels. */

import { useContext, type ReactNode } from "react";
import { FlatList, Modal, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { useChatStyles, type ChatColors } from "./theme";

/** A model that can be chosen; `efforts`: how long it may be told to think, none when it cannot.
 * `available` false: shown, not chosen, with `reason` under it. */
export type ModelChoice = { id: string; label: string; efforts?: string[]; available?: boolean; reason?: string | null };

/** An effort's words: "xhigh" is "Extra high", any other its own word capitalised. */
export function effortWord(effort: string): string {
  return effort === "xhigh" ? "Extra high" : effort ? effort[0].toUpperCase() + effort.slice(1) : "";
}

export type ModelPanelProps = {
  models: ModelChoice[];
  /** What is meant by choosing none; "" offers no such row. */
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
  /** The panel's title ("Model"). */
  title?: string;
  /** Under the list, always in sight: a confirmation, a problem. */
  footer?: ReactNode;
};

export function ModelPanel({ models, unchosen, chosen, note, onPick, efforts = [], effort = "", onEffort, onClose, title = "Model", footer }: ModelPanelProps) {
  const styles = useChatStyles(makeStyles);
  const insets = useContext(SafeAreaInsetsContext) ?? { top: 0, bottom: Platform.OS === "web" ? 0 : 32, left: 0, right: 0 };
  return (
    <Modal visible transparent animationType="none" onRequestClose={onClose}>
      <View style={styles.shade}>
        <Pressable style={styles.above} onPress={onClose} accessibilityLabel={`Close ${title}`} />
        <View style={[styles.panel, { paddingBottom: insets.bottom + 12 }]}>
          <View style={styles.head}>
            <Text style={styles.title} accessibilityRole="header">
              {title}
            </Text>
            <Pressable onPress={onClose} hitSlop={12} accessibilityRole="button" accessibilityLabel="Close">
              <Text style={styles.link}>Close</Text>
            </Pressable>
          </View>
          {note ? <Text style={styles.note}>{note}</Text> : null}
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
            renderItem={({ item }) => {
              const off = (item as ModelChoice).available === false;
              const why = (item as ModelChoice).reason || "Not available now.";
              return (
                <Pressable style={[styles.row, styles.beside]} disabled={off} onPress={() => onPick(item.id)} accessibilityRole="radio" accessibilityState={{ checked: item.id === chosen, disabled: off }} aria-checked={item.id === chosen} accessibilityLabel={off ? `${item.label}, unavailable: ${why}` : item.label}>
                  <View style={styles.words}>
                    <Text style={[styles.name, off && styles.off]}>{item.label}</Text>
                    {off ? <Text style={styles.note}>{why}</Text> : null}
                  </View>
                  {item.id === chosen ? <Text style={styles.link}>✓</Text> : null}
                </Pressable>
              );
            }}
          />
          {footer}
        </View>
      </View>
    </Modal>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    shade: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.35)" },
    above: { flex: 1, minHeight: 80 },
    panel: { maxHeight: "80%", backgroundColor: c.card, borderTopLeftRadius: 16, borderTopRightRadius: 16, padding: 16, gap: 10 },
    head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
    title: { color: c.text, fontSize: 18, fontWeight: "700" },
    link: { color: c.accent, fontSize: 16, fontWeight: "600" },
    row: { paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: c.border, gap: 3 },
    beside: { flexDirection: "row", alignItems: "center", gap: 12 },
    words: { flex: 1 },
    name: { color: c.text, fontSize: 16, fontWeight: "600" },
    off: { color: c.muted },
    note: { color: c.muted, fontSize: 14 },
    efforts: { gap: 8, paddingBottom: 4 },
    chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
    chip: { minHeight: 40, justifyContent: "center", paddingHorizontal: 14, borderRadius: 20, borderWidth: 1, borderColor: c.border },
    chipOn: { backgroundColor: c.accent, borderColor: c.accent },
    chipText: { color: c.text, fontSize: 15 },
    chipTextOn: { color: c.onAccent, fontSize: 15, fontWeight: "600" },
  });
