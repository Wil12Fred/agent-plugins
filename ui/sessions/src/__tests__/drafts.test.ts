/* What was written and not sent. */

import { draftOf, forgetDrafts, givenBack, keepDraft } from "../drafts";

it("is kept for the session it was written for, and for no other; nothing but spaces is none", () => {
  keepDraft("a", "half a thought");
  expect([draftOf("a"), draftOf("b")]).toEqual(["half a thought", ""]);
  keepDraft("a", "  ");
  expect(draftOf("a")).toBe("");
});

it("is gone with the server it was for", () => {
  keepDraft("a", "x");
  forgetDrafts();
  expect(draftOf("a")).toBe("");
});

it("gives back what did not go without losing what was written meanwhile", () => {
  expect(givenBack("first", "")).toBe("first");
  expect(givenBack("first", "second")).toBe("first\nsecond");
});
