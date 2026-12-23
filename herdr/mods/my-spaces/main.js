// my-spaces: copy of Herdr 0.1.20's `spaces` list (mods/spaces/main.js) for the `my` layout.
// Changes (only in row()): the box is tinted with the space's color (right click → color), stronger when
// it is selected; a notice when an agent is waiting for you ("needs you") or finished without you looking
// ("done"); and a second line with the path, the branch, ↑↓, its ports and how many tabs and agents it has.
// Also pinned spaces (pins.js): they come first inside their machine (this computer's first in herdr's order too),
// and survive being closed as a thin row that opens them again (folder, name, color); a star pins and unpins.
// Machine sections (sections.js): with more than one machine each one is a section under a band
// (its name, this computer's as Agents names it, "● n" needing you), and the title row carries a pill per machine
// with a space that needs you out of sight; one machine keeps the flat list.
// And "⇄ N" on the second line when its agents have peer links (peers.js, a copy of my-agents/peers.js).
// The rest (order, worktrees, machines, dragging) is the original, touched on lines marked my-herdr: compare
// it when updating herdr.
// With the layout prop `part: "sound"` this copy is only the sound-mode row (sound.js), not the list.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, ScrollHandle } from "gpui-base";
import { spaces, machines, panes, terminals, focused, run, openOverlay, exec, hc, theme, shared, setShared, watchFolder, window, layout, props, notify } from "herdr";
import { initSound, soundRow } from "./sound.js";
import { watchPeers, peerLinks, linksOf, peerName, nowMinutes } from "./peers.js";
import { folderKey, openPinned, togglePin, movePin, refreshPins, parsePins, pinFirst, workFolder, isHome, pickColor, landsHome, sameMachinePins, railMarks, START_FOLDER_SH } from "./pins.js";
import { loadOwnMachine, band, machineTitle, railMark, sectionBody, waitPills, waitingCount } from "./sections.js";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The sidebar's rail goes by its width, not a flag: dragging its edge narrows it too.
// my-herdr: git without network or fsmonitor: this runs in every space's folder, and looking at one starts no other program.
// Command-line -c options override the repo's config.
const NO_NETWORK = ["--no-optional-locks", "-c", "core.fsmonitor=false", ...["", ".file", ".ssh", ".git", ".http", ".https", ".ext"]
  .flatMap((p) => ["-c", `protocol${p}.allow=never`])];

const narrow = () => (find(layout(), "sidebar")?.size?.px ?? Infinity) < 160;

// Where a space is now: its first terminal's live folder, else where it was made.
// `ps`: panes(), read once by the caller (each read copies every pane).
function place(s, ps) {
  const tabs = new Set((s.tabs ?? []).map((c) => c.id));
  return ps.find((p) => tabs.has(p.tab) && p.cwd)?.cwd || s.folder;
}
const rowHeight = ({ tree }) => (tree ? 28 : 30);
const RAIL_CELL = 32;
// A space's name and its git tail never shrink below this, so a short one ("api")
// stays readable instead of turning into an ellipsis next to a long branch.
const SIDE_MIN = 48;
const railCell = (el) => h_flex().flex_none().justify_center().child(el);
const where = (s, ps) => JSON.stringify([s.machine ?? null, place(s, ps)]);
const base = (path) => path.replace(/\/+$/, "").split("/").pop();
// A repo's name from its git folder: the folder holding .git, a bare repo's own
// name, or the folder holding a hidden bare repo (<project>/.bare).
const repoName = (common) => {
  if (common.endsWith("/.git")) return base(common.slice(0, -5));
  const own = base(common);
  return own === ".bare" ? base(common.slice(0, -own.length - 1)) : own.replace(/\.git$/, "");
};
// Changes made outside Herdr (an editor's save, a commit in another app): looked
// for this often, in repos the list shows, while the window is in front.
const FALLBACK = 60000;
// Places looked at together (two git runs each). All at once, a few hundred spaces
// run out of the app's open files (256 when started from the Dock on macOS) or
// past a machine core's 16 running execs, and those spaces wait for FALLBACK.
const AT_ONCE = 6;

// Both runs, finished: a place isn't done while one of its runs still holds a slot.
async function both(a, b) {
  const done = await Promise.allSettled([a, b]);
  const failed = done.find((d) => d.status === "rejected");
  if (failed) throw failed.reason;
  return done.map((d) => /** @type {PromiseFulfilledResult<any>} */ (d).value);
}

// What a stored color name looks like on an avatar (the same in every mod
// that draws space avatars): one strong color per hue, light and dark alike.
const MARK = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };

