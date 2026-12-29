/* What the sessions app decides by itself. */

import { withStops, findNested, sessionInLink, actionsFor, closingWords, connectorNote, effortWord, offeredFor, shortModel, ago, answerOf, answered, arrived, standing, matchesSearch, newKey, projectName, orderedModels, replyOf, titleOf, type Model, stepLine, stepsToShow, sessionHeading, foldersFor, writtenOf, insideLine, runningLine, nested, formAnswers, picked, modeChoices, modeWords, needDetail, type Draft } from "../logic";
import { isActive, isClosed, rowsOf } from "../filters";
import { SseDecoder } from "chat-ui/src/stream";

it("a new chat has a new key the channel accepts", () => {
  const key = newKey(1_000, () => 0.5);
  expect(key).toMatch(/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/);
  expect(newKey(1_000, () => 0.1)).not.toBe(key);
});

it("takes the reply from the answer, else its text", () => {
  expect(replyOf({ reply: "hi" }, "raw")).toBe("hi");
  expect(replyOf(null, "raw")).toBe("raw");
  expect(replyOf({ other: 1 })).toBe("");
});

it("shows a Codex permission's tool and full command in a waiting row", () => {
  const command = "git worktree add -b codex/permissions .claude/worktrees/codex-permissions origin/main --with-a-long-option";
  expect(needDetail({ kind: "permission", text: "", permission: { tool: "Shell", text: command } })).toBe(`Shell: ${command}`);
  expect(needDetail({ kind: "answer", text: "Which part first?" })).toBe("Which part first?");
});

it("titles a chat by its first line, cut", () => {
  expect(titleOf("  hello\n  there ")).toBe("hello there");
  expect(titleOf("x".repeat(60)).length).toBe(48);
  expect(titleOf("   ")).toBe("New chat");
});

it("offers the default first, then the available ones", () => {
  const models: Model[] = [
    { id: "b:off", label: "Off", engine: "b", available: false },
    { id: "a:x", label: "X", engine: "a", available: true },
    { id: "a:def", label: "Default", engine: "a", available: true },
  ];
  expect(orderedModels(models, "a:def").map((m) => m.id)).toEqual(["a:def", "a:x", "b:off"]);
});

it("reads the channel's frames across chunks, pings dropped", () => {
  const decoder = new SseDecoder();
  expect(decoder.push('event: start\ndata: {"key":"k"}\n')).toEqual([]);
  const frames = decoder.push('\n: ping\n\nevent: done\ndata: {"output":{"reply":"hi"}}\n\n');
  expect(frames.map((f) => f.event)).toEqual(["start", "done"]);
  expect(JSON.parse(frames[1].data).output.reply).toBe("hi");
});

it("names a session by its project's last folder", () => {
  expect(projectName("/home/me/src/agent-plugins/")).toBe("agent-plugins");
  expect(projectName("/var/tmp/x")).toBe("x");
  expect(projectName(null)).toBe("");
});

it("says how long ago in the largest whole unit", () => {
  const now = 1_000_000_000_000;
  const s = now / 1000;
  expect(ago(s - 10, now)).toBe("now");
  expect(ago(s - 5 * 60, now)).toBe("5 min");
  expect(ago(s - 3 * 3600, now)).toBe("3 h");
  expect(ago(s - 2 * 86400, now)).toBe("2 d");
  expect(ago(null, now)).toBe("");
});

it("finds a session by every word, in its title, project or id", () => {
  const one = { title: "Fix the build", project: "/src/agent-plugins", name: "", sid: "abc12345-x", engine: "claude" };
  expect(matchesSearch(one, "build plugins")).toBe(true);
  expect(matchesSearch(one, "ABC123")).toBe(true);
  expect(matchesSearch(one, "build other")).toBe(false);
  expect(matchesSearch(one, "")).toBe(true);
});

it("offers what the engine and the state allow: compact is Claude's, a busy session is left alone", () => {
  expect(actionsFor({ engine: "claude", status: "idle" })).toEqual(["compact", "archive", "delete"]);
  expect(actionsFor({ engine: "codex", status: "idle" })).toEqual(["archive", "delete"]);
  expect(actionsFor({ engine: "claude", status: "busy" })).toEqual([]);
  expect(actionsFor({ engine: "codex", status: "archived" })).toEqual(["unarchive", "delete"]);
});

