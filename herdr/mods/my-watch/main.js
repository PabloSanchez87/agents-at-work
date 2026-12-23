// my-watch: the bars of the "watch mode" window. my-tabs opens it (command "my-tabs.watch"), and works
// out which terminals to show and the grid in herdr/mods/my-tabs/grid.js: a mod command only reaches a
// visible copy, and this one is only visible with the window open.
// Props: { terminal } → a cell's bar: name, status, context (Claude Code status line,
//          ~/.cache/my-herdr/cc/<terminal>.json, see claude/statusline.py), Open in tab and Peek.
//        { terminal, compact } → the same, with icon-only buttons (narrow cells).
//        { list, depth, grid } → with more than 6 agents: one row per agent with the same as the
//          bar, sorted live by urgency (blocked, done, working, idle); depth indents the
//          grandchildren and grid marks those in the grid.
//        { header, parent, shown, total, children, gridWhat } → top bar: what is shown, Refresh and close.
//        { empty } → an empty grid slot.
// In the cells of a window with a layout, init's parameter arrives empty: the source is props().
// Closing or killing agents is left out on purpose.
import { View, div, svg, image } from "gpui-kit";
import { h_flex } from "gpui-base";
import { agents, terminals, panes, run, theme, props, closeOverlay, exec, checking, shared, setShared } from "herdr";

const WORDS = { working: "working", blocked: "blocked", done: "done", idle: "idle" };

// Copied from Herdr 0.1.20's mods (Apache-2.0).
function icon(p, size, color) {
  if (!p?.icon) return null;
  return p.tint ? svg(p.icon).size(size).flex_none().text_color(color) : image(p.icon).w(size).h(size).flex_none();
}
// That terminal's status line file (numbers only). With exec, because in the Windows app in WSL mode
// fs does not reach the distro's home (https://github.com/herdrdev/herdr-app/issues/1735).
const READ = 'cat "${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/cc/$1.json" 2>/dev/null';
// The list: every file in a single call, one "<terminal>\t<json>" line per terminal.
const READ_MANY = 'd="${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/cc"; for a; do printf "%s\\t" "$a"; tr -d "\\n" < "$d/$a.json" 2>/dev/null; echo; done';
const RANK = { blocked: 0, done: 1, working: 2, idle: 3 };   // as in herdr/mods/my-tabs/grid.js
const ADDR = /^[A-Za-z0-9_-]+$/;
const EVERY = 10000;
// The snapshot format this reader understands (claude/statusline.py); other versions are ignored.
const VERSION = 4;
export const snapshot = (d) => (d && d.v === VERSION ? d : null);
const thousands = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : `${Math.round(n / 1e3)}k`);

