// node mods/github/milestones.test.mjs
import { milestoneMenu, menuStaysOpen } from "./milestones.js";
import assert from "assert";

const list = [{ title: "v1", open: 3 }, { title: "v2" }];
const brief = (rows) => rows.map((r) => [r.id, r.label, r.disabled ? "disabled" : r.on ? "on" : "off"]);

assert.deepEqual(brief(milestoneMenu(list, null)), [["all", "All milestones", "on"], ["m0", "v1", "off"], ["m1", "v2", "off"]], "nothing picked: All marked");
assert.deepEqual(brief(milestoneMenu(list, "v2")), [["all", "All milestones", "off"], ["m0", "v1", "off"], ["m1", "v2", "on"]], "the picked one marked");
assert.deepEqual(milestoneMenu(list, null).map((r) => r.value), [null, "v1", "v2"], "values: null clears, else the title");
assert.deepEqual(milestoneMenu(list, null).map((r) => r.note), [undefined, "3 open", "0 open"], "open issue counts");
assert.deepEqual(brief(milestoneMenu(list, "old")), [["all", "All milestones", "off"], ["picked", "old", "on"], ["m0", "v1", "off"], ["m1", "v2", "off"]], "picked but not open: listed, marked");
assert.deepEqual(brief(milestoneMenu([], null)), [["all", "All milestones", "on"], ["none", "No open milestones in this repository", "disabled"]], "no milestones: says so");
assert.deepEqual(brief(milestoneMenu(null, null)), [["all", "All milestones", "on"], ["loading", "Loading milestones…", "disabled"]], "loading");
assert.deepEqual(brief(milestoneMenu(null, null, "boom")), [["all", "All milestones", "on"], ["error", "Couldn't load milestones", "disabled"]], "error");
assert.deepEqual(brief(milestoneMenu([{ title: "" }, null, { title: "ok" }], null)), [["all", "All milestones", "on"], ["m0", "ok", "off"]], "bad entries dropped");
assert.equal(menuStaysOpen(true, "o/a", "o/a"), true, "same repository: stays open");
assert.equal(menuStaysOpen(true, "o/a", "o/b"), false, "repository changed: closes");
assert.equal(menuStaysOpen(false, "o/a", "o/a"), false, "closed stays closed");
console.log("milestones: ok");
