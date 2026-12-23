// node herdr/mods/my-status/fit.test.mjs : which boxes fit in the bottom bar (fit.js).
import assert from "assert";
import { fit, PAD, GAP, BOX_GAP, HINT_MAX, BRANCH_MIN, MACHINE_MIN } from "./fit.js";

const boxes = (o = {}) => [
  { id: "grant", kind: "grant", w: o.grant ?? 70 },
  { id: "system", kind: "system", w: o.system ?? 150 },
  { id: "claude", kind: "provider", w: o.claude ?? 230 },
  { id: "codex", kind: "provider", w: o.codex ?? 90 },
  { id: "agy", kind: "provider", w: o.agy ?? 85 },
];
// machine = MACHINE_MIN: boxes outrank the machine label beyond MACHINE_MIN (tested below), so here the label is full.
const base = { hint: 60, agents: 70, machine: MACHINE_MIN, branch: null };
const total = (bs) => bs.reduce((s, b, i) => s + b.w + (i ? BOX_GAP : 0), 0);
// The width that fits the left side (full), the hint and these boxes exactly.
const exact = (bs, m = base) => 2 * PAD + m.agents + GAP + m.machine + (m.branch ? GAP + m.branch : 0) + (bs.length ? GAP + total(bs) : 0) + GAP + Math.min(m.hint, HINT_MAX);

// Not measured yet (first frame): no boxes, no limits.
assert.deepEqual(fit({}), { boxes: [], machine: null, branch: null });
assert.deepEqual(fit({ ...base, boxes: boxes() }), { boxes: [], machine: null, branch: null });
assert.deepEqual(fit({ ...base, width: 1200, hint: undefined, boxes: boxes() }).boxes, []);
// Missing or broken shared data: nothing drawn, nothing thrown.
assert.deepEqual(fit({ ...base, width: 1200, boxes: undefined }).boxes, []);
assert.deepEqual(fit({ ...base, width: 1200, boxes: [null, { kind: "system" }] }).boxes, []);

// Wide: everything, in its own order, and no label limit.
const all = boxes();
assert.deepEqual(fit({ ...base, width: exact(all), boxes: all }), { boxes: ["grant", "system", "claude", "codex", "agy"], machine: null, branch: null });

// Drop order: System first, then providers from the right, the grant last.
const noSys = all.filter((b) => b.id !== "system");
assert.deepEqual(fit({ ...base, width: exact(noSys), boxes: all }).boxes, ["grant", "claude", "codex", "agy"]);
assert.deepEqual(fit({ ...base, width: exact(all.slice(0, 1).concat(all.slice(2, 4))) , boxes: all }).boxes, ["grant", "claude", "codex"]);
assert.deepEqual(fit({ ...base, width: exact([all[0]]), boxes: all }).boxes, ["grant"]);

// Backfill: when a big box leaves, a smaller less important one takes the gap.
// Room for grant + claude only? No: claude is too big, so grant + codex + agy fill in.
assert.deepEqual(fit({ ...base, width: exact([all[0], all[3], all[4]]), boxes: all }).boxes, ["grant", "codex", "agy"]);
// System (150) comes back beside the grant when it fits, although Claude (230) does not.
assert.deepEqual(fit({ ...base, width: exact([all[0], all[1]]), boxes: all.filter((b) => b.id !== "codex" && b.id !== "agy") }).boxes, ["grant", "system"]);

// A box not measured yet waits (it is measured off-screen) and the others are not hidden for it.
const unmeasured = [{ id: "grant", kind: "grant" }, ...all.slice(1)];
assert.deepEqual(fit({ ...base, width: exact(all), boxes: unmeasured }).boxes, ["system", "claude", "codex", "agy"]);
// A small new grant fits where a guess would have rejected it.
assert.deepEqual(fit({ ...base, width: exact([{ w: 50 }]), boxes: [{ id: "grant", kind: "grant", w: 50 }] }).boxes, ["grant"]);

// Measured left width, not a fixed reserve: short labels leave room for a box.
const short = { hint: 55, agents: 60, machine: 40, branch: null };
assert.deepEqual(fit({ ...short, width: 400, boxes: [{ id: "system", kind: "system", w: 100 }] }).boxes, ["system"]);

// The hint always has its place: with every box gone the left labels give way, never the hint.
assert.deepEqual(fit({ ...base, width: 300, boxes: all }).boxes, []);
// A long multi-stroke shortcut counts as HINT_MAX.
assert.deepEqual(fit({ ...base, hint: 400, width: exact([all[0]], { ...base, hint: 400 }), boxes: all }).boxes, ["grant"]);
assert.deepEqual(fit({ ...base, hint: 400, width: exact([all[0]], { ...base, hint: 400 }) - 1, boxes: all }).boxes, []);

// Boxes outrank the machine label beyond MACHINE_MIN: a long machine name truncates before a box leaves.
const long = { ...base, machine: 200 };
r0: {
  const r = fit({ ...long, width: exact(noSys), boxes: all });
  assert.deepEqual(r.boxes, ["grant", "claude", "codex", "agy"]);
  assert.equal(r.machine, MACHINE_MIN);
}

// Left labels: the branch first (truncated down to BRANCH_MIN, then hidden), then the machine; never the agents count.
const lab = { ...base, machine: 110 };
const br = { ...lab, branch: 300 };
assert.deepEqual(fit({ ...br, width: exact([], br), boxes: [] }), { boxes: [], machine: null, branch: null });
let r = fit({ ...br, width: exact([], br) - 100, boxes: [] });
assert.equal(r.branch, 200); assert.equal(r.machine, null);
r = fit({ ...br, width: exact([], br) - 300 + BRANCH_MIN, boxes: [] });
assert.equal(r.branch, BRANCH_MIN); assert.equal(r.machine, null);
r = fit({ ...br, width: exact([], br) - 300 + BRANCH_MIN - 1, boxes: [] });
assert.equal(r.branch, 0); assert.equal(r.machine, null);
r = fit({ ...br, width: exact([], lab) - 30, boxes: [] });
assert.equal(r.branch, 0); assert.equal(r.machine, 80);
r = fit({ ...base, width: 2 * PAD + 70 + GAP + GAP + 60, boxes: [] });
assert.equal(r.machine, 0);

// Zoom is the caller's job (window px / zoom): the same written widths give the same answer at any zoom.
const zoomed = (z) => fit({ ...base, width: (exact(noSys) * z) / z, boxes: all }).boxes;
assert.deepEqual(zoomed(1.5), zoomed(1));

// Stable: same input, same output (the widths it reads never depend on what it hides).
assert.deepEqual(fit({ ...base, width: 700, boxes: all }), fit({ ...base, width: 700, boxes: all }));

console.log("fit: ok");
