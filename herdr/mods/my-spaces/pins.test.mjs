// node herdr/mods/my-spaces/pins.test.mjs : the pure pin logic (pins.js).
import assert from "assert";
import { folderKey, openPinned, togglePin, movePin, refreshPins, parsePins, pinFirst, workFolder, isHome, pickColor, landsHome, sectionItems, sameMachinePins, waitingMachines, railMarks } from "./pins.js";

// folderKey
assert.equal(folderKey("C:\\Dev\\Repo\\", null), folderKey("c:/dev/repo", null));
assert.equal(folderKey("//Server/Share/X/", null), folderKey("\\\\server\\share\\x", null));
assert.notEqual(folderKey("/home/a/Repo", null), folderKey("/home/a/repo", null));
assert.notEqual(folderKey("/x", "srv"), folderKey("/x", null));
assert.equal(folderKey("/home/a/", null), folderKey("/home/a", null));
assert.equal(folderKey("/", null), "|/");
assert.equal(folderKey("C:\\", null), folderKey("c:/", null));
assert.equal(folderKey("", undefined), "|");

// workFolder / isHome: the folder a space works in, not where its new terminals start
assert.equal(workFolder("C:\\Users\\me", "C:\\Dev-Folder\\my-herdr\\docs", "C:/Dev-Folder/my-herdr"), "C:/Dev-Folder/my-herdr");
assert.equal(workFolder("C:\\Users\\me", "C:\\Dev-Folder\\tmp", null), "C:\\Dev-Folder\\tmp");
assert.equal(workFolder("/home/u/repo", undefined, undefined), "/home/u/repo");
assert.equal(workFolder("", null, null), "");
assert.ok(isHome("") && isHome("~") && isHome("/home/u") && isHome("/home/u/") && isHome("/root"));
assert.ok(isHome("C:\\Users\\me") && isHome("c:/Users/me/") && isHome("/Users/me"));
assert.ok(!isHome("/home/u/repo") && !isHome("C:\\Users\\me\\proj") && !isHome("C:\\Dev-Folder\\my-herdr") && !isHome("/"));
// two spaces made with "+" share the home folder but work in different repos: two pins, each matches its own
const home = "C:\\Users\\me";
const s1 = { id: "1", name: "a", named: false, machine: null, folder: workFolder(home, "C:\\Dev\\a", null) };
const s2 = { id: "2", name: "b", named: false, machine: null, folder: workFolder(home, "C:\\Dev\\b", null) };
const two = togglePin(togglePin([], s1, "ansi1"), s2, "ansi2");
assert.equal(two.length, 2);
assert.deepEqual(openPinned(two, [s2, s1]), ["1", "2"]);

// pickColor: a reopened pin keeps its color unless an open space already uses it (when avoidable)
const PAL = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];
assert.equal(pickColor("ansi4", ["ansi6", "ansi3"], PAL), "ansi4");
assert.equal(pickColor("ansi3", ["ansi6", "ansi3"], PAL), "ansi4");
assert.equal(pickColor("ansi1", [], PAL), "ansi1");
assert.equal(pickColor("ansi1", PAL, PAL), "ansi1"); // all used once: repeating its own is as good as any
assert.equal(pickColor("ansi1", [...PAL, "ansi1"], PAL), "ansi6");
assert.equal(pickColor("#ff0000", ["ansi6"], PAL), "#ff0000");
assert.equal(pickColor(undefined, ["ansi6"], PAL), "ansi3");
// with the nine colors (six theme ones, then three #rrggbb): theme colors first, then ours, no repeat
const PAL9 = [...PAL, "#d4a72c", "#d65151", "#8a94a6"];
assert.equal(pickColor(undefined, PAL, PAL9), "#d4a72c");
assert.equal(pickColor("ansi6", PAL, PAL9), "#d4a72c");
assert.equal(pickColor("#d65151", PAL, PAL9), "#d65151");
assert.equal(pickColor("ansi6", PAL9, PAL9), "ansi6");

