// my-peers: the Peers panel (group boxes and a conversation list).
// The sessions that talk with hc send, linked by the my.peer.* labels
// (peers.js, twin of claude/hooks/peers.py), as two tables in words (board.js groups()): a box per group (GROUP
// coordinated by ★ <name>: session, role, computer), a box for the sessions in no group (SESSIONS when there is no
// orchestrator), which computer this is, then CONVERSATIONS: Live now, Quiet for over N min, Computer offline. No
// strokes, no legend; the details are in the tooltips.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { terminals, panes, run, exec, hc, checking, theme, openOverlay, closeOverlay, props, window as appWindow, layout } from "herdr";
import { watchPeers, peerLinks, linksOf, removeLinkLabel, peerName, sessionName, clock, nowMinutes, ORCHESTRATOR } from "./peers.js";
import { groups, columnOf, agoWords, activeInk, explainTips } from "./board.js";

// Copied from Herdr 0.1.20's mods (Apache-2.0).
function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The panel is open: the right column shows and its stack has this block on top. Its polls run only then.
export function panelShown() {
  const root = /** @type {any} */ (layout());
  return Boolean(find(root, "panel") && !find(root, "panel").hidden && find(root, "panel-body")?.active === "peers");
}

// This machine's display name, from my-name (as my-agents does: by name through sh, once, never in render).
const OWN_MACHINE = 'c=$(command -v my-name 2>/dev/null) || c="$HOME/.local/bin/my-name"; exec "$c" --show t0';

const NARROW = 300;   // below it (measured width): no role column, a conversation on two lines
const WIDE = 400;     // from it: the state column

export default class Peers extends View {
  init(_props, cx) {
    if (props()?.peerMenu) return;
    this.aloneOpen = false;
    this.width = null;
    this.quietOpen = true;
    this.ownMachine = null;
    this.peerCtx = null;   // {own, machines, th}: watchPeers fills it
    watchPeers(this, cx, { visible: panelShown });
    if (checking()) return;
    // Ages ("3 min ago") move on, only while it shows.
    cx.timer.every(60000, (cx) => { if (appWindow()?.visible !== false && panelShown()) cx.notify(); });
    cx.spawn(async (cx) => {
      try {
        const r = await exec("sh", ["-c", OWN_MACHINE], { timeout: 20000 });
        const word = r.code === 0 ? r.stdout.trim().split(/\s+/)[0] : "";
        if (/^[a-z0-9-]+$/.test(word)) { this.ownMachine = word; cx.notify(); }
      } catch (e) {
        console.warn(`my-peers: my-name: ${e?.message ?? e}`);
      }
    });
  }

  // The right-click menu: one Remove link per shown link with an end on this computer (peers.js
  // removeLinkLabel: the cut goes on that local end's own label, never on another machine's terminal).
  peerMenu(t) {
    const items = props().peerMenu;
    return v_flex().w_full().p(5).bg(t.popover).text_size(12.8)
      .children(items.map((it, i) => h_flex().id(`unpeer-${i}`).h(31).px(8).gap(9).rounded(7).items_center()
        .text_color(t.foreground).hover((el) => el.bg(t.hover))
        .on_click(() => {
          hc(["label", it.terminal, `${it.peerKey}=${it.value}`]).then((r) => {
            if (r.code !== 0) console.warn(`my-peers: Remove link: ${r.stderr.trim()}`);
          }, (e) => console.warn(`my-peers: Remove link: ${e?.message ?? e}`));
          closeOverlay(props().overlay);
        })
        .child(div().flex_none().text_color(t.muted).child("⇄"))
        .child(div().flex_1().min_w(0).truncate().child(`Remove link · ${it.label}`))));
  }

  unpeerItems(address, terms) {
    const now = nowMinutes();
    return linksOf(this.links ?? [], address).flatMap((l) => {
      const w = removeLinkLabel(l, address, terms, this.peerCtx, now);
      return w ? [{ ...w, label: peerName(l.peer, terms) }] : [];
    });
  }

  // Click: a session with a pane here gets the focus (its tab); any other known one is peeked.
  open(address, terms) {
    if (!terms.has(address)) return;
    if (!address.includes("/") && panes().some((p) => p.terminal === address)) run("pane.focus", { terminal: address });
    else run("terminal.peek", { terminal: address });
  }

  // A conversation's section, in the panel's words: Live now, Quiet for over N min, Computer offline.
  sectionName(l) {
    return l.state === "active" ? "Live now" : l.state === "offline" ? "Computer offline"
      : `Quiet for over ${this.peerCtx?.th?.active_minutes ?? 10} min`;
  }

  linkTip(l, peer, terms, minute) {
    return `⇄ ${peerName(peer, terms)}: ${this.sectionName(l)}, last message ${agoWords(l.last, minute)}, ${l.n} message${
      l.n === 1 ? "" : "s"}${l.openable ? "" : " (seen from one side only)"}`;
  }

