// my-agents: copy of Herdr 0.1.20's `agents` panel (mods/agents/main.js), changed on the lines marked my-herdr.
// Agents in grouped or priority views; parents take their most urgent sub-agent's place.

import { View, div, image, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { agents, terminals, panes, focused, spaces, run, exec, hc, checking, theme, shared, setShared, setAgentOrder, openOverlay, closeOverlay, props, window, layout } from "herdr";
import { byMachine, ICON, resolveName, rowsOf, sectionsOf, orderOf, railOf } from "./by-machine.js";
import { watchPeers, peerLinks, linksOf, removeLinkLabel, peerName, ago, clock, nowMinutes } from "./peers.js";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The sidebar's rail goes by its width, not a flag: dragging its edge narrows it too.
const narrow = () => (find(layout(), "sidebar")?.size?.px ?? Infinity) < 160;

// To the rail (on macOS wide enough for the traffic lights), or back to the width it had.
function toggleSidebar() {
  const width = find(layout(), "sidebar")?.size?.px;
  if (!narrow()) setShared("sidebar.width", width);
  // Mods edited before the rail went by width still read the flag.
  setShared("sidebar.collapsed", !narrow());
  run("layout.resize", { id: "sidebar", px: narrow() ? (shared("sidebar.width") ?? 268) : window()?.platform === "macos" ? 76 : 44 });
}

// Drops what an agent puts before its title: a status glyph or spinner and the separator
// after it ("✦  Working", "⠋ - Thinking"), and Codex's blinking "[ ! ] " / "[ . ] " mark.
// Stops at an opening bracket or quote, so a title that starts with one ("[web] login") keeps it,
// and at an emoji ("🔴 login", "❤️ deploy"), except for known status marks.
const clean = (s) => (s ?? "").replace(/^(?:\[ [!.] \] |[✋⏳]\uFE0F?(?=\s)|(?!(?:\p{Emoji}\uFE0F|[#*]\u20E3))[^\p{L}\p{N}\p{Ps}\p{Pi}\p{Emoji_Presentation}])+/u, "").trim();

// my-herdr: this machine's display name, from my-name (scripts/my_name.py: ~/.config/my-herdr/machine-name, else
// fric's machine, else the host name). By name through sh, like my-fric runs fric: on native Windows the app runs
// Git Bash's sh and link.ps1 writes ~/.local/bin/my-name as a sh launcher.
const OWN_MACHINE = 'c=$(command -v my-name 2>/dev/null) || c="$HOME/.local/bin/my-name"; exec "$c" --show t0';

function leadPanes(all) {
  const leads = new Map();
  for (const p of all) {
    if (!p.terminal) continue;
    const current = leads.get(p.tab);
    // First agent, else first focused terminal, else first terminal in the tab.
    if (!current || (!current.program?.agent && (p.program?.agent || (!current.focused && p.focused)))) leads.set(p.tab, p);
  }
  return leads;
}

function title(tab, l) {
  const prog = l?.program?.name;
  const live = clean(l?.title);
  // clean() would strip a path's leading ~ or /: test the title with only its status glyph gone.
  const path = /^[~/]|^[A-Za-z]:\\/.test((l?.title ?? "").replace(/^[^\p{L}\p{N}~/]+/u, ""));
  const telling = live && live !== (l?.terminal ?? l?.address) && live !== prog && !path && !live.includes("@") && live.toLowerCase() !== l?.program?.key;
  return (tab.name === prog || !tab.named) && telling ? live : tab.name;
}
const RANK = { blocked: 4, done: 3, working: 2, idle: 1 };
// A sub-agent without a pane isn't in agents(): its raw word, error counting as
// blocked. It's never done: it reports to its parent, and the parent's done is the news.
// A kept sub-agent (one with a pane) is in agents() too: it keeps its own status, done included.
const kidStatus = (k, listed) => {
  if (listed.has(k.address)) return listed.get(k.address);
  const s = k.status;
  return s === "error" ? "blocked" : s === "done" ? "idle" : s;
};
// my-herdr: "By machine" (by-machine.js) first and the default; the choice lives in shared "my-agents.sort".
const SORTS = [
  { id: "machine", label: "By machine", icon: "server" },
  { id: "priority", label: "Priority", icon: "clock" },
  { id: "grouped", label: "Grouped by space", icon: "layers" },
];
const SORT_KEY = "my-agents.sort";
const sortOf = () => SORTS.find((s) => s.id === shared(SORT_KEY)) ?? SORTS[0];
const SECTION = { 4: "Needs you", 3: "Done", 2: "Working", 1: "Idle" };
const SECTION_STATUS = { 4: "blocked", 3: "done", 2: "working" };

function duration(ms) {
  const m = Math.floor(ms / 60000);
  if (m < 1) return "<1m";
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h` : `${Math.floor(h / 24)}d`;
}

// The agent's icon from the app's program table: a one-color glyph or a picture.
function icon(p, size, color) {
  if (!p?.icon) return null;
  return p.tint ? svg(p.icon).size(size).flex_none().text_color(color) : image(p.icon).w(size).h(size).flex_none();
}

export default class Agents extends View {
  init(_props, cx) {
    if (props()?.sortMenu || props()?.peerMenu) return;
    this.folded = new Set();
    // Each agent's last state and when it changed (ms), kept across restarts.
    try { this.changed = JSON.parse(localStorage.getItem("changed") ?? "{}"); } catch { this.changed = {}; }
    if (!this.changed || typeof this.changed !== "object" || Array.isArray(this.changed)) this.changed = {};
    try { this.pendingPins = JSON.parse(localStorage.getItem("pins") ?? "[]"); } catch { this.pendingPins = []; }
    if (!Array.isArray(this.pendingPins)) this.pendingPins = [];
    if (!this.pendingPins.length) localStorage.removeItem("pins");
    this.migratingPins = new Set();
    cx.timer.every(30000, (cx) => cx.notify());
    // my-herdr: the "by machine" view's name for this computer ("desktop · …" → "desktop"); a host name
    // (my-name's last fallback) may carry a hyphen.
    this.ownMachine = null;
    // my-herdr: peer links (peers.js): core ids, machines and thresholds, outside render.
    this.peerCtx = null;   // {own, machines, th}: watchPeers fills it
    watchPeers(this, cx);
    if (!checking()) cx.spawn(async (cx) => {
      try {
        const r = await exec("sh", ["-c", OWN_MACHINE], { timeout: 20000 });
        const word = r.code === 0 ? r.stdout.trim().split(/\s+/)[0] : "";
        if (/^[a-z0-9-]+$/.test(word)) { this.ownMachine = word; cx.notify(); }
      } catch (e) {
        console.warn(`my-agents: my-name: ${e?.message ?? e}`);
      }
    });
  }

  // Stamps agents whose state changed. Done and idle count as one: looking at a
  // finished agent turns done into idle, and looking isn't the agent doing anything.
  track(list, now) {
    let dirty = false;
    for (const a of list) {
      const s = a.status === "done" ? "idle" : a.status;
      if (this.changed[a.address]?.s === s) continue;
      this.changed[a.address] = { s, at: now };
      dirty = true;
    }
    if (!dirty) return;
    // Gone and old: the list alone is empty right after a start.
    const listed = new Set(list.map((a) => a.address));
    for (const [k, c] of Object.entries(this.changed)) if (!listed.has(k) && now - c.at > 30 * 86400000) delete this.changed[k];
    localStorage.setItem("changed", JSON.stringify(this.changed));
  }

  // Keep offline pins until their terminal returns, and keep each pending until
  // core echoes the label so a failed write doesn't erase the old pin.
  migratePins(all) {
    const listed = new Map(all.filter((t) => t.state === "live").map((t) => [t.address, t]));
    const pending = this.pendingPins.filter((address) => {
      const terminal = listed.get(address);
      if (!terminal) return true;
      if (terminal.labels?.["herdr.pinned"]) return false;
      if (!this.migratingPins.has(address)) {
        this.migratingPins.add(address);
        run("terminal.pin", { terminal: address, pinned: true });
      }
      return true;
    });
    if (pending.length === this.pendingPins.length) return;
    this.pendingPins = pending;
    if (pending.length) localStorage.setItem("pins", JSON.stringify(pending));
    else localStorage.removeItem("pins");
  }

  since(a) {
    return this.changed[a.address]?.at ?? 0;
  }

  rank(a) {
    return RANK[a.status] ?? 0;
  }

  sortMenu(t) {
    const on = sortOf().id;
    return v_flex()
      .w_full()
      .p(5)
      .bg(t.popover)
      .text_size(12.8)
      .child(div().px(8).pt(4).pb(6).text_size(11).text_color(t.dim).child("Sort agents"))
      .children(SORTS.map((s) => h_flex()
        .id(`sort-${s.id}`)
        .h(31)
        .px(8)
        .gap(9)
        .rounded(7)
        .items_center()
        .text_color(t.foreground)
        .hover((el) => el.bg(t.hover))
        .on_click(() => {
          setShared(SORT_KEY, s.id);
          closeOverlay(props().overlay);
        })
        .child(svg(`mods/workspace-chrome/${s.icon}.svg`).size(14).flex_none().text_color(t.muted))
        .child(div().flex_1().child(s.label))
        .when(s.id === on, (el) => el.child(svg("mods/workspace-chrome/check.svg").size(14).flex_none().text_color(t.foreground)))));
  }

  // my-herdr: the row's right-click menu: "Remove link" per link with an end on this computer. Each item
  // carries the label to write on that local end, worked out when the menu opened: only ever this computer's terminals.
  peerMenu(t) {
    const items = props().peerMenu;
    return v_flex()
      .w_full()
      .p(5)
      .bg(t.popover)
      .text_size(12.8)
      .children(items.map((it, i) => h_flex()
        .id(`unpeer-${i}`)
        .h(31)
        .px(8)
        .gap(9)
        .rounded(7)
        .items_center()
        .text_color(t.foreground)
        .hover((el) => el.bg(t.hover))
        .on_click(() => {
          hc(["label", it.terminal, `${it.peerKey}=${it.value}`]).then((r) => {
            if (r.code !== 0) console.warn(`my-agents: Remove link: ${r.stderr.trim()}`);
          }, (e) => console.warn(`my-agents: Remove link: ${e?.message ?? e}`));
          closeOverlay(props().overlay);
        })
        .child(div().flex_none().text_color(t.muted).child("\u21c4"))
        .child(div().flex_1().min_w(0).truncate().child(`Remove link \u00b7 ${it.label}`))));
  }

  // The Remove link items of a row: one per shown link with an end on this computer (peers.js removeLinkLabel).
  unpeerItems(address, terms) {
    const now = nowMinutes();
    return linksOf(this.links ?? [], address).flatMap((l) => {
      const w = removeLinkLabel(l, address, terms, this.peerCtx, now);
      return w ? [{ ...w, label: peerName(l.peer, terms) }] : [];
    });
  }

  peek(addr) {
    run("terminal.peek", { terminal: addr });
  }

  // Live sub-agents of `addr`, depth first, each with the tree lines in front of it.
  tree(all, addr, lead = []) {
    const kids = all.filter((k) => k.parent === addr && k.state === "live");
    return kids.flatMap((k, i) => {
      const last = i === kids.length - 1;
      return [
        { t: k, lines: [...lead, last ? "└" : "├"] },
        ...this.tree(all, k.address, [...lead, last ? "" : "│"]),
      ];
    });
  }

  subRow(t, s, shown, compact) {
    const k = s.t;
    const st = kidStatus(k, this.listed);
    const pic = icon(k.program, 14, t.foreground);
    const on = k.address === shown;
    return h_flex()
      .id(`sub-${k.address}`)
      .pl(39)
      .pr(8)
      .rounded(8)
      .h(26)
      .flex_none()
      .gap(0)
      .items_center()
      .text_size(12.5)
      .when(on, (el) => el.bg(t.raised))
      .hover((s) => s.bg(t.hover))
      .on_click(() => (this.listed.has(k.address) ? run("pane.focus", { terminal: k.address }) : this.peek(k.address)))
      .children(s.lines.map(l => div().self_start().mt(-4).w(9).h(17).mr(4).flex_none()
        .when(Boolean(l), el => el.border_l(1.5).border_color(t.input))
        .when(l === "└" || l === "├", el => el.border_b(1.5).rounded_bl(6))))
      .when(Boolean(pic), el => el.child(div().mr(8).child(pic)))
      .child(div().flex_1().truncate().text_color(on ? t.foreground : t.muted).child(k.name || k.template || k.program?.name || k.address))
      .child(this.status(t, { status: st }, compact));
  }

  // compact: a ! for blocked where a header already says "Needs you".
  status(t, a, compact = false) {
    const color = t[a.status] ?? t.dim;
    if (a.status === "working") return svg("mods/workspace-chrome/spinner.svg").size(12).mx(1).flex_none().text_color(t.working).spin(900);
    if (a.status === "blocked" && compact) return div().size(14).flex_none().rounded(4).bg(/** @type {any} */ (t.blocked + "26")).text_size(10.5).font_bold().text_color(t.blocked).flex().items_center().justify_center().child("!");
    if (a.status === "blocked") return div().flex_none().px(6).h(18).rounded(5).bg(/** @type {any} */ (t.blocked + "26")).text_size(10.5).font_semibold().text_color(t.blocked).flex().items_center().child("Needs you");
    // Idle: a ring; done: a dot.
    if (a.status === "idle") return div().size(7).mx(3).flex_none().rounded(4).border(1.5).border_color(t.idle ?? t.dim);
    return div().size(7).mx(3).flex_none().rounded(4).bg(a.status === "done" ? color : t.dim + "00");
  }

  // my-herdr: the "by machine" view. Rows are agents() plus the live agents without a pane (spawn-child's), from
  // terminals() as my-tabs/blocked-watch.js merge() does, every machine's; byMachine (by-machine.js) groups them:
  // a header per machine (this one first), each main session with its children nested under it.
  machineRows(t, collapsed, list, all, shown, now) {
    const terms = new Map(all.map((x) => [x.address, x]));
    const groups = byMachine(rowsOf(list, all), this.ownMachine ?? "This computer");
    // my-herdr: peer links (peers.js). The hovered row's peers, else the selected one's, get the highlight.
    const minute = nowMinutes();
    // Not before this core's id is known: until then a local peer would read as "<core8>/<t>".
    this.links = this.peerCtx?.own ? peerLinks(all, { ...this.peerCtx, now: minute }) : [];
    const lit = this.hoverRow ?? (list.find((a) => a.focused)?.address ?? shown);
    const litPeers = new Set(lit ? linksOf(this.links, lit).map((l) => l.peer) : []);
    // What a row shows: agents() already says error as blocked; a paneless one is never done (kidStatus).
    const shownStatus = (r) => (r.agent ? r.agent.status : kidStatus(r.term, this.listed));
    setAgentOrder(orderOf(groups));

    if (collapsed) {
      const rail = railOf(groups);
      return rail.flatMap((s) => [
        ...(rail.length > 1 ? [h_flex().id(`rail-${s.id}`).h(20).mt(4).flex_none().justify_center().items_center().text_color(t.dim)
          .tooltip(s.local ? `${s.machine} (this computer)` : s.machine)
          .child(svg(`mods/workspace-chrome/${s.local ? "monitor" : "server"}.svg`).size(12))] : []),
        ...s.rows.map((r) => this.railRow(t, r.agent, r.number - 1)),
      ]);
    }
    const sections = sectionsOf(groups, this.folded);

    const header = (s) => {
      const open = !this.folded.has(s.id);
      const count = (want) => {
        const walk = (nodes) => nodes.reduce((c, n) => c + (want.includes(n.row.status) ? 1 : 0) + walk(n.kids), 0);
        return walk(s.g.sessions);
      };
      const blocked = count(["blocked", "error"]), working = count(["working"]);
      const pill = (n, status) => div().flex_none().text_size(10.5).text_color(t[status] ?? t.dim).child(`${ICON[status]} ${n}`);
      return h_flex()
        .id(s.id)
        .px(8)
        .pt(8)
        .h(32)
        .flex_none()
        .gap(7)
        .items_center()
        .text_size(11)
        .font_medium()
        .text_color(t.dim)
        .cursor_pointer()
        .hover((el) => el.text_color(t.foreground))
        .tooltip(s.local ? `${s.g.machine}: this computer` : `${s.g.machine}: another machine`)
        .on_click((_e, cx) => {
          open ? this.folded.add(s.id) : this.folded.delete(s.id);
          cx.notify();
        })
        .child(svg(`mods/workspace-chrome/${s.local ? "monitor" : "server"}.svg`).size(13).flex_none())
        .child(div().min_w(0).truncate().child(s.g.machine))
        .when(!open, (el) => el.child(div().flex_none().text_color(t.dim).child(String(count(Object.keys(ICON))))))
        .child(div().flex_1())
        .when(blocked > 0, (el) => el.child(pill(blocked, "blocked")))
        .when(working > 0, (el) => el.child(pill(working, "working")))
        .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(11).flex_none());
    };

    const item = ({ n, depth, lines }) => {
      const r = n.row;
      const a = r.agent;
      const kid = depth > 0;
      const status = shownStatus(r);
      const on = a ? a.focused : r.address === shown;
      const idle = (status === "idle" || status === "done") && !on;
      const pic = icon(r.term?.program ?? a?.program, kid ? 14 : 16, t.foreground);
      const open = !this.folded.has(r.address);
      // A main session whose parent lives elsewhere (another machine) says whose it is. terminals() writes a parent on
      // this computer as a bare id; one it could not map stays bare too, so the row's own machine is looked at first.
      const mine = r.address.includes("/") && r.parent && !r.parent.includes("/") ? terms.get(`${r.address.split("/")[0]}/${r.parent}`) : null;
      const parent = !kid && r.parent ? mine ?? terms.get(r.parent) : null;
      const owner = parent && parent.state === "live" ? resolveName(parent) : null;
      const when = a ? this.since(a) : 0;
      const peers = linksOf(this.links, r.address);
      const star = r.term?.labels?.["my.orchestrator"] === "1";
      const lights = litPeers.has(r.address) && !on;
      const removable = peers.length > 0 && this.unpeerItems(r.address, terms).length > 0;
      // The chip gives way first (shrink 100 against the name's 1), down to "⇄…": the row says who it is before
      // whom it talks to.
      const peerChip = peers.length === 0 ? null : div()
        .id(`peers-${r.address}`)
        .min_w(22)
        .flex_shrink(100)
        .truncate()
        .text_size(10.5)
        .text_color(t.dim)
        .when(peers.every((l) => l.state !== "active"), (el) => el.opacity(0.6))
        .tooltip(peers.map((l) => `⇄ ${peerName(l.peer, terms)}: ${l.state === "offline" ? `offline since ${clock(l.last)}` : l.state}`
          + `, last message ${ago(l.last, minute)} ago, ${l.n} message${l.n === 1 ? "" : "s"}`
          + (l.openable ? "" : " (seen from one side only)")).join("\n") + (removable ? "\nRight click: Remove link" : ""))
        .child(peers.length === 1 ? `⇄ ${peerName(peers[0].peer, terms)}${peers[0].state === "offline" ? " (offline)" : ""}` : `⇄ ${peers.length}`);
      const top = (nodes) => nodes.reduce((m, k) => { const s = shownStatus(k.row); return (RANK[s] ?? 0) > (RANK[m] ?? 0) ? s : m; }, null);
      const total = (nodes) => nodes.reduce((c, k) => c + 1 + total(k.kids), 0);
      const chevron = n.kids.length === 0 ? null : div()
        .id(`mfold-${r.address}`)
        .h(18)
        .px(3)
        .gap(3)
        .flex()
        .flex_none()
        .items_center()
        .rounded(4)
        .text_size(11)
        .text_color(open ? t.dim : (t[top(n.kids)] ?? t.dim))
        .cursor_pointer()
        .hover((el) => el.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => {
          cx.stop_propagation();
          open ? this.folded.add(r.address) : this.folded.delete(r.address);
          cx.notify();
        })
        .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(11).flex_none())
        .when(!open, (el) => el.child(String(total(n.kids))));
      return h_flex()
        .id(`mrow-${r.address}`)
        .relative()
        .when(kid, (el) => el.pl(15).h(26).text_size(12.5))
        .when(!kid, (el) => el.pl(8).h(30))
        .pr(8)
        .flex_none()
        .rounded(8)
        .items_center()
        .gap(kid ? 0 : 9)
        .when(on, (el) => el.bg(kid ? t.raised : t.selected))
        .when(lights, (el) => el.when(/^#[0-9a-fA-F]{6}$/.test(t.accent ?? ""), (el) => el.bg(/** @type {any} */ (t.accent + "1f")))
          .child(div().absolute().left(0).top(5).bottom(5).w(3).rounded(2).bg(t.accent)))
        .cursor_pointer()
        .hover((el) => el.bg(t.hover))
        .on_hover((over, cx) => {
          const next = over ? r.address : this.hoverRow === r.address ? null : this.hoverRow;
          if (next !== this.hoverRow) { this.hoverRow = next; cx.notify(); }
        })
        .on_click(() => (a ? run("pane.focus", { pane: a.pane }) : this.peek(r.address)))
        .when(peers.length > 0, (el) => el.on_mouse_down("right", () => {
          const items = this.unpeerItems(r.address, terms);
          if (items.length) openOverlay({ mod: "my-agents", kind: "popup", width: 260, height: 10 + 31 * items.length, props: { peerMenu: items } });
        }))
        .children(lines.map((l) => div().self_start().mt(-4).w(9).h(17).mr(4).flex_none()
          .when(Boolean(l), (el) => el.border_l(1.5).border_color(t.input))
          .when(l === "└" || l === "├", (el) => el.border_b(1.5).rounded_bl(6))))
        .when(Boolean(pic), (el) => el.child(div().flex_none().when(kid, (el) => el.mr(8)).child(pic)))
        .child(h_flex().flex_1().min_w(0).gap(6).items_center()
          .child(div().min_w(0).truncate().text_color(idle || kid ? t.muted : t.foreground).when(on, (el) => el.text_color(t.foreground)).child(r.name))
          .when(star, (el) => el.child(div().id(`star-${r.address}`).flex_none().text_size(11).text_color(t.ansi3 ?? t.accent)
            .tooltip("Orchestrator of its linked group, marked by the user").child("\u2605")))
          .child(div().flex_none().text_size(10.5).text_color(t.dim).child(r.address.split("/").pop()))
          .when(Boolean(owner), (el) => el.child(div().min_w(0).truncate().text_size(10.5).text_color(t.dim).child(`← ${owner}`)))
          .when(Boolean(peerChip), (el) => el.child(peerChip)))
        .when(Boolean(chevron), (el) => el.child(chevron))
        .when(!kid && Boolean(when), (el) => el.child(div().flex_none().ml(kid ? 6 : 0).text_size(11).text_color(t.dim).child(duration(now - when))))
        .child(div().flex_none().when(kid, (el) => el.ml(6)).child(this.status(t, { status }, kid)));
    };

    return sections.flatMap((s) => [header(s), ...s.items.map(item)]);
  }

  // The rail's row (the sidebar narrowed to numbers): the same as the other views draw.
  railRow(t, a, i) {
    return h_flex()
      .id(`ag-${a.address}`)
      .h(26)
      .mx(6)
      .px(2)
      .rounded(6)
      .flex_none()
      .items_center()
      .gap(4)
      .when(a.focused, (el) => el.bg(t.selected))
      .hover((s) => s.bg(t.hover))
      .on_click(() => run("pane.focus", { pane: a.pane }))
      .child(div().flex_1().min_w(0).whitespace_nowrap().text_right().text_color(a.focused ? t.foreground : t.muted).child(String(i + 1)))
      .child(h_flex().w(14).flex_none().items_center().justify_center().child(this.status(t, a, true)));
  }

  render(cx) {
    const t = theme();
    if (props()?.sortMenu) return this.sortMenu(t);
    if (props()?.peerMenu) return this.peerMenu(t);
    const collapsed = narrow();
    const sort = sortOf();
    let list = agents();
    this.listed = new Map(list.map((a) => [a.address, a.status]));
    const all = terminals();
    this.migratePins(all);
    const shown = focused()?.agent;
    const now = Date.now();
    this.track(list, now);
    if (sort.id === "machine") {
      const rows = this.machineRows(t, collapsed, list, all, shown, now);
      return this.frame(t, collapsed, sort, rows, rows.length === 0);
    }
    // A kept sub-agent (one with a pane) is in agents() too: where a tree shows
    // it, it gets no row of its own, unless it's pinned.
    const nested = new Set(collapsed ? [] : list.flatMap((a) => this.tree(all, a.address).map((s) => s.t.address)));
    list = list.filter((a) => a.pinned || !nested.has(a.address));
    const tabCounts = new Map();
    for (const a of list) tabCounts.set(a.tab, (tabCounts.get(a.tab) ?? 0) + 1);
    const byPriority = sort.id === "priority";
    // A helper's done is its own row's news: it doesn't pull a working parent out of Working.
    const kidRank = (k) => { const s = kidStatus(k, this.listed); return RANK[s === "done" ? "idle" : s] ?? 0; };
    const urgency = new Map(list.map((a) => [a.address, Math.max(this.rank(a), ...this.tree(all, a.address).map((s) => kidRank(s.t)))]));
    const rankOf = (a) => urgency.get(a.address);
    if (byPriority) list = [...list].sort((x, y) => rankOf(y) - rankOf(x) || this.since(y) - this.since(x) || y.seq - x.seq);
    const pinned = list.filter((a) => a.pinned);
    const rest = list.filter((a) => !a.pinned);
    list = [...pinned, ...rest];
    setAgentOrder(list.map((a) => a.address));

    const withKids = (a, i) => {
      const subs = collapsed ? [] : this.tree(all, a.address);
      const r = row(a, i, subs);
      if (this.folded.has(a.address)) return [r];
      return [r, ...subs.map((s) => this.subRow(t, s, shown, byPriority))];
    };

    // The fold chevron; folded, the count too, colored by the most urgent one.
    const fold = (a, subs) => {
      const sts = subs.map((s) => kidStatus(s.t, this.listed));
      const top = sts.reduce((m, s) => ((RANK[s] ?? 0) > (RANK[m] ?? 0) ? s : m), null);
      const open = !this.folded.has(a.address);
      return div()
        .id(`fold-${a.address}`)
        .h(18)
        .px(3)
        .gap(3)
        .flex()
        .items_center()
        .rounded(4)
        .text_size(11)
        .text_color(open ? t.dim : (t[top] ?? t.dim))
        .cursor_pointer()
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => {
          cx.stop_propagation();
          open ? this.folded.add(a.address) : this.folded.delete(a.address);
          cx.notify();
        })
        .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(11).flex_none())
        .when(!open, (el) => el.child(String(subs.length)));
    };

    // A row reads "space \u00b7 detail": the detail is a tab someone named or the
    // agent's own title, never an automatic tab number unless two rows would
    // otherwise read the same.
    // Read the pane snapshot once: every host read copies the whole list into JS.
    const leads = leadPanes(panes());
    const tabs = new Map(spaces().flatMap(s => s.tabs).map(tab => [tab.id, tab]));
    const labels = new Map(list.map(a => {
      const tab = tabs.get(a.tab);
      const many = tabCounts.get(a.tab) > 1;
      return [a.address, tab ? title(many ? { ...tab, named: false } : tab, many ? a : leads.get(a.tab)) : (a.title || a.program?.name || "")];
    }));
    const label = (a) => labels.get(a.address);
    const detail = new Map(list.map(a => [a.address, /^\d+$/.test(label(a)) ? null : label(a)]));
    const seen = {};
    for (const a of list) { const k = `${a.space_name}\u0000${detail.get(a.address) ?? ""}`; seen[k] = (seen[k] ?? 0) + 1; }
    for (const a of list) {
      if (detail.get(a.address) == null && seen[`${a.space_name}\u0000`] > 1) detail.set(a.address, label(a));
    }

    const row = (a, i, subs = []) => {
      const pic = icon(a.program, 16, t.foreground);
      const more = detail.get(a.address);
      // An agent on another machine (`vps/t7`) says which.
      const machine = a.address.includes("/") ? a.address.split("/")[0] : null;
      if (collapsed) {
        return h_flex()
          .id(`ag-${a.address}`)
          .h(26)
          .mx(6)
          .px(2)
          .rounded(6)
          .flex_none()
          .items_center()
          .gap(4)
          .when(a.focused, (el) => el.bg(t.selected))
          .hover((s) => s.bg(t.hover))
          .on_click(() => run("pane.focus", { pane: a.pane }))
          .child(div().flex_1().min_w(0).whitespace_nowrap().text_right().text_color(a.focused ? t.foreground : t.muted).child(String(i + 1)))
          .child(h_flex().w(14).flex_none().items_center().justify_center().child(this.status(t, a, true)));
      }
      const when = this.since(a);
      const idle = a.status === "idle" && !a.focused;
      const isPinned = a.pinned;
      const pin = div()
        .id(`pin-${a.address}`)
        .flex_none()
        .p(2)
        .rounded(4)
        .text_color(t.dim)
        .cursor_pointer()
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .tooltip(isPinned ? "Unpin" : "Pin to the top")
        .on_click((_e, cx) => {
          cx.stop_propagation();
          run("terminal.pin", { terminal: a.address, pinned: !isPinned });
          // The row moves away from under the pointer, and no hover-out comes.
          this.hovered = null;
          cx.notify();
        })
        .child(svg(`mods/workspace-chrome/${isPinned ? "pin-off" : "pin"}.svg`).size(13));
      // Under a space header the space goes without saying; an automatic tab number says nothing.
      // Without a space header above (priority, pinned) the row names its space.
      const full = byPriority || isPinned;
      const name = full ? a.space_name || label(a) : more ?? (/^\d+$/.test(label(a)) ? a.program?.name || label(a) : label(a));
      return h_flex()
        .id(`ag-${a.address}`)
        .px(8)
        .h(30)
        .flex_none()
        .rounded(8)
        .items_center()
        .gap(9)
        .when(a.focused, (el) => el.bg(t.selected))
        .cursor_pointer()
        .hover((s) => s.bg(t.hover))
        .on_hover((on, cx) => {
          if (on) this.hovered = a.address;
          else if (this.hovered === a.address) this.hovered = null;
          cx.notify();
        })
        .on_click(() => run("pane.focus", { pane: a.pane }))
        .when(Boolean(pic), el => el.child(div().id(`agent-fold-${a.address}`)
          .when(subs.length > 0, el => el.on_click((_e, cx) => {
            cx.stop_propagation();
            this.folded.has(a.address) ? this.folded.delete(a.address) : this.folded.add(a.address);
            cx.notify();
          })).child(pic)))
        .child(h_flex().flex_1().min_w(0).gap(5).items_center()
          .child(div().min_w(0).max_w(full && more ? 120 : 200).truncate().text_color(idle ? t.muted : t.foreground).child(name))
          .when(full && Boolean(more), el => el.child(div().flex_1().min_w(0).truncate().text_color(t.dim).child(`\u00b7 ${more}`))))
        .when(Boolean(machine), el => el.child(div().text_size(10).text_color(t.dim).child(machine)))
        .when(subs.length > 0, el => el.child(fold(a, subs)))
        .when(this.hovered === a.address, el => el.child(pin))
        .when(this.hovered !== a.address && Boolean(when), el => el.child(div().flex_none().text_size(11).text_color(t.dim).child(duration(now - when))))
        .child(this.status(t, a, byPriority && !isPinned));
    };

    // Groups in list order: spaces (grouped) or priority sections. Agents of a
    // space are next to each other in agents(), so neighbours make a group.
    const groups = pinned.length ? [{ id: "pinned", label: "Pinned", status: null, members: pinned }] : [];
    for (const a of rest) {
      const r = rankOf(a) || RANK.idle;
      const id = byPriority ? `sec-${r}` : `sp-${a.space}`;
      if (groups.at(-1)?.id === id) groups.at(-1).members.push(a);
      else groups.push({ id, label: byPriority ? SECTION[r] : a.space_name || "", status: byPriority ? SECTION_STATUS[r] : null, members: [a] });
    }

    // A group's header; it folds the group. Folded, it says how many and the most urgent state.
    const header = (g) => {
      const open = !this.folded.has(g.id);
      const top = g.members.reduce((m, a) => ((RANK[a.status] ?? 0) > (RANK[m] ?? 0) ? a.status : m), null);
      return h_flex()
        .id(g.id)
        .px(8)
        .pt(8)
        .h(30)
        .flex_none()
        .gap(6)
        .items_center()
        .text_size(11)
        .font_medium()
        .cursor_pointer()
        .hover((s) => s.text_color(t.foreground))
        .on_click((_e, cx) => {
          open ? this.folded.add(g.id) : this.folded.delete(g.id);
          cx.notify();
        })
        .child(div().truncate().text_color(t[g.status] ?? t.dim).child(g.label))
        .when(byPriority || !open, (el) => el.child(div().text_color(t.dim).child(String(g.members.length))))
        .child(div().flex_1())
        .when(!open, (el) => el
          .when(!byPriority && top && top !== "idle", (el) => el.child(this.status(t, { status: top }, true)))
          .child(svg("mods/workspace-chrome/chevron-right.svg").size(11).flex_none().text_color(t.dim)));
    };
    const rows = collapsed
      ? list.flatMap(withKids)
      : groups.flatMap((g) => [header(g), ...(this.folded.has(g.id) ? [] : g.members.flatMap(withKids))]);

    return this.frame(t, collapsed, sort, rows, list.length === 0);
  }

  // The panel around the rows: title and view button on top, the empty note, the rail's » at the bottom.
  frame(t, collapsed, sort, rows, empty) {
    return v_flex()
      .size_full()
      .min_h(0)
      .bg(t.chrome)
      .border_t(1)
      .border_color(t.border)
      .text_size(13)
      .when(!collapsed, (el) =>
        el.child(
          h_flex()
            .px(16)
            .h(41)
            .pt(14)
            .pb(5)
            .flex_none()
            .items_center()
            .justify_between()
            .child(div().text_size(11.5).font_medium().text_color(t.dim).child("Agents"))
            .child(
              div()
                .id("ag-sort")
                .text_size(11)
                .text_color(t.dim)
                .hover((s) => s.text_color(t.foreground))
                .on_click(() => openOverlay({ mod: "my-agents", kind: "popup", width: 200, height: 171, props: { sortMenu: true } }))
                .tooltip(`Sort agents: ${sort.label}`)
                .child(svg(`mods/workspace-chrome/${sort.icon}.svg`).size(14)),
            ),
        ),
      )
      .when(empty && !collapsed, (el) =>
        el.child(div().px(12).text_size(12).text_color(t.dim).child("No agent status yet. Agents show up here when they report their status. Older versions and agents inside tmux may not.")),
      )
      .child(v_flex().id("ag-list").flex_1().min_h(0).px(collapsed ? 0 : 8).overflow_y_scrollbar().mode("always").children(rows))
      .when(collapsed, (el) =>
        el.child(
          h_flex()
            .h(28)
            .items_center()
            .justify_center()
            .child(
              div()
                .id("collapse")
                .text_size(13)
                .text_color(t.dim)
                .hover((s) => s.text_color(t.foreground))
                .on_click(toggleSidebar)
                .child("»"),
            ),
        ),
      );
  }
}