// openPinned
const pin = (folder, machine = null, extra = {}) => ({ name: "p", named: false, folder, machine, color: "ansi6", ...extra });
const sp = (id, folder, machine = null, extra = {}) => ({ id, name: id, named: false, folder, machine, ...extra });
assert.deepEqual(openPinned([pin("/a"), pin("/b")], [sp("1", "/b/"), sp("2", "/c")]), [null, "1"]);
assert.deepEqual(openPinned([pin("/a")], [sp("1", "/a"), sp("2", "/a")]), ["1"]);
assert.deepEqual(openPinned([pin("/a"), pin("/a")], [sp("1", "/a")]), ["1", null]);
assert.deepEqual(openPinned([pin("/a", "srv")], [sp("1", "/a")]), [null]);
assert.deepEqual(openPinned([pin("C:\\Dev\\Repo")], [sp("1", "c:/dev/repo/")]), ["1"]);

// togglePin
const space = { id: "1", name: "api", named: true, folder: "/a", machine: null };
const on = togglePin([], space, "ansi3");
assert.deepEqual(on, [{ name: "api", named: true, folder: "/a", machine: null, color: "ansi3" }]);
assert.deepEqual(togglePin(on, { ...space, folder: "/a/" }, "ansi1"), []);

// movePin
assert.deepEqual(movePin(["a", "b", "c"], 0, 2), ["b", "c", "a"]);
assert.deepEqual(movePin(["a", "b", "c"], 2, 0), ["c", "a", "b"]);
const same = ["a"];
assert.equal(movePin(same, 0, 5), same);

// refreshPins
const pins = [pin("/a", null, { name: "1", color: "ansi6" }), pin("/z", null, { name: "gone" })];
const spaces = [sp("1", "/a")];
assert.equal(refreshPins(pins, spaces, { 1: "ansi6" }), pins);
assert.equal(refreshPins(pins, spaces, {}), pins);
const recolored = refreshPins(pins, spaces, { 1: "ansi4" });
assert.notEqual(recolored, pins);
assert.equal(recolored[0].color, "ansi4");
assert.equal(recolored[1], pins[1]);
const renamed = refreshPins(pins, [sp("1", "/a", null, { name: "web", named: true })], { 1: "ansi6" });
assert.deepEqual([renamed[0].name, renamed[0].named], ["web", true]);

// parsePins
assert.deepEqual(parsePins(null), []);
assert.deepEqual(parsePins("{bad"), []);
assert.deepEqual(parsePins('{"a":1}'), []);
assert.deepEqual(parsePins(JSON.stringify([pin("/a"), { folder: 3 }, null])), [pin("/a")]);
// a pin without color, named or machine (hand-edited, older format) is completed, never left half
assert.deepEqual(parsePins('[{"name":"api","folder":"/a"}]'), [{ name: "api", named: false, folder: "/a", machine: null, color: "ansi6" }]);
assert.deepEqual(parsePins('[{"name":"api","folder":"/a","color":7,"machine":"","named":1}]'), [{ name: "api", named: true, folder: "/a", machine: null, color: "ansi6" }]);

// pinFirst: local pinned blocks first in pin order; a remote pinned block is marked but keeps its place
const row = (id, machine = null, tree = null) => ({ w: { id, machine }, tree });
const blocks = [[row("L1")], [row("L2"), row("L2w", null, "└─")], [row("R", "srv")]];
const { rows, pinOf } = pinFirst(blocks, ["R", "L2", null]);
assert.deepEqual(rows.map((r) => r.w.id), ["L2", "L2w", "L1", "R"]);
assert.deepEqual(rows.map((r) => [r.zone ?? null, r.pin ?? null]), [[1, 1], [1, null], [null, null], [0, 0]]);
assert.deepEqual(pinOf, { R: 0, L2: 1 });
// a pinned space that is not the head of a block (a nested worktree) is left alone
assert.deepEqual(pinFirst(blocks, ["L2w"]).rows.map((r) => r.w.id), ["L1", "L2", "L2w", "R"]);
assert.deepEqual(pinFirst(blocks, []).rows.map((r) => r.w.id), ["L1", "L2", "L2w", "R"]);

// landsHome: a new space that herdr would start in this computer's home
const SP = [{ id: "a", machine: null }, { id: "r", machine: "vps" }];
assert.equal(landsHome(null, null, SP), true);                                         // nothing focused
assert.equal(landsHome(undefined, null, []), true);
assert.equal(landsHome(null, { space: "a", terminal: "t1" }, SP), false);              // a local terminal: its folder
assert.equal(landsHome(undefined, { space: "a", terminal: "t1" }, SP), false);
assert.equal(landsHome(null, { space: "a", terminal: null }, SP), true);               // a mod pane focused
assert.equal(landsHome(null, { space: "r", terminal: "vps/t2" }, SP), true);           // a remote terminal: home here
assert.equal(landsHome(undefined, { space: "r", terminal: "vps/t2" }, SP), false);     // "+" on the focused remote machine
assert.equal(landsHome("vps", null, SP), false);                                       // another machine: its home, not ours
assert.equal(landsHome("", null, SP), true);