it("opening in a terminal is for a closed session of Claude's, and only that one", () => {
  expect(actionsFor({ engine: "claude", status: "closed", open: false })).toEqual(["open", "compact", "archive", "delete"]);
  // The controls: Codex opens none from here, and one open, at work or archived is not opened.
  expect(actionsFor({ engine: "codex", status: "closed", open: false })).not.toContain("open");
  expect(actionsFor({ engine: "claude", status: "idle", open: true })).not.toContain("open");
  expect(actionsFor({ engine: "claude", status: "busy", open: true })).not.toContain("open");
  expect(actionsFor({ engine: "claude", status: "archived" })).not.toContain("open");
});

it("closing is for one open in a terminal, at rest, that may be closed", () => {
  const offers = (more: object) => actionsFor({ engine: "codex", status: "idle", open: true, ...more }).includes("close");
  expect(offers({})).toBe(true);
  expect(offers({ status: "waiting" })).toBe(true);
  expect(offers({ can: ["close"] })).toBe(true);
  for (const not of [{ open: false }, { open: undefined }, { status: "busy" }, { status: "archived" }, { can: [] }]) expect(offers(not)).toBe(false);
  expect(actionsFor({ engine: "claude", status: "idle", open: true })).toEqual(["compact", "close", "archive", "delete"]);
});

it("before closing, what is lost is said: the mode only when it is known, the question only when one is open", () => {
  const all = closingWords("my work", "plan", true);
  expect(all).toContain('"my work"');
  expect(all).toContain("Its question is dropped.");
  expect(all).toContain("Its permission is Plan now; resumed, it goes on with the server's default one.");
  expect(closingWords("my work", "", false)).not.toMatch(/question|permission/);
});

it("counts a reply as answered only when something new ends with the assistant", () => {
  const before: { role: string; at?: string }[] = [{ role: "user" }, { role: "assistant" }];
  const stood = standing(before);
  expect(answered(before, stood)).toBe(false);
  expect(answered([...before, { role: "user" }], stood)).toBe(false);
  expect(answered([...before, { role: "user" }, { role: "assistant" }], stood)).toBe(true);
  // Another agent may write after the answer, or before it.
  expect(answered([...before, { role: "user" }, { role: "assistant" }, { role: "agent" }], stood)).toBe(true);
  expect(answered([...before, { role: "user" }, { role: "agent" }], stood)).toBe(false);
  // A long one is read by its newest messages: as many as before, and others.
  const long = [{ role: "user", at: "1" }, { role: "assistant", at: "2" }];
  expect(answered([{ role: "user", at: "3" }, { role: "assistant", at: "4" }], standing(long))).toBe(true);
});

describe("a message just sent", () => {
  const old = [{ role: "user", content: "yes", at: "1" }, { role: "assistant", content: "done", at: "2" }];
  const then = (content: string) => [...old, { role: "user", content, at: "3" }];
  it("is known in the history though the session kept it on one line, files and all", () => {
    expect(arrived(then("- one - two three"), standing(old), "- one\n- two\n\nthree")).toBe(true);
    const files = "look Attached files, on this computer: - /home/u/files/ab/shot.jpg (image/jpeg, 9 kB)";
    expect(arrived(then(files), standing(old), "look")).toBe(true);
    expect(writtenOf(files)).toEqual({ text: "look", files: ["shot.jpg"] });
  });
  it("is known when it was joined to words left unsent in the session's box, which showed it twice", () => {
    expect(arrived(then("add those two placesYes, and write in the thread"), standing(old), "Yes, and write\nin the thread")).toBe(true);
    expect(arrived(then("add those two places"), standing(old), "Yes, and write in the thread")).toBe(false);
  });
  it("is not taken for another: the same word said before, or other words", () => {
    expect(arrived(old, standing(old), "yes")).toBe(false);
    expect(arrived(then("yes please"), standing(old), "yes")).toBe(false);
  });
});

