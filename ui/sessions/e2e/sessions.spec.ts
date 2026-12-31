/* In a browser: the web build, the real sessions-api, a scripted channel. */

import { expect, test, type Page } from "@playwright/test";

import { calls, commands, readState } from "./harness";

async function connect(page: Page, token = readState().token) {
  await page.goto(readState().web);
  await page.getByLabel("Address").fill(readState().api);
  await page.getByLabel("Token").fill(token);
  await page.getByRole("button", { name: "Connect" }).click();
}

/** Sooner than this after a screen changed, a tap is the second one of a double tap. */
const settle = (page: Page) => page.waitForTimeout(350);

async function newChat(page: Page, model: string) {
  await settle(page);
  await page.getByRole("button", { name: "New", exact: true }).click();
  await page.getByRole("menuitem", { name: "New chat" }).click();
  await page.getByRole("button", { name: model, exact: true }).click();
}

async function say(page: Page, text: string) {
  await page.getByLabel("Message").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
}

/** Which sessions are listed: chosen in the filters' last tab. */
async function show(page: Page, status: "Active" | "Active and closed" | "Archived") {
  await settle(page);
  await page.getByRole("button", { name: /^Filters/ }).click();
  await page.getByRole("tab", { name: "Status" }).click();
  await page.getByRole("radio", { name: new RegExp(`^${status}(,|$)`) }).click();
  await page.getByRole("button", { name: /^Show (\d|archived)/ }).last().click();
}

async function options(page: Page) {
  await page.getByRole("button", { name: "Session options" }).click();
}