// sectionItems: each machine's pins first in pin order (open: its rows; closed: { closed }), a line, the rest
const PINS = [pin("/r", "srv"), pin("/b"), pin("/gone"), pin("/x", "srv")];
const marked = pinFirst(blocks, ["R", "L2", null, null]).rows;
const show = (items) => items.map((it) => (it.row ? it.row.w.id : it.closed != null ? `closed:${it.closed}` : "line"));
assert.deepEqual(show(sectionItems(marked, PINS, null)), ["L2", "L2w", "closed:2", "line", "L1"]);
assert.deepEqual(show(sectionItems(marked, PINS, "srv")), ["R", "closed:3"]);          // all pinned: no line
assert.deepEqual(show(sectionItems(marked, PINS, undefined)), show(sectionItems(marked, PINS, null)));
assert.deepEqual(show(sectionItems(pinFirst(blocks, []).rows, [], null)), ["L1", "L2", "L2w"]); // no pins: the rows as they come
assert.deepEqual(show(sectionItems([], [pin("/a", "old")], "old")), ["closed:0"]);    // a machine with only a closed pin
assert.deepEqual(show(sectionItems(marked, PINS, "other")), []);

// sameMachinePins: a pin is dropped only among its own machine's pins
assert.equal(sameMachinePins(PINS, 0, 3), true);
assert.equal(sameMachinePins(PINS, 1, 2), true);
assert.equal(sameMachinePins(PINS, 0, 1), false);
assert.equal(sameMachinePins(PINS, null, 1), false);
assert.equal(sameMachinePins(PINS, 1, 9), false);

// waitingMachines: machines with a blocked space out of sight (not the active space's machine, or folded)
const W = [
  { id: "a", machine: null, status: "blocked", active: false },
  { id: "b", machine: null, status: "idle", active: true },
  { id: "c", machine: "srv", status: "blocked" },
  { id: "d", machine: "srv", status: "blocked" },
  { id: "e", machine: "box", status: "done" },
  { id: "f", machine: "alp", status: "blocked" },
];
assert.deepEqual(waitingMachines(W, new Set()), [{ machine: "alp", ids: ["f"] }, { machine: "srv", ids: ["c", "d"] }]);
assert.deepEqual(waitingMachines(W, new Set([null])).map((x) => x.machine), [null, "alp", "srv"]);   // this computer folded
assert.deepEqual(waitingMachines(W.map((s) => ({ ...s, active: s.id === "c" })), new Set()).map((x) => x.machine), [null, "alp"]);
assert.deepEqual(waitingMachines(W.map((s) => ({ ...s, active: false })), new Set()).map((x) => x.machine), [null, "alp", "srv"]); // nothing active
assert.deepEqual(waitingMachines([], new Set()), []);

// railMarks: unique rail marks among the machines shown
assert.deepEqual(railMarks(["server", "desktop"]), { server: "se", desktop: "de" });
assert.deepEqual(railMarks(["srv1", "srv2", "box"]), { srv1: "s1", srv2: "s2", box: "bo" });
assert.deepEqual(railMarks(["Srv1", "srv2"]), { Srv1: "S1", srv2: "s2" });            // compared without case
assert.deepEqual(railMarks(["abx", "acx"]), { abx: "ab", acx: "ac" });
assert.deepEqual(railMarks(["web-a", "web-b-a"]), { "web-a": "web-a", "web-b-a": "web-b" }); // same first+last: longer prefixes
assert.deepEqual(railMarks(["a", "ab"]), { a: "a", ab: "ab" });
assert.deepEqual(railMarks(["x"]), { x: "x" });
assert.deepEqual(railMarks([]), {});
{ const many = ["node1", "node2", "node3", "nodeA", "n0de1"]; const m = railMarks(many);
  assert.equal(new Set(Object.values(m).map((v) => v.toLowerCase())).size, many.length); }

console.log("pins: ok");
