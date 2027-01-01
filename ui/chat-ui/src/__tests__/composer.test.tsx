import { act } from "react";
import { createRoot, type Root, type TestInstance } from "test-renderer";

jest.mock("expo-image", () => ({ Image: () => null }));

import { Composer } from "../Composer";
import { LIGHT } from "../palette";
import { ChatTheme } from "../theme";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
beforeEach(() => {
  root = createRoot();
});
afterEach(async () => {
  await act(async () => root.unmount());
});

async function draw(props: Partial<Parameters<typeof Composer>[0]> = {}) {
  await act(async () =>
    root.render(
      <ChatTheme colors={LIGHT}>
        <Composer value="" onChange={() => {}} onSend={() => {}} label="Reply" placeholder="Ask about English" {...props} />
      </ChatTheme>,
    ),
  );
}

const texts = () => root.container.queryAll((node: TestInstance) => node.type === "Text");

// 2026-12-31: a field's own placeholder wrapped on a phone, and the field's height cut its second line.
it("draws the placeholder on one line, cut at its end, and says it as the field's hint", async () => {
  await draw();
  const shown = texts().find((node: TestInstance) => node.children.join("") === "Ask about English");
  expect(shown?.props.numberOfLines).toBe(1);
  expect(shown?.props.ellipsizeMode).toBe("tail");
  const field = root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === "Reply")[0];
  expect(field.props.placeholder).toBeUndefined();
  expect(field.props.accessibilityHint).toBe("Ask about English");
});

it("hides the placeholder once something is written", async () => {
  await draw({ value: "Hi" });
  expect(texts().some((node: TestInstance) => node.children.join("") === "Ask about English")).toBe(false);
});

it("has voice mode's disc beside the card only when asked, named as it is given", async () => {
  await draw();
  const named = (name: string) => root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === name);
  expect(named("Voice mode")).toHaveLength(0);
  const talk = jest.fn();
  await draw({ talk: { name: "Voice mode", onPress: talk } });
  expect(named("Voice mode")).toHaveLength(1);
});

it("hides voice mode's disc while the field is written in", async () => {
  await draw({ talk: { name: "Voice mode", onPress: () => {} } });
  const field = root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === "Reply")[0];
  await act(async () => field.props.onFocus?.());
  const named = root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === "Voice mode");
  expect(named).toHaveLength(0);
});

// 2027-01-01 (owner): while voice mode starts, the field is gone, a line says so with its dots
// moving on, and Cancel stands where the voice mark was.
it("while voice mode starts, shows its line with moving dots and Cancel in the disc's place", async () => {
  jest.useFakeTimers();
  try {
    const cancel = jest.fn();
    await draw({ talk: { name: "Voice mode", onPress: () => {}, starting: "Starting voice mode", onCancel: cancel } });
    const named = (name: string) => root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === name);
    expect(named("Reply")).toHaveLength(0);
    expect(named("Voice mode")).toHaveLength(0);
    const shown = () => texts().map((node: TestInstance) => node.children.filter((one) => typeof one === "string").join(""));
    expect(shown()).toContain(".");
    await act(async () => jest.advanceTimersByTime(500));
    expect(shown()).toContain("..");
    await act(async () => jest.advanceTimersByTime(500));
    expect(shown()).toContain("...");
    await act(async () => jest.advanceTimersByTime(500));
    expect(shown()).toContain(".");
    await act(async () => named("Cancel voice mode")[0].props.onClick?.() ?? named("Cancel voice mode")[0].props.onPress?.());
    expect(cancel).toHaveBeenCalledTimes(1);
  } finally {
    jest.useRealTimers();
  }
});
