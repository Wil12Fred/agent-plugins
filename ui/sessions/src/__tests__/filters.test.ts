import { agentOf, ALL, askedOf, choicesOf, howMany, isActive, passes, rowsOf, statusOf, toggled } from "../filters";

const session = (sid: string, more: object = {}) => ({ sid, short: sid.slice(0, 8), engine: "claude", name: "", title: `about ${sid}`, project: "/home/u/shop", model: "claude-opus-5-5", status: "idle", app: "", updated_at: 100, ...more });

const rows = rowsOf(
  [
    session("d", { title: "hello", app: "Sessions", project: "/var/tmp/chats", model: "qwen3:30b", updated_at: 150 }),
    session("a"),
    session("b", { engine: "codex", model: "gpt-6.2-sol", project: "/home/u/site", updated_at: 200 }),
    session("c", { app: "Any other app", project: "/var/tmp/other", model: "qwen3:30b", title: 'What is a rank? Context (JSON, from the application): {"brief"' }),
  ],
);

it("puts everything in one list, newest first, each with whose it is, its project and its agent", () => {
  expect(rows.map((r) => [r.heading, r.origin, r.project, r.agent])).toEqual([
    ["about b", "", "/home/u/site", "Codex"],
    ["hello", "Sessions", "", "Local model"],
    ["about a", "", "/home/u/shop", "Claude"],
    ["What is a rank?", "Any other app", "", "Local model"],
  ]);
});

it("with nothing chosen shows all; within a question any answer does, across questions all must", () => {
  const seen = (f: object) => rows.filter((r) => passes(r, { ...ALL, ...f })).map((r) => r.heading);
  expect(seen({})).toHaveLength(4);
  expect(seen({ origin: ["Sessions", "Any other app"] })).toEqual(["hello", "What is a rank?"]);
  expect(seen({ origin: [""], agent: ["Codex"] })).toEqual(["about b"]);
  expect(seen({ origin: ["Sessions"], agent: ["Codex"] })).toEqual([]);
});

it("counts what each answer would show given the other questions, and keeps a chosen empty one", () => {
  const projects = choicesOf(rows, "project", { ...ALL, agent: ["Codex"] });
  expect(projects.map((c) => [c.label, c.count])).toEqual([["site", 1], ["shop", 0], ["No project", 0]]);
  expect(choicesOf(rows, "agent", { ...ALL, agent: ["Gone"] }).map((c) => c.label)).toContain("Gone");
});

it("tells two projects of one name apart by their path", () => {
  const twins = rowsOf([session("a"), session("b", { project: "/home/u/old/shop" })]);
  expect(choicesOf(twins, "project", ALL).map((c) => c.note).sort()).toEqual(["/home/u/old/shop", "/home/u/shop"]);
});

it("an answer is put on and taken off; a local model kept as a Claude session is not Claude", () => {
  const on = toggled(toggled(ALL, "origin", ""), "agent", "Codex");
  expect(howMany(on)).toBe(2);
  expect(toggled(on, "origin", "").origin).toEqual([]);
  expect([agentOf("claude", "qwen3:30b"), agentOf("claude", null), agentOf("codex", "x")]).toEqual(["Local model", "Claude", "Codex"]);
  expect(askedOf("plain")).toBe("plain");
  expect(askedOf("Attached by the user: - a recording (audio/mp4, 124 kB, 10 s) What is said")).toBe("Attached: recording");
  expect(askedOf("and this? Attached by the user: - a picture: @/home/u/shot.png")).toBe("and this?");
});

it("puts who waits for a person first, the newest of them before, and then the rest", () => {
  const asks = { needs: { kind: "answer" } };
  const listed = rowsOf([session("new", { updated_at: 9 }), session("old", { updated_at: 1, ...asks }), session("mid", { updated_at: 5, ...asks })]);
  expect(listed.map((r) => r.session.sid)).toEqual(["mid", "old", "new"]);
});

describe("the closed ones", () => {
  const listed = rowsOf([
    session("open"),
    session("shut", { status: "closed" }),
    session("asks", { status: "closed", needs: { kind: "answer" } }),
    session("read", { status: "closed" }),
    session("talk", { status: "closed", chat: { key: "k", model: "m" } }),
  ]);
  const active = listed.filter(isActive).map((row) => row.session.sid);
  it("puts every closed row in Closed, including one that needs somebody or has a draft", () => {
    expect(active.sort()).toEqual(["open", "talk"]);
    expect(listed.filter((row) => !isActive(row)).map((row) => row.session.sid).sort()).toEqual(["asks", "read", "shut"]);
  });
  it("a chat that only talks is not one: nothing of it runs between two messages", () => {
    expect([statusOf({ status: "closed", chat: {} }), statusOf({ status: "closed", chat: null }), statusOf({ status: "busy", chat: {} })]).toEqual(["idle", "closed", "busy"]);
  });
  it("a project of closed ones only can still be chosen, and counts none", () => {
    const rows = rowsOf([session("a"), session("b", { project: "/old", status: "closed" })]);
    expect(choicesOf(rows, "project", ALL, rows.filter(isActive)).map((c) => [c.label, c.count])).toEqual([["shop", 1], ["old", 0]]);
  });
});
