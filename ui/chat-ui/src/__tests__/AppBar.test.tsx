import { act, type ComponentRef, type ReactNode, type RefObject } from "react";
import * as ReactNative from "react-native";
import { Pressable, StyleSheet, Text } from "react-native";
import { createRoot, type Root, type TestInstance } from "test-renderer";

jest.mock("expo-image", () => ({ Image: () => null }));
jest.mock("react-native", () => {
  const actual = jest.requireActual("react-native") as typeof ReactNative & { useWindowDimensions: jest.Mock };
  Object.defineProperty(actual, "useWindowDimensions", { value: jest.fn(), configurable: true });
  return actual;
});

import { AppBar, AppBarButton } from "../AppBar";
import { LIGHT } from "../palette";
import { ChatTheme, SPACE } from "../theme";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let dimensions = { fontScale: 1, width: 400, height: 800, scale: 1 };
const windowDimensions = ReactNative.useWindowDimensions as jest.MockedFunction<typeof ReactNative.useWindowDimensions>;
beforeEach(() => {
  dimensions = { fontScale: 1, width: 400, height: 800, scale: 1 };
  windowDimensions.mockReturnValue(dimensions);
  root = createRoot();
});
afterEach(async () => {
  await act(async () => root.unmount());
});

const texts = () => root.container.queryAll((node: TestInstance) => node.type === "Text");
const button = (label: string) => root.container.queryAll((node: TestInstance) => node.props.accessibilityLabel === label)[0];
const byTestID = (testID: string) => root.container.queryAll((node: TestInstance) => node.props.testID === testID)[0];
const beside = () => byTestID("beside");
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

it("uses the requested title lines and grants a second line only above the large-font threshold", async () => {
  await mount(<AppBar title="A long title" titleLines={3} />);
  expect(texts().find((node) => node.props.accessibilityRole === "header")!.props.numberOfLines).toBe(3);

  await mount(<AppBar title="A long title" />);
  expect(texts().find((node) => node.props.accessibilityRole === "header")!.props.numberOfLines).toBe(1);

  dimensions.fontScale = 1.31;
  await mount(<AppBar title="A long title" />);
  expect(texts().find((node) => node.props.accessibilityRole === "header")!.props.numberOfLines).toBe(2);
});

it("keeps beside in the row through 1.3, then drops it for larger text or narrow windows", async () => {
  const element = () => <AppBar title="Chats" beside={<Text testID="beside">status</Text>} />;
  await mount(element());
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.xs });

  dimensions.fontScale = 1.3;
  await mount(element());
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.xs });

  dimensions.fontScale = 1.31;
  await mount(element());
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.m });

  dimensions.fontScale = 1;
  dimensions.width = 319;
  await mount(element());
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.m });
});

it("drops beside at the app's own threshold: at 1.3 with dropAbove 1.29, not with the default", async () => {
  // Rule: an app whose beside is wider (StudyTutor's course pill) drops it at 1.3; Sessions' limit
  // boxes fit there. Control: the default keeps it in the row at 1.3.
  dimensions.fontScale = 1.3;
  await mount(<AppBar title="Chats" beside={<Text testID="beside">status</Text>} />);
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.xs });
  await mount(<AppBar title="Chats" dropAbove={1.29} beside={<Text testID="beside">status</Text>} />);
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.m });
});

it("lets an app keep beside in the row when it opts out of dropping", async () => {
  dimensions.fontScale = 1.31;
  dimensions.width = 300;
  await mount(<AppBar title="Chats" besideDrops={false} beside={<Text testID="beside">status</Text>} />);
  expect(StyleSheet.flatten(beside().parent.props.style)).toMatchObject({ marginLeft: SPACE.xs });
});

it("renders below under the bar row", async () => {
  await mount(<AppBar title="Chats" below={<Text testID="below">Offline</Text>} />);
  const slot = byTestID("below").parent;
  expect(slot.parent.props.testID).toBe("app-bar");
  expect(StyleSheet.flatten(slot.parent.props.style)).toMatchObject({ paddingHorizontal: SPACE.xs });
});

it("gives a root heading level one and a back heading level two on the web", async () => {
  await mount(<AppBar title="Chats" />);
  expect(texts().find((node) => node.props.accessibilityRole === "header")!.props["aria-level"]).toBe(1);

  await mount(<AppBar title="Chat" back={{ label: "Back", onPress: jest.fn() }} />);
  expect(texts().find((node) => node.props.accessibilityRole === "header")!.props["aria-level"]).toBe(2);
});

it("passes focusRef through to the app bar Pressable", async () => {
  const focusRef = { current: null } as RefObject<ComponentRef<typeof Pressable>>;
  await mount(<AppBarButton icon="more" accessibilityLabel="More options" onPress={jest.fn()} focusRef={focusRef} />);
  expect(focusRef.current).toBeDefined();
  expect((focusRef.current as unknown as TestInstance).props.accessibilityLabel).toBe("More options");
});