  // The computer cell: this computer's name from my-name (else "this computer"), or the machine before the "/".
  computerOf(address) {
    const c = columnOf(address);
    return c === "" ? this.ownMachine ?? "this computer" : c;
  }

  // Remove link for one conversation: written on its end on this computer (removeLinkLabel), or null.
  removeItem(c, terms) {
    const w = removeLinkLabel({ ...c.link, peer: c.b }, c.a, terms, this.peerCtx, nowMinutes());
    return w ? { ...w, label: `${this.shortName(c.a, terms)} ↔ ${this.shortName(c.b, terms)}` } : null;
  }

  shortName(address, terms) {
    return terms.has(address) ? sessionName(terms.get(address)) : address;
  }

  // The columns of a session row: a 14 px slot for ★, the name (what is left), role, computer, and state from WIDE px.
  cells(t, { star, name, role, roleId, roleTip, computer, state }, cols, ink) {
    return [
      div().w(14).flex_none().text_size(11.5).text_color(t.ansi3 ?? t.accent).child(star ? "★" : ""),
      div().flex_1().min_w(0).truncate().text_size(12.5).text_color(ink ?? t.foreground).child(name),
      ...(cols.role ? [div().id(roleId).w(cols.roleW).flex_none().min_w(0).truncate().text_size(11).text_color(t.muted)
        .when(Boolean(roleTip), (el) => el.tooltip(roleTip)).child(role ?? "")] : []),
      div().w(86).flex_none().min_w(0).truncate().text_size(11).text_color(t.muted).child(computer ?? ""),
      ...(cols.state ? [div().w(58).flex_none().min_w(0).truncate().text_size(11).text_color(t.muted).child(state ?? "")] : []),
    ];
  }

  headerRow(t, cols) {
    return h_flex().w_full().h(18).gap(4).items_center().text_size(10.5).text_color(t.dim)
      .child(div().w(14).flex_none())
      .child(div().flex_1().min_w(0).child("session"))
      .when(cols.role, (el) => el.child(div().w(cols.roleW).flex_none().child("role")))
      .child(div().w(86).flex_none().child("computer"))
      .when(cols.state, (el) => el.child(div().w(58).flex_none().child("state")));
  }

  // A session's row in a box: click to focus or peek, right click for Remove link per link; the tooltip has the full
  // name, the agent state, its links and the Orchestrator wording.
  sessionRow(t, rid, address, role, cols, terms, minute, ms, roleTip) {
    const x = terms.get(address);
    const status = typeof x?.status === "string" && x.status ? x.status : null;
    const star = x?.labels?.[ORCHESTRATOR] === "1";
    const peers = linksOf(this.links, address);
    const tip = [`${x ? sessionName(x) : address} (${address})${status ? `: ${status}` : ""}`,
      ...(role ? [role] : []), ...peers.map((l) => this.linkTip(l, l.peer, terms, minute))];
    if (star) tip.push("★ Orchestrator of its linked group, marked by the user");
    if (peers.length && this.unpeerItems(address, terms).length) tip.push("Right click: Remove link");
    const c = columnOf(address), m = ms.find((y) => y.name === c);
    if (c && !m) tip.push(`${c}: not a machine added here`);
    const offline = c !== "" && m && m.state !== "connected";
    return h_flex().id(`s-${rid}-${address}`).w_full().h(22).gap(4).items_center().rounded(4)
      .when(Boolean(offline), (el) => el.opacity(0.6))
      .when(Boolean(x), (el) => el.cursor_pointer()).hover((el) => el.bg(t.hover))
      .tooltip(tip.join("\n"))
      .on_click(() => this.open(address, terms))
      .on_mouse_down("right", () => {
        const items = this.unpeerItems(address, terms);
        if (items.length) openOverlay({ mod: "my-peers", kind: "popup", width: 260, height: 10 + 31 * items.length, props: { peerMenu: items } });
      })
      .children(this.cells(t, { star, name: x ? sessionName(x) : address, role, roleId: `r-${rid}-${address}`, roleTip, computer: this.computerOf(address), state: status }, cols,
        x ? t.foreground : t.muted));
  }

  box(t, rid, title, tip, rows, header, cols) {
    return v_flex().w_full().gap(3)
      .child(h_flex().id(`title-${rid}`).w_full().gap(4).items_center().text_size(11).font_semibold().tooltip(tip).children(title))
      .child(v_flex().id(`box-${rid}`).w_full().p(6).gap(1).rounded(6).border(1).border_color(t.border).bg(t.raised)
        .when(header, (el) => el.child(this.headerRow(t, cols)))
        .children(rows));
  }