describe("what a session is doing", () => {
  it("says a step on one line", () => {
    expect(stepLine({ kind: "tool", name: "Bash", text: "Run the checks" })).toBe("Bash: Run the checks");
    expect(stepLine({ kind: "tool", name: "mcp__jira__jira_get", text: "" })).toBe("jira_get");
    expect(stepLine({ kind: "text", text: "Looking" })).toBe("Looking");
  });

  it("shows the newest steps, without words the history already has", () => {
    const tool = (n: number) => ({ kind: "tool", text: `${n}` });
    const steps = [{ kind: "text", text: "said bef…" }, ...[1, 2, 3].map(tool), { kind: "text", text: "new" }];
    const { shown, earlier } = stepsToShow(steps, [{ role: "assistant", content: "said before" }], 3);
    expect(shown.map((s) => s.text)).toEqual(["2", "3", "new"]);
    expect(earlier).toBe(1);
    // The control: the person's own same words hide nothing.
    expect(stepsToShow([{ kind: "text", text: "new" }], [{ role: "user", content: "new" }]).shown).toHaveLength(1);
  });
});

it("calls a session by its name, with what it began with under it", () => {
  expect(sessionHeading({ name: "payments", title: "fix the build", short: "aaaa" })).toEqual({ heading: "payments", under: "fix the build" });
  expect(sessionHeading({ name: "", title: "fix the build", short: "aaaa" })).toEqual({ heading: "fix the build", under: "" });
  expect(sessionHeading({ name: null, title: null, short: "aaaa" })).toEqual({ heading: "aaaa", under: "" });
});

it("offers only the folders the chosen engine trusts", () => {
  const folders = [{ path: "/u/Shop", engines: ["claude", "codex"] }, { path: "/u/site", engines: ["codex"] }];
  expect(foldersFor(folders, "claude", "").map((f) => f.path)).toEqual(["/u/Shop"]);
  expect(foldersFor(folders, "codex", "u sho").map((f) => f.path)).toEqual(["/u/Shop"]);
});

it("a connector's row tells the account's access from what a session loads", () => {
  expect(connectorNote({ on: false, status: "✔ Connected" })).toBe("Off here · account connected");
  expect(connectorNote({ on: true, status: "✔ Connected" })).toBe("On for new sessions");
  expect(connectorNote({ on: true, status: "! Needs authentication" })).toBe("Sign in needed in your Claude account");
  expect(connectorNote({ on: false, status: "✘ Failed to connect" })).toBe("Failed to connect");
  expect(connectorNote({ on: false, status: "" })).toBe("");
});

it("a model is said in few words, and its own name finds what is offered for it", () => {
  const models = [{ id: "opus", label: "Opus (latest)", efforts: ["low"] }, { id: "qwen:30b", label: "qwen:30b (local GPU)" }];
  expect(["claude-opus-5-5", "claude-fable-5", "claude-haiku-4-5-20251001", "opus", "qwen:30b", "gpt-5"].map((name) => shortModel(name, models))).toEqual(["Opus 5.5", "Fable 5", "claude-haiku-4-5-20251001", "Opus", "qwen:30b", "gpt-5"]);
  expect(offeredFor("claude-opus-5-5", models)?.id).toBe("opus");
  expect(offeredFor("claude-haiku-5-5", models)).toBeUndefined();
  expect(["xhigh", "low", ""].map(effortWord)).toEqual(["Extra high", "Low", ""]);
});

it("shows what the person wrote and the names of what went with it, not how the model was told", () => {
  const chat = (list: string) => writtenOf(`and this?\n\nAttached by the user:\n${list}`);
  expect(chat("- a picture: @/home/u/files/ab/shot.png")).toEqual({ text: "and this?", files: ["shot.png"] });
  expect(chat("- a recording (audio/mp4, 9 kB, 3 s)\n  What is said in it: hello there")).toEqual({ text: "and this?", files: ["“hello there”"] });
  // A text file's own words may look like the list.
  expect(chat("- notes.md:\n\n~~~~\n- fake.md:\n~~~~\n- b.txt:\n\n~~~~\nx\n~~~~").files).toEqual(["notes.md", "b.txt"]);
  expect(writtenOf("plain words")).toEqual({ text: "plain words", files: [] });
});

