/* Back goes to the screen before, whichever it was. */

import { pop, push, replace, top } from "../nav";

it("goes back to the screen before, not always to the list", () => {
  const stack = push(push(["chats"], "session"), "server");
  expect(top(pop(stack))).toBe("session");
  expect(top(pop(pop(stack)))).toBe("chats");
});

it("keeps the first screen: Back there is the system's, to leave", () => {
  expect(pop(["chats"])).toEqual(["chats"]);
});

it("replaces the model picker with its chat, so Back from the chat skips the picker", () => {
  const stack = replace(push(["chats"], "new"), "chat");
  expect(stack).toEqual(["chats", "chat"]);
  expect(top(pop(stack))).toBe("chats");
});
