import { act } from "react";
import { createRoot, type Root, type TestInstance } from "test-renderer";

import { ModelPanel, effortWord } from "../ModelPanel";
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

const labelled = (name: string) => root.container.queryAll((node: TestInstance) => typeof node.type === "string" && node.props.accessibilityLabel === name);

// 2027-01-01: one panel for the Sessions app and Study Tutor's tutor.
it("lists the models, says an unavailable one's reason and does not take it, and offers the efforts", async () => {
  const picked: string[] = [];
  const efforts: string[] = [];
  await act(async () =>
    root.render(
      <ChatTheme colors={LIGHT}>
        <ModelPanel
          models={[
            { id: "a", label: "Model A", efforts: ["low", "xhigh"] },
            { id: "b", label: "Model B", available: false, reason: "not signed in" },
          ]}
          unchosen=""
          chosen="a"
          note="A new chat starts."
          onPick={(id) => picked.push(id)}
          efforts={["low", "xhigh"]}
          effort="low"
          onEffort={(one) => efforts.push(one)}
          onClose={() => {}}
          footer={null}
        />
      </ChatTheme>,
    ),
  );
  expect(labelled("Model A")[0].props.accessibilityState).toMatchObject({ checked: true });
  const off = labelled("Model B, unavailable: not signed in")[0];
  expect(off.props.accessibilityState).toMatchObject({ disabled: true });
  await act(async () => labelled("Extra high effort")[0].props.onClick?.() ?? labelled("Extra high effort")[0].props.onPress?.());
  expect(efforts).toEqual(["xhigh"]);
  expect(labelled("Low effort")[0].props.accessibilityState).toEqual({ checked: true });
  expect(effortWord("xhigh")).toBe("Extra high");
  expect(picked).toEqual([]);
});