// twin of my-tabs/names.js resolveName: tests/test_my_tabs_names.py checks it (the pane name stays as a fallback).
function nameOf(k, a) {
  const clean = (s) => (s ?? "").replace(/^[^\p{L}\p{N}_(\["'¿¡]+/u, "").trim();
  for (const v of [k?.labels?.["my.name"], k?.name, a?.pane_name, clean(a?.title || k?.title)]) if (typeof v === "string" && v.trim()) return v.trim();
  return k?.address || "?";
}

export default class Watch extends View {
  // When the window closes (Close, Esc, layout change): it is no longer open. Only if the mark is its own
  // (on refresh, the new window may have set it already).
  async close(_cx) {
    if (this.ov && shared("my-watch.overlay") === this.ov) setShared("my-watch.overlay", null);
  }

  init(p, cx) {
    this.cc = null; this.ccs = {};
    const pr = props() ?? p ?? {};   // like render(): in the cells of a window with a layout, props() is the source
    if (checking()) return;
    // The window stores its id in shared "my-watch.overlay" while it is open: my-tabs' Agents button
    // closes it with that (open/close like the other buttons). close() clears it on closing.
    this.ov = pr.overlay ?? null;
    if (this.ov && shared("my-watch.overlay") !== this.ov) setShared("my-watch.overlay", this.ov);
    if (Array.isArray(pr.list)) return this.watchList(pr.list.filter((a) => ADDR.test(a)), cx);
    const addr = pr.terminal;
    if (!addr || !ADDR.test(addr)) return;
    cx.spawn(async (cx) => {
      for (;;) {
        try {
          const r = await exec("sh", ["-c", READ, "cc", addr]);
          const d = r.code === 0 && r.stdout.trim() ? snapshot(JSON.parse(r.stdout)) : null;
          if (JSON.stringify(d) !== JSON.stringify(this.cc)) { this.cc = d; cx.notify(); }
        } catch (e) {
          console.error(`my-watch: context of ${addr}: ${e?.message ?? e}`);
        }
        // If the "window open" mark was lost (mod reload, or the new window of a Refresh with the same
        // id as the old one), it is restored: the Agents button closes it again.
        if (this.ov && !shared("my-watch.overlay")) setShared("my-watch.overlay", this.ov);
        await cx.sleep(EVERY);
      }
    });
  }

  // Context of every row in the list, every EVERY ms.
  watchList(list, cx) {
    if (!list.length) return;
    cx.spawn(async (cx) => {
      for (;;) {
        try {
          const r = await exec("sh", ["-c", READ_MANY, "cc", ...list]);
          const all = {};
          for (const line of r.stdout.split("\n")) {
            const i = line.indexOf("\t");
            if (i < 0) continue;
            try { const d = line.slice(i + 1).trim(); const s = d ? snapshot(JSON.parse(d)) : null; if (s) all[line.slice(0, i)] = s; } catch { /* file half written */ }
          }
          if (JSON.stringify(all) !== JSON.stringify(this.ccs)) { this.ccs = all; cx.notify(); }
        } catch (e) {
          console.error(`my-watch: context of the list: ${e?.message ?? e}`);
        }
        await cx.sleep(EVERY);
      }
    });
  }

  // "ctx 49% (488k)" and, if the prompt cache expired, "cold cache": thresholds as in the status line.
  context(t, c = this.cc) {
    if (!c || c.ctx_pct == null) return null;
    const pct = c.ctx_pct, col = pct >= 90 ? t.blocked : pct >= 70 ? t.working : t.muted;
    const txt = `ctx ${Math.round(pct)}%` + ((c.ctx_tokens ?? 0) > 200000 ? ` (${thousands(c.ctx_tokens)})` : "");
    const cold = c.cache_warm === false && (c.cache_reload_tokens ?? 0) >= 50000;
    return h_flex().id("ctx").flex_none().gap(6).items_center()
      .tooltip(`Context used, measured against auto-compact${c.model ? ` · ${c.model}` : ""}`)
      .child(div().text_color(col).child(txt))
      .when(cold, (el) => el.child(div().text_color(t.working).child("cold cache")));
  }

  // compact: icon only, with the text as tooltip.
  button(t, id, label, onClick, iconPath, compact = false) {
    return h_flex().id(id).h(22).px(compact ? 5 : 8).gap(5).items_center().flex_none().rounded(5).text_size(12)
      .text_color(t.muted).cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((_e, cx) => { cx.stop_propagation(); onClick(); })
      .when(Boolean(iconPath), (el) => el.child(svg(iconPath).size(13)))
      .when(compact && Boolean(iconPath), (el) => el.tooltip(label))
      .when(!compact || !iconPath, (el) => el.child(label));
  }

  render() {
    const t = theme();
    const p = props() ?? {};
    if (p.empty) return div().size_full().bg(t.chrome);
    if (p.header) return this.header(t, p);
    if (Array.isArray(p.list)) return this.list(t, p);
    return this.row(t, p.terminal, this.cc, { id: "bar", compact: Boolean(p.compact) })
      .size_full().px(10).border_b(1).border_color(t.border);
  }

  // A row: a cell's bar or a list row. Returns the h_flex without a size.
  row(t, addr, cc, { id, depth = 0, inGrid = false, compact = false }, k = terminals().find((x) => x.address === addr), a = agents().find((x) => x.address === addr)) {
    const st = a?.status ?? k?.status ?? null;
    const color = st ? (t[st] ?? t.dim) : t.dim;
    const home = panes().some((x) => x.terminal === addr);
    return h_flex().id(id).gap(8).items_center().bg(t.chrome).text_size(12.5)
      .when(depth > 1, (el) => el.child(div().flex_none().w(12 * (depth - 1)).text_color(t.dim).child("└")))
      .child(icon(k?.program, 14, t.foreground) ?? div())
      .child(div().min_w(90).truncate().text_color(t.foreground).child(nameOf(k, a)))   // the name is not swallowed whole
      .child(div().flex_none().text_color(t.dim).child(addr ?? ""))
      .when(st === "working", (el) => el.child(svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(color).spin(900)))
      .when(st && st !== "working", (el) => el.child(div().size(7).flex_none().rounded(4).bg(color)))
      .child(div().flex_none().text_color(color).child(st ? WORDS[st] ?? st : k ? "no status" : "ended"))
      .children([this.context(t, cc)].filter(Boolean))
      .when(inGrid, (el) => el.child(div().flex_none().text_color(t.dim).text_size(11).child("· grid")))
      .child(div().flex_1())
      .child(this.button(t, `keep-${addr}`, home ? "Go to tab" : "Open in tab",
        () => run(home ? "pane.focus" : "terminal.keep", { terminal: addr }), "mods/my-watch/tab.svg", compact))
      .child(this.button(t, `peek-${addr}`, "Peek", () => run("terminal.peek", { terminal: addr }), "mods/my-watch/eye.svg", compact));
  }

  // The list (more than 6): one row per agent, re-sorted live by urgency; at equal urgency,
  // the order the window was opened with.
  list(t, p) {
    const ks = terminals(), as = agents(), grid = new Set(p.grid ?? []);
    const info = p.list.map((addr, i) => {
      const k = ks.find((x) => x.address === addr), a = as.find((x) => x.address === addr);
      const st = a?.status ?? k?.status ?? null;
      return { addr, i, k, a, r: st ? RANK[st] ?? 4 : k ? 4 : 5 };
    }).sort((x, y) => x.r - y.r || x.i - y.i);
    return div().id("list").size_full().flex().flex_col().bg(t.chrome).border_l(1).border_color(t.border).overflow_y_scrollbar()
      .children(info.map(({ addr, k, a }) => this.row(t, addr, this.ccs[addr] ?? null,
        { id: `row-${addr}`, depth: p.depth?.[addr] ?? 0, inGrid: grid.has(addr), compact: true }, k, a)
        .flex_none().h(30).px(10).border_b(1).border_color(t.border)));
  }

  header(t, p) {
    const parent = p.parent ? terminals().find((x) => x.address === p.parent) : null;
    const who = p.children ? `Agents under ${parent?.name ? `${parent.name} (${p.parent})` : p.parent}` : "All live agents";
    const more = p.total > p.shown
      ? ` · ${p.total} agents · grid: ${p.gridWhat === "blocked" ? `the ${p.shown} blocked` : `the ${p.shown} most urgent`}`
      : "";
    const none = p.shown === 0 ? " · nothing to watch" : "";
    return h_flex().size_full().px(12).gap(8).items_center().bg(t.raised ?? t.chrome).border_b(1).border_color(t.border).text_size(12.5)
      .child(svg("mods/my-watch/agents.svg").size(14).flex_none().text_color(t.muted))
      .child(div().flex_none().text_color(t.foreground).child("Watch agents"))
      .child(div().min_w(0).truncate().text_color(t.muted).child(`${who}${more}${none}`))
      .child(div().flex_1())
      .child(this.button(t, "refresh", "Refresh", () => run("my-tabs.watch-refresh"), "mods/my-watch/refresh.svg"))
      .child(this.button(t, "close", "Close", () => closeOverlay(props()?.overlay)));
  }
}