  // A conversation's row: its dot, "a ↔ b" (each name truncates and opens its session), and how long ago the last
  // message was; two lines when narrow. Right click: Remove link for this one (its end on this computer).
  conversationRow(t, c, kind, terms, minute, narrow) {
    const l = c.link;
    const ink = kind === "live" ? t.foreground : kind === "quiet" ? t.muted : t.dim;
    const nm = (a, first) => div().id(`n-${l.a}-${l.b}-${a}`).min_w(0).truncate().text_size(12.5)
      .when(first, (el) => el.flex_shrink_0().max_w_1_2()).when(!first, (el) => el.flex_shrink_1())
      .when(terms.has(a), (el) => el.cursor_pointer().hover((e) => e.text_color(t.foreground)).on_click(() => this.open(a, terms)))
      .child(this.shortName(a, terms));
    const dot = kind === "live" ? div().size(7).flex_none().rounded(4).bg(activeInk(t))
      : div().size(7).flex_none().rounded(4).border(1).border_color(t.dim);
    const names = h_flex().flex_1().min_w(0).gap(5).items_center()
      .child(dot).child(nm(c.a, true)).child(div().flex_none().text_size(11.5).text_color(t.dim).child("↔")).child(nm(c.b, false));
    const when = div().flex_none().text_size(11).child(agoWords(l.last, minute));
    const lines = [`${peerName(c.a, terms)} ↔ ${peerName(c.b, terms)}`, `${l.n} message${l.n === 1 ? "" : "s"} since ${clock(l.since)}`];
    if (c.sender) lines.push(`Last message: ${peerName(c.sender, terms)} → ${peerName(c.sender === c.a ? c.b : c.a, terms)}, ${agoWords(l.last, minute)}`);
    if (!l.openable) lines.push("(seen from one side only)");
    const item = this.removeItem(c, terms);
    if (item) lines.push("Right click: Remove link");
    const row = narrow
      ? v_flex().w_full().gap(1).child(names.w_full()).child(h_flex().w_full().justify_end().child(when))
      : h_flex().w_full().h(22).gap(8).items_center().child(names).child(when);
    return div().id(`c-${l.a}-${l.b}`).w_full().pl(6).pr(4).py(narrow ? 3 : 0).rounded(4).text_color(ink)
      .when(kind === "offline", (el) => el.opacity(0.6)).hover((el) => el.bg(t.hover))
      .tooltip(lines.join("\n"))
      .on_mouse_down("right", () => {
        if (item) openOverlay({ mod: "my-peers", kind: "popup", width: 260, height: 41, props: { peerMenu: [item] } });
      })
      .child(row);
  }