// Keep the whole leading emoji in the avatar (same rule in spaces and picker).
// Newer pictographs such as 🖥 may be drawn as emoji without VS16. A trailing
// selector, modifier or joiner can signal that we matched only part of a glyph.
const EMOJI = /^(?:[#*0-9]\uFE0F?\u20E3|\p{Regional_Indicator}{2}|(?:\p{Emoji_Presentation}|(?=[\u{1F000}-\u{1FFFF}])\p{Extended_Pictographic}|\p{Extended_Pictographic}(?=\uFE0F)|\p{Emoji_Modifier_Base}(?=\p{Emoji_Modifier}))\uFE0F?[\p{Emoji_Modifier}\u{E0020}-\u{E007F}]*(?:\u200D\p{Extended_Pictographic}\uFE0F?\p{Emoji_Modifier}?)*)(?![\p{Grapheme_Extend}\p{Emoji_Modifier}\u200D])/u;
function spaceAvatar(name) {
  return EMOJI.exec(name)?.[0] ?? ([...name][0]?.toUpperCase() ?? "?");
}
const fillOf = (color, t) => (typeof color !== "string" ? MARK.ansi6 : color.startsWith("#") ? color : (MARK[color] ?? t[color]));
// my-herdr: the same order is pushed again at most this many times while herdr does not reach it.
const ORDER_TRIES = 5;
// A pinned space that is closed waits this long to show up after space.new; then it tells and gives up.
const REOPEN_WAIT = 10000;
// The colors a space can take: herdr's six theme colors first, in its order (its spaces and picker mods give a
// new space the least used, so the first six spaces get the same as there), then three of our own as #rrggbb
// (space.colors takes those too): yellow, red, slate.
const PALETTE = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1", "#d4a72c", "#d65151", "#8a94a6"];
// my-herdr: the gap above each box of the list (none above a worktree's, so it hangs from its repo's).
const ROW_GAP = 3;
// ...and is remembered this long, so a space that shows up late (a machine slow to wake) still gets its color.
const REOPEN_KEEP = 60000;

// A space speaks up only when something in it needs you.
export function glyph(status) {
  return status === "blocked" || status === "done" ? "●" : "·";
}

export function tone(t, status) {
  return t[status] ?? t.unknown;
}

// Short path for the second line: ~ for the home folder and, if it is long, only the last two parts.
export function shortPath(path) {
  if (!path) return "";
  let p = path.replace(/\\/g, "/").replace(/\/+$/, "");
  p = p.replace(/^\/home\/[^/]+(?=\/|$)/, "~").replace(/^\/root(?=\/|$)/, "~").replace(/^[A-Za-z]:\/Users\/[^/]+(?=\/|$)/, "~");
  const parts = p.split("/");
  return parts.length > 3 ? `${parts[0] === "~" ? "~/" : ""}…/${parts.slice(-2).join("/")}` : p;
}

// A 6-digit color with transparency (palette ones are; one that already has alpha is left alone).
export function withAlpha(hex, aa) {
  return /^#[0-9a-fA-F]{6}$/.test(hex ?? "") ? hex + aa : hex;
}

// A space's notice: only when something is waiting for you.
export function notice(status) {
  return status === "blocked" ? "needs you" : status === "done" ? "done" : null;
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// A space's ports (shared "my-services", published by my-tabs/services.js). The criterion of what is shown
// lives there (field `visible`), the same one the Services panel uses. A port with two processes (IPv4 and
// IPv6) shows once.
export function portsOf(items, spaceId) {
  return [...new Set((items ?? []).filter((r) => r.space === spaceId && (r.visible ?? (r.docker || r.pid))).map((r) => r.port))];
}
export function portsChip(ps) {
  if (!ps.length) return "";
  return "⇄ " + ps.slice(0, 3).map((p) => `:${p}`).join(" ") + (ps.length > 3 ? ` +${ps.length - 3}` : "");
}

export default class Spaces extends View {
  init(_props, cx) {
    this.part = props()?.part ?? null;
    if (this.part === "sound") { initSound(this, cx, narrow); return; }
    this.git = {}; // where() -> { name, branch, ahead, behind, repo, linked }, null: not a repo
    this.checked = {}; // where() -> when it was last looked at
    this.unsure = new Set(); // where()s git couldn't answer for (a machine away)
    this.pending = new Set(); // where()s to look at next
    this.busy = {}; // pane -> an agent working or a program in front of its shell
    this.ready = {}; // machine -> its layout was readable at the last look
    this.at = {}; // space -> its where() at the last look
    this.watching = new Map(); // local repos' pending folder watches
    // Spaces made while this runs wait (at most a moment) for their git, so a
    // worktree appears under its repo instead of jumping there.
    this.shown = new Set(spaces().map((s) => s.id));
    this.born = {};
    this.pressed = null;
    this.over = null;
    this.scroll = ScrollHandle.new(); // the list's position: the active space is brought into view through it
    this.activeAt = -1; // the active space's place among the list's children (headers and rows), -1 when not drawn
    this.machines = [];
    // my-herdr: peer links' core id and thresholds, outside render; the machines are this.machines (refreshMachines).
    this.peerCtx = null;   // {own, machines, th}: watchPeers fills it
    watchPeers(this, cx, { machines: false });
    try {
      this.reconnecting = JSON.parse(localStorage.getItem("machines.reconnecting") ?? "{}");
      if (!this.reconnecting || typeof this.reconnecting !== "object" || Array.isArray(this.reconnecting)) this.reconnecting = {};
      for (const state of Object.values(this.reconnecting)) state.busy = false;
    } catch { this.reconnecting = {}; }
    try { this.folded = new Set(JSON.parse(localStorage.getItem("machines.folded") ?? "[]")); } catch { this.folded = new Set(); }
    this.pins = parsePins(localStorage.getItem("my-spaces.pinned"));
    this.pinsJson = JSON.stringify(this.pins);
    localStorage.removeItem("my-spaces.pinned-folded"); // the old "Pinned" zone's fold
    loadOwnMachine(this, cx); // this computer's name for its band
    this.pinKeys = new Set(); // folderKey()s of the pins (set by ordered())
    this.pinOf = {}; // open pinned space id -> its pin's index (set by ordered())
    this.reopening = new Map(); // folderKey() -> { color, name, at, before, warned }: closed pins being opened again
    this.starDown = null; // the star a press started on (only that star acts on the release)
    this.hoverId = null; // the row under the pointer (its star shows)
    this.colorFor = null; // the space whose color swatches are open
    this.colorShut = null; // { id, at }: swatches just closed by a press outside (the avatar's own press reopens nothing)
    this.colorFocus = cx.focus_handle(); // the swatches hold the keyboard while open, for Esc
    this.refreshMachines(cx);
    cx.timer.every(15000, cx => this.refreshMachines(cx));
    // Refresh only when the refs could have changed (see `due`).
    cx.timer.every(250, (cx) => this.checkNew(cx));
  }

  checkNew(cx) {
    const now = Date.now();
    const sp = spaces();
    for (const s of sp) if (!this.shown.has(s.id)) this.born[s.id] ??= now;
    const due = this.due(now, sp, panes());
    if (due.size) this.refreshGit(due, cx);
    const late = [...this.reopening.values()].some((r) => !r.warned && now - r.at > REOPEN_WAIT);
    if (sp.some((s) => !this.shown.has(s.id)) || this.orderingDue(now) || late) cx.notify();
  }

  // Pins are written only when they change (never on every render).
  savePins(pins) {
    const json = JSON.stringify(pins);
    this.pins = pins;
    if (json === this.pinsJson) return;
    this.pinsJson = json;
    localStorage.setItem("my-spaces.pinned", json);
  }

  // `pin:<n>` (a closed pin's row) or an open pinned space's id → its pin's index, else null.
  pinIndexOf(key) {
    if (typeof key === "string" && key.startsWith("pin:")) return Number(key.slice(4));
    return this.pinOf[key] ?? null;
  }

  // Select a pinned space, or create it again (folder, name, machine) when it is closed; render() gives it its
  // color when it shows up. A second click on the same pin while it is on its way does nothing.
  reopen(n) {
    const pin = this.pins[n];
    if (!pin) return;
    const sp = spaces();
    const id = openPinned(this.pins, this.located(sp))[n];
    if (id) { run("space.select", { id }); return; }
    const key = folderKey(pin.folder, pin.machine);
    const pending = this.reopening.get(key);
    if (pending && !pending.warned && Date.now() - pending.at <= REOPEN_WAIT) return;
    this.reopening.set(key, { color: pin.color, name: pin.name, at: Date.now(), before: new Set(sp.map((s) => s.id)), warned: false });
    try {
      // machine "" is this computer; left out, space.new would use the focused space's machine.
      run("space.new", { folder: pin.folder, machine: pin.machine ?? "", ...(pin.named ? { name: pin.name } : {}), focus: true });
    } catch {
      this.reopening.delete(key);
      notify({ title: `Could not reopen ${pin.name}`, level: "error" });
    }
  }

  // "+" for a new space on `machine` (null: this computer; undefined: the focused space's, as space.new with no
  // machine). One that would start at home here starts in the start folder instead, if there is one.
  newSpace(machine) {
    if (!landsHome(machine, focused(), spaces())) { run("space.new", machine === undefined ? {} : { machine: machine ?? "" }); return; }
    exec("sh", ["-c", START_FOLDER_SH]).catch(() => null).then((r) => {
      const folder = r?.code === 0 ? r.stdout : "";
      run("space.new", { machine: "", ...(folder ? { folder } : {}) });
    });
  }

  togglePinOf(w) {
    const colors = shared("space.colors") ?? {};
    this.savePins(togglePin(this.pins, this.located([w])[0], colors[w.id] ?? "ansi6"));
  }

  // Spaces as pins see them: `folder` is where each one really works (workFolder(): its repo's top, else its
  // first terminal's folder; SpaceInfo.folder is only where new terminals start), `home` whether that is home.
  located(sp = spaces(), ps = panes()) {
    return sp.map((s) => {
      const cwd = place(s, ps);
      return { ...s, folder: workFolder(s.folder, cwd, this.git[where(s, ps)]?.top), home: isHome(cwd) };
    });
  }

  // The star that pins and unpins. Its press never reaches the row (no select, no drag).
  star(pinned, color, t, id, toggle) {
    return div().id(id).flex_none().p(2).rounded(4).text_color(pinned ? color : t.dim)
      .hover((s) => s.bg(t.hover).text_color(pinned ? color : t.foreground))
      .tooltip(pinned ? "Unpin" : "Pin space")
      .on_mouse_down("left", (_e, cx) => {
        cx.stop_propagation();
        this.starDown = id;
      })
      // Only a press that started here: a drag dropped on a star is the row's drop, not a toggle.
      .on_mouse_up("left", (_e, cx) => {
        if (this.starDown !== id) return;
        cx.stop_propagation();
        this.starDown = null;
        this.pressed = null;
        this.over = null;
        toggle();
        cx.notify();
      })
      .child(svg("mods/my-spaces/star.svg").size(12));
  }

  // Places whose git could have changed: new ones (a new space, a cd), where a
  // command or an agent's turn just ended (a checkout, a commit, edits), those on
  // a machine that is back, and repos in view whose fallback is due.
  due(now, sp, ps) {
    // Moved there: what it knew of that place may be old.
    const at = {};
    for (const s of sp) at[s.id] = where(s, ps);
    const keys = new Set(Object.values(at).filter((k) => JSON.parse(k)[1]));
    for (const k of Object.keys(this.git)) if (!keys.has(k)) {
      delete this.git[k];
      delete this.checked[k];
      this.unsure.delete(k);
    }
    const repos = new Set(Object.values(this.git).filter(Boolean).map((g) => g.repo));
    for (const [repo, pending] of this.watching) if (!repos.has(JSON.stringify([null, repo]))) {
      this.watching.delete(repo);
      pending.cancel();
    }
    const due = new Set([...keys].filter((k) => !(k in this.git)));
    for (const [id, k] of Object.entries(at)) if (this.at[id] && this.at[id] !== k && keys.has(k)) due.add(k);
    this.at = at;
    const spaceOf = {};
    for (const s of sp) for (const t of s.tabs ?? []) spaceOf[t.id] = s;
    const busy = {};
    for (const p of ps) {
      if (!p.terminal || !spaceOf[p.tab]) continue;
      busy[p.pane] = p.status === "working" || !(p.program?.shell || p.program?.agent);
      if (this.busy[p.pane] && !busy[p.pane]) this.sameRepo(at[spaceOf[p.tab].id], keys).forEach((k) => due.add(k));
    }
    this.busy = busy;
    for (const m of machines()) {
      const ready = m.layout === "ready";
      if (ready && this.ready[m.name] === false) for (const k of keys) if (JSON.parse(k)[0] === m.name) due.add(k);
      this.ready[m.name] = ready;
    }
    if (window().active) {
      for (const k of keys) {
        const asks = this.git[k] || this.unsure.has(k);
        if (asks && !this.folded.has(JSON.parse(k)[0]) && now - (this.checked[k] ?? 0) > FALLBACK) due.add(k);
      }
    }
    return due;
  }

  // `key` and the other places in its repo (a commit there moves their ahead/behind).
  sameRepo(key, keys) {
    const repo = this.git[key]?.repo;
    return [key, ...(repo ? [...keys].filter((k) => this.git[k]?.repo === repo) : [])];
  }

  refreshMachines(cx) {
    cx.spawn(async cx => {
      try { const r = await hc(["machine", "ls", "--json"]); if (r.code === 0) this.machines = (JSON.parse(r.stdout).machines ?? []).filter((m) => !m.temporary); } catch {}
      cx.notify();
    });
  }

  rebuilt(machine) {
    return machine?.state === "unreachable" && /^a different core answers there \("[^"]+"\)$/.test(machine.why ?? "");
  }

  reconnect(machine, cx) {
    const name = machine.name;
    if (this.reconnecting[name]?.busy) return;
    const state = this.reconnecting[name] ??= { machine, removed: false };
    state.busy = true;
    state.error = null;
    localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
    cx.notify();
    cx.spawn(async cx => {
      try {
        const ask = async args => {
          const r = await hc([...args, "--json"]);
          if (r.code !== 0) {
            let error;
            try { error = JSON.parse(r.stdout || r.stderr).error?.message; } catch {}
            throw new Error(error || r.stderr || r.stdout || "Couldn't connect.");
          }
        };
        if (!state.removed) {
          await ask(["machine", "rm", name]);
          state.removed = true;
          localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
        }
        const args = ["machine", "add"];
        if (machine.via) args.push("--via", machine.target);
        else args.push(machine.target);
        args.push("--name", name);
        if (machine.session) args.push("--session", machine.session);
        if (machine.temporary) args.push("--temp");
        await ask(args);
        this.folded.delete(name);
        localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
        delete this.reconnecting[name];
      } catch (e) {
        state.error = String(e.message ?? e);
        state.busy = false;
      }
      localStorage.setItem("machines.reconnecting", JSON.stringify(this.reconnecting));
      this.refreshMachines(cx);
      cx.notify();
    });
  }

  // One look at a time, each place once however often it was asked for meanwhile.
  refreshGit(keys, cx) {
    for (const k of keys) this.pending.add(k);
    if (this.refreshing) return;
    this.refreshing = true;
    cx.spawn(async (cx) => {
      while (this.pending.size) {
        const keys = [...this.pending];
        this.pending.clear();
        let next = 0;
        await Promise.all(Array.from({ length: Math.min(AT_ONCE, keys.length) }, async () => {
          while (next < keys.length) await this.check(keys[next++], cx);
        }));
      }
      this.refreshing = false;
      cx.notify();
    });
  }

  // One place's git: branch, ahead/behind, its repo.
  async check(key, cx) {
    const [on, cwd] = JSON.parse(key);
    this.checked[key] = Date.now();
    this.unsure.delete(key);
    try {
      // Ref-only reads avoid scanning the worktree or waking its index watch.
      // Two reads: a folder name may itself contain a newline.
      const [r, common] = await both(
        exec("git", [...NO_NETWORK, "rev-parse", "--path-format=absolute", "--show-toplevel"], { cwd, on }),
        exec("git", [...NO_NETWORK, "rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd, on }),
      );
      if (r.code !== 0 || common.code !== 0) {
        // Only git's own "no" is remembered as no repo; anything else is asked again.
        if (!/not a git repository/i.test(r.code !== 0 ? r.stderr : common.stderr)) {
          this.unsure.add(key);
          this.git[key] ??= null;
        } else this.git[key] = null;
        return;
      }
      // The repo's own .git folder names it; a worktree's top differs from it.
      const top = r.stdout.replace(/\n$/, ""), repo = common.stdout.replace(/\n$/, "");
      const [branch, counts] = await both(
        exec("git", [...NO_NETWORK, "symbolic-ref", "-q", "HEAD"], { cwd, on }),
        exec("git", [...NO_NETWORK, "rev-list", "--left-right", "--count", "HEAD...@{upstream}"], { cwd, on }),
      );
      const name = repoName(repo);
      const [ahead, behind] = counts.code === 0 ? counts.stdout.trim().split(/\s+/).map(Number) : [0, 0];
      const info = { name, branch: branch.code === 0 ? branch.stdout.trim().replace(/^refs\/heads\//, "") : "(detached)", ahead, behind, repo: JSON.stringify([on, repo]), linked: repo !== `${top}/.git`, top };
      this.git[key] = info;
      if (!on) this.watch(repo, cx);
    } catch {
      // Couldn't ask (the machine is away): keep what it showed, look again later.
      this.git[key] ??= null;
      this.unsure.add(key);
    }
  }

  watch(repo, cx) {
    if (this.watching.has(repo)) return;
    const pending = watchFolder(repo);
    this.watching.set(repo, pending);
    cx.spawn(async (cx) => {
      let current = pending;
      try {
        for (;;) {
          await current;
          if (this.watching.get(repo) !== current) return;
          const mine = JSON.stringify([null, repo]);
          const keys = Object.keys(this.git).filter((k) => this.git[k]?.repo === mine);
          if (!keys.length) break;
          this.refreshGit(keys, cx);
          current = watchFolder(repo);
          this.watching.set(repo, current);
        }
      } catch {}
      if (this.watching.get(repo) === current) this.watching.delete(repo);
    });
  }

  menu(w) {
    // A popup is as tall as its items; height is only the most.
    openOverlay({ mod: "menu", kind: "popup", width: 200, height: 260, props: { tab: "space", target: { id: w.id } } });
  }

  orderingDue(now) {
    return this.ordering && now - this.ordering.at >= 1000 && this.ordering.tries < ORDER_TRIES
      && this.ordering.machines.every(name => machines().some(m => m.name === name && m.layout === "ready"));
  }

  // Spaces in order, each worktree space moved under its main checkout's.
  ordered() {
    const sp = spaces(), ps = panes();
    const ready = (w) => this.shown.has(w.id) || where(w, ps) in this.git || Date.now() - (this.born[w.id] ??= Date.now()) > 1500;
    for (const w of sp) if (!this.shown.has(w.id) && ready(w)) this.shown.add(w.id);
    const list = sp.map((w, i) => ({ w, i, g: this.git[where(w, ps)] ?? null }));
    const mains = new Set(list.filter((r) => r.g && !r.g.linked).map((r) => r.g.repo));
    const nested = (r) => r.g?.linked && mains.has(r.g.repo);
    const out = [];
    const placed = new Set(); // repos whose worktrees are listed (under the first of its spaces)
    for (const r of list) {
      if (nested(r)) continue;
      out.push({ ...r, tree: null });
      if (!r.g || r.g.linked || placed.has(r.g.repo)) continue;
      placed.add(r.g.repo);
      const kids = list.filter((k) => nested(k) && k.g.repo === r.g.repo);
      kids.forEach((k, n) => out.push({ ...k, tree: n === kids.length - 1 ? "└─" : "├─", parent: r.w.id }));
    }
    // my-herdr: this computer's open pinned spaces first, in pin order, each with its worktrees (`zone`: its
    // pin's index; `pin` only on the space itself); the sync below makes herdr's real order match. Another
    // machine's pinned spaces are drawn first in its section but keep their real place (pinFirst() says why).
    const blocks = [];
    for (const r of out) {
      if (r.tree && blocks.length) blocks.at(-1).push(r);
      else blocks.push([r]);
    }
    this.pinKeys = new Set(this.pins.map((p) => folderKey(p.folder, p.machine)));
    const pinned = pinFirst(blocks, openPinned(this.pins, this.located(sp, ps)));
    this.pinOf = pinned.pinOf;
    out.splice(0, out.length, ...pinned.rows);
    // Simulate the batch so later indexes include earlier moves. An attempted
    // write can lose a sync conflict: allow the echo to settle before retrying.
    const order = sp.map(w => w.id);
    const target = out.map(r => r.w.id);
    const key = JSON.stringify([order, target, machines()]);
    if (order.every((id, i) => id === target[i])) {
      this.ordering = null;
    } else if (this.ordering?.key !== key || this.orderingDue(Date.now())) {
      const moved = new Set();
      // my-herdr: tries, so an order herdr never reaches stops being pushed (see orderingDue()).
      this.ordering = { key, at: Date.now(), machines: [], tries: this.ordering?.key === key ? this.ordering.tries + 1 : 1 };
      for (let i = 0; i < out.length; i++) {
        const from = order.indexOf(out[i].w.id);
        if (from === i) continue;
        run("space.move", { id: out[i].w.id, index: i + 1 });
        moved.add(out[i].w.machine ?? null);
        order.splice(i, 0, order.splice(from, 1)[0]);
      }
      this.ordering.machines = [...moved];
    }
    this.shownRows = out.filter(r => this.shown.has(r.w.id));   // render() reuses them to publish the tree
    return this.shownRows;
  }

  // The rows, under a header per machine once one isn't this computer.
  grouped(t, collapsed) {
    const all = this.ordered();
    const draw = (r) => (collapsed ? this.compact(r, t) : this.row(r, t));
    // Where the active space's row lands among the children this returns: the list scrolls by its direct
    // children, and machine headers, login notes and loading rows count too.
    this.activeAt = -1;
    return this.machineGroups(all, t, collapsed, draw);
  }

  // A closed pin: a thin row with its color, initial and name. Click: open it again. Drag: reorder the pins.
  pinRow(pin, n, t) {
    const key = `pin:${n}`;
    const fill = fillOf(pin.color, t);
    const machine = pin.machine ? this.machines.find((m) => m.name === pin.machine) : null;
    // Until `hc machine ls` answers, nothing is dimmed.
    const away = pin.machine && this.machines.length && machine?.state !== "connected" ? (machine?.state ?? "asleep").replace(/_/g, " ") : null;
    const from = this.pinIndexOf(this.pressed);
    return h_flex().id(`pinned-${n}`).relative().mt(ROW_GAP).h(22).flex_none().pl(12).pr(8).gap(8).items_center().rounded(6)
      .cursor_pointer().hover((s) => s.bg(t.hover))
      .when(Boolean(away), (el) => el.opacity(0.6).tooltip(`${pin.machine} · ${away}`))
      .when(this.pressed === key && this.over !== key, (el) => el.opacity(0.5))
      .when(this.pressed !== null && this.over === key && this.pressed !== key, (el) => el.child(
        div().absolute().left(0).right(0).h(2).bg(t.accent)
          .when(from < n, (line) => line.bottom(0))
          .when(from > n, (line) => line.top(0)),
      ))
      .on_mouse_down("left", () => {
        this.pressed = key;
        this.over = key;
      })
      .on_mouse_move((_e, cx) => {
        const over = sameMachinePins(this.pins, this.pinIndexOf(this.pressed), n) ? key : null; // my-herdr: among its machine's pins
        if (this.pressed !== null && this.over !== over) {
          this.over = over;
          cx.notify();
        }
      })
      .on_mouse_up("left", (_e, cx) => {
        const pressed = this.pressed, over = this.over, fromPin = this.pinIndexOf(pressed);
        this.pressed = null;
        this.over = null;
        if (pressed === key) this.reopen(n);
        else if (over === key && fromPin !== null) this.savePins(movePin(this.pins, fromPin, n));
        cx.notify();
      })
      .child(h_flex().size(14).flex_none().rounded(4).bg(fill).items_center().justify_center()
        .text_size(9).font_bold().text_color("#ffffff").child(spaceAvatar(pin.name)))
      .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.dim).child(pin.name))
      .child(this.star(true, fill, t, `pinned-star-${n}`, () => this.savePins(this.pins.filter((_p, k) => k !== n))));
  }

  // The palette's six colors under a row's first line: a click sets the space's color (a pinned space's pin
  // follows it through refreshPins). Esc or a press elsewhere closes it.
  swatches(w, current, t) {
    const close = (cx) => { this.colorFor = null; cx.notify(); };
    return h_flex().id(`space-colors-${w.id}`).track_focus(this.colorFocus).pl(27).pt(4).gap(5).items_center().flex_wrap()
      .on_key_down((e, cx) => { if (e.key === "escape") close(cx); })
      .on_mouse_down_out((_e, cx) => { this.colorShut = { id: w.id, at: Date.now() }; close(cx); })
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_mouse_up("left", (_e, cx) => cx.stop_propagation())
      .children(PALETTE.map((c) => div().id(`space-color-${w.id}-${c}`).size(14).flex_none().rounded(4).cursor_pointer()
        .bg(fillOf(c, t)).border_1().border_color(c === current ? t.foreground : "#00000000")
        .on_click((_e, cx) => {
          setShared("space.colors", { .../** @type {Record<string, string>} */ (shared("space.colors") ?? {}), [w.id]: c });
          close(cx);
        })));
  }

  // A closed pin on the rail: its initial on its color, dimmed.
  pinCell(pin, n, t) {
    return railCell(h_flex().id(`pinned-${n}`).w(RAIL_CELL).h(26).rounded(6).justify_center().items_center()
      .hover((s) => s.bg(t.hover)).tooltip(pin.machine ? `${pin.name} · ${pin.machine}` : pin.name)
      .on_click(() => this.reopen(n))
      .child(h_flex().size(18).rounded(5).bg(fillOf(pin.color, t)).opacity(0.6).items_center().justify_center()
        .text_size(10.5).font_bold().text_color("#ffffff").child(spaceAvatar(pin.name))));
  }

  // The original grouping (a header per machine once one isn't this computer).
  machineGroups(all, t, collapsed, draw) {
    let before = 0;
    // my-herdr: a pin's machine gets its section too (to reopen or unpin it), even when no longer linked.
    const remote = [...new Set([...all.map(r => r.w.machine).filter(Boolean), ...this.machines.map(m => m.name), ...Object.keys(this.reconnecting), ...this.pins.map(p => p.machine).filter(Boolean)])].sort();
    this.sectioned = remote.length > 0; // my-herdr: waitPills() only with sections
    const loading = m => {
      const layout = machines().find(k => k.name === m)?.layout;
      return layout === "loading" || (!layout && this.machines.some(k => k.name === m && k.state === "connected"))
        || spaces().some(s => (s.machine ?? null) === m && !this.shown.has(s.id));
    };
    const loadingRow = m => h_flex().id(`machine-loading-${m ?? "local"}`).h(28).flex_none().px(collapsed ? 0 : 8).items_center().when(collapsed, el => el.justify_center()).text_size(12).text_color(t.dim).child(collapsed ? "…" : "Loading…");
    if (!remote.length) {
      if (loading(null) && !all.length) return [loadingRow(null)];
      const body = sectionBody(this, null, all, t, collapsed, draw); // my-herdr: pins first
      this.activeAt = body.active;
      return body.items;
    }
    const machineNames = [null, ...remote];
    return machineNames.flatMap((m) => {
      const body = sectionBody(this, m, all, t, collapsed, draw); // my-herdr: its pins first, then the rest
      const repair = this.reconnecting[m];
      const machine = this.machines.find(k => k.name === m) ?? repair?.machine;
      const connected = !m || machine?.state === "connected";
      const rebuilt = this.rebuilt(machine) || !!repair;
      const login = machine?.state === "needs_login" ? `hc machine login ${m}` : null;
      const folded = this.folded.has(m);
      const icon = (collapsed && m ? railMark(railMarks(remote)[m]) : null) ?? svg(`mods/workspace-chrome/${m ? "server" : "monitor"}.svg`).size(13).flex_none(); // my-herdr: railMark
      const badge = div().absolute().right(-3).bottom(-2).size(6).rounded(3).border_1().border_color(t.chrome).bg(waitingCount(m) ? t.blocked : connected ? t.ansi2 : t.dim); // my-herdr: needs you
      const head = h_flex().id(`machine-${m ?? "local"}`).h(26).flex_none().px(collapsed ? 0 : 8).gap(7).items_center().text_size(11).text_color(t.dim)
        .when(!collapsed, el => band(el, t, m === null)) // my-herdr: a band
        .when(collapsed, el => el.mt(4).w(RAIL_CELL).justify_center().rounded(6).tooltip(login ? `${m} needs a login: run ${login}. Click for Copy.` : m ? `${m} · ${connected ? "connected" : (machine?.state ?? "asleep").replace(/_/g, " ")}` : "This computer"))
        .cursor_pointer().hover(s => s.bg(t.hover))
        .on_click((_e, cx) => {
          if (collapsed && login) { run("app.settings", { section: "machines" }); return; }
          folded ? this.folded.delete(m) : this.folded.add(m);
          localStorage.setItem("machines.folded", JSON.stringify([...this.folded]));
          cx.notify();
        })
        .when(machine?.keeps_running_after_logout === false, el => el.child(div().id(`machine-logout-${m}`)
          .flex_none().text_color(t.blocked).tooltip("Agents stop when you disconnect. Click for the fix.")
          .on_click((_e, cx) => { cx.stop_propagation(); openOverlay({ mod: "machine-add", kind: "dialog", width: 560 }); }).child("⚠")))
        .when(!collapsed, el => el.child(icon))
        .when(collapsed, el => el.child(div().relative().flex_none().child(icon).when(Boolean(m), el => el.child(badge))))
        .when(!collapsed, el => el.child(machineTitle(this, m, t)) // my-herdr: name, "this computer", needs you
          .when(!connected && !rebuilt && !login, el => el.child(div().flex_none().child((machine?.state ?? "asleep").replace(/_/g, " "))))
          .when(rebuilt, el => el.child(h_flex().flex_none().gap(3).items_center()
            .child(div().max_w(140).truncate().child(repair?.error || "rebuilt ·"))
            .child(div().id(`machine-connect-${m}`).text_color(repair?.error ? t.blocked : t.muted)
              .hover(s => s.text_color(t.foreground))
              .tooltip(repair?.error || "This machine was rebuilt or replaced. Click to connect to the new one.")
              .on_click((_e, cx) => { cx.stop_propagation(); this.reconnect(machine, cx); })
              .child(repair?.busy ? "Connecting…" : "Connect"))))
          .when(connected, el => el.child(div().id(`machine-add-${m ?? "local"}`).flex_none().px(4).rounded(4).hover(s => s.bg(t.hover).text_color(t.foreground))
            .on_click((_e, cx) => { cx.stop_propagation(); this.newSpace(m ?? null); }).child("+")))
          .child(div().size(6).rounded(3).flex_none().bg(connected ? t.ansi2 : t.dim))
          .child(svg(`mods/workspace-chrome/chevron-${folded ? "right" : "down"}.svg`).size(11).flex_none()));
      const empty = h_flex().id(`machine-new-${m ?? "local"}`).h(28).flex_none().px(collapsed ? 0 : 8).gap(7).items_center().rounded(7)
        .text_size(12).text_color(t.dim).hover(s => s.bg(t.hover).text_color(t.foreground))
        .on_click(() => this.newSpace(m ?? null))
        .when(collapsed, el => el.w(RAIL_CELL).rounded(6).justify_center().tooltip(`New space on ${m ?? "this computer"}`)
          .child(h_flex().size(18).rounded(5).border_1().border_color(t.dim).items_center().justify_center()
            .child(svg("mods/workspace-chrome/plus.svg").size(10))))
        .when(!collapsed, el => el.child(svg("mods/workspace-chrome/plus.svg").size(12)).child("New space there"));
      if (!collapsed && rebuilt) { before += 1; return [head]; }
      const cell = collapsed ? railCell : (el) => el;
      const guidance = !collapsed && login ? [v_flex().px(8).pb(6).gap(3).flex_none()
        .child(div().text_size(11).text_color(t.blocked).child("needs a login: run"))
        .child(h_flex().gap(5).items_center()
          .child(div().flex_1().min_w(0).truncate().tooltip(login).text_size(11).text_color(t.muted).child(login))
          .child(div().id(`machine-login-copy-${m}`).flex_none().px(5).py(2).rounded(4)
            .text_size(11).text_color(t.foreground).bg(t.raised).cursor_pointer().hover(s => s.bg(t.hover))
            .on_click((_e, cx) => { cx.stop_propagation(); cx.write_to_clipboard(login); this.copiedLogin = login; cx.notify(); })
            .child(this.copiedLogin === login ? "Copied" : "Copy")))] : [];
      const items = [cell(head), ...guidance, ...(folded ? [] : body.items.length ? body.items : [loading(m) ? loadingRow(m) : cell(empty)])];
      const first = folded ? -1 : body.active;
      if (first >= 0) this.activeAt = before + 1 + guidance.length + first;
      before += items.length;
      return items;
    });
  }

  // Only what's unusual, after the name: "herdr \u00b7 spike \u21912 \u21931". The repo or
  // branch goes when the name already says it (a worktree is named after its branch),
  // and master/main go: nearly every space is on one. When the row is full, it
  // and the name both start from their text's width and give way in proportion.
  gitTail(g, tree, name, t) {
    const raw = g.branch ?? "detached";
    const fullName = name.toLowerCase();
    const emoji = EMOJI.exec(name)?.[0];
    const label = emoji ? name.slice(emoji.length).trim().toLowerCase() : fullName;
    const same = (a) => {
      const text = a.toLowerCase();
      return text === fullName || text === label;
    };
    const branch = same(raw) || raw === "master" || raw === "main" ? "" : raw;
    const repo = tree || same(g.name) ? "" : g.name;
    const where = [repo, branch].filter(Boolean).join(" \u00b7 ");
    return h_flex()
      .flex_auto()
      .min_w(where ? SIDE_MIN : 0)
      .gap(5)
      .justify_end()
      .items_center()
      .text_size(11.5)
      .text_color(t.dim)
      .when(Boolean(where), (el) => el.child(div().min_w(0).truncate().child(where)))
      .when(g.ahead > 0, (el) => el.child(div().flex_none().text_color(t.ansi2).child(`\u2191${g.ahead}`)))
      .when(g.behind > 0, (el) => el.child(div().flex_none().text_color(t.ansi1).child(`\u2193${g.behind}`)));
  }

  row({ w, i, g, tree, pin = null, zone = null }, t) {
    const on = w.active;
    // my-herdr: a pinned row is dragged among the pins (by pin index), the others as before.
    const fromIndex = this.pressed === null ? -1 : pin !== null ? (this.pinIndexOf(this.pressed) ?? -1) : spaces().findIndex(s => s.id === this.pressed);
    const at = pin ?? i;
    const colors = shared("space.colors") ?? {};
    const color = colors[w.id] ?? "ansi6";
    const fill = fillOf(color, t);
    const ps = panes();
    const mine = new Set((w.tabs ?? []).map((c) => c.id));
    const agentCount = ps.filter((p) => mine.has(p.tab) && p.program?.agent).length;
    const tabCount = (w.tabs ?? []).length;
    // A worktree is named like its branch and hangs from its repo: no path and no repeated branch, just "worktree".
    const path = tree ? "" : shortPath(place(w, ps));
    const av = notice(w.status);
    const avColor = tone(t, w.status);
    const branch0 = g ? (g.branch ?? "detached") : null;
    const branch = tree && branch0 && branch0.toLowerCase() === w.name.toLowerCase() ? null : branch0;
    const here = this.located([w], ps)[0];
    const chip = portsChip(portsOf((/** @type {any} */ (shared("my-services")))?.items, w.id));
    // my-herdr: the shown peer links of this space's terminals, each pair once.
    const peerLinksHere = new Map();
    for (const p of ps) if (mine.has(p.tab) && p.terminal) for (const l of linksOf(this.links ?? [], p.terminal)) peerLinksHere.set(`${l.a} ${l.b}`, l);
    const names = this.peerTerms ?? new Map();
    const peerTip = [...peerLinksHere.values()].map((l) => `${peerName(l.a, names)} ⇄ ${peerName(l.b, names)} (${l.state})`).join("\n");
    return v_flex()
      .relative()
      .id(`space-${w.id}`)
      // A worktree's card is indented under its repo's, so it reads as a child of it.
      .when(Boolean(tree), (el) => el.ml(16))
      // my-herdr: a small gap between boxes; a worktree stays attached to its repo's box.
      .when(!tree, (el) => el.mt(ROW_GAP))
      .pl(12)
      .pr(8)
      .py(6)
      .gap(2)
      .flex_none()
      .justify_center()
      .rounded(8)
      .border_1()
      .border_color(on ? fill : "#00000000")
      .bg(withAlpha(fill, on ? "40" : "14"))
      .when(!on, (el) => el.hover((s) => s.bg(withAlpha(fill, "26"))))
      .child(div().absolute().left(3).top(8).bottom(8).w(3).rounded(2).bg(fill).opacity(on ? 1 : 0.45))
      .when(this.pressed === w.id && this.over !== w.id, (el) => el.opacity(0.5))
      .when(this.pressed !== null && this.over === w.id && this.pressed !== w.id, (el) => el.child(
        div().absolute().left(0).right(0).h(2).bg(t.accent)
          .when(fromIndex < at, line => line.bottom(0))
          .when(fromIndex > at, line => line.top(0)),
      ))
      .on_hover((hovered, cx) => {
        const id = hovered ? w.id : this.hoverId === w.id ? null : this.hoverId;
        if (id !== this.hoverId) { this.hoverId = id; cx.notify(); }
      })
      .on_mouse_down("left", () => {
        this.pressed = w.id;
        this.over = w.id;
      })
      .on_mouse_move((_e, cx) => {
        // Pins among their machine's pins, the rest among the rest: never across the line between them.
        const fromPin = this.pinIndexOf(this.pressed);
        const source = spaces().find(s => s.id === this.pressed);
        const over = pin !== null ? (sameMachinePins(this.pins, fromPin, pin) ? w.id : null)
          : fromPin === null && zone === null && source && (source.machine ?? null) === (w.machine ?? null) ? w.id : null;
        if (this.pressed !== null && this.over !== over) {
          this.over = over;
          cx.notify();
        }
      })
      .on_mouse_up("left", (_e, cx) => {
        const from = this.pressed;
        const over = this.over;
        const fromPin = this.pinIndexOf(from);
        this.pressed = null;
        this.over = null;
        if (from !== null && over === w.id && from !== w.id) {
          if (pin !== null) {
            if (fromPin !== null) this.savePins(movePin(this.pins, fromPin, pin));
          } else if (fromPin === null) {
            const index = spaces().findIndex(s => s.id === w.id);
            if (index !== -1) run("space.move", { id: from, index: index + 1 });
          }
        } else if (from === w.id) run("space.select", { id: w.id });
        cx.notify();
      })
      .on_mouse_down("right", () => this.menu(w))
      .child(
        h_flex()
          .gap(9)
          .items_center()
          .when(Boolean(tree), el => el.pl(6).child(svg("mods/workspace-chrome/branch.svg").size(13).flex_none().text_color(t.dim)))
          // my-herdr: the avatar opens the color swatches (its press never selects or drags the row).
          .when(!tree, el => el.child(h_flex().id(`space-avatar-${w.id}`).size(18).flex_none().rounded(5).bg(fill).items_center().justify_center().text_size(10.5).font_bold().text_color("#ffffff")
            .cursor_pointer().tooltip("Color")
            .on_mouse_down("left", (_e, cx) => { cx.stop_propagation(); this.avatarDown = w.id; })
            .on_mouse_up("left", (_e, cx) => {
              if (this.avatarDown !== w.id) return;
              cx.stop_propagation();
              this.avatarDown = null;
              const shut = this.colorShut?.id === w.id && Date.now() - this.colorShut.at < 500;
              this.colorFor = this.colorFor === w.id || shut ? null : w.id;
              this.colorShut = null;
              if (this.colorFor) this.colorFocus.focus();
              cx.notify();
            })
            .child(spaceAvatar(w.name))))
          .child(div().flex_1().min_w(SIDE_MIN).truncate().text_color(t.foreground).when(on, (el) => el.font_semibold()).child(w.name))
          .when(Boolean(av), (el) => el.child(h_flex().flex_none().gap(4).items_center().px(6).h(18).rounded(9)
            .bg(withAlpha(avColor, "33")).text_size(11).text_color(avColor).child("●").child(av)))
          .when(!av && w.status === "working", (el) => el.child(div().flex_none().text_size(11).text_color(avColor).child("●")))
          // A second space in a pinned folder is a normal row: no star (it would unpin the other one).
          // Not on a worktree (also before its git nests it), nor on a home space ("" matches any space at home).
          .when(!tree && (pin !== null || (this.hoverId === w.id && !g?.linked && !here.home && !this.pinKeys.has(folderKey(here.folder, w.machine)))), (el) => el.child(this.star(pin !== null, fill, t, `space-star-${w.id}`, () => this.togglePinOf(w)))),
      )
      .child(
        h_flex()
          .pl(tree ? 33 : 27)
          .gap(6)
          .items_center()
          .text_size(11)
          .text_color(on ? t.muted : t.dim)
          .when(Boolean(tree), (el) => el.child(div().flex_none().child("worktree")))
          .when(Boolean(path), (el) => el.child(div().flex_initial().min_w(0).truncate().child(path)))
          .when(Boolean(branch), (el) => el.child(div().flex_initial().min_w(24).truncate().text_color(fill).child(branch)))
          .when(g?.ahead > 0, (el) => el.child(div().flex_none().text_color(t.ansi2).child(`\u2191${g.ahead}`)))
          .when(g?.behind > 0, (el) => el.child(div().flex_none().text_color(t.ansi1).child(`\u2193${g.behind}`)))
          .child(div().flex_1())
          .when(Boolean(chip), (el) => el.child(div().flex_none().text_color(t.accent).tooltip("Services: open the Ports panel")
            .child(chip)))
          .when(peerLinksHere.size > 0, (el) => el.child(div().id(`space-peers-${w.id}`).flex_none().tooltip(`Peer links\n${peerTip}`)
            .child(`\u21c4 ${peerLinksHere.size}`)))
          .child(div().flex_none().child(agentCount ? `${plural(tabCount, "tab", "tabs")} · ${plural(agentCount, "agent", "agents")}` : plural(tabCount, "tab", "tabs"))),
      )
      .when(!tree && this.colorFor === w.id, (el) => el.child(this.swatches(w, color, t)));
  }

  compact({ w, i }, t) {
    return railCell(h_flex()
      .id(`space-${w.id}`)
      .relative()
      .w(RAIL_CELL)
      .h(26)
      .rounded(6)
      .justify_center()
      .items_center()
      .when(w.active, (el) => el.bg(t.selected))
      .when(!w.active, (el) => el.hover((s) => s.bg(t.hover)))
      .on_click(() => run("space.select", { id: w.id }))
      .child(div().text_color(w.active ? t.foreground : t.muted).child(String(i + 1)))
      .child(div().absolute().right(5).text_color(tone(t, w.status)).child(glyph(w.status))));
  }

  render() {
    if (this.part === "sound") return soundRow(this, narrow());
    const t = theme();
    // my-herdr: peer links, once per render (row() counts them per space).
    const terms = terminals();
    this.peerTerms = new Map(terms.map((x) => [x.address, x]));
    // Not before this core's id is known: until then a local peer would read as "<core8>/<t>".
    this.links = this.peerCtx?.own ? peerLinks(terms, { ...this.peerCtx, machines: this.machines, now: nowMinutes() }) : [];
    const collapsed = narrow();
    const palette = PALETTE;
    const sp = spaces();
    const ids = new Set(sp.map(p => p.id));
    const kept = Object.fromEntries(Object.entries(shared("space.colors") ?? {}).filter(([id]) => ids.has(id)));
    let changed = Object.keys(kept).length !== Object.keys(shared("space.colors") ?? {}).length;
    // my-herdr: a closed pin opened again gets its color back when its space shows up; past REOPEN_WAIT, a
    // notice (once), but its color still comes back if it shows up before REOPEN_KEEP.
    const now = Date.now();
    const placed = this.located(sp);
    for (const [at, back] of this.reopening) {
      const p = placed.find((s) => !back.before.has(s.id) && folderKey(s.folder, s.machine) === at);
      if (p) {
        this.reopening.delete(at);
        // Its saved color, unless another open space has it and a free one exists (the pin follows: refreshPins).
        const color = pickColor(back.color, Object.entries(kept).filter(([id]) => id !== p.id).map(([, c]) => c), PALETTE);
        if (kept[p.id] !== color) { kept[p.id] = color; changed = true; }
      } else if (now - back.at > REOPEN_KEEP) this.reopening.delete(at);
      else if (!back.warned && now - back.at > REOPEN_WAIT) {
        back.warned = true;
        notify({ title: `Could not reopen ${back.name}`, level: "error" });
      }
    }
    for (const p of sp) {
      if (kept[p.id] || p.name === "~") continue;
      const uses = c => Object.values(kept).filter(v => v === c).length;
      kept[p.id] = palette.reduce((best, c) => uses(c) < uses(best) ? c : best);
      changed = true;
    }
    if (changed) setShared("space.colors", kept);
    this.savePins(refreshPins(this.pins, placed, kept));
    const list = this.grouped(t, collapsed);
    // Which space is a worktree of which ({ child: repo }), for the Services panel (my-services). shared is
    // written to disk and repaints everything: only when it changes. It comes from the rows already shown
    // (this.shown): a newly created space enters when it appears in the list, and if the list is not drawn
    // (a layout without it) the last stored tree stays; Services only uses it to indent, never to assign.
    const tree = Object.fromEntries((this.shownRows ?? []).filter((r) => /** @type {any} */ (r).parent).map((r) => [r.w.id, /** @type {any} */ (r).parent]));
    const treeJson = JSON.stringify(tree);
    if (treeJson !== this.treeJson) { this.treeJson = treeJson; setShared("my-spaces.tree", tree); }
    // Bring the active space into view when it, or its place in the list, changes; a row already in view stays put.
    const active = sp.find(p => p.active)?.id;
    if (active !== this.revealed || this.activeAt !== this.revealedAt) {
      this.revealed = active;
      this.revealedAt = this.activeAt;
      if (this.activeAt >= 0) this.scroll.scroll_to_item(this.activeAt);
    }
    return v_flex().size_full().min_h(0).bg(t.chrome).text_size(13)
      .child(h_flex().h(31).pl(16).pr(10).items_center().justify_between().text_size(11.5).text_color(t.dim)
        .when(collapsed, el => el.pl(0).pr(0).justify_center())
        .when(!collapsed, el => el.child("Spaces").child(h_flex().flex_1().min_w(0).justify_end().gap(4).px(6).children(waitPills(this, t)))) // my-herdr: needs-you pills
        .child(div().id("space-new").size(26).flex_none().flex().items_center().justify_center().rounded(6).hover(s => s.bg(t.hover).text_color(t.foreground))
          .on_click(() => this.newSpace(undefined)).child(svg("mods/workspace-chrome/plus.svg").size(14))))
      // The stable id keeps the area (and its on_size_change) the same element between renders: without it the
      // handler ran on every render, as if the size were new, and pulled the list back to the active space.
      .child(v_flex().id("spaces-list").flex_1().min_h(0).px(collapsed ? 0 : 8).pb(14).overflow_y_scrollbar().mode("always").track_scroll(this.scroll)
        // A block above (another mod's) growing, or the window resizing, shrinks this list and can push the active space out.
        // Only a real change of height counts: scrolling must never bring the active space back.
        .on_size_change((size, cx) => {
          if (size.height === this.listHeight) return;
          this.listHeight = size.height;
          if (this.activeAt >= 0) { this.scroll.scroll_to_item(this.activeAt); cx.notify(); }
        })
        .on_mouse_up("left", (_e, cx) => { this.pressed = null; this.starDown = null; cx.notify(); })
        .children(list));
  }
}
