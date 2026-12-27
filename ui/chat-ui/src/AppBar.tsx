import { type ReactNode } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { Icon, type IconName } from "./Icon";
import { APP_BAR_HEIGHT, RADIUS, SPACE, TOUCH, TYPE, type ChatColors, useChatStyles } from "./theme";

export type AppBarBack = { label: string; onPress: () => void };

export type AppBarProps = {
  title: string;
  back?: AppBarBack;
  beside?: ReactNode;
  right?: ReactNode;
};

export function AppBar({ title, back, beside, right }: AppBarProps) {
  const styles = useChatStyles(makeStyles);
  return (
    <View style={styles.bar} testID="app-bar">
      {back ? <AppBarButton icon="back" accessibilityLabel={back.label} onPress={back.onPress} testID="header-back" /> : null}
      <Text style={[styles.title, back ? styles.titleWithBack : styles.rootTitle]} numberOfLines={1} ellipsizeMode="tail" accessibilityRole="header">
        {title}
      </Text>
      {beside ? <View style={styles.beside}>{beside}</View> : null}
      <View style={styles.right}>{right}</View>
    </View>
  );
}

export function AppBarButton({ icon, accessibilityLabel, onPress, disabled = false, testID }: { icon: IconName; accessibilityLabel: string; onPress: () => void; disabled?: boolean; testID?: string }) {
  const styles = useChatStyles(makeStyles);
  return (
    <Pressable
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
  bar: { minHeight: APP_BAR_HEIGHT, flexDirection: "row", alignItems: "center", paddingHorizontal: SPACE.xs, borderBottomWidth: 1, borderColor: c.border },
  // It takes the room left, so what is beside it sits against the buttons on the right, as the
  // chats list's limit boxes were placed (UI/UX review, 2026-12-27).
  title: { color: c.text, flex: 1 },
  rootTitle: { ...TYPE.title, marginLeft: SPACE.m },
  titleWithBack: { ...TYPE.heading },
  beside: { flexDirection: "row", alignItems: "center", marginLeft: SPACE.xs },
  right: { flexDirection: "row", alignItems: "center", justifyContent: "flex-end", marginLeft: "auto" },
  button: { width: TOUCH.min, height: TOUCH.min, alignItems: "center", justifyContent: "center", borderRadius: RADIUS.s },
  pressed: { backgroundColor: c.sunken },
  disabled: { opacity: 0.55 },
});
