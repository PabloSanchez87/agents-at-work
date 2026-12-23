// node herdr/mods/my-commands/commands.test.mjs : the pure logic of the picker (commands.js) and commands.json.
import assert from "assert";
import { readFileSync } from "fs";
import { commandsPath, parseCommands, installedOnly, filterCommands, rowsOf, targetState, pasteFor, pasteText, hasMod } from "./commands.js";

// commandsPath
assert.equal(commandsPath("/home/u/.config/herdr-app"), "/home/u/.config/herdr-app/mods/my-commands/commands.json");
assert.equal(commandsPath("/home/u/.config/herdr-app/"), "/home/u/.config/herdr-app/mods/my-commands/commands.json");
assert.equal(commandsPath("C:\\Users\\a\\AppData\\herdr-app\\"), "C:\\Users\\a\\AppData\\herdr-app\\mods\\my-commands\\commands.json");

// parseCommands: the real file parses; bad shapes throw
const real = parseCommands(readFileSync(new URL("./commands.json", import.meta.url), "utf8"));
assert.ok(real.length > 5);
assert.ok(real.find((c) => c.name === "my-grant").user_only);
assert.ok(!real.find((c) => c.name === "fric").user_only);
const one = (forms, extra = {}) => JSON.stringify({ commands: [{ name: "x", about: "a", forms, ...extra }] });
assert.throws(() => parseCommands("{}"));
assert.throws(() => parseCommands(one([])));
assert.throws(() => parseCommands(one([{ cmd: "  " }])));
assert.throws(() => parseCommands(one([{ cmd: "x\nrm -rf ~" }])));
assert.throws(() => parseCommands(one([{ cmd: "x \u202e" }])));
assert.deepEqual(parseCommands(one([{ cmd: "x go" }], { user_only: "yes" })),
  [{ name: "x", about: "a", user_only: false, posix_only: false, module: "", forms: [{ cmd: "x go", about: "", shell_only: false, i: 0 }] }]);
assert.ok(real.find((c) => c.name === "fric").forms.find((f) => f.cmd === "fric --review").shell_only);
// The accounts' names of this computer in the forms; without them, or with a name that is not a plain word, the identifiers
const claude = (labels) => parseCommands(one([{ cmd: "x {second}" }, { cmd: "x {main}" }]), labels)[0].forms.map((f) => f.cmd);
assert.deepEqual(claude(), ["x second", "x main"]);
assert.deepEqual(claude({ main: "office", second: "home" }), ["x home", "x office"]);
assert.deepEqual(claude({ main: "a; rm -rf ~", second: 5 }), ["x second", "x main"]);
assert.ok(real.find((c) => c.name === "my-claude").forms.every((f) => !/[{}]/.test(f.cmd)));

// installedOnly: a command of a module that is off is not listed; without the file, everything is
const names = (text) => installedOnly(real, text).map((c) => c.name);
assert.equal(names("").length, real.length);
assert.equal(names(undefined).length, real.length);
assert.equal(names("feedback=on\nnew-one=off\n# machines=off\n").length, real.length);
const less = names("feedback=off\r\nmachines=off\n");
assert.ok(less.includes("fric"));   // core: fric --mode turns the notes on
for (const gone of ["my-retro", "my-web", "my-orchestrator"]) assert.ok(!less.includes(gone), gone);
assert.equal(less.length, real.length - 3);

// filterCommands
const list = [
  { name: "my-grant", about: "Let agents merge", user_only: true, posix_only: false, forms: [{ cmd: "my-grant 2h", about: "two hours" }, { cmd: "my-grant revoke", about: "withdraw it" }] },
  { name: "fric", about: "Log a friction", user_only: false, posix_only: false, forms: [{ cmd: "fric --review", about: "ask before pushing" }] },
];
assert.equal(filterCommands(list, ""), list);
assert.equal(filterCommands(list, "   "), list);
assert.deepEqual(filterCommands(list, "GRANT").map((c) => c.forms.length), [2]);            // by name: all its forms
assert.deepEqual(filterCommands(list, "revoke").map((c) => c.forms.map((f) => f.cmd)), [["my-grant revoke"]]);
assert.deepEqual(filterCommands(list, "grant withdraw").map((c) => c.forms.map((f) => f.cmd)), [["my-grant revoke"]]);
assert.deepEqual(filterCommands(list, "push"), [list[1]]);                                   // by a form's about
assert.deepEqual(filterCommands(list, "nothing-like-this"), []);

