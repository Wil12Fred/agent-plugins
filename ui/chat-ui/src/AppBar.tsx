import { type ComponentRef, type ReactNode, type Ref } from "react";
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";

import { Icon, type IconName } from "./Icon";
import { APP_BAR_HEIGHT, MOST_SCALE, RADIUS, SPACE, TOUCH, TYPE, type ChatColors, useChatStyles } from "./theme";

export type AppBarBack = { label: string; onPress: () => void };

export type AppBarProps = {
  title: string;
  back?: AppBarBack;
  beside?: ReactNode;
  titleLines?: number;
  besideDrops?: boolean;
  /** The font scale above which `beside` drops under the title and the title may take two lines:
   * MOST_SCALE by default (at 1.3 the plan-limit boxes still fit, measured); an app whose `beside` is
   * wider passes less, e.g. 1.29 to drop at 1.3. */
  dropAbove?: number;
  below?: ReactNode;
  right?: ReactNode;
};

export function AppBar({ title, back, beside, titleLines = 1, besideDrops = true, dropAbove = MOST_SCALE, below, right }: AppBarProps) {
  const styles = useChatStyles(makeStyles);
  const { fontScale, width } = useWindowDimensions();
  const dropsBeside = !!beside && besideDrops && (fontScale > dropAbove || width < 320);
  const lines = fontScale > dropAbove ? Math.max(titleLines, 2) : titleLines;
  return (
    <View style={styles.bar} testID="app-bar">
      <View style={styles.row}>
        {back ? <AppBarButton icon="back" accessibilityLabel={back.label} onPress={back.onPress} testID="header-back" /> : null}
        <Text style={[styles.title, back ? styles.titleWithBack : styles.rootTitle]} numberOfLines={lines} ellipsizeMode="tail" accessibilityRole="header" aria-level={back ? 2 : 1}>
          {title}
        </Text>
        {beside && !dropsBeside ? <View style={styles.beside}>{beside}</View> : null}
        <View style={styles.right}>{right}</View>
      </View>
      {beside && dropsBeside ? <View style={[styles.beside, styles.besideDropped, back ? styles.besideDroppedWithBack : styles.besideDroppedRoot]}>{beside}</View> : null}
      {below ? <View style={styles.below}>{below}</View> : null}
    </View>
  );
}

export function AppBarButton({ icon, accessibilityLabel, onPress, disabled = false, testID, focusRef }: { icon: IconName; accessibilityLabel: string; onPress: () => void; disabled?: boolean; testID?: string; focusRef?: Ref<ComponentRef<typeof Pressable>> }) {
  const styles = useChatStyles(makeStyles);
  return (
    <Pressable
      ref={focusRef}
      style={({ pressed }) => [styles.button, pressed && styles.pressed, disabled && styles.disabled]}
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ disabled }}
      testID={testID}
    >
      <Icon name={icon} />
    </Pressable>
  );
}

const makeStyles = (c: ChatColors) => StyleSheet.create({
  bar: { minHeight: APP_BAR_HEIGHT, paddingHorizontal: SPACE.xs, borderBottomWidth: 1, borderColor: c.border },
  row: { minHeight: APP_BAR_HEIGHT, flexDirection: "row", alignItems: "center" },
  // It takes the room left, so what is beside it sits against the buttons on the right, as the
  // chats list's limit boxes were placed (UI/UX review, 2026-12-27).
  title: { color: c.text, flex: 1 },
  rootTitle: { ...TYPE.title, marginLeft: SPACE.m },
  titleWithBack: { ...TYPE.heading },
  beside: { flexDirection: "row", alignItems: "center", marginLeft: SPACE.xs },
  besideDropped: { marginLeft: SPACE.m },
  besideDroppedRoot: {},
  besideDroppedWithBack: { marginLeft: TOUCH.min },
  below: { paddingHorizontal: SPACE.xs },
  right: { flexDirection: "row", alignItems: "center", justifyContent: "flex-end", marginLeft: "auto" },
  button: { width: TOUCH.min, height: TOUCH.min, alignItems: "center", justifyContent: "center", borderRadius: RADIUS.s },
  pressed: { backgroundColor: c.sunken },
  disabled: { opacity: 0.55 },
});
