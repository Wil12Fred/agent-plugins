import { act, type ReactNode } from "react";
import { StyleSheet } from "react-native";
import { createRoot, type Root, type TestInstance } from "test-renderer";

jest.mock("expo-image", () => ({ Image: () => null }));

import { AppBar, AppBarButton } from "../AppBar";
import { LIGHT } from "../palette";
import { ChatTheme, SPACE } from "../theme";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
beforeEach(() => {
  root = createRoot();
});
afterEach(async () => {
  await act(async () => root.unmount());
});

const texts = () => root.container.queryAll((node: TestInstance) => node.type === "Text");
const button = (label: string) => root.container.queryAll((node: TestInstance) => node.props.accessibilityLabel === label)[0];
const mount = async (element: ReactNode) => {
  await act(async () => root.render(<ChatTheme colors={LIGHT}>{element}</ChatTheme>));
};

it("names the title as a header and uses the root title scale without Back", async () => {
  await mount(<AppBar title="Chats" />);
  const title = texts().find((node) => node.props.accessibilityRole === "header")!;
  expect(title.props.accessibilityRole).toBe("header");
  expect(StyleSheet.flatten(title.props.style)).toMatchObject({ fontSize: 20, lineHeight: 26, fontWeight: "700", marginLeft: SPACE.m });
  expect(button("Back")).toBeUndefined();
});

it("puts a back title beside Back at the heading scale", async () => {
  await mount(<AppBar title="Chat" back={{ label: "Back", onPress: jest.fn() }} />);
  const title = texts().find((node) => node.props.accessibilityRole === "header")!;
  expect(StyleSheet.flatten(title.props.style)).toMatchObject({ fontSize: 17, lineHeight: 22, fontWeight: "600" });
  expect(button("Back")).toBeDefined();
});

it("requires a spoken label and exposes disabled state on an app bar button", async () => {
  await mount(<AppBarButton icon="more" accessibilityLabel="More options" onPress={jest.fn()} disabled />);
  const more = button("More options");
  expect(more.props.accessibilityLabel).toBe("More options");
  expect(more.props.accessibilityState).toEqual({ disabled: true });
  expect(StyleSheet.flatten(more.props.style)).toMatchObject({ opacity: 0.55 });
});

it("keeps an enabled labelled button enabled as the control", async () => {
  await mount(<AppBarButton icon="more" accessibilityLabel="More options" onPress={jest.fn()} />);
  expect(button("More options").props.accessibilityState).toEqual({ disabled: false });
});