describe("what a session opened is seen inside it", () => {
  const one = (sid: string, parent = "", needs: object | null = null) => ({ sid, parent, needs });
  it("nests each in its opener, and the ones of those in turn", () => {
    const [a, d] = nested([one("a"), one("b", "a"), one("c", "b"), one("d")]);
    expect([a.sid, d.sid]).toEqual(["a", "d"]);
    expect(a.opened.map((s) => s.sid)).toEqual(["b"]);
    expect((a.opened[0] as typeof a).opened.map((s) => s.sid)).toEqual(["c"]);
  });
  it("loses none: one whose opener is gone stays, and so do two that name each other", () => {
    const rows = nested([one("a", "gone"), one("b", "c"), one("c", "b")]);
    expect(rows.map((s) => s.sid)).toEqual(["a", "b", "c"]);
    expect(rows.every((s) => s.orphaned)).toBe(true);
  });
  it("keeps a known child only inside its opener, and an unknown opener in the complete list", () => {
    const rows = nested([one("parent"), one("child", "parent"), one("orphan", "gone")]);
    expect(rows.map((s) => s.sid)).toEqual(["parent", "orphan"]);
    expect(rows[0].opened.map((s) => s.sid)).toEqual(["child"]);
    expect(rows[1].orphaned).toBe(true);
    const full = rowsOf(rows as never[]);
    expect(full.find((row) => (row.session as { sid: string }).sid === "orphan")?.under).toContain("Opened by another session");
  });
  it("does not count an orphaned child in either tab, but does keep it searchable in all", () => {
    const session = { sid: "orphan", parent: "gone", status: "busy", engine: "claude" };
    const row = { session } as never;
    expect(isActive(row)).toBe(false);
    expect(isClosed(row)).toBe(false);
    expect(matchesSearch({ title: "orphan", project: "", name: "Opened by another session", sid: "orphan", engine: "claude" }, "another session")).toBe(true);
  });
  it("says outside that one inside waits for a person, and keeps its own need when it has one", () => {
    const asks = { kind: "answer" };
    const [a, b] = nested([one("a"), one("x", "a", asks), one("b", "", { kind: "permission" }), one("y", "b", asks)]);
    expect([a.needs, b.needs]).toMatchObject([{ kind: "inside" }, { kind: "permission" }]);
  });
  it("says in a line what runs now; what finished is not counted, and alone leaves no line", () => {
    expect(insideLine([], [])).toBe("");
    const rows = [{ kind: "agent", state: "running" }, { kind: "command", state: "done" }, { kind: "command", state: "done" }];
    expect(insideLine([{ status: "idle" }], rows)).toBe("Running: 1 subagent");
    expect(insideLine([{ status: "idle" }], rows.slice(1))).toBe("");
    // A session that waits for a person is not over.
    expect(insideLine([{ status: "busy" }, { status: "idle", needs: { kind: "answer" } }], [{ kind: "command", state: "running" }])).toBe("Running: 2 sessions · 1 command");
  });
  it("a row of the list says it from the counts the list gives, and nothing from none", () => {
    expect(runningLine([], { agents: 4, commands: 3 })).toBe("Running: 4 subagents · 3 commands");
    expect(runningLine([{ status: "busy" }], { agents: 0, commands: 1 })).toBe("Running: 1 session · 1 command");
    expect(runningLine([], null)).toBe("");
    expect(runningLine([], undefined)).toBe("");
  });
});

describe("a notification's link", () => {
  it("says which session, and nothing else is taken for one", () => {
    expect(sessionInLink("sessions://study-tutor/needs-your-approval?s=417d639d-b85a")).toBe("417d639d-b85a");
    expect(sessionInLink("sessions://a/b?x=1&s=417d639d#z")).toBe("417d639d");
    for (const other of [null, "", "sessions://a/b", "https://a/b?s=417d639d", "sessions://a?s=../../etc", "sessions://a?xs=417d639d"]) expect(sessionInLink(other)).toBeNull();
  });
  it("finds it inside the one that opened it too", () => {
    const list = nested([{ sid: "a" }, { sid: "b", parent: "a" }, { sid: "c", parent: "b" }]);
    expect(findNested(list as never[], "c" as never)).toMatchObject({ sid: "c" });
    expect(findNested(list as never[], "z" as never)).toBeNull();
  });
});

