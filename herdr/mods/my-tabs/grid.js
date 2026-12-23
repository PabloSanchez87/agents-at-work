// Module of my-tabs: builds the "Watch agents" window. The bars of each cell and the list are
// drawn by the my-watch mod, but the builder lives here: the shortcut and the palette send
// "my-tabs.watch" and a mod command only reaches a copy that is visible (my-watch is not
// until the window opens).
import { openOverlay, setShared, terminals, focused } from "herdr";

// Watch mode (mod my-watch): a floating window with the live agents under the focused agent
// (children, grandchildren and further down). Up to VMAX, all in a grid; with more, a list with
// one row per agent and the grid only with the blocked ones (or, if there are none, the VMAX most
// urgent). The bars and the list are drawn by my-watch; its Refresh button sends
// "my-tabs.watch-refresh" (a mod cannot import another mod's files).
const VKEY = "my-watch";
export const VMAX = 6;
const BAR = 30, HEADER = 32, LIST_W = 500;

// Urgency: what asks the user for something first. Same order in my-watch/main.js (the list).
const RANK = { blocked: 0, done: 1, working: 2, idle: 3 };
const rank = (t) => RANK[t.status] ?? 4;
// Most urgent first; at equal urgency, the newest first.
export function urgent(list) {
  return [...list].sort((a, b) => rank(a) - rank(b) || (b.created_ms ?? 0) - (a.created_ms ?? 0));
}

// Live descendants of `parent` with their depth (1 = child, 2 = grandchild…).
function descendants(parent, live) {
  const depth = {}, out = [];
  let frontier = new Set([parent]);
  for (let d = 1; frontier.size && d <= 16; d++) {
    const next = live.filter((t) => frontier.has(t.parent) && t.address !== parent && !(t.address in depth));
    for (const t of next) { depth[t.address] = d; out.push(t); }
    frontier = new Set(next.map((t) => t.address));
  }
  return { out, depth };
}

// What to show. Without descendants, all live agents.
// Returns { parent, children, total, grid, gridWhat, list, depth } (addresses).
export function pick(parent, all = terminals()) {
  const live = all.filter((t) => t.state === "live");
  const { out: kids, depth } = parent ? descendants(parent, live) : { out: [], depth: {} };
  const children = kids.length > 0;
  const ranked = urgent(children ? kids : live.filter((t) => t.status || t.agent || t.report));
  const big = ranked.length > VMAX;
  const blocked = ranked.filter((t) => t.status === "blocked");
  const onlyBlocked = big && blocked.length > 0;
  const grid = (onlyBlocked ? blocked : ranked).slice(0, VMAX);
  const addr = (t) => t.address;
  return {
    parent, children, total: ranked.length,
    grid: grid.map(addr), gridWhat: big ? (onlyBlocked ? "blocked" : "urgent") : "all",
    list: big ? ranked.map(addr) : [], depth: children ? depth : {},
  };
}

// 1 → 1×1; 2 → 2×1; 3-4 → 2×2; 5-6 → 3×2.
export function shape(n) {
  if (n <= 1) return [1, 1];
  if (n === 2) return [2, 1];
  if (n <= 4) return [2, 2];
  return [3, 2];
}

// compact: with a list beside it the cells are narrow and their buttons have no text.
const cell = (address, compact) => ({
  type: "column",
  border: { width: 1, color: "border" },
  children: [
    { type: "block", size: { px: BAR }, content: { mod: VKEY, props: { terminal: address, compact } } },
    { type: "block", content: { terminal: address } },
  ],
});
const empty = () => ({ type: "block", content: { mod: VKEY, props: { empty: true } } });

function gridOf(addresses, compact) {
  if (!addresses.length) return empty();
  const [cols, rows] = shape(addresses.length);
  const grid = [];
  for (let r = 0; r < rows; r++) {
    const row = [];
    for (let c = 0; c < cols; c++) {
      const a = addresses[r * cols + c];
      row.push(a ? cell(a, compact) : empty());
    }
    grid.push({ type: "row", children: row });
  }
  return { type: "column", children: grid };
}

export function buildLayout(sel) {
  const header = { type: "block", size: { px: HEADER }, content: { mod: VKEY, props: {
    header: true, parent: sel.parent, shown: sel.grid.length, total: sel.total, children: sel.children, gridWhat: sel.gridWhat,
  } } };
  /** @type {any} */ let body = gridOf(sel.grid, sel.list.length > 0);
  if (sel.list.length) {
    const list = { type: "block", size: { px: LIST_W }, content: { mod: VKEY, props: { list: sel.list, depth: sel.depth, grid: sel.grid } } };
    body = { type: "row", children: [body, list] };
  }
  return { type: "column", children: [header, body] };
}

// Opens (or replaces: same key) the window. Without an argument, shows what hangs from the focused
// agent; with null, all live agents.
export function openWatch(parent) {
  if (parent === undefined) parent = focused()?.terminal ?? null;
  const sel = pick(parent);
  setShared("my-watch.parent", parent);
  return openOverlay({ kind: "window", key: VKEY, width: sel.list.length ? 1600 : 1400, height: 860, layout: buildLayout(sel) });
}
