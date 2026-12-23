// my-spaces pins: spaces kept first in their machine's section, even after they are closed; and which machines
// have a space that needs you, and each machine's mark on the rail. Pure logic (no herdr import), tested with node (pins.test.mjs). Stored in
// localStorage "my-spaces.pinned", in pin order.

/** @typedef {{name:string, named:boolean, folder:string, machine:string|null, color:string}} Pin */

// A folder on a machine, the same however it is written: "\" or "/", a trailing "/", and the case of
// a Windows path (C:\Dev\Repo and c:/dev/repo/ are one place).
export function folderKey(folder, machine) {
  let p = String(folder ?? "").replace(/\\/g, "/");
  if (p.length > 1) p = p.replace(/\/+$/, "") || "/";
  if (/^[A-Za-z]:/.test(p) || p.startsWith("//")) {
    p = p.toLowerCase();
    if (/^[a-z]:$/.test(p)) p += "/";
  }
  return `${machine ?? ""}|${p}`;
}

const keyOf = (x) => folderKey(x.folder, x.machine ?? null);

// Where a space really works, which is what a pin keeps and matches: its git repo's top folder, else its first
// terminal's current folder, else its `folder` (SpaceInfo.folder is only where NEW terminals start: the home
// folder for a space made with "+", whatever its terminal does).
export function workFolder(folder, cwd, top) {
  return top || cwd || folder || "";
}

// A home folder ("" too, the machine's home for space.new): a space working there is not pinnable, since one
// pin there would stand for every space at home.
export function isHome(path) {
  const p = String(path ?? "").replace(/\\/g, "/").replace(/(.)\/+$/, "$1");
  return !p || p === "~" || /^\/home\/[^/]+$|^\/root$|^\/Users\/[^/]+$|^[A-Za-z]:\/Users\/[^/]+$/.test(p);
}

// Whether a "+" for `machine` (null: this computer; undefined: the focused space's) would start the new space in this
// computer's home: space.new starts in the focused terminal's folder when that terminal is on the target machine,
// else in that machine's home (reference/herdr-app/AGENTS.md), and herdr has no setting for another start folder.
// focus is focused(), spaces is spaces(). Then my-spaces uses ~/.config/my-herdr/start-folder, if it names one.
export function landsHome(machine, focus, spaces) {
  const sp = focus ? (spaces ?? []).find((s) => s.id === focus.space) : null;
  const target = machine === undefined ? (sp?.machine ?? null) : (machine || null);
  if (target) return false;
  return !(focus?.terminal && sp && !sp.machine);
}

// This computer's start folder for new spaces that would start at home (landsHome): the first line of
// ~/.config/my-herdr/start-folder ($XDG_CONFIG_HOME instead of ~/.config when set; one per machine, not in the
// repo; e.g. D:\Dev-Folder on native Windows, /mnt/d/Dev-Folder in WSL), only if it is a folder. Read by sh: Git Bash's or the distro's $HOME.
// Strips a BOM, CRs and blanks around the line (a file written from PowerShell or Notepad).
export const START_FOLDER_SH = 'f="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/start-folder"; [ -f "$f" ] || exit 0; ' +
  String.raw`d=$(tr -d "\r" < "$f" | sed -n "1s/^\xef\xbb\xbf//; /[^[:space:]]/{s/^[[:space:]]*//;s/[[:space:]]*\$//;p;q;}"); ` +
  String.raw`[ -n "$d" ] && [ -d "$d" ] && printf %s "$d"`;

// Per pin, the id of the first open space (in the given order) in its folder, else null.
// A space answers for one pin only.
export function openPinned(pins, spaces) {
  const used = new Set();
  return pins.map((pin) => {
    const key = keyOf(pin);
    const s = spaces.find((s) => !used.has(s.id) && keyOf(s) === key);
    if (!s) return null;
    used.add(s.id);
    return s.id;
  });
}

// Pin a space (at the end), or unpin it when its folder is already pinned.
export function togglePin(pins, space, color) {
  const key = keyOf(space);
  if (pins.some((p) => keyOf(p) === key)) return pins.filter((p) => keyOf(p) !== key);
  return [...pins, { name: space.name, named: !!space.named, folder: space.folder, machine: space.machine ?? null, color }];
}

export function movePin(pins, from, to) {
  if (from === to || from < 0 || to < 0 || from >= pins.length || to >= pins.length) return pins;
  const out = [...pins];
  out.splice(to, 0, out.splice(from, 1)[0]);
  return out;
}

// Open pins take their space's current name and color. The same array when nothing changed.
export function refreshPins(pins, spaces, colors) {
  const ids = openPinned(pins, spaces);
  let changed = false;
  const out = pins.map((pin, i) => {
    const s = ids[i] && spaces.find((s) => s.id === ids[i]);
    if (!s) return pin;
    const color = colors[s.id] ?? pin.color;
    if (s.name === pin.name && !!s.named === pin.named && color === pin.color) return pin;
    changed = true;
    return { ...pin, name: s.name, named: !!s.named, color };
  });
  return changed ? out : pins;
}