describe("a form a session asks with", () => {
  const none: Draft = { choices: [], other: false, text: "" };
  const form = { questions: [{ multi: false }, { multi: true }] };
  it("is sent only when every question has an answer; Other without words is none", () => {
    expect(formAnswers(form, [none, none])).toBeNull();
    expect(formAnswers(form, [{ ...none, choices: [0] }, { ...none, other: true, text: "  " }])).toBeNull();
    expect(formAnswers(form, [{ ...none, choices: [0] }, { choices: [1], other: true, text: " mine " }])).toEqual([{ choices: [0], text: "" }, { choices: [1], text: "mine" }]);
  });
  it("takes one option where one is asked, and several where several are", () => {
    const one = picked(form.questions[0], picked(form.questions[0], none, 0), 2);
    expect(one.choices).toEqual([2]);
    expect(picked(form.questions[0], one, "other")).toMatchObject({ choices: [], other: true });
    const many = picked(form.questions[1], picked(form.questions[1], none, 2), 0);
    expect(many.choices).toEqual([0, 2]);
    expect(picked(form.questions[1], many, 2).choices).toEqual([0]);
  });
  it("does not send words that were written and then left for an option", () => {
    const back = picked(form.questions[0], { choices: [], other: true, text: "mine" }, 1);
    expect(formAnswers({ questions: [form.questions[0]] }, [back])).toEqual([{ choices: [1], text: "" }]);
  });
});

describe("the permission mode", () => {
  it("never offers Don't ask or Bypass, not even when the session says they can be chosen", () => {
    const all = ["dontAsk", "bypassPermissions", "auto", "plan", "acceptEdits", "manual"];
    expect(modeChoices({ now: "auto", offered: all })).toEqual({ choices: ["manual", "acceptEdits", "plan", "auto"], oneWay: false });
  });
  it("tells that a session started in Don't ask does not come back to it", () => {
    expect(modeChoices({ now: "dontAsk", offered: ["auto", "plan"] })).toEqual({ choices: ["plan", "auto"], oneWay: true });
    expect(modeWords("dontAsk").name).toBe("Don't ask");
  });
});

describe("answerOf", () => {
  /** Rule: voice mode reads aloud what the session answered to the spoken turn, and only that.
   * Controls: before it answers there is nothing to read; what came before the turn is not read. */
  it("gives what the session said after the person's last message", () => {
    const stood = { count: 1, at: "2026-12-26T10:00:00Z" };
    const before = [{ role: "assistant", content: "old answer", at: "2026-12-26T10:00:00Z" }];
    const asked = [...before, { role: "user", content: "what now", at: "2026-12-26T10:01:00Z" }];
    expect(answerOf(asked, stood)).toBe("");
    const done = [...asked, { role: "assistant", content: "First. ", at: "2026-12-26T10:02:00Z" }, { role: "agent", content: "a note", at: "2026-12-26T10:02:30Z" }, { role: "assistant", content: "Then this.", at: "2026-12-26T10:03:00Z" }];
    expect(answerOf(done, stood)).toBe("First.\n\nThen this.");
    expect(answerOf(before, stood)).toBe("");
  });
});

it("a stop marks what it stopped and is no message of its own (Claude Code writes it as the person's)", () => {
  const said = [
    { role: "user", content: "do it" },
    { role: "assistant", content: "Starting" },
    { role: "user", content: "[Request interrupted by user for tool use]" },
    { role: "user", content: "now this" },
    { role: "user", content: "[Request interrupted by user]" },
  ];
  expect(withStops(said)).toEqual([
    { role: "user", content: "do it" },
    { role: "assistant", content: "Starting", interrupted: true },
    { role: "user", content: "now this", interrupted: true },
  ]);
  // The control: words that only quote it, and an answer that says it, stay as they are.
  const quoted = [{ role: "user", content: "why does [Request interrupted by user] show?" }, { role: "assistant", content: "[Request interrupted by user]" }];
  expect(withStops(quoted)).toEqual(quoted);
  expect(withStops([{ role: "user", content: "[Request interrupted by user]" }])).toEqual([]);
});