// rowsOf
const rows = rowsOf(list);
assert.deepEqual(rows.map((r) => r.header ? "#" + r.name : r.cmd), ["#my-grant", "my-grant 2h", "my-grant revoke", "#fric", "fric --review"]);
assert.ok(rows[0].user_only && !rows[3].user_only);
assert.equal(new Set(rows.map((r) => r.key)).size, rows.length);
// Stable keys: a form keeps its key whatever the filter (the real parse gives each form its place in the file).
const parsed = parseCommands(JSON.stringify({ commands: list }));
const keyOf = (rs, cmd) => rs.find((r) => r.cmd === cmd).key;
assert.equal(keyOf(rowsOf(filterCommands(parsed, "revoke")), "my-grant revoke"), keyOf(rowsOf(parsed), "my-grant revoke"));
assert.notEqual(keyOf(rowsOf(filterCommands(parsed, "revoke")), "my-grant revoke"), keyOf(rowsOf(parsed), "my-grant 2h"));

// targetState / pasteFor / pasteText
// Real shapes: terminals().agent names the program hc sees, shells included (hc ls --json: "zsh", a pwsh.exe path).
const terms = [
  { address: "t1", agent: "claude-code", program: { key: "claude", agent: true } },
  { address: "t2", program: { agent: true } },
  { address: "t3", agent: "zsh", program: { key: "shell", agent: false } },
  { address: "t6", agent: "C:\\Program Files\\WindowsApps\\pwsh.exe", program: { key: "shell", agent: false } },
  { address: "t7", agent: "claude-code" },
];
const S = (term, focus, ag = []) => targetState(term, terms, ag);   // focus: what focused() said, ignored
assert.deepEqual(S("t1", { terminal: "t1" }), { agent: true, blocked: false });
assert.deepEqual(S("t2", { terminal: "t2" }), { agent: true, blocked: false });
assert.deepEqual(S("t3", { terminal: "t3" }), { agent: false, blocked: false });
assert.deepEqual(S("t6", { terminal: "t6" }), { agent: false, blocked: false });
assert.deepEqual(S("t7", { terminal: "t7" }), { agent: false, blocked: false });   // a name alone is not an agent
// focused().agent keeps the last selected agent while a plain shell has the focus: the shell stays a shell.
assert.deepEqual(S("t3", { terminal: "t3", agent: "t1" }), { agent: false, blocked: false });
assert.deepEqual(S("t5", { terminal: "t5" }, [{ address: "t5", status: "working" }]), { agent: true, blocked: false });
assert.deepEqual(S("t1", { terminal: "t1" }, [{ address: "t1", status: "blocked" }]), { agent: true, blocked: true });
assert.deepEqual(targetState("t4", undefined, undefined), { agent: false, blocked: false });
const plain = { cmd: "my-grant 2h", shell_only: false }, tty = { cmd: "fric --review", shell_only: true };
assert.deepEqual(pasteFor(plain, { agent: true, blocked: false }), { text: "! my-grant 2h" });
assert.deepEqual(pasteFor(plain, { agent: false, blocked: false }), { text: "my-grant 2h" });
assert.deepEqual(pasteFor(tty, { agent: false, blocked: false }), { text: "fric --review" });
assert.deepEqual(pasteFor(tty, { agent: true, blocked: false }), { problem: "shell" });
assert.deepEqual(pasteFor(plain, { agent: true, blocked: true }), { problem: "blocked" });
assert.equal(pasteText("fric --review", false), "fric --review");

// hasMod: the real layout my has my-tabs; a tree without it does not
const my = JSON.parse(readFileSync(new URL("../../layouts/my.json", import.meta.url), "utf8"));
assert.ok(hasMod(my, "my-tabs"));
assert.ok(!hasMod({ children: [{ content: { mod: "my-spaces" } }] }, "my-tabs"));
assert.ok(!hasMod(null, "my-tabs"));

console.log("commands: ok");