  section(t, kind, title, tip, list, terms, minute, narrow) {
    if (!list.length) return null;
    const folds = kind === "quiet";
    const open = !folds || this.quietOpen !== false;
    return v_flex().w_full().gap(1)
      .child(h_flex().id(`sec-${kind}`).w_full().h(20).gap(5).items_center().text_size(11).text_color(t.muted)
        .when(Boolean(tip), (el) => el.tooltip(tip))
        .when(folds, (el) => el.cursor_pointer().hover((e) => e.text_color(t.foreground))
          .on_click((_e, cx) => { this.quietOpen = !open; cx.notify(); })
          .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(10).flex_none()))
        .child(`${title} (${list.length})`))
      .when(open, (el) => el.children(list.map((c) => this.conversationRow(t, c, kind, terms, minute, narrow))));
  }

  footer(t, alone, terms) {
    if (!alone.length) return null;
    const n = alone.length;
    return v_flex().w_full().flex_none().px(10).py(6).gap(4).border_t(1).border_color(t.border)
      .child(h_flex().id("alone").gap(6).items_center().text_size(11.5).text_color(t.muted)
        .cursor_pointer().hover((e) => e.text_color(t.foreground))
        .on_click((_e, cx) => { this.aloneOpen = !this.aloneOpen; cx.notify(); })
        .child(svg(`mods/workspace-chrome/chevron-${this.aloneOpen ? "down" : "right"}.svg`).size(11).flex_none())
        .child(`${n} more session${n === 1 ? "" : "s"} with no conversation`))
      .when(this.aloneOpen, (el) => el.child(v_flex().gap(2).pl(17)
        .children(alone.map((a) => div().id(`alone-${a}`).h(20).min_w(0).truncate().text_size(11.5).text_color(t.muted)
          .cursor_pointer().hover((e) => e.text_color(t.foreground)).on_click(() => this.open(a, terms))
          .child(peerName(a, terms))))));
  }

  render() {
    const t = theme();
    if (props()?.peerMenu) return this.peerMenu(t);
    const all = terminals();
    const terms = new Map(all.map((x) => [x.address, x]));
    const minute = nowMinutes();
    // Not before this core's id is known: until then a local peer would read as "<core8>/<t>", and the empty state
    // would flicker.
    const known = Boolean(this.peerCtx?.own);
    this.links = known ? peerLinks(all, { ...this.peerCtx, now: minute }) : [];
    const ms = this.peerCtx?.machines ?? [];
    const g = known ? groups(this.links, terms) : { groups: [], others: [], conversations: { live: [], quiet: [], offline: [] }, sessions: [], alone: [] };
    const w = this.width ?? 330;
    const narrow = w < NARROW;
    const cols = { role: !narrow && g.groups.length > 0, roleW: g.others.some((o) => o.role) || g.groups.some((gr) => Object.keys(gr.children ?? {}).length) ? 120 : 82, state: w >= WIDE };
    const boxes = [];
    const tips = explainTips(this.peerCtx?.th);
    for (const [i, gr] of g.groups.entries()) {
      const o = gr.orchestrator, x = terms.get(o);
      const title = [div().text_color(t.muted).child("GROUP coordinated by"), div().text_color(t.ansi3 ?? t.accent).child("★"),
        div().min_w(0).truncate().text_color(t.foreground).child(x ? sessionName(x) : o)];
      // Each session's children right under it, indented one step per generation.
      const withKids = (a, role, tip, depth) => [
        this.sessionRow(t, `g${i}`, a, role, cols, terms, minute, ms, tip).pl(14 * depth),
        ...(gr.children?.[a] ?? []).flatMap((k) => withKids(k, `child of ${terms.has(a) ? sessionName(terms.get(a)) : a}`, null, depth + 1))];
      const rows = [...withKids(o, "coordinator", tips.coordinator, 0),
        ...gr.members.flatMap((a) => withKids(a, "member", tips.member, 0))];
      if (!gr.members.length) rows.push(div().h(18).pl(18).text_size(11).text_color(t.dim).child("no members yet"));
      boxes.push(this.box(t, `g${i}`, title, tips.group, rows, boxes.length === 0, cols));
    }
    if (g.others.length) {
      const title = [div().text_color(t.muted).child(g.groups.length ? "NOT IN A GROUP" : "SESSIONS")];
      boxes.push(this.box(t, "others", title, g.groups.length ? tips.others : tips.sessions, g.others.map((o) => this.sessionRow(t, "o", o.address, o.role, cols, terms, minute, ms)),
        boxes.length === 0, cols));
    }
    const offline = [...new Set(g.sessions.map(columnOf))].filter((c) => c && ms.some((m) => m.name === c && m.state !== "connected"));
    const computers = [...(this.ownMachine ? [`This computer is ${this.ownMachine}.`] : []), ...offline.map((c) => `${c} is offline.`)].join(" ");
    const cv = g.conversations;
    const quietMin = this.peerCtx?.th?.active_minutes ?? 10;
    const talking = cv.live.length + cv.quiet.length + cv.offline.length > 0;
    const content = v_flex().w_full().px(10).pt(10).pb(8).gap(10)
      .child(div().text_size(11.5).text_color(t.muted).child("Agent sessions that message each other."))
      .children(boxes)
      .when(Boolean(computers), (el) => el.child(div().text_size(11).text_color(t.dim).child(computers)))
      .when(talking, (el) => el.child(v_flex().w_full().gap(4)
        .child(h_flex().id("conversations").w_full().h(18).items_center().justify_between().text_size(11).text_color(t.dim)
          .tooltip("Conversations where neither side is Claude Code are not shown.")
          .child(div().font_semibold().child("CONVERSATIONS")).child(div().text_size(10.5).child("last message")))
        .children([
          this.section(t, "live", "Live now", tips.live, cv.live, terms, minute, narrow),
          this.section(t, "quiet", `Quiet for over ${quietMin} min`, tips.quiet, cv.quiet, terms, minute, narrow),
          this.section(t, "offline", "Computer offline", null, cv.offline, terms, minute, narrow),
        ].filter(Boolean))));
    const empty = known && !talking && !g.groups.length;
    const footer = this.footer(t, g.alone, terms);
    return v_flex().id("peers-root").size_full().min_w(0)
      .on_size_change((size, cx) => {
        const nw = Math.round(size.width);
        if (nw !== this.width) { this.width = nw; cx.notify(); }
      })
      .child(v_flex().id("peers-rows").flex_1().min_h(0).overflow_y_scrollbar()
        .when(known && !empty, (el) => el.child(content))
        .when(empty, (el) => el.child(v_flex().w_full().px(20).py(28).gap(8).items_center()
          .child(div().text_size(12.5).text_color(t.muted).child("No sessions are talking yet"))
          .child(div().w_full().text_center().text_size(11).text_color(t.dim)
            .child("A link appears when a session sends another one a message with hc send (not to its own parent or children).")))))
      .when(Boolean(footer), (el) => el.child(footer));
  }
}
