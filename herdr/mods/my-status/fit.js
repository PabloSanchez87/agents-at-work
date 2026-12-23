// my-status: which boxes fit in the bottom bar and how far the left labels may shrink (pure, no herdr imports, so
// node can test it: fit.test.mjs). Every width is in the px a mod writes (window px divided by the zoom).

export const PAD = 14;         // the bar's padding, left and right
export const GAP = 16;         // between the bar's parts (left labels, boxes row, hint)
export const BOX_GAP = 8;      // between two boxes
export const HINT_MAX = 110;   // the palette hint never grows past this (a long multi-stroke shortcut truncates)
export const BRANCH_MIN = 80;  // narrower than this, the branch label goes away instead of truncating further
export const MACHINE_MIN = 40; // the machine label (icon + a few letters) kept when boxes compete for room

// Which boxes stay, most important first: the grant, then providers left to right, System last.
const RANK = { grant: 0, provider: 1, system: 2 };
const rank = (b) => RANK[b?.kind] ?? RANK.provider;

/**
 * @param {{width?: number, hint?: number, agents?: number, machine?: number, branch?: number | null,
 *          boxes?: {id: string, kind?: string, w?: number}[]}} m  natural widths, undefined while not measured;
 *        branch null = there is no branch
 * @returns {{boxes: string[], machine: number | null, branch: number | null}}  ids of the boxes to draw (in their
 *        order), and the max width of the machine and branch labels (null: no limit; branch 0: hide it)
 */
export function fit(m) {
  const boxes = Array.isArray(m?.boxes) ? m.boxes.filter((b) => b && b.id != null) : [];
  const known = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0;
  // Before the first measurement: no boxes, so nothing can push the hint off the edge.
  if (!known(m?.width) || !known(m?.hint) || !known(m?.agents) || !known(m?.machine)) return { boxes: [], machine: null, branch: null };
  const inner = m.width - 2 * PAD;
  const hint = Math.min(m.hint, HINT_MAX);
  const agents = m.agents, machine = m.machine, branch = known(m.branch) ? m.branch : null;
  const leftMin = agents + GAP + Math.min(machine, MACHINE_MIN);

  // Boxes: the most important first, each one taken if it still fits (a smaller one fills a gap a bigger one left).
  const budget = inner - hint - GAP - leftMin - GAP;
  const order = boxes.map((b, i) => ({ b, i })).sort((x, y) => rank(x.b) - rank(y.b) || x.i - y.i);
  const taken = new Set();
  let used = 0;
  for (const { b } of order) {
    if (!known(b.w)) continue;
    const need = b.w + (taken.size ? BOX_GAP : 0);
    if (used + need <= budget) { taken.add(b.id); used += need; }
  }

  // Left labels: what is left once the boxes and the hint are placed. The branch gives way first, then the machine;
  // the agents count never shrinks.
  const left = inner - hint - GAP - (taken.size ? used + GAP : 0);
  let machineMax = null, branchMax = null;
  const withoutBranch = agents + GAP + machine;
  if (branch != null) {
    const room = left - withoutBranch - GAP;
    if (room >= branch) branchMax = null;
    else if (room >= BRANCH_MIN) branchMax = Math.floor(room);
    else branchMax = 0;
  }
  if ((branch == null || branchMax === 0) && left < withoutBranch) machineMax = Math.max(0, Math.floor(left - agents - GAP));
  return { boxes: boxes.filter((b) => taken.has(b.id)).map((b) => b.id), machine: machineMax, branch: branchMax };
}