// The color for a space coming back: its own (`preferred`) unless that would repeat a color that a less used
// one avoids; then the least used of the palette (herdr's rule for a new space: the first one wins a tie).
// `used`: the colors of the other open spaces. With more spaces than colors, repeats are unavoidable.
export function pickColor(preferred, used, palette) {
  const uses = (c) => used.filter((v) => v === c).length;
  const least = palette.reduce((best, c) => (uses(c) < uses(best) ? c : best));
  return preferred && uses(preferred) <= uses(least) ? preferred : least;
}

// What localStorage holds, every field checked (a pin without a color must not break drawing), or [] when it
// is missing or not a list.
export function parsePins(text) {
  let v;
  try { v = JSON.parse(text ?? "[]"); } catch { return []; }
  if (!Array.isArray(v)) return [];
  return v.filter((p) => p && typeof p.folder === "string" && typeof p.name === "string").map((p) => ({
    name: p.name,
    named: !!p.named,
    folder: p.folder,
    machine: typeof p.machine === "string" && p.machine ? p.machine : null,
    color: typeof p.color === "string" && p.color ? p.color : "ansi6",
  }));
}

// The list's blocks (a space and its worktrees, `b[0].w` the space) with the pinned ones marked (`zone` on
// every row, `pin` on the space's own) and this computer's pinned blocks first, in pin order. A pinned space of
// another machine keeps its place: herdr keeps each machine's spaces together (space.move stays inside the
// machine's block), and other screens share that machine's order with their own pins, so moving it would
// never settle. `ids`: openPinned()'s answer. Returns the rows in order and { space id: pin index }.
export function pinFirst(blocks, ids) {
  const rest = [...blocks];
  const first = [];
  const pinOf = {};
  ids.forEach((id, n) => {
    const at = id ? rest.findIndex((b) => b[0].w.id === id) : -1;
    if (at < 0) return;
    pinOf[id] = n;
    const marked = rest[at].map((r, k) => ({ ...r, zone: n, pin: k ? null : n }));
    if (rest[at][0].w.machine) rest[at] = marked;
    else { rest.splice(at, 1); first.push(marked); }
  });
  return { rows: [...first.flat(), ...rest.flat()], pinOf };
}

// One machine's section of the list (machine: null for this computer), top to bottom: its pins in pin order (an
// open one is its rows, the space and its worktrees, marked by pinFirst(); a closed one { closed: pin index }),
// then { line: true } when both pins and other rows are there, then its other rows. `rows` is the whole list.
/** @returns {{ row?: any, closed?: number, line?: boolean }[]} */
export function sectionItems(rows, pins, machine) {
  const m = machine ?? null;
  const out = [];
  pins.forEach((pin, n) => {
    if ((pin.machine ?? null) !== m) return;
    const open = rows.filter((r) => r.zone === n);
    if (open.length) open.forEach((row) => out.push({ row }));
    else out.push({ closed: n });
  });
  const rest = rows.filter((r) => r.zone == null && (r.w.machine ?? null) === m);
  if (out.length && rest.length) out.push({ line: true });
  rest.forEach((row) => out.push({ row }));
  return out;
}

// Whether a pin can be dropped on another: only among one machine's pins (each section orders its own).
export function sameMachinePins(pins, from, to) {
  return from !== null && to !== null && !!pins[from] && !!pins[to] && (pins[from].machine ?? null) === (pins[to].machine ?? null);
}

// The machines worth a "needs you" pill above the list: those with a space waiting for you (status "blocked")
// that is out of sight, that is, on a machine other than the active space's, or on a folded one. In list order
// (this computer first), each with its waiting spaces' ids. `folded`: a Set of machine names (null: this computer).
export function waitingMachines(spaces, folded) {
  const active = spaces.find((s) => s.active);
  const here = active ? (active.machine ?? null) : undefined;
  const by = new Map();
  for (const s of spaces) {
    if (s.status !== "blocked") continue;
    const m = s.machine ?? null;
    if (m === here && !folded.has(m)) continue;
    if (!by.has(m)) by.set(m, []);
    by.get(m).push(s.id);
  }
  return [...by].map(([machine, ids]) => ({ machine, ids })).sort((a, b) => (a.machine === null ? -1 : b.machine === null ? 1 : a.machine < b.machine ? -1 : a.machine > b.machine ? 1 : 0));
}

// Each linked machine's mark on the rail, unique among `names` (compared without case): its first two letters;
// where two marks match, the first letter and the last (srv1, srv2 → s1, s2); still equal, more of the name.
// Returns { name: mark }.
export function railMarks(names) {
  const options = (name) => {
    const c = [...name];
    const all = [c.slice(0, 2).join(""), c[0] + c.at(-1)];
    for (let k = 3; k <= c.length; k++) all.push(c.slice(0, k).join(""));
    return [...new Set(all.filter(Boolean))];
  };
  const list = [...new Set(names)].map((name) => ({ name, opts: options(name), at: 0 }));
  for (let moved = true; moved;) {
    moved = false;
    const seen = new Map();
    for (const x of list) {
      const key = x.opts[x.at].toLowerCase();
      seen.set(key, [...(seen.get(key) ?? []), x]);
    }
    for (const group of seen.values()) {
      if (group.length < 2) continue;
      for (const x of group) if (x.at < x.opts.length - 1) { x.at++; moved = true; }
    }
  }
  return Object.fromEntries(list.map((x) => [x.name, x.opts[x.at]]));
}