test.describe.serial("a chat from start to forgotten", () => {
  let page: Page;

  test.beforeAll(async ({ browser }) => {
    page = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  });

  test("a. the first launch asks for the server; a wrong token is refused, the right one connects", async () => {
    await page.goto(readState().web);
    // Nowhere to go back to yet: the screen is called by what it asks for.
    await expect(page.getByRole("heading", { name: "Connect" })).toBeVisible();
    await expect(page.getByTestId("header-back")).toHaveCount(0);
    await connect(page, "wrong-token");
    await expect(page.getByText("The token is wrong.")).toBeVisible();
    await page.getByLabel("Token").fill(readState().token);
    await page.getByRole("button", { name: "Connect" }).click();
    // One list from the start: the server's sessions are there already.
    await expect(page.getByRole("radio", { name: "3 active" })).toBeChecked();
    // In the bar, after the title and before + and ⋮: each engine's plan used, edged in its colour.
    // Under the filter, the one control that chooses the closed or the active ones.
    await expect(page.getByTestId("box-chats")).toHaveCount(0);
    await expect(page.getByTestId("box-claude")).toHaveText("45%claude");
    await expect(page.getByTestId("box-codex")).toHaveText("8%chatgpt");
    await expect(page.getByTestId("box-claude")).toHaveCSS("border-top-color", "rgb(193, 95, 60)");
    await expect(page.getByTestId("box-codex")).toHaveCSS("border-top-color", "rgb(0, 0, 0)");
    // What is heard holds what is seen (WCAG 2.5.3): the box says chatgpt, so does its name.
    await expect(page.getByRole("button", { name: /^Claude weekly limit: 45 percent used/ })).toBeVisible();
    await expect(page.getByTestId("box-codex")).toHaveAccessibleName(/^ChatGPT /);
    await expect(page.getByRole("radiogroup", { name: "Show" })).toBeVisible();
    // No line of boxes over the search any more: the list starts a line higher.
    await expect(page.getByTestId("limits-line")).toHaveCount(0);
    // At a narrow phone and a wide one: title, claude, chatgpt, +, ⋮ in that order, nothing over
    // another and nothing past the edge; the title whole; the boxes the same size, at least 60 x 36.
    const wide = page.viewportSize()!;
    const at = async (id: string) => (await page.getByTestId(id).boundingBox())!;
    const title = page.getByRole("heading", { name: "Chats" });
    for (const width of [360, 412]) {
      await page.setViewportSize({ width, height: wide.height });
      await settle(page);
      const [name, claude, codex, add, more] = [(await title.boundingBox())!, await at("box-claude"), await at("box-codex"), await at("header-new"), await at("header-more")];
      const row = [name, claude, codex, add, more];
      for (let k = 1; k < row.length; k++) expect(row[k].x).toBeGreaterThanOrEqual(row[k - 1].x + row[k - 1].width - 0.5);
      // The boxes sit against + (the room left goes to the title), not against the title.
      expect(add.x - (codex.x + codex.width)).toBeLessThanOrEqual(8);
      expect(more.x + more.width).toBeLessThanOrEqual(width);
      // The title's words start SPACE.l from the edge: the bar's 4 and its own 12 in.
      expect(name.x + (await title.evaluate((el) => parseFloat(getComputedStyle(el).paddingLeft)))).toBeGreaterThanOrEqual(15);
      expect(await title.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
      expect(Math.abs(claude.width - codex.width)).toBeLessThanOrEqual(1);
      expect(Math.abs(claude.y - codex.y)).toBeLessThanOrEqual(0.5);
      expect(claude.width).toBeGreaterThanOrEqual(60);
      expect(Math.round(claude.height)).toBe(36);
      // Inside the bar, centred on it with + and ⋮.
      const bar = add.y + add.height / 2;
      expect(Math.abs(claude.y + claude.height / 2 - bar)).toBeLessThanOrEqual(1);
      expect(Math.abs(more.y + more.height / 2 - bar)).toBeLessThanOrEqual(1);
    }
    await page.setViewportSize(wide);
    // A field's edge is seen against what is around it, in light and dark (WCAG 1.4.11, 3:1). It
    // was 1.31:1 and 1.25:1.
    const edge = () =>
      page.getByTestId("list-top").getByLabel("Search").evaluate((field) => {
        const rgb = (c: string) => (c.match(/\d+(\.\d+)?/g) || []).slice(0, 3).map(Number);
        const lum = ([r, g, b]: number[]) => {
          const f = (v: number) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
          return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
        };
        const ratio = (a: string, b: string) => {
          const [x, y] = [lum(rgb(a)), lum(rgb(b))].sort((m, n) => n - m);
          return (x + 0.05) / (y + 0.05);
        };
        let ground: Element | null = field.parentElement;
        while (ground && getComputedStyle(ground).backgroundColor.replace(/\s/g, "") === "rgba(0,0,0,0)") ground = ground.parentElement;
        const line = getComputedStyle(field).borderTopColor;
        return Math.min(ratio(line, getComputedStyle(field).backgroundColor), ratio(line, getComputedStyle(ground || document.body).backgroundColor));
      });
    expect(await edge()).toBeGreaterThanOrEqual(3);
    await page.emulateMedia({ colorScheme: "dark" });
    await settle(page);
    expect(await edge()).toBeGreaterThanOrEqual(3);
    await page.emulateMedia({ colorScheme: "light" });
    await settle(page);
    await page.setViewportSize(wide);
    // A tap on an engine's box opens its limits.
    await page.getByTestId("box-codex").click();
    await expect(page.getByText("ChatGPT · weekly")).toBeVisible();
    await page.getByRole("button", { name: "Close", exact: true }).click();
  });

  test("a2. the shared app bar keeps its title, actions and back button inside narrow screens", async () => {
    const check = async (back: boolean) => {
      for (const width of [360, 412]) {
        await page.setViewportSize({ width, height: 844 });
        await settle(page);
        const barLocator = page.locator('[data-testid="app-bar"]:visible');
        const bar = (await barLocator.boundingBox())!;
        expect(bar.height).toBeGreaterThanOrEqual(56);
        const title = (await barLocator.getByRole("heading").boundingBox())!;
        if (!back) expect(title.x).toBeGreaterThanOrEqual(15.5);
        const more = barLocator.getByTestId("header-more");
        const moreBox = (await more.boundingBox())!;
        expect(moreBox.width).toBe(48);
        expect(moreBox.height).toBe(48);
        await expect(more.getByTestId("icon-more")).toBeVisible();
        if (back) {
          await expect(barLocator.getByTestId("header-back").getByTestId("icon-back")).toBeVisible();
        }
        for (const control of (back ? [more] : [barLocator.getByTestId("header-new"), more])) {
          const box = (await control.boundingBox())!;
          expect(box.x + box.width).toBeLessThanOrEqual(width);
        }
      }
    };
    await check(false);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await check(true);
    await page.goBack();
    await page.setViewportSize({ width: 390, height: 844 });
  });

  test("b. the models: the default first, an unavailable one shown with why and not choosable", async () => {
    await settle(page);
    await page.getByRole("button", { name: "New", exact: true }).click();
    await page.getByRole("menuitem", { name: "New chat" }).click();
    const names = page.getByRole("button", { name: /Fast|Local|Signed out/ });
    await expect(names.first()).toHaveAccessibleName("Fast");
    await expect(page.getByText("Fast  ·  default")).toBeVisible();
    await expect(page.getByText(/not signed in/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Signed out" })).toBeDisabled();
    await settle(page);
    await page.getByRole("button", { name: "Back" }).click();
  });

  test("c. a new chat: the answer streams in, then the next message carries the first exchange", async () => {
    await newChat(page, "Local");
    await say(page, "slow hello");
    await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
    await expect(page.getByText("Thinking about", { exact: false })).toBeVisible();
    await expect(page.getByText("echo: slow hello (after 0 exchanges, on gateway-chat:local)")).toBeVisible({ timeout: 15_000 });
    await say(page, "and again");
    await expect(page.getByText("echo: and again (after 1 exchanges, on gateway-chat:local)")).toBeVisible();
    // Under its name, as in every chat: the model, how it stands, what it holds of what it can.
    await expect(page.getByLabel("Local · idle")).toBeVisible();
    await expect(page.getByText("12.4k / 65.5k", { exact: true }).last()).toBeVisible();
    const posts = (await calls()).filter((call) => call.method === "POST");
    const last = posts[posts.length - 1];
    expect(last.path).toMatch(/^\/v1\/apps\/chat\/sessions\/chat-[a-z0-9-]+\/messages$/);
    expect(last.body).toMatchObject({
      text: "and again",
      model: "gateway-chat:local",
      history: [
        { role: "user", content: "slow hello" },
        { role: "assistant", content: "echo: slow hello (after 0 exchanges, on gateway-chat:local)" },
      ],
    });
  });

  test("d. a failed answer says why, keeps the text to send again, and adds nothing to the chat", async () => {
    await say(page, "please fail");
    await expect(page.getByText("The model failed.")).toBeVisible();
    await expect(page.getByLabel("Message")).toHaveValue("please fail");
    await page.getByLabel("Message").fill("fixed");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText("echo: fixed (after 2 exchanges, on gateway-chat:local)")).toBeVisible();
  });

  test("e. Stop ends a slow answer and keeps the question to send again", async () => {
    await say(page, "slow and stopped");
    await expect(page.getByText("Thinking", { exact: false }).first()).toBeVisible();
    await page.getByRole("button", { name: "Stop" }).click();
    await expect(page.getByText("Stopped.")).toBeVisible();
    await expect(page.getByLabel("Message")).toHaveValue("slow and stopped");
  });

  test("f. the list shows the chat with its model; a second chat on another model is its own key", async () => {
    await settle(page);
    await page.getByRole("button", { name: "Back to chats" }).click();
    await expect(page.getByRole("button", { name: "slow hello, claude, idle" })).toBeVisible();
    await newChat(page, "Fast");
    await say(page, "hi fast");
    await expect(page.getByText("echo: hi fast (after 0 exchanges, on codex:fast)")).toBeVisible();
    const keys = new Set((await calls()).filter((c) => c.method === "POST").map((c) => c.path.split("/")[5]));
    expect(keys.size).toBe(2);
    await settle(page);
    await page.getByRole("button", { name: "Back to chats" }).click();
  });

  test("g. nothing of a chat is kept here: a reload reads it all from the server, newest first", async () => {
    const kept = await page.evaluate(() => JSON.stringify({ ...localStorage }));
    expect(kept).toContain("sessions.connection");
    expect(kept).not.toContain("hello");
    await page.reload();
    const rows = page.getByRole("button", { name: /^(slow hello|hi fast), / });
    await expect(rows).toHaveCount(2);
    await expect(rows.first()).toHaveAccessibleName("hi fast, codex, idle");
    await settle(page);
    await rows.last().click();
    await expect(page.getByText("echo: fixed (after 2 exchanges, on gateway-chat:local)")).toBeVisible();
    // It goes on where it was, on its own model, with what was said before.
    await say(page, "still there");
    await expect(page.getByText("echo: still there (after 3 exchanges, on gateway-chat:local)")).toBeVisible();
    await settle(page);
    await page.getByRole("button", { name: "Back to chats" }).click();
  });

  test("h. Delete forgets the chat here and in the channel", async () => {
    page.once("dialog", (dialog) => dialog.accept());
    await settle(page);
    await page.getByRole("button", { name: "hi fast, codex, idle" }).click();
    await page.getByRole("button", { name: "Chat options" }).click();
    await page.getByRole("menuitem", { name: "Delete chat" }).click();
    await expect(page.getByRole("button", { name: "hi fast, codex, idle" })).toHaveCount(0);
    const deleted = (await calls()).filter((call) => call.method === "DELETE");
    expect(deleted).toHaveLength(1);
    expect(deleted[0].path).toMatch(/^\/v1\/apps\/chat\/sessions\/chat-/);
  });

  test("i. one list: this app's chats and every session on the machine; one of these opens", async () => {
    await expect(page.getByRole("radio", { name: "4 active" })).toBeVisible();
    const first = page.getByRole("button", { name: "fix the build, claude, busy" });
    await expect(first).toBeVisible();
    await expect(page.getByRole("button", { name: "write tests, codex, idle" })).toBeVisible();
    // What still runs in it is in its row, as on its screen; one where nothing runs says nothing.
    await expect(first.getByText("↳ Running: 2 subagents · 1 command")).toBeVisible();
    await expect(page.getByRole("button", { name: "write tests, codex, idle" }).getByText(/Running:/)).toHaveCount(0);
    await settle(page);
    await first.click();
    await expect(page.getByText("hello", { exact: true })).toBeVisible();
    await expect(page.getByText("hi", { exact: true })).toBeVisible();
    // Not this app's chat composer: a machine session has its own reply box.
    await expect(page.getByLabel("Message")).toHaveCount(0);
    await expect(page.getByLabel("Reply")).toBeVisible();
    await settle(page);
    await page.getByRole("button", { name: "Back to chats" }).click();
    await expect(page.getByRole("button", { name: /^slow hello, / })).toHaveCount(1);
  });

  test("i2. the filter button: several answers in each tab, counted, said over the list, and taken off", async () => {
    const rows = page.getByRole("button", { name: /, (claude|codex), \w+($|, )/ });
    await expect(rows).toHaveCount(4);
    await page.getByRole("button", { name: "Filters" }).click();
    await expect(page.getByRole("tab", { name: "From" })).toHaveAttribute("aria-selected", "true");
    await page.getByRole("checkbox", { name: "On the server, 3" }).click();
    await expect(page.getByRole("button", { name: "Show 3" })).toBeVisible();
    await page.getByRole("checkbox", { name: "Sessions, 1" }).click();
    await page.getByRole("tab", { name: "Project" }).click();
    await page.getByRole("checkbox", { name: "q, 2" }).click();
    await page.getByRole("checkbox", { name: "p, 1" }).click();
    await page.getByRole("tab", { name: "Agent" }).click();
    await page.getByRole("checkbox", { name: /^Codex, / }).click();
    await page.getByRole("button", { name: /^Show \d/ }).click();
    const now = await rows.count();
    await expect(page.getByRole("radio", { name: `${now} active` })).toBeVisible();
    for (const name of await rows.evaluateAll((all) => all.map((one) => one.getAttribute("aria-label")))) expect(name).toContain("codex");
    await page.getByRole("button", { name: "Remove the filter Codex" }).click();
    await expect(rows).toHaveCount(3);
    await page.getByRole("button", { name: "Filters, 4 on" }).click();
    await page.getByRole("button", { name: "Clear all" }).click();
    await page.getByRole("button", { name: "Show 4" }).click();
    await expect(rows).toHaveCount(4);
  });

  test("j. Back goes one screen back: from a session to the server list as it was, from a chat to the list", async () => {
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await expect(page.getByRole("button", { name: "Session options" })).toBeVisible();
    await settle(page);
    await page.goBack();
    // The same tab and the list as it was left.
    await expect(page.getByRole("radio", { name: "4 active" })).toBeVisible();
    await expect(page.getByRole("button", { name: "write tests, codex, idle" })).toBeVisible();
    // A chat opened from a fresh model picker: Back lands on the list, not on the picker.
    await newChat(page, "Local");
    await expect(page.getByLabel("Message")).toBeVisible();
    await settle(page);
    await page.goBack();
    // Nothing was said in it, so there is nothing of it.
    await expect(page.getByRole("radio", { name: "4 active" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Filters" })).toBeVisible();
    await expect(page.getByText("Choose a model")).toHaveCount(0);
    // The list's menu reads it again: pulling it down cannot be the only way. Only the list's own
    // read counts, and it is asked for before Settings, since coming back from there reads it too.
    const listed = () => commands().filter((c) => c.includes("list") && !c.includes("--live") && !c.includes("--archived")).length;
    await settle(page);
    const before = listed();
    await page.getByRole("button", { name: "More options" }).click();
    await page.getByRole("menuitem", { name: "Refresh list" }).click();
    await expect.poll(listed).toBeGreaterThan(before);
    // The server is in the same menu, under Settings; the header's own Back arrow does the same as the browser's.
    await settle(page);
    await page.getByRole("button", { name: "More options" }).click();
    await page.getByRole("menuitem", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
    await expect(page.getByLabel("Address")).toBeVisible();
    await settle(page);
    await page.getByRole("button", { name: "Back" }).click();
    await expect(page.getByRole("button", { name: "Filters" })).toBeVisible();
  });

  test("k. a machine session: search, compact, archive, the archived list, unarchive, delete after a yes", async () => {
    await page.getByLabel("Search", { exact: true }).fill("tests");
    await expect(page.getByText("1 of 4 chats", { exact: true })).toBeVisible();
    await page.getByLabel("Search", { exact: true }).fill("");

    // A busy one can only be read again; an idle Claude one compacts and stays open.
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await options(page);
    await expect(page.getByText("At work: wait for it to finish to act on it.")).toBeVisible();
    await expect(page.getByRole("menuitem")).toHaveText(["Refresh", "Agents and commands"]);
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 500 } });
    await settle(page);
    await page.goBack();

    // Codex: no compact; archive goes back to the list, which says what happened.
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await options(page);
    await expect(page.getByRole("menuitem", { name: "Archive session" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Compact session" })).toHaveCount(0);
    await page.waitForTimeout(100); // the menu listens for Escape once it is drawn
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menuitem")).toHaveCount(0);
    await options(page);
    await page.getByRole("menuitem", { name: "Archive session" }).click();
    await expect(page.getByText("archive bbbb2222-y done")).toBeVisible();

    // The archived list, asked for while the active one is still being read again: the
    // slower, older answer must not land over it.
    await show(page, "Archived");
    await expect(page.getByText("1 archived", { exact: true })).toBeVisible();
    await page.waitForTimeout(2000); // past the slow read of the active list
    await expect(page.getByText("1 archived", { exact: true })).toBeVisible();
    await settle(page);
    await page.getByRole("button", { name: "old work, codex, archived" }).click();
    await options(page);
    await page.getByRole("menuitem", { name: "Unarchive session" }).click();
    await expect(page.getByText("unarchive cccc3333-z done")).toBeVisible();

    // Delete asks first: a no changes nothing, a yes deletes.
    await settle(page);
    await page.getByRole("button", { name: "old work, codex, archived" }).click();
    page.once("dialog", (dialog) => dialog.dismiss());
    await options(page);
    await page.getByRole("menuitem", { name: "Delete session" }).click();
    await expect(page.getByRole("button", { name: "Session options" })).toBeVisible();
    page.once("dialog", (dialog) => dialog.accept());
    await options(page);
    await page.getByRole("menuitem", { name: "Delete session" }).click();
    await expect(page.getByText("delete cccc3333-z done")).toBeVisible();
    await show(page, "Active");
  });

  test("l. a reply to a machine session: it goes, the wait shows, the answer appears; an archived one takes none", async () => {
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await page.getByLabel("Reply").fill("slow please");
    await expect(page.getByLabel("Reply")).toBeFocused();
    await page.getByRole("button", { name: "Send" }).click();
    // Sent: the keyboard goes, and the answer has the screen. (The button keeps the focus in the
    // field, so it is the send that lets it go.)
    await expect(page.getByLabel("Reply")).not.toBeFocused();
    await expect(page.getByTestId("working")).toHaveText(/^Working\.\.\.\d+s$/);
    await expect(page.getByText("answered: slow please")).toBeVisible({ timeout: 20_000 });
    // Among the messages, under what was asked, though the history has neither yet.
    await expect(page.getByText("slow please", { exact: true })).toBeVisible();
    await expect(page.getByText(/^Sent\./)).toHaveCount(0);
    await expect(page.getByTestId("working")).toHaveCount(0);
    await settle(page);
    await page.goBack();

    // A failure says why and gives the text back.
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await page.getByLabel("Reply").fill("fail on purpose");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText("claude timed out (900s)")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByLabel("Reply")).toHaveValue("fail on purpose");
    await settle(page);
    await page.goBack();

    await show(page, "Archived");
    await settle(page);
    await page.getByRole("button", { name: "old work, codex, archived" }).click();
    await expect(page.getByLabel("Reply")).toHaveCount(0);
    await settle(page);
    await page.goBack();
    await show(page, "Active");
  });

  test("m. a long session opens at its last message", async () => {
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await expect(page.getByText(/^message 60\b/)).toBeInViewport({ timeout: 15_000 });
    await expect(page.getByText(/^message 1\b/)).not.toBeInViewport();
    await settle(page);
    await page.goBack();
  });

  test("n. a busy session says what it is doing: in the list, and step by step as it goes", async () => {
    await expect(page.getByText("▸ Run the checks")).toBeVisible();
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await expect(page.getByText("Looking at the build")).toBeVisible();
    await expect(page.getByLabel("Bash: Run the checks, running")).toBeVisible();
    // The next step arrives by itself, and the one before it is done.
    await expect(page.getByLabel("Edit: /p/app.py, running")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByLabel("Bash: Run the checks, done")).toBeVisible();
    // How full it is, as it works; and the closed field is one line, whatever it says.
    await expect(page.getByLabel("190,000 of 200,000 tokens of context used, 95 percent", { exact: true })).toHaveText("190k / 200k");
    expect((await page.getByPlaceholder("Reply", { exact: true }).boundingBox())!.height).toBe(54);
    await expect(page.getByLabel("Edit: /p/app.py, running")).toBeInViewport();
    // Its line folds the steps as a curtain, leaving the newest, and brings them back.
    await page.getByRole("button", { name: /^Fold the \d+ steps$/ }).click();
    await expect(page.getByLabel("Bash: Run the checks, done")).toHaveCount(0);
    await expect(page.getByLabel("Edit: /p/app.py, running")).toBeVisible();
    await page.getByRole("button", { name: /^Show the \d+ steps$/ }).click();
    await expect(page.getByLabel("Bash: Run the checks, done")).toBeVisible();
    await settle(page);
    await page.goBack();
    // The control: an idle one shows no work.
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await expect(page.getByText(/^message 60\b/)).toBeVisible();
    await expect(page.getByTestId("working")).toHaveCount(0);
    await settle(page);
    await page.goBack();
  });

  test("o. an answer is drawn as it was meant: no Markdown marks left, code and tables inside the screen", async () => {
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await expect(page.getByRole("heading", { name: "What changed" })).toBeVisible();
    // An answer is no bubble: nothing behind it, no edge, and the whole width; what the person
    // wrote still is one.
    const answer = page.getByTestId("answer").filter({ has: page.getByRole("heading", { name: "What changed" }) });
    await expect(answer).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    await expect(answer).toHaveCSS("border-top-width", "0px");
    const [wide, screen] = [(await answer.boundingBox())!.width, page.viewportSize()!.width];
    expect(wide).toBeGreaterThan(screen - 48);
    await expect(page.getByText("passes", { exact: true })).toHaveCSS("font-weight", "700");
    await expect(page.getByRole("link", { name: "the docs" })).toBeVisible();
    await expect(page.getByText("Parser", { exact: true })).toBeVisible();
    for (const mark of ["**", "```", "## ", "|---"]) await expect(page.getByText(mark)).toHaveCount(0);
    // The long command scrolls inside its box; the page does not grow sideways.
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: process.env.E2E_SHOT || "test-results/formatted.png" });
    await settle(page);
    await page.goBack();
  });

  test("p. a session is renamed: a refusal says why, and the new name is its heading", async () => {
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await options(page);
    await expect(page.getByText("At work: wait for it to finish to act on it.")).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Rename session" })).toHaveCount(0);
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 500 } });
    await settle(page);
    await page.goBack();
    await settle(page);
    await page.getByRole("button", { name: "write tests, codex, idle" }).click();
    await options(page);
    await page.getByRole("menuitem", { name: "Rename session" }).click();
    await expect(page.getByLabel("New name")).toHaveValue("write tests");
    await page.getByLabel("New name").fill("refuse me");
    await page.getByRole("button", { name: "Save name" }).click();
    await expect(page.getByText("bbbb2222-y is a worker's")).toBeVisible();
    await page.getByLabel("New name").fill("payments work");
    await page.getByRole("button", { name: "Save name" }).click();
    await expect(page.getByText("bbbb2222-y is now payments work")).toBeVisible();
    await expect(page.getByRole("heading", { name: "payments work" })).toBeVisible();
    await expect(page.getByLabel("New name")).toHaveCount(0);
    // Asked for in the menu too: pulling up at the end is not the only way.
    await settle(page);
    await options(page);
    await page.getByRole("menuitem", { name: "Refresh session" }).click();
    await expect(page.getByRole("menuitem")).toHaveCount(0);
    // What it began with is the list's to say, under its name; inside, the first message says it.
    await settle(page);
    await page.goBack();
    await expect(page.getByText("write tests", { exact: true }).last()).toBeVisible();
  });

  test("q. a new session on the server: only the folders the program trusts, then it opens at work", async () => {
    await settle(page);
    await page.getByRole("button", { name: "New", exact: true }).click();
    await page.getByRole("menuitem", { name: "New session on the server" }).click();
    await expect(page.getByText("1 folder Claude Code trusts")).toBeVisible();
    await page.getByRole("tab", { name: "Codex" }).click();
    await expect(page.getByText("2 folders Codex trusts")).toBeVisible();
    await page.getByLabel("Search folders").fill("site");
    await expect(page.getByText("1 folder Codex trusts")).toBeVisible();
    await page.getByLabel("Search folders").fill("");
    await page.getByRole("tab", { name: "Claude Code" }).click();
    await page.getByRole("button", { name: "/home/u/code/shop" }).click();
    await page.getByLabel("First message").fill("fail please");
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.getByText("no terminal here")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByLabel("First message")).toHaveValue("fail please");
    await page.getByLabel("First message").fill("fix the cart");
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.getByRole("heading", { name: "fix the cart" })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByLabel("Bash: Run the checks, running")).toBeVisible();
    // Back is the list, not the form.
    await settle(page);
    await page.goBack();
    await expect(page.getByRole("radio", { name: /^\d+ active$/ })).toBeVisible();
  });

  test("r. an open session: deleting says its terminal closes, and only a done one leaves the screen", async () => {
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).click();
    let asked = "";
    page.once("dialog", (dialog) => {
      asked = dialog.message();
      dialog.accept();
    });
    await options(page);
    await page.getByRole("menuitem", { name: "Delete session" }).click();
    await expect(page.getByText("delete dddd4444-w done")).toBeVisible();
    expect(asked).toContain("open in a terminal on the server, which will be closed");
    // A refusal stays on the session and says why.
    await page.route("**/v1/sessions/dddd4444-w?close=1", (route) => route.fulfill({ status: 409, headers: { "access-control-allow-origin": "*" }, json: { error: { code: "refused", message: "it did not close" } } }));
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).click();
    page.once("dialog", (dialog) => dialog.accept());
    await options(page);
    await page.getByRole("menuitem", { name: "Delete session" }).click();
    await expect(page.getByText("it did not close")).toBeVisible();
    await expect(page.getByRole("button", { name: "Session options" })).toBeVisible();
    await settle(page);
    await page.goBack();
  });

  /** Attach through the + menu, as a person does. */
  async function attach(files: { name: string; mimeType: string; buffer: Buffer }[]) {
    await page.getByRole("button", { name: "Attach", exact: true }).click();
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.getByRole("menuitem", { name: "File", exact: true }).click()]);
    await chooser.setFiles(files);
  }

  test("s. files go with a message to a session, one taken off does not, and the server's paths are not shown", async () => {
    await page.getByRole("button", { name: /^write tests/ }).click();
    await attach([
      { name: "plan.txt", mimeType: "text/plain", buffer: Buffer.from("one") },
      { name: "oops.txt", mimeType: "text/plain", buffer: Buffer.from("two") },
    ]);
    await expect(page.getByText("1 kB").nth(1)).toBeVisible();
    await page.getByRole("button", { name: "Remove oops.txt" }).click();
    await page.getByLabel("Reply").fill("slow read this");
    await page.getByRole("button", { name: "Send" }).click();
    // The file's name under the message, after the file icon: no emoji, which each phone draws its own.
    await expect(page.getByText("plan.txt", { exact: true })).toBeVisible();
    await expect(page.getByText(/📎/)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Remove plan.txt" })).toHaveCount(0);
    await expect.poll(() => commands().filter((c) => c.includes("send")).at(-1)?.at(-1)).toContain("/plan.txt (text/plain");
    const told = commands().filter((c) => c.includes("send")).at(-1)!.at(-1)!;
    expect(told).toContain("slow read this\n\nAttached files, on this computer:");
    expect(told).not.toContain("oops.txt");
    await expect(page.getByText("answered: slow read this", { exact: false })).toBeVisible({ timeout: 15_000 });
  });

  test("t. a voice note is recorded, transcribed by the server, and sent on its own", async () => {
    // Beside Send, not in the + menu; sending it is one tap, with nothing to attach first.
    await page.getByRole("button", { name: "Attach", exact: true }).click();
    await expect(page.getByRole("menuitem", { name: "File", exact: true })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /record/i })).toHaveCount(0);
    await page.getByLabel("Close", { exact: true }).click({ position: { x: 5, y: 5 } });
    await page.getByRole("button", { name: "Record a voice note" }).click();
    await expect(page.getByText("Recording 0:01")).toBeVisible();
    await page.getByRole("button", { name: "Cancel the recording" }).click();
    await expect(page.getByRole("button", { name: /^Remove voice/ })).toHaveCount(0);
    // Stopped, it waits beside the message: nothing is sent until Send.
    const sent = commands().filter((c) => c.includes("send")).length;
    await page.getByRole("button", { name: "Record a voice note" }).click();
    await expect(page.getByText("Recording 0:01")).toBeVisible();
    await page.getByRole("button", { name: "Stop the recording" }).click();
    await expect(page.getByText("hello from the recording", { exact: false })).toBeVisible();
    await expect(page.getByRole("button", { name: "Send", exact: true })).toBeEnabled();
    await page.waitForTimeout(500);
    expect(commands().filter((c) => c.includes("send")).length).toBe(sent);
    await page.getByRole("button", { name: /^Remove voice/ }).click();
    await page.getByRole("button", { name: "Record a voice note" }).click();
    await expect(page.getByText("Recording 0:01")).toBeVisible();
    await page.getByRole("button", { name: "Send the recording" }).click();
    await expect.poll(() => commands().filter((c) => c.includes("send")).at(-1)?.at(-1)).toContain("What is said in it: hello from the recording");
    await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
    await expect(page.getByTestId("working")).toHaveCount(0, { timeout: 15_000 });
  });

  test("u. a skill is called first in the message, and the next one takes its place", async () => {
    await page.getByLabel("Reply").fill("the cart page");
    for (const [name, text] of [["deploy", "/deploy the cart page"], ["review", "/review the cart page"]]) {
      await page.getByRole("button", { name: "Attach", exact: true }).click();
      await page.getByRole("menuitem", { name: "Skill" }).click();
      await page.getByRole("button", { name, exact: true }).click();
      await expect(page.getByLabel("Reply")).toHaveValue(text);
    }
    await page.getByLabel("Reply").fill("");
  });

  test("u2. voice mode: a spoken turn is heard, checked, sent, and its answer read aloud", async () => {
    // The fake microphone says one turn: quiet, a tone, then quiet that ends it.
    // The server caches WAVs by their text, language, and command. Count the browser's audio
    // request instead of the fake command: a repeated suite run may legitimately serve the cache.
    let spoken = 0;
    page.on("request", (request) => {
      const path = new URL(request.url()).pathname;
      if (request.method() === "GET" && /^\/v1\/speech\/[0-9a-f]{32}$/.test(path)) spoken += 1;
    });
    const spokenBefore = spoken;
    // Voice mode is the disc beside the composer (2026-12-31), no longer in the + menu.
    await page.getByRole("button", { name: "Voice mode", exact: true }).click();
    await expect(page.getByLabel("Reply")).toHaveCount(0);
    // A session is told what to do: what was heard waits to be checked.
    await expect(page.getByLabel("What you said, to check")).toHaveValue("hello from the recording", { timeout: 15_000 });
    await page.getByRole("button", { name: "Send what you said" }).click();
    await expect.poll(() => commands().filter((c) => c.includes("send")).at(-1)?.at(-1)).toContain("hello from the recording");
    await expect(page.getByText("answered: hello from the recording", { exact: false })).toBeVisible({ timeout: 20_000 });
    // The answer goes to the server's voice to be read aloud.
    await expect.poll(() => spoken, { timeout: 15_000 }).toBeGreaterThan(spokenBefore);
    await page.getByRole("button", { name: "End voice mode and type" }).click();
    await expect(page.getByLabel("Reply")).toBeVisible();
  });

  test("v. a closed session goes on with another model; Codex's connectors are shown, not switched", async () => {
    // The model stands beside the text while one writes, and no longer in the menu.
    await page.getByLabel("Reply").click();
    await page.getByRole("button", { name: /^Model: / }).click();
    await page.getByRole("radio", { name: "Fast" }).click();
    await expect(page.getByText("next: Fast", { exact: false })).toBeVisible();
    await page.getByLabel("Reply").fill("go on");
    await page.getByRole("button", { name: "Send" }).click();
    await expect.poll(() => commands().filter((c) => c.includes("send")).at(-1)?.join(" ")).toContain("--model fast");
    await expect(page.getByTestId("working")).toHaveCount(0, { timeout: 15_000 });
    await settle(page);
    await page.goBack();
    // Open in a terminal: its model is changed there, so it is not in the menu.
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).click();
    await options(page);
    await expect(page.getByRole("menuitem", { name: "Rename session" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Model session" })).toHaveCount(0);
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 700 } });
    // An open one is told at once; what it refuses is said, and what was there stays.
    await page.getByLabel("Reply").click();
    await page.getByRole("button", { name: /^Model: / }).click();
    await page.getByRole("radio", { name: "Opus (latest)" }).click();
    await expect(page.getByText("Set model to Opus")).toBeVisible();
    expect(commands().filter((c) => c.includes("switch")).at(-1)?.join(" ")).toContain("--model opus");
    await page.getByLabel("Reply").click();
    await page.getByRole("button", { name: "Model: Opus" }).click();
    await page.getByRole("radio", { name: "Low effort" }).click();
    await expect(page.getByText("Changing it in the session…")).toHaveCount(0);
    expect(commands().filter((c) => c.includes("switch")).at(-1)?.join(" ")).toContain("--effort low");
    await page.getByLabel("Reply").click();
    await expect(page.getByRole("button", { name: "Model: Opus, Low" })).toBeVisible();
    await settle(page);
    await page.goBack();
  });

  test("w. a new Claude session: its folder's connectors are switched one by one", async () => {
    await settle(page);
    await page.getByRole("button", { name: "New", exact: true }).click();
    await page.getByRole("menuitem", { name: "New session on the server" }).click();
    await page.getByRole("button", { name: "/home/u/code/shop" }).click();
    // Which model answers is said before one is chosen, and the server's own is offered.
    await page.getByRole("button", { name: "Model: Opus, High" }).click();
    await expect(page.getByRole("radio", { name: "Default: Opus (latest)" })).toBeChecked();
    await page.getByRole("radio", { name: "qwen:30b (local GPU)" }).click();
    await expect(page.getByRole("button", { name: "Model: qwen:30b" })).toBeVisible();
    await page.getByRole("button", { name: "Attach", exact: true }).click();
    await page.getByRole("menuitem", { name: "Connectors" }).click();
    const mail = page.getByRole("switch", { name: "Mail" });
    await expect(mail).not.toBeChecked();
    await mail.click();
    await expect(mail).toBeChecked();
    expect(commands().at(-1)).toContain("--on=https://mail.example.com/mcp");
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await settle(page);
    await page.goBack();
  });

  test("x. a chat gets a file's words, refuses what it cannot see, and draws formulas", async () => {
    await newChat(page, "Local");
    // Writing gives the text the whole width, the buttons under it, and it goes back when left empty.
    const field = page.getByLabel("Message");
    const send = page.getByRole("button", { name: "Send" });
    const narrow = (await field.boundingBox())!;
    expect(narrow.x + narrow.width).toBeLessThan((await send.boundingBox())!.x);
    await field.click();
    const wide = (await field.boundingBox())!;
    expect(wide.width).toBeGreaterThan(narrow.width + 100);
    expect(wide.y + wide.height).toBeLessThanOrEqual((await send.boundingBox())!.y);
    await page.keyboard.type("hi");
    await expect(field).toHaveValue("hi");
    // It grows with what is written, up to a limit, and Send stays under it.
    await field.fill("more and more words ".repeat(12));
    const tall = (await field.boundingBox())!;
    expect(tall.height).toBeGreaterThan(wide.height + 40);
    expect(tall.y + tall.height).toBeLessThanOrEqual((await send.boundingBox())!.y);
    await field.fill("more and more words ".repeat(90));
    expect((await field.boundingBox())!.height).toBe(240);
    await field.fill("");
    await field.blur();
    expect((await field.boundingBox())!.width).toBe(narrow.width);
    await attach([{ name: "shot.png", mimeType: "image/png", buffer: Buffer.from([137, 80, 78, 71, 0]) }]);
    await expect(page.getByText("1 kB")).toBeVisible();
    await say(page, "what is it");
    await expect(page.getByText(/does not see pictures/)).toBeVisible();
    await expect(page.getByLabel("Message")).toHaveValue("what is it");
    await page.getByRole("button", { name: "Remove shot.png" }).click();
    await attach([{ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("the cart is red") }]);
    await expect(page.getByText("1 kB")).toBeVisible();
    await say(page, "so $x^2 + a_1$");
    await expect(page.getByText(/x² \+ a₁/)).toBeVisible();
    const sent = (await calls()).filter((c) => c.method === "POST").at(-1)!;
    expect(sent.body!.text).toContain("the cart is red");
  });

  test("y. while one thing is done nothing else can be, and a double tap counts once", async () => {
    await settle(page);
    await page.getByRole("button", { name: "Back to chats" }).click();
    // Two taps on a row open one screen: one Back returns to the list.
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).dblclick();
    await expect(page.getByRole("button", { name: "Session options" })).toBeVisible();
    let deletes = 0;
    await page.route("**/v1/sessions/dddd4444-w?close=1", async (route) => {
      if (route.request().method() !== "DELETE") return route.fallback();
      deletes += 1;
      await new Promise((done) => setTimeout(done, 1500));
      await route.fulfill({ status: 409, headers: { "access-control-allow-origin": "*" }, json: { error: { code: "refused", message: "it did not close this time" } } });
    });
    await page.getByLabel("Reply").fill("wait for me");
    page.on("dialog", (dialog) => dialog.accept());
    await options(page);
    await page.getByRole("menuitem", { name: "Delete session" }).dblclick();
    await expect(page.getByText("Deleting…")).toBeVisible();
    await expect(page.getByRole("button", { name: "Session options" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Attach", exact: true })).toBeDisabled();
    await expect(page.getByText("it did not close this time")).toBeVisible();
    // Done: everything is back, with what was written.
    await expect(page.getByText("Deleting…")).toHaveCount(0);
    await expect(page.getByLabel("Reply")).toHaveValue("wait for me");
    expect(deletes).toBe(1);
    const before = commands().filter((c) => c.includes("send")).length;
    await page.getByRole("button", { name: "Send" }).dblclick();
    await expect(page.getByText("answered: wait for me", { exact: false })).toBeVisible({ timeout: 15_000 });
    expect(commands().filter((c) => c.includes("send")).length).toBe(before + 1);
    await page.waitForTimeout(500);
    await settle(page);
    await page.goBack();
    await expect(page.getByRole("radio", { name: /^\d+ active$/ })).toBeVisible();
  });

  test("z. a session that waits for a person comes first, says what for, and is not written over", async () => {
    const permission = { id: "toolu_list", tool: "Shell", text: "git worktree add -b codex/permissions .claude/worktrees/codex-permissions origin/main --with-a-long-option" };
    await page.route("**/v1/sessions", async (route) => {
      const answer = await route.fetch();
      const told = await answer.json();
      for (const one of told.sessions) if (one.sid === "bbbb2222-y") one.needs = { kind: "permission", text: "", since: 1, open: true, permission };
      await route.fulfill({ response: answer, json: told });
    });
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify({ running: false, since: "t1", steps: [], needs: { kind: "permission", text: "", since: 1, open: true, permission } })}\n\n` }));
    await show(page, "Archived");
    await show(page, "Active");
    const rows = page.getByRole("button", { name: /, (claude|codex), \w+/ });
    await expect(rows.first()).toHaveAccessibleName(/Needs your approval: Shell: git worktree add/);
    await expect(page.getByText("Needs your approval: Shell: git worktree add -b codex\/permissions .claude\/worktrees\/codex-permissions origin\/main --with-a-long-option")).toBeVisible();
    // The hand is drawn, not the emoji ✋.
    await expect(page.getByTestId("icon-hand").first()).toBeVisible();
    await expect(page.getByText(/✋/)).toHaveCount(0);
    await settle(page);
    await rows.first().click();
    await expect(page.getByTestId("permission")).toContainText("git worktree add -b codex/permissions");
    // What is written waits for it to be answered: it would be the answer, typed in now.
    await page.getByLabel("Reply").fill("yes");
    await expect(page.getByRole("button", { name: "Send" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Queue message" })).toBeEnabled();
    await page.getByLabel("Reply").fill("");
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions/bbbb2222-y/activity");
    await page.unroute("**/v1/sessions");
  });

  test("z1. a menu open in its terminal is named for what it is, not as a question to look for", async () => {
    // Measured on a phone (2026-12-25): "Waits for you / Answer it on the server" for a session whose
    // Claude Code said `dialog open`, while its terminal showed nothing to answer.
    await page.route("**/v1/sessions", async (route) => {
      const answer = await route.fetch();
      const told = await answer.json();
      for (const one of told.sessions) if (one.sid === "bbbb2222-y") one.needs = { kind: "dialog", text: "", since: 1, open: true };
      await route.fulfill({ response: answer, json: told });
    });
    await show(page, "Archived");
    await show(page, "Active");
    const rows = page.getByRole("button", { name: /, (claude|codex), \w+/ });
    await expect(rows.first()).toHaveAccessibleName(/A menu is open in its terminal$/);
    await expect(page.getByText("A menu is open in its terminal")).toBeVisible();
    await settle(page);
    await rows.first().click();
    await expect(page.getByText("press Esc in that terminal on the server", { exact: false })).toBeVisible();
    await expect(page.getByText("Answer it on the server, in its terminal", { exact: false })).toHaveCount(0);
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions");
    // The list asks again, so the menu it was told of is not carried into the next test.
    await show(page, "Archived");
    await show(page, "Active");
    await expect(page.getByText("A menu is open in its terminal")).toHaveCount(0);
  });

  test("z2. a form is answered from here: every question first, a refusal keeps what was chosen, and it goes once", async () => {
    const form = {
      id: "toolu_1",
      questions: [
        { header: "Scope", question: "Which part first?", multi: false, options: [{ label: "The API", description: "The route, without the screen" }, { label: "The app", description: "" }] },
        { header: "Checks", question: "What must pass?", multi: true, options: [{ label: "Types", description: "" }, { label: "Tests", description: "All of them" }] },
      ],
    };
    const told = { running: true, since: "t1", steps: [], needs: { kind: "answer", text: "Which part first?", since: 1, open: true, form } };
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify(told)}\n\n` }));
    const sent: unknown[] = [];
    let half = false;
    await page.route("**/v1/sessions/bbbb2222-y/answer", async (route) => {
      if (route.request().method() === "OPTIONS") return route.fallback();
      sent.push(route.request().postDataJSON());
      if (half) return route.fulfill({ status: 409, headers: { "Access-Control-Allow-Origin": "*" }, json: { error: { code: "half_answered", message: "Finish it in its terminal, please." } } });
      const refused = sent.length === 1;
      await route.fulfill({ status: refused ? 409 : 200, headers: { "Access-Control-Allow-Origin": "*" }, json: refused ? { error: { code: "refused", message: "Another window has it open." } } : { result: "Answered." } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    const go = page.getByRole("button", { name: "Send the answer" });
    await expect(page.getByText("2 to answer")).toBeVisible();
    await expect(page.getByText("in its terminal", { exact: false })).toHaveCount(0);
    await page.getByRole("radio", { name: "The app" }).click();
    await page.getByRole("radio", { name: /^The API/ }).click();
    await expect(page.getByRole("radio", { name: "The app" })).not.toBeChecked();
    await expect(go).toBeDisabled();
    await page.getByRole("checkbox", { name: /^Tests/ }).click();
    await page.getByRole("checkbox", { name: "Other" }).click();
    await expect(go).toBeDisabled();
    // Each choice is drawn, never the marks ☑ ☐ ◉ ○: one radio on, the other off; two boxes ticked,
    // one not (each question has its Other).
    const form_ = page.getByRole("radiogroup", { name: "Which part first?" });
    await expect(form_.getByTestId("icon-radioOn")).toHaveCount(1);
    await expect(form_.getByTestId("icon-radio")).toHaveCount(2);
    await expect(page.getByTestId("icon-boxChecked")).toHaveCount(2);
    await expect(page.getByTestId("icon-box")).toHaveCount(1);
    await expect(page.getByText(/[☑☐◉○]/)).toHaveCount(0);
    await page.getByLabel("Your own answer: What must pass?").fill("the name\ngate");
    await go.click();
    await expect(page.getByText("Another window has it open.")).toBeVisible();
    await expect(page.getByRole("radio", { name: /^The API/ })).toBeChecked();
    await go.click();
    await expect(go).toHaveCount(0);
    const right = { id: "toolu_1", answers: [{ choices: [0], text: "" }, { choices: [1], text: "the name gate" }] };
    expect(sent).toEqual([right, right]);
    // The session says the same form until it goes on: it is not asked again.
    await page.waitForTimeout(3500);
    await expect(go).toHaveCount(0);
    // Another one stops half way: it is not offered again, and where to finish it stays said.
    half = true;
    form.id = "toolu_2";
    form.questions.pop();
    await page.getByRole("radio", { name: "The app" }).click();
    await go.click();
    await expect(page.getByText("Finish it in its terminal, please.")).toBeVisible();
    await expect(go).toHaveCount(0);
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions/bbbb2222-y/activity");
    await page.unroute("**/v1/sessions/bbbb2222-y/answer");
  });

  test("z2m. a menu the program draws itself is offered as its form: its rows, and words only where it has a row for them", async () => {
    const menu = (other: boolean) => ({
      id: "menu-0123456789ab",
      questions: [{ header: "Model switch", question: "Switch to the other model and keep going?", multi: false, other, options: [{ label: "Switch automatically", description: "Without asking from now on" }, { label: "Stay on this model", description: "Ask me each time" }] }],
    });
    let shown = menu(true);
    const told = () => ({ running: false, since: "t1", steps: [], needs: { kind: "answer", text: "", since: 1, open: true, form: shown } });
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify(told())}\n\n` }));
    const sent: unknown[] = [];
    await page.route("**/v1/sessions/bbbb2222-y/answer", async (route) => {
      if (route.request().method() === "OPTIONS") return route.fallback();
      sent.push(route.request().postDataJSON());
      await route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { result: "Chosen." } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    // Not "answer it in its terminal": the menu itself, heading, words and rows.
    await expect(page.getByText("Switch to the other model and keep going?")).toBeVisible();
    await expect(page.getByText("Answer it on the server, in its terminal", { exact: false })).toHaveCount(0);
    await expect(page.getByRole("radio", { name: /^Stay on this model/ })).toBeVisible();
    // Its row for one's own words is the form's Other.
    await expect(page.getByRole("radio", { name: "Other" })).toBeVisible();
    await page.getByRole("radio", { name: /^Stay on this model/ }).click();
    await page.getByRole("button", { name: "Send the answer" }).click();
    await expect.poll(() => sent).toEqual([{ id: "menu-0123456789ab", answers: [{ choices: [1], text: "" }] }]);
    await settle(page);
    await page.goBack();
    // Control: a menu with no such row has no Other.
    shown = { ...menu(false), id: "menu-ba9876543210" };
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await expect(page.getByRole("radio", { name: /^Switch automatically/ })).toBeVisible();
    await expect(page.getByRole("radio", { name: "Other" })).toHaveCount(0);
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions/bbbb2222-y/activity");
    await page.unroute("**/v1/sessions/bbbb2222-y/answer");
  });

  test("z5. the closed ones are asked for with one tap; opening one does not make it Active, and a draft is there on coming back", async () => {
    await page.route("**/v1/sessions", async (route) => {
      const answer = await route.fetch();
      const told = await answer.json();
      const like = told.sessions.find((one: { sid: string }) => one.sid === "bbbb2222-y");
      for (const n of [1, 2, 3]) told.sessions.push({ ...like, sid: `eeee000${n}-v`, short: `eeee000${n}`, title: `old thing ${n}`, name: null, status: "closed", project: n === 3 ? "/only-closed" : "/q", updated_at: 0.5 });
      await route.fulfill({ response: answer, json: told });
    });
    await show(page, "Archived");
    await expect(page.getByRole("heading", { name: "Archived" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Filters, 1 on" })).toBeVisible();
    await page.getByRole("button", { name: "Remove the filter Archived" }).click();
    const old = page.getByRole("button", { name: /^old thing \d, / });
    const closedOnes = page.getByRole("radio", { name: "3 closed" });
    await expect(closedOnes).toBeVisible();
    await expect(old).toHaveCount(0);
    // Only the closed ones, and the active ones are a tap away.
    await closedOnes.click();
    await expect(old).toHaveCount(3);
    await expect(closedOnes).toBeChecked();
    await expect(page.getByRole("button", { name: "write tests, codex, idle" })).toHaveCount(0);
    // Read and left: it remains Closed when the Active tab is selected.
    await settle(page);
    await page.getByRole("button", { name: /^old thing 1, / }).click();
    const reply = page.getByLabel("Reply");
    await expect(reply).toBeVisible();
    await settle(page);
    await page.goBack();
    await page.getByRole("radio", { name: /^\d+ active$/ }).click();
    await expect(old).toHaveCount(0);
    await expect(page.getByRole("button", { name: "write tests, codex, idle" })).toBeVisible();
    await expect(page.getByRole("radio", { name: "3 closed" })).toBeVisible();
    // A search looks through them all, and offers no link.
    await page.getByLabel("Search", { exact: true }).fill("old thing");
    await expect(old).toHaveCount(3);
    await expect(page.getByRole("radio", { name: /^\d+ (closed|active)$/ })).toHaveCount(0);
    await page.getByLabel("Search", { exact: true }).fill("");
    // The tab and the link are one choice; a project of closed ones only can be chosen, and says so.
    await page.getByRole("button", { name: "Filters", exact: true }).click();
    await page.getByRole("tab", { name: "Status" }).click();
    await expect(page.getByRole("radio", { name: /^Active, / })).toBeChecked();
    await page.getByRole("tab", { name: "Project" }).click();
    await page.getByRole("checkbox", { name: "only-closed, 0" }).click();
    await page.getByRole("button", { name: "Show 0" }).click();
    await expect(page.getByText("No active chat matches.")).toBeVisible();
    await page.getByRole("button", { name: "Show 1 closed" }).click();
    await expect(old).toHaveCount(1);
    await page.getByRole("radio", { name: "0 active" }).click();
    await page.getByRole("button", { name: "Show all" }).click();
    // What was written and not sent.
    await page.getByRole("radio", { name: "3 closed" }).click();
    await settle(page);
    await page.getByRole("button", { name: /^old thing 1, / }).click();
    await reply.fill("half a thought,\nand more");
    await settle(page);
    await page.goBack();
    await expect(page.getByText("Draft: half a thought, and more")).toBeVisible();
    await expect(page.getByRole("button", { name: "old thing 1, codex, closed, draft" })).toBeVisible();
    await page.getByRole("button", { name: /^old thing 1, / }).click();
    await expect(reply).toHaveValue("half a thought,\nand more");
    await reply.fill("");
    await settle(page);
    await page.goBack();
    await expect(page.getByText(/^Draft:/)).toHaveCount(0);
    // Files that the server has stay too.
    await page.getByRole("button", { name: /^old thing 1, / }).click();
    await page.getByRole("button", { name: "Attach", exact: true }).click();
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.getByRole("menuitem", { name: "File", exact: true }).click()]);
    await chooser.setFiles({ name: "kept.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
    await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
    await settle(page);
    await page.goBack();
    await expect(page.getByText("Draft: 1 file")).toBeVisible();
    await page.getByRole("button", { name: /^old thing 1, / }).click();
    await page.getByRole("button", { name: "Remove kept.txt" }).click();
    await settle(page);
    await page.goBack();
    await expect(page.getByText(/^Draft:/)).toHaveCount(0);
    // The tab stays where it was left: the tests after this one start from Active.
    await page.getByRole("radio", { name: /^\d+ active$/ }).click();
    await page.unroute("**/v1/sessions");
  });

  test("z4. a message of several lines is shown once, though the session keeps it on one", async () => {
    let went = false;
    const at = new Date().toISOString();
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify({ running: went, since: went ? "t2" : "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "codex", sid: "bbbb2222-y", messages: [{ role: "assistant", content: "Ready.", at: "2026-01-01T00:00:00Z" }, ...(went ? [{ role: "user", content: "- first thing - second thing", at }] : [])] } }));
    await page.route("**/v1/sessions/bbbb2222-y/messages", (route) => {
      if (route.request().method() === "POST") went = true;
      return route.request().method() === "OPTIONS" ? route.fallback() : route.fulfill({ status: 202, headers: { "Access-Control-Allow-Origin": "*" }, json: { state: "sending", result: "" } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await expect(page.getByText("Ready.")).toBeVisible();
    await page.getByLabel("Reply").fill("- first thing\n- second thing");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/first thing/)).toHaveCount(1);
    await page.waitForTimeout(4000);
    await expect(page.getByText("- first thing - second thing")).toBeVisible();
    await expect(page.getByText(/first thing/)).toHaveCount(1);
    await settle(page);
    await page.goBack();
    for (const path of ["activity", "history", "messages"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
  });

  test("z7. a message joined to what the session's box already held is shown once, while it works", async () => {
    let went = false;
    const at = new Date().toISOString();
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify({ running: went, since: went ? "t2" : "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "codex", sid: "bbbb2222-y", messages: [{ role: "assistant", content: "Ready.", at: "2026-01-01T00:00:00Z" }, ...(went ? [{ role: "user", content: "add those placesYes, write in the thread", at }] : [])] } }));
    await page.route("**/v1/sessions/bbbb2222-y/messages", (route) => {
      if (route.request().method() === "POST") went = true;
      return route.request().method() === "OPTIONS" ? route.fallback() : route.fulfill({ status: 202, headers: { "Access-Control-Allow-Origin": "*" }, json: { state: "sending", result: "" } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    // Idle when it is sent (one written while it works waits its turn), at work as soon as it went.
    await expect(page.getByPlaceholder("Reply", { exact: true })).toBeVisible();
    await page.getByLabel("Reply").fill("Yes, write in the thread");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText("add those placesYes, write in the thread")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/write in the thread/)).toHaveCount(1);
    await settle(page);
    await page.goBack();
    for (const path of ["activity", "history", "messages"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
  });

  test("z8. what another agent wrote says whose it is; a long one is opened without moving it", async () => {
    const at = (minute: number) => new Date(Date.UTC(2026, 0, 5, 15, minute)).toISOString();
    const long = ["Please run this:", "", "```sql", ...Array.from({ length: 40 }, (_, i) => `SELECT ${i + 1};`), "```", "", "The last line."].join("\n");
    const said = [
      { role: "user", content: "wait for the others", at: at(1) },
      { role: "assistant", content: "Waiting.", at: at(2) },
      { role: "notice", from: "builds", content: "builds is idle", at: at(3) },
      { role: "agent", from: "support-worker", content: "The **build** is ready.", at: at(4) },
      { role: "agent", from: "", content: "No name here.", at: at(5) },
      { role: "agent", from: "support-worker", content: long, at: at(6) },
    ];
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify({ running: true, since: "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "codex", sid: "bbbb2222-y", messages: said } }));
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await expect(page.getByTestId("from")).toHaveCount(3);
    await expect(page.getByText("From support-worker", { exact: true })).toHaveCount(2);
    await expect(page.getByText("From another session", { exact: true })).toBeVisible();
    await expect(page.getByTestId("notice")).toHaveText(/^builds is idle · /);
    await expect(page.getByText("The last line.")).toHaveCount(0);
    if (process.env.E2E_SHOTS) {
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        await page.waitForTimeout(200);
        await page.screenshot({ path: `${process.env.E2E_SHOTS}/from-${scheme}.png` });
      }
      await page.emulateMedia({ colorScheme: null });
    }
    const all = page.getByRole("button", { name: "Show all of the message from support-worker" });
    expect((await all.boundingBox())!.height).toBeGreaterThanOrEqual(48);
    const top = async () => Math.round((await page.getByTestId("from").last().boundingBox())!.y);
    // Past the time in which the list still goes to its end by itself.
    await page.waitForTimeout(1200);
    const before = await top();
    await all.click();
    await expect(page.getByText("The last line.")).toHaveCount(1);
    await page.waitForTimeout(500);
    expect(await top()).toBe(before);
    await expect(all).toHaveCount(0);
    await settle(page);
    await page.goBack();
    for (const path of ["activity", "history"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
  });

  test("z3. what a session may do without asking is in the + menu, and it is changed there; unknown, it is not offered", async () => {
    const told = { running: false, since: "t1", steps: [], needs: null, mode: { now: "auto", offered: ["manual", "acceptEdits", "plan", "auto"], why: undefined as string | undefined } };
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify(told)}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/mode", async (route) => {
      if (route.request().method() === "OPTIONS") return route.fallback();
      const asked = route.request().postDataJSON().mode;
      if (asked === "manual") return route.fulfill({ status: 409, headers: { "Access-Control-Allow-Origin": "*" }, json: { error: { code: "refused", message: "A dialog is open in it." } } });
      told.mode.now = asked;
      await route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { mode: asked, result: "" } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    const add = page.getByRole("button", { name: "Attach", exact: true });
    const entry = (now: string) => page.getByRole("menuitem", { name: `Permission, ${now}` });
    await expect(page.getByText(/ · idle$/)).toBeVisible();
    await add.click();
    await expect(page.getByRole("menuitem")).toHaveText([/Photo or video/, /File/, /Skill/, /Connectors/, /Permission\s*Auto/]);
    await entry("Auto").click();
    await expect(page.getByRole("radio", { name: /^Auto/ })).toBeChecked();
    await page.getByRole("radio", { name: /^Plan/ }).click();
    await expect(page.getByText("Permission: Plan.")).toBeVisible();
    await add.click();
    await entry("Plan").click();
    await page.getByRole("radio", { name: /^Manual/ }).click();
    await expect(page.getByText("A dialog is open in it.")).toBeVisible();
    await add.click();
    await expect(entry("Plan")).toBeVisible();
    await page.getByLabel("Close", { exact: true }).click({ position: { x: 5, y: 5 } });
    // One left waiting by another test would answer first.
    page.removeAllListeners("dialog");
    // Started in Don't ask: it is told, it can be left after a yes, and it is not offered again.
    told.mode.now = "dontAsk";
    await add.click();
    await entry("Don't ask").click();
    await expect(page.getByRole("radio")).toHaveCount(5);
    await expect(page.getByText("cannot be put back in it from here", { exact: false })).toBeVisible();
    page.once("dialog", (dialog) => dialog.dismiss());
    await page.getByRole("radio", { name: /^Auto/ }).click();
    await add.click();
    await entry("Don't ask").click();
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("radio", { name: /^Auto/ }).click();
    await expect(page.getByText("Permission: Auto.")).toBeVisible();
    await add.click();
    await entry("Auto").click();
    await expect(page.getByRole("radio")).toHaveCount(4);
    await page.getByRole("button", { name: "Close", exact: true }).click();
    // Where it cannot be changed it is told with why, and there is nothing to choose.
    told.mode = { now: "dontAsk", offered: [], why: "`3ee90e12` is a worker: its profile sets its mode." };
    await add.click();
    await entry("Don't ask").click();
    await expect(page.getByRole("radio")).toHaveCount(1);
    await expect(page.getByText("3ee90e12 is a worker: its profile sets its mode.")).toBeVisible();
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await add.click();
    await page.getByLabel("Close", { exact: true }).click({ position: { x: 5, y: 5 } });
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions/bbbb2222-y/activity");
    await page.unroute("**/v1/sessions/bbbb2222-y/mode");
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await add.click();
    await expect(page.getByRole("menuitem", { name: "Connectors" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /^Permission/ })).toHaveCount(0);
    await page.getByLabel("Close", { exact: true }).click({ position: { x: 5, y: 5 } });
    await settle(page);
    await page.goBack();
  });

  test("za. what runs inside a chat is looked at over it and closed, and a session it opened is not in the list", async () => {
    await page.route("**/v1/sessions", async (route) => {
      const answer = await route.fetch();
      const told = await answer.json();
      for (const one of told.sessions) if (one.sid === "dddd4444-w") one.parent = "aaaa1111-x";
      const child = told.sessions.find((one: { sid: string }) => one.sid === "dddd4444-w");
      if (child) told.sessions.push({ ...child, sid: "eeee4444-z", short: "eeee4444", title: "orphan child", parent: "gone1111-x", status: "busy" });
      await route.fulfill({ response: answer, json: told });
    });
    await show(page, "Archived");
    await show(page, "Active");
    const mother = page.getByRole("button", { name: /^fix the build, / });
    await expect(mother).toBeVisible();
    await expect(page.getByRole("button", { name: /^left open, / })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^orphan child, / })).toHaveCount(0);
    await page.getByLabel("Search").fill("orphan child");
    await expect(page.getByRole("button", { name: /^orphan child, / })).toBeVisible();
    await expect(page.getByText(/Opened by another session/)).toBeVisible();
    await page.getByLabel("Search").fill("");
    await settle(page);
    await mother.click();
    const line = page.getByRole("button", { name: "Running: 1 subagent" });
    const finished = page.getByRole("button", { name: /^Run every test, Command · done/ });
    await line.click();
    await expect(page.getByRole("button", { name: /^Look for the cause, Subagent · running/ })).toBeVisible();
    await expect(finished).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^left open, Session/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Close", exact: true }).click();
    const everything = async () => {
      await page.getByRole("button", { name: "Session options" }).click();
      await page.getByRole("menuitem", { name: "Agents and commands" }).click();
    };
    await everything();
    await page.getByRole("button", { name: /^Look for the cause, Subagent · running/ }).click();
    await expect(page.getByText("The parser drops a line")).toBeVisible();
    await page.getByRole("button", { name: "All", exact: true }).click();
    await finished.click();
    await expect(page.getByText("12 passed")).toBeVisible();
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await expect(page.getByText("12 passed")).toHaveCount(0);
    await everything();
    await page.getByRole("button", { name: /^left open, Session/ }).click();
    await expect(page.getByRole("heading", { name: "left open" })).toBeVisible();
    await settle(page);
    await page.goBack();
    await expect(line).toBeVisible();
    await settle(page);
    await page.goBack();
    await page.unroute("**/v1/sessions");
  });

  test("zb. a session at work can be stopped, and what is written meanwhile is sent instead", async () => {
    await page.getByRole("button", { name: /^fix the build, / }).click();
    const stop = page.getByRole("button", { name: "Stop the current work", exact: true });
    await expect(stop).toBeVisible();
    await page.getByLabel("Reply").fill("and then this");
    await expect(stop).toHaveCount(0);
    // At work and asking nothing: it goes into the work, as typed in its terminal.
    await expect(page.getByRole("button", { name: "Send" })).toBeEnabled();
    await page.getByLabel("Reply").fill("");
    await stop.click();
    await expect(page.getByText("Stopped.")).toBeVisible();
    expect(commands().some((c) => c.includes("stop") && c.includes("aaaa1111-x"))).toBe(true);
    await settle(page);
    await page.goBack();
    await page.getByRole("button", { name: /^write tests, / }).click();
    await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
    await expect(stop).toHaveCount(0);
    await settle(page);
    await page.goBack();
  });

  test("zc. a chat opens at its very end: nothing of the last message is left under the composer", async () => {
    await page.setViewportSize({ width: 400, height: 420 });
    await page.route("**/v1/sessions/*/history", async (route) => {
      const answer = await route.fetch();
      const told = await answer.json();
      const many = Array.from({ length: 12 }, (_, n) => ({ role: n % 2 ? "assistant" : "user", content: `message ${n}\n\nwith a second paragraph` }));
      await route.fulfill({ response: answer, json: { ...told, messages: many } });
    });
    await page.getByRole("button", { name: /^write tests, / }).click();
    const last = page.getByText("message 11");
    await expect(last).toBeVisible();
    const short = () =>
      last.evaluate((node) => {
        let at: HTMLElement | null = node as HTMLElement;
        while (at && !(at.scrollHeight > at.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(at).overflowY))) at = at.parentElement;
        return at ? Math.round(at.scrollHeight - at.scrollTop - at.clientHeight) : -1;
      });
    await page.waitForTimeout(1500);
    expect(await short()).toBeLessThanOrEqual(1);
    expect(await short()).toBeGreaterThanOrEqual(0);
    await page.unroute("**/v1/sessions/*/history");
    await settle(page);
    await page.goBack();
  });

  test("zd. what is at work has a light that beats, still for whoever asked for less motion", async () => {
    const busy = page.getByRole("button", { name: /^fix the build, claude, busy/ });
    const light = busy.getByTestId("pulse");
    const values = async () => {
      const seen = new Set<string>();
      for (let n = 0; n < 5; n += 1) {
        seen.add(await light.evaluate((node) => getComputedStyle(node).opacity));
        await page.waitForTimeout(150);
      }
      return seen.size;
    };
    await expect(light).toBeVisible();
    await expect(page.getByTestId("pulse")).toHaveCount(1);
    expect(await values()).toBeGreaterThan(1);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.waitForTimeout(300);
    expect(await values()).toBe(1);
    await page.emulateMedia({ reducedMotion: null });
    await page.waitForTimeout(300);
    expect(await values()).toBeGreaterThan(1);
    // Off for good from the Settings screen, and fully lit wherever the beat was.
    await settle(page);
    await page.getByRole("button", { name: "More options" }).click();
    await page.getByRole("menuitem", { name: "Settings" }).click();
    await page.getByRole("switch", { name: "Moving lights" }).click();
    await settle(page);
    await page.goBack();
    expect(await values()).toBe(1);
    expect(await light.evaluate((node) => getComputedStyle(node).opacity)).toBe("1");
    await page.reload();
    await expect(light).toBeVisible();
    expect(await values()).toBe(1);
    await page.evaluate(() => localStorage.removeItem("sessions.moving"));
    await page.reload();
    await expect(light).toBeVisible();
  });

  test("ze. the three dots take their room from the start: the seconds after them do not move", async () => {
    await page.getByRole("button", { name: /^fix the build, claude, busy/ }).click();
    const dots = page.getByTestId("dots");
    await expect(dots).toBeVisible();
    const lit = new Set<number>();
    const widths = new Set<number>();
    for (let n = 0; n < 16; n += 1) {
      const [count, width] = await dots.evaluate((node) => [[...node.children].filter((one) => Number(getComputedStyle(one).opacity) > 0.5).length, node.getBoundingClientRect().width] as const);
      lit.add(count);
      widths.add(width);
      await page.waitForTimeout(130);
    }
    expect([...lit].sort()).toEqual([1, 2, 3]);
    expect(widths.size).toBe(1);
    await settle(page);
    await page.goBack();
  });

  test("zf. each message says when, and a day is told once, over its first message; what is sent keeps its height", async () => {
    const on = (days: number, hour: number, minute: number) => {
      const day = new Date();
      day.setDate(day.getDate() - days);
      day.setHours(hour, minute, 0, 0);
      return day.toISOString();
    };
    const said = [
      { role: "user", content: "old question", at: on(400, 9, 5) },
      { role: "assistant", content: "late answer", at: on(1, 23, 59) },
      { role: "user", content: "no time known" },
      { role: "assistant", content: "**First** of today\n\n- one\n- two", at: on(0, 0, 0) },
    ];
    let went = "";
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `event: activity\ndata: ${JSON.stringify({ running: false, since: "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "codex", sid: "bbbb2222-y", messages: [...said, ...(went ? [{ role: "user", content: "and now", at: went }] : [])] } }));
    await page.route("**/v1/sessions/bbbb2222-y/messages", (route) => {
      if (route.request().method() === "POST") went = new Date().toISOString();
      return route.request().method() === "OPTIONS" ? route.fallback() : route.fulfill({ status: 202, headers: { "Access-Control-Allow-Origin": "*" }, json: { state: "sending", result: "" } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    const days = page.getByTestId("day");
    const times = page.getByTestId("time");
    await expect(days).toHaveText([/^[A-Z][a-z]{2} \d{1,2}, \d{4}$/, "Yesterday", "Today"]);
    // The one whose time is not known says none.
    await expect(times).toHaveText(["9:05 AM", "11:59 PM", "12:00 AM"]);
    if (process.env.E2E_SHOTS) {
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        await page.waitForTimeout(200);
        await page.screenshot({ path: `${process.env.E2E_SHOTS}/times-${scheme}.png` });
      }
      await page.emulateMedia({ colorScheme: null });
    }
    await page.getByLabel("Reply").fill("and now");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(times).toHaveCount(4);
    const bubble = () => page.getByText("and now", { exact: true }).evaluate((node) => Math.round(node.parentElement!.getBoundingClientRect().height));
    const before = await bubble();
    await page.waitForTimeout(4000);
    await expect(page.getByText("and now", { exact: true })).toHaveCount(1);
    expect(await bubble()).toBe(before);
    await expect(days).toHaveCount(3);
    await settle(page);
    await page.goBack();
    for (const path of ["activity", "history", "messages"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
  });

  const OPEN = "Open this session in a terminal on the server";

  test("zf2. a stop is drawn on what it stopped, not as a bubble the person never wrote", async () => {
    const at = (s: number) => new Date(Date.now() - 60_000 + s * 1000).toISOString();
    const messages = [
      { role: "user", content: "check the usage boxes", at: at(1) },
      { role: "user", content: "[Request interrupted by user for tool use]", at: at(2) },
      { role: "user", content: "fix the bubble first", at: at(3) },
      { role: "assistant", content: "On it.", at: at(4) },
    ];
    await page.route("**/v1/sessions/dddd4444-w/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "claude", sid: "dddd4444-w", messages } }));
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).click();
    await expect(page.getByText("On it.")).toBeVisible();
    await expect(page.getByText(/Request interrupted/)).toHaveCount(0);
    await expect(page.getByText("Interrupted", { exact: true })).toHaveCount(1);
    // On the message it stopped, and not on the one after it: wait for FlatList's layout and
    // scroll frame before reading coordinates; visibility alone does not promise either.
    await expect.poll(async () => {
      const [stopped, mark, next] = await Promise.all([
        page.getByText("check the usage boxes").boundingBox(),
        page.getByText("Interrupted", { exact: true }).boundingBox(),
        page.getByText("fix the bubble first").boundingBox(),
      ]);
      return Boolean(stopped && mark && next && stopped.y < mark.y && mark.y < next.y);
    }).toBe(true);
    await page.unroute("**/v1/sessions/dddd4444-w/history");
    await page.goBack();
    await settle(page);
  });

  test("zg. an open session is closed after a yes: it stays on the screen, closed, and its next message goes", async () => {
    await page.route("**/v1/sessions/dddd4444-w/history", (route) => route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, json: { engine: "claude", sid: "dddd4444-w", messages: [{ role: "assistant", content: "Ready when you are.", at: new Date().toISOString() }] } }));
    await settle(page);
    // The control: one that is not in a terminal has nothing to close.
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await options(page);
    await expect(page.getByRole("menuitem", { name: "Archive session" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Close session" })).toHaveCount(0);
    await expect(page.getByRole("menuitem", { name: OPEN })).toHaveCount(0);
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 5 } });
    await settle(page);
    await page.goBack();
    await settle(page);
    await page.getByRole("button", { name: "left open, claude, idle" }).click();
    await options(page);
    await expect(page.getByRole("menuitem", { name: OPEN })).toHaveCount(0);
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 5 } });
    await expect(page.getByText("Ready when you are.")).toBeVisible();
    const closed = () => commands().filter((c) => c[2] === "close").length;
    const before = closed();
    const press = async (yes: boolean) => {
      let asked = "";
      page.once("dialog", (dialog) => {
        asked = dialog.message();
        void (yes ? dialog.accept() : dialog.dismiss());
      });
      await options(page);
      if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/close-menu.png` });
      await page.getByRole("menuitem", { name: "Close session", exact: true }).click();
      return asked;
    };
    expect(await press(false)).toContain("Anything running inside it ends too.");
    await page.waitForTimeout(300);
    expect(closed()).toBe(before);
    // Refused: why, and it goes on as it was.
    await page.route("**/v1/sessions/dddd4444-w/close", (route) => route.fulfill({ status: 409, headers: { "access-control-allow-origin": "*" }, json: { error: { code: "refused", message: "it is a worker's" } } }));
    await press(true);
    await expect(page.getByText("it is a worker's")).toBeVisible();
    await expect(page.getByText(/· idle$/)).toBeVisible();
    await page.unroute("**/v1/sessions/dddd4444-w/close");
    await press(true);
    await expect(page.getByText("Closed. Your next message resumes it.")).toBeVisible();
    await expect(page.getByText(/· closed$/)).toBeVisible();
    expect(closed()).toBe(before + 1);
    if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/close-done.png` });
    await options(page);
    await expect(page.getByRole("menuitem", { name: "Archive session" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Close session" })).toHaveCount(0);
    // Closed, it can be opened again in a terminal on the server, and is open then.
    await page.getByRole("menuitem", { name: OPEN }).click();
    await expect(page.getByText("Opened: tmux session claude-dddd4444.")).toBeVisible();
    await expect(page.getByText(/· idle$/)).toBeVisible();
    expect(commands().filter((c) => c[2] === "open" && c[3] === "dddd4444-w")).toHaveLength(1);
    await options(page);
    await expect(page.getByRole("menuitem", { name: OPEN })).toHaveCount(0);
    await expect(page.getByRole("menuitem", { name: "Close session" })).toBeVisible();
    await page.getByLabel("Close menu").click({ position: { x: 5, y: 5 } });
    await page.getByLabel("Reply").fill("go on");
    await page.getByRole("button", { name: "Send" }).click();
    await expect.poll(() => commands().some((c) => c.includes("send") && c.includes("dddd4444-w") && c.at(-1) === "go on")).toBe(true);
    await page.unroute("**/v1/sessions/dddd4444-w/history");
    await settle(page);
    await page.goBack();
  });

  test("zh. what is written while it works waits in line, drawn apart, and goes in turn; it can be taken back, or sent now", async () => {
    const sent = (text: string) => commands().some((c) => c.includes("send") && c.at(-1) === text);
    // While the message before is on its way, the next waits for it, and then goes by itself.
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await page.getByLabel("Reply").fill("slow first");
    await page.getByRole("button", { name: "Send" }).click();
    await page.getByLabel("Reply").fill("then the second");
    await page.getByRole("button", { name: "Queue message" }).click();
    await expect(page.getByTestId("queued")).toContainText("Queued");
    await expect(page.getByLabel("Reply")).toHaveValue("");
    expect(sent("then the second")).toBe(false);
    // Two in line: only the first can be sent now; any can be taken back to the box. On a phone's
    // width its buttons stay inside the bubble (2026-12-24: Send now stood half outside).
    await page.getByLabel("Reply").fill("and another");
    await page.getByRole("button", { name: "Queue message" }).click();
    await expect(page.getByTestId("queued")).toHaveCount(2);
    await expect(page.getByTestId("queued").first()).toContainText("Queued · 1 of 2");
    await expect(page.getByPlaceholder("Add to queue (2)")).toBeVisible();
    await expect(page.getByRole("button", { name: "Stop the current work and send this message now" })).toHaveCount(1);
    const wide = page.viewportSize()!;
    await page.setViewportSize({ width: 360, height: wide.height });
    const bubble = (await page.getByTestId("queued").first().boundingBox())!;
    for (const name of ["Stop the current work and send this message now", "Remove queued message, return it to the input"]) {
      const box = (await page.getByTestId("queued").first().getByRole("button", { name }).boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(bubble.x);
      expect(box.x + box.width).toBeLessThanOrEqual(bubble.x + bubble.width);
    }
    await page.setViewportSize(wide);
    await page.getByTestId("queued").nth(1).getByRole("button", { name: "Remove queued message, return it to the input" }).click();
    await expect(page.getByTestId("queued")).toHaveCount(1);
    await expect(page.getByLabel("Reply")).toHaveValue("and another");
    await page.getByLabel("Reply").fill("");
    // Once the first is answered, the next goes by itself, after it.
    await expect.poll(() => sent("then the second"), { timeout: 20_000 }).toBe(true);
    await expect(page.getByTestId("queued")).toHaveCount(0, { timeout: 15_000 });
    expect(commands().findIndex((c) => c.at(-1) === "slow first")).toBeLessThan(commands().findIndex((c) => c.at(-1) === "then the second"));
    await settle(page);
    await page.goBack();
  });

  test("zi. what the session answered to a send is not put over the chat: answers are only in it, from its history", async () => {
    // Measured on a phone: the answer came back with the send while the history did not have it yet,
    // and was drawn whole in the notice, fixed over the list, covering most of the chat.
    const answer = ["The API is restarted with content version 50.", "", "I'm waiting on the figures agent before building the app.", "", "The other agent is still running."].join("\n");
    const cors = { "Access-Control-Allow-Origin": "*" };
    // Idle when it is sent; at work again at once, as with subagents of its own, so that what the
    // server says it answered may be the answer to an earlier turn.
    let went = false;
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: cors, body: `event: activity\ndata: ${JSON.stringify({ running: went, since: went ? "t2" : "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: cors, json: { engine: "codex", sid: "bbbb2222-y", messages: [{ role: "assistant", content: "Ready.", at: "2026-01-01T00:00:00Z" }] } }));
    await page.route("**/v1/sessions/bbbb2222-y/messages", (route) => {
      const method = route.request().method();
      if (method === "OPTIONS") return route.fallback();
      if (method === "POST") went = true;
      return route.fulfill({ status: method === "POST" ? 202 : 200, headers: cors, json: method === "POST" ? { state: "sending", result: "" } : { state: "done", result: answer } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await page.getByLabel("Reply").fill("restart it");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/^Sent\./)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/figures agent/)).toHaveCount(0);
    // What the notice is for is still said there, in a line. (The control, an answer to a session
    // at rest drawn among the messages, is in l.)
    const notice = page.getByText(/^Sent\./);
    expect((await notice.boundingBox())!.height).toBeLessThan(80);
    for (const path of ["activity", "history", "messages"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
    await settle(page);
    await page.goBack();
  });

  test("zj. what the server hears in the sessions comes by itself: a row changes, without the list being read again", async () => {
    // Measured on 2026-12-24: the list was read again every 30 s while it was in front, and stale
    // when one came back to it.
    const listed = () => commands().filter((c) => c.includes("list") && !c.includes("--live") && !c.includes("--archived")).length;
    const row = { engine: "codex", sid: "bbbb2222-y", short: "bbbb2222", name: null, status: "busy", title: "tests renamed elsewhere", project: "/q", model: "n", open: true, updated_at: Date.now() / 1000 };
    const said = { change: "status", sid: "bbbb2222-y", engine: "codex", row };
    await page.route("**/v1/sessions/events", (route) => route.fulfill({ contentType: "text/event-stream", headers: { "Access-Control-Allow-Origin": "*" }, body: `id: 7\nevent: session\ndata: ${JSON.stringify(said)}\n\n` }));
    // Opened again with that stream: the list is read once, then the event is in it by itself.
    await page.reload();
    await expect(page.getByRole("button", { name: "Filters" })).toBeVisible();
    await expect(page.getByRole("radio", { name: /^\d+ active$/ })).toBeVisible({ timeout: 15_000 });
    const before = listed();
    await expect(page.getByRole("button", { name: /^tests renamed elsewhere, codex, busy/ })).toBeVisible({ timeout: 15_000 });
    expect(listed()).toBe(before);
    await page.unroute("**/v1/sessions/events");
    // The real stream again: it starts with resync, and the list is read again as it is.
    await expect(page.getByRole("button", { name: "write tests, codex, idle" })).toBeVisible({ timeout: 40_000 });
  });

  test("zk. a queued message the session has taken is drawn once, though the server still says it is on its way", async () => {
    // Measured on a phone: given to an open session, it was in its history at once, and the send was
    // over only with the answer; meanwhile it was there twice, sent and "Sending…".
    const cors = { "Access-Control-Allow-Origin": "*" };
    const text = "and then the next thing";
    let busy = true;
    let taken = false;
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: cors, body: `event: activity\ndata: ${JSON.stringify({ running: busy, since: taken ? "t2" : "t1", steps: [], needs: null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: cors, json: { engine: "codex", sid: "bbbb2222-y", messages: [{ role: "assistant", content: "Ready.", at: "2026-01-01T00:00:00Z" }, ...(taken ? [{ role: "user", content: text, at: "2026-01-01T00:01:00Z" }] : [])] } }));
    await page.route("**/v1/sessions/bbbb2222-y/messages", (route) => {
      const method = route.request().method();
      if (method === "OPTIONS") return route.fallback();
      if (method === "POST") taken = true;
      return route.fulfill({ status: method === "POST" ? 202 : 200, headers: cors, json: { state: method === "POST" ? "sending" : taken ? "sending" : "none", result: "" } });
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await page.getByLabel("Reply").fill(text);
    // At work and asking nothing: it goes into the work at once; the session has it, and the server
    // says it is still on its way.
    await page.getByRole("button", { name: "Send" }).click();
    await expect.poll(() => taken, { timeout: 20_000 }).toBe(true);
    // Its turn ends with the message in its history: drawn there, once, and not as on its way.
    busy = false;
    await expect(page.getByText(text, { exact: true })).toHaveCount(1, { timeout: 15_000 });
    await expect(page.getByTestId("queued")).toHaveCount(0);
    for (const path of ["activity", "history", "messages"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
    await settle(page);
    await page.goBack();
  });

  test("zl. what a session asks permission for is shown, allowed once or denied from here, and what is written meanwhile waits", async () => {
    // Measured on a phone (2026-12-24): only "Answer it on the server, in its terminal", and nothing
    // could be queued while it asked.
    const cors = { "Access-Control-Allow-Origin": "*" };
    let asking: { id: string; tool: string; text: string } | null = { id: "toolu_ask", tool: "Shell", text: "git worktree add -b codex/permissions .claude/worktrees/codex-permissions origin/main --with-a-long-option\nReason: prepare the isolated worktree" };
    const answered: Array<{ id: string; allow: boolean }> = [];
    await page.route("**/v1/sessions/bbbb2222-y/activity", (route) => route.fulfill({ contentType: "text/event-stream", headers: cors, body: `event: activity\ndata: ${JSON.stringify({ running: false, since: "t1", steps: [], needs: asking ? { kind: "permission", text: "", since: 1, open: true, permission: asking } : null })}\n\n` }));
    await page.route("**/v1/sessions/bbbb2222-y/permission", (route) => {
      if (route.request().method() === "OPTIONS") return route.fallback();
      const body = route.request().postDataJSON() as { id: string; allow: boolean };
      answered.push(body);
      if (body.id === "toolu_stale") return route.fulfill({ status: 409, headers: cors, json: { error: { code: "refused", message: "it is no longer asked" } } });
      return route.fulfill({ headers: cors, json: { sid: "bbbb2222-y", allowed: body.allow, result: body.allow ? "Allowed, this once." : "Refused. Tell it what to do instead." } });
    });
    const sent = (text: string) => commands().some((c) => c.includes("send") && c.at(-1) === text);
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    // What an earlier test left in line goes first: this one starts from an empty line.
    await expect(page.getByTestId("queued")).toHaveCount(0, { timeout: 30_000 });
    const card = page.getByTestId("permission");
    await expect(card).toContainText("Shell");
    await expect(card).toContainText("git worktree add -b codex/permissions");
    await expect(card).toContainText("Reason: prepare the isolated worktree");
    // Written meanwhile: it waits in line, and nothing goes while the question is open.
    await page.getByLabel("Reply").fill("then do the docs");
    await page.getByRole("button", { name: "Queue message" }).click();
    await expect(page.getByTestId("queued").filter({ hasText: "then do the docs" })).toContainText("Queued");
    await page.waitForTimeout(4000);
    expect(sent("then do the docs")).toBe(false);
    // Denied: the call named, refused; the card goes at once.
    await card.getByRole("button", { name: "Deny" }).click();
    await expect.poll(() => answered.length).toBe(1);
    expect(answered[0]).toEqual({ id: "toolu_ask", allow: false });
    await expect(page.getByTestId("permission")).toHaveCount(0);
    await expect(page.getByText("Refused. Tell it what to do instead.")).toBeVisible();
    // An outdated answer is refused and told to the person; the prompt remains available.
    asking = { id: "toolu_stale", tool: "Shell", text: "old command" };
    await settle(page);
    await page.goBack();
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await page.getByRole("button", { name: "Allow once: Shell" }).click();
    await expect(page.getByText("it is no longer asked")).toBeVisible();
    await expect(page.getByTestId("permission")).toBeVisible();
    // The next one, allowed once.
    asking = { id: "toolu_two", tool: "Write", text: "/p/notes.md" };
    await settle(page);
    await page.goBack();
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await expect(page.getByTestId("permission")).toContainText("/p/notes.md");
    await page.getByRole("button", { name: "Allow once: Write" }).click();
    await expect.poll(() => answered.length).toBe(3);
    expect(answered[2]).toEqual({ id: "toolu_two", allow: true });
    // Asked nothing any more: what waited goes by itself.
    asking = null;
    await expect.poll(() => sent("then do the docs"), { timeout: 30_000 }).toBe(true);
    for (const path of ["activity", "permission"]) await page.unroute(`**/v1/sessions/bbbb2222-y/${path}`);
    await settle(page);
    await page.goBack();
  });

  test("zm. files chosen together go one after the other; one the network lost is sent again by itself, and one that never went has Retry", async () => {
    // Measured on a phone: of two photos sent at once the first failed before the server heard of
    // it, and the second went; and later, now and then, one went only on Retry (2026-12-24).
    let open = 0;
    let most = 0;
    const lose: Record<string, number> = { one: 1, two: 3 };
    const tried: Record<string, number> = { one: 0, two: 0 };
    await page.route("**/v1/files?**", async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      const which = route.request().postData() === "one" ? "one" : "two";
      tried[which] += 1;
      open += 1;
      most = Math.max(most, open);
      await new Promise((done) => setTimeout(done, 400));
      open -= 1;
      if (lose[which] > 0) {
        lose[which] -= 1;
        return route.abort("failed");
      }
      return route.fallback();
    });
    await settle(page);
    await page.getByRole("button", { name: /^write tests/ }).click();
    await attach([
      { name: "one.txt", mimeType: "text/plain", buffer: Buffer.from("one") },
      { name: "two.txt", mimeType: "text/plain", buffer: Buffer.from("two") },
    ]);
    // Lost once, it goes by itself; lost three times, it says so.
    await expect(page.getByText(/^The file could not be sent: the server was not reached \(3 tries, the last after \d+\.\d s\)\.$/)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("1 kB")).toHaveCount(1);
    expect(tried).toEqual({ one: 2, two: 3 });
    expect(most).toBe(1);
    await expect(page.getByRole("button", { name: "Send one.txt again" })).toHaveCount(0);
    // The control: the same file goes when sent again.
    await page.getByRole("button", { name: "Send two.txt again" }).click();
    await expect(page.getByText("1 kB")).toHaveCount(2, { timeout: 10_000 });
    await expect(page.getByText(/^The file could not be sent/)).toHaveCount(0);
    for (const name of ["one.txt", "two.txt"]) await page.getByRole("button", { name: `Remove ${name}` }).click();
    await page.unroute("**/v1/files?**");
    await settle(page);
    await page.goBack();
  });

  test("zn. a message sent with pictures from somewhere else says so, and one that was only pictures is there", async () => {
    // What was pasted in a terminal, or sent from the web, has no name and no line of its own: it
    // read as words alone, and a message of pictures alone was not there.
    const cors = { "Access-Control-Allow-Origin": "*" };
    await page.route("**/v1/sessions/bbbb2222-y/history", (route) => route.fulfill({ headers: cors, json: { engine: "codex", sid: "bbbb2222-y", messages: [
      { role: "user", content: "look at this", images: 1, at: "2026-01-01T00:00:00Z" },
      { role: "user", content: "", images: 2, at: "2026-01-01T00:01:00Z" },
      { role: "assistant", content: "Seen.", at: "2026-01-01T00:02:00Z" },
    ] } }));
    await settle(page);
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    await expect(page.getByText("look at this")).toBeVisible();
    await expect(page.getByText("1 picture", { exact: true })).toBeVisible();
    await expect(page.getByText("2 pictures", { exact: true })).toBeVisible();
    // The control: an answer says nothing of pictures. Each that went is after the file icon.
    await expect(page.getByTestId("answer").getByText(/picture/)).toHaveCount(0);
    await expect(page.getByTestId("icon-file")).toHaveCount(2);
    await expect(page.getByText(/📎/)).toHaveCount(0);
    await page.unroute("**/v1/sessions/bbbb2222-y/history");
    await settle(page);
    await page.goBack();
  });

  test("zo. the search stays over the chats, which alone are pulled, and a list of models that failed is asked again", async () => {
    // Measured on 2026-12-24: the list's top was in the list, so pulling to read it again took
    // almost the whole screen; and the models' failure while the server restarted stayed on it
    // after the server answered again.
    let refused = 0;
    await page.route("**/v1/models", (route) => {
      if (refused++ === 0) return route.fulfill({ status: 502, contentType: "application/json", headers: { "Access-Control-Allow-Origin": "*" }, body: JSON.stringify({ error: { code: "channel_unreachable", message: "the agent channel did not answer: on purpose", retryable: true } }) });
      return route.fallback();
    });
    await page.reload();
    await expect(page.getByText("the agent channel did not answer: on purpose")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("list-top").getByLabel("Search")).toBeVisible();
    await expect(page.getByTestId("chats").getByLabel("Search")).toHaveCount(0);
    await expect(page.getByTestId("chats").getByRole("button", { name: "write tests, codex, idle" })).toBeVisible({ timeout: 15_000 });
    // Asked again by itself: the failure goes.
    await expect(page.getByText("the agent channel did not answer: on purpose")).toHaveCount(0, { timeout: 20_000 });
    expect(refused).toBeGreaterThan(1);
    await page.unroute("**/v1/models");
  });

  test("zp. what is written while it works, asking nothing, goes into the work at once, which goes on", async () => {
    // Measured on 2026-12-24: typed with Enter while at work, Claude Code takes it at its next step
    // and Codex into the turn. The owner (2026-12-26): in the terminal one asks while it works; in
    // the app it waited in line. Stop & send stops it first; this does not.
    const sent = (text: string) => commands().some((c) => c.includes("send") && c.at(-1) === text);
    const stops = () => commands().filter((c) => c.includes("stop") && c.includes("aaaa1111-x")).length;
    await settle(page);
    await page.getByRole("button", { name: /^fix the build, / }).click();
    await expect(page.getByRole("button", { name: "Stop the current work", exact: true })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByPlaceholder("Reply", { exact: true })).toBeVisible();
    const before = stops();
    await page.getByLabel("Reply").fill("into the work please");
    await expect(page.getByRole("button", { name: "Queue message" })).toHaveCount(0);
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByLabel("Reply")).toHaveValue("");
    await expect.poll(() => sent("into the work please"), { timeout: 20_000 }).toBe(true);
    expect(stops()).toBe(before);
    await expect(page.getByTestId("queued")).toHaveCount(0, { timeout: 20_000 });
    await settle(page);
    await page.goBack();
  });

  test("zq. an answer is copied as it was written, and heard part by part from the server's voice; without one it says so", async () => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    const spoken: string[] = [];
    const listen = (request: { url: () => string }) => {
      if (/\/v1\/speech\/[0-9a-f]{32}$/.test(request.url())) spoken.push(request.url());
    };
    page.on("request", listen);
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    const answer = page.getByTestId("answer").filter({ has: page.getByRole("heading", { name: "What changed" }) });
    await answer.getByRole("button", { name: "Copy the answer" }).click();
    await expect(answer.getByRole("button", { name: "Copied" })).toBeVisible();
    // What was written, its marks and its code too: what is pasted elsewhere is formatted there.
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toContain("## What changed");
    expect(copied).toContain("```");
    await expect(answer.getByRole("button", { name: "Copy the answer" })).toBeVisible({ timeout: 5000 });
    // Longer than this answer, so that it is read in several parts, as a long one is.
    let parts: string[] = [];
    await page.route("**/v1/speech", async (route) => {
      if (route.request().method() === "OPTIONS") return route.fallback();
      const asked = route.request().postDataJSON() as { text: string };
      const longer = `${asked.text}\n\n${"Esta frase se lee en voz alta, una parte tras otra, hasta el final. ".repeat(12)}`;
      const answered = await route.fetch({ postData: JSON.stringify({ text: longer }) });
      parts = ((await answered.json()) as { parts: { id: string }[] }).parts.map((one) => one.id);
      await route.fulfill({ response: answered });
    });
    await answer.getByRole("button", { name: "Read the answer aloud" }).click();
    await expect(answer.getByRole("button", { name: "Stop reading aloud" })).toBeVisible();
    // Every part is heard, one after the other, and then it is still.
    await expect(answer.getByRole("button", { name: "Read the answer aloud" })).toBeVisible({ timeout: 30_000 });
    expect(parts.length).toBeGreaterThan(1);
    expect(new Set(spoken.map((url) => url.split("/").pop()))).toEqual(new Set(parts));
    await page.unroute("**/v1/speech");
    await expect(answer.getByText("did not answer", { exact: false })).toHaveCount(0);
    // Control: a server with no voice says so, under the answer, and nothing is played.
    await page.route("**/v1/speech", (route) =>
      route.request().method() === "OPTIONS" ? route.fallback() : route.fulfill({ status: 501, headers: { "Access-Control-Allow-Origin": "*" }, json: { error: { code: "no_voice", message: "no voice is set here: SESSIONS_API_SPEECH_COMMAND names one" } } }),
    );
    const before = spoken.length;
    await answer.getByRole("button", { name: "Read the answer aloud" }).click();
    await expect(answer.getByText("no voice is set here", { exact: false })).toBeVisible();
    expect(spoken.length).toBe(before);
    await page.unroute("**/v1/speech");
    page.off("request", listen);
    await settle(page);
    await page.goBack();
  });

  test("zr. the plan's limit of a chat's engine is beside its menu, said as used; the panel has every window; a reset one is a dash", async () => {
    await settle(page);
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    const badge = page.getByTestId("header-limit");
    await expect(badge).toHaveText("45% wk");
    await expect(badge).toHaveAccessibleName(/^Claude weekly limit: 45 percent used, normal\. .*As of 1 min ago\. Double-tap for details\.$/);
    // Beside the menu, inside the bar, and the title still there.
    const [limit, more] = [(await badge.boundingBox())!, (await page.getByRole("button", { name: "Session options" }).boundingBox())!];
    expect(limit.x + limit.width).toBeLessThanOrEqual(more.x + 1);
    expect(limit.y).toBeGreaterThanOrEqual(0);
    await badge.click();
    await expect(page.getByRole("heading", { name: "Plan limits" })).toBeVisible();
    await expect(page.getByTestId("limit-claude.week")).toHaveAccessibleName(/^Claude · weekly\. 45% used\. Resets in .*\. As of 1 min ago\.$/);
    await expect(page.getByTestId("limit-codex.5h")).toHaveAccessibleName("ChatGPT · 5-hour. Reset since it was read. A new reading comes with its next answer.");
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await settle(page);
    await page.goBack();
    // Codex shows its week, then its 5 hours; the one that reset is a dash, never its old percent.
    await page.getByRole("button", { name: /^write tests, codex, / }).click();
    const both = page.getByTestId("header-limit");
    await expect(both).toHaveText("8% wk · — 5h");
    await expect(both).toHaveAccessibleName(/^ChatGPT limits: weekly 8 percent used, normal, resets in (4 d 23 h|5 d); 5-hour reset, waiting for a new reading\. Double-tap for details\.$/);
    // It fits whole beside the menu, and the title is still there to read.
    const [wide, menu, title] = [(await both.boundingBox())!, (await page.getByRole("button", { name: "Session options" }).boundingBox())!, (await page.getByRole("heading", { name: /write tests/ }).first().boundingBox())!];
    expect(wide.x + wide.width).toBeLessThanOrEqual(menu.x + 1);
    expect(title.x + title.width).toBeLessThanOrEqual(wide.x + 1);
    expect(title.width).toBeGreaterThan(60);
    await settle(page);
    await page.goBack();
    // Control: a server that shows none has no such button.
    await page.route("**/v1/limits", (route) => route.fulfill({ status: 501, headers: { "Access-Control-Allow-Origin": "*" }, json: { error: { code: "not_set", message: "set SESSIONS_API_LIMITS_COMMAND" } } }));
    await page.getByRole("button", { name: "fix the build, claude, busy" }).click();
    await expect(page.getByRole("button", { name: "Session options" })).toBeVisible();
    await expect(page.getByTestId("header-limit")).toHaveCount(0);
    await page.unroute("**/v1/limits");
    await settle(page);
    await page.goBack();
  });
});
