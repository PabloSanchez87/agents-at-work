import { View, div, svg, image } from "gpui-kit";
import { h_flex, ScrollHandle } from "gpui-base";
import { exec, spaces, panes, terminals, run, openOverlay, closeOverlay, theme, window, shared, setShared, layout, settings, nextCommand, checking } from "herdr";
import { watchAgents } from "./blocked-watch.js";
import { openWatch } from "./grid.js";
import { watchPlan, claudeAccounts } from "./plan.js";
import { watchServices } from "./services.js";
import { watchResources, systemBox } from "./resources.js";
import { DATA } from "./pills.js";
import { watchGrant, grantBox } from "./grant.js";
import { watchCodex } from "./codex.js";
import { watchAgy } from "./agy.js";
import { buildBoxes } from "./providers.js";
import { watchGithub, buttonDot } from "./github.js";
import { pasteSuggested, pastePicked } from "./bang.js";
import { resolveName } from "./names.js";
import { watchNames } from "./name-watch.js";

// my-tabs: the tab bar of the "my" layout. Base: tabs-ports (herdr-ports, Apache-2.0),
// which in turn clones Herdr 0.1.15's "tabs". Adds one button per panel of the layout's
// "panel-body" stack: Files, Git, GitHub, Ports and Peers.

// block id in the stack → label and icon. Only drawn if the block exists in the layout.
const PANELS = [
  { id: "files", label: "Files", icon: "mods/my-files/icons/folder.svg" },
  { id: "changes", label: "Git", icon: "mods/changes/changes.svg" },
  { id: "github", label: "GitHub", icon: "mods/github/icons/github.svg" },
  { id: "ports", label: "Ports", icon: "mods/ports/ports.svg" },
  { id: "peers", label: "Peers", icon: "mods/my-peers/peers.svg" },
];

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// The panels of a module that is not installed here (~/.config/my-herdr/modules, written by the installers) are
// not offered. Read once: installing ends with a reload.
const PANEL_MODULE = { peers: "machines" };
const READ_MODULES = 'cat "${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/modules" 2>/dev/null';

// Shows a panel (or closes it if it was already visible).
function toggle(id, on) {
  if (on) { run("layout.hide", { id: "panel" }); return; }
  run("layout.select", { stack: "panel-body", child: id });
  run("layout.show", { id: "panel" });
  if (id === "files") run("my-files.focus-side"); // the Files panel takes the keyboard
}

// Agents button and Ctrl+Shift+M: opens "Watch agents" or, if it is already open, closes it (like the panels).
// my-watch stores the window id in shared "my-watch.overlay" while it is open.
function toggleWatch() {
  const ov = /** @type {any} */ (shared("my-watch.overlay"));
  if (ov) { closeOverlay(ov); setShared("my-watch.overlay", null); }
  else openWatch();
}

export default class Tabs extends View {
  // The bottom bar's boxes (grant, System, Claude, Codex, Antigravity: providers.js) for the status bar (mod
  // my-status), which draws them. Only when they change: shared is written to disk and repaints every mod.
  publishBoxes() {
    if (window()?.visible === false) return;   // hidden: no shared writes (it is written to disk); shown again, it catches up
    const boxes = buildBoxes({ system: systemBox(this), claude: claudeAccounts(this), codex: /** @type {any} */ (this).codex, agy: /** @type {any} */ (this).agy, grant: grantBox(this) },
      Math.round(Date.now() / 1000));
    const json = JSON.stringify(boxes);
    if (json !== this.boxesJson) { this.boxesJson = json; setShared(DATA, boxes); }
  }

  init(_props, cx) {
    this.pressed = null;
    this.scroll = ScrollHandle.new();
    this.panels = JSON.parse(localStorage.getItem("panels") ?? "{}");
    this.notInstalled = checking() ? [] : null;   // null until read: such a button waits, so it never flashes
    if (!checking()) cx.spawn(async (cx) => {
      try {
        const text = (await exec("sh", ["-c", READ_MODULES])).stdout;
        this.notInstalled = Object.keys(PANEL_MODULE).filter((id) => new RegExp(`^${PANEL_MODULE[id]}=off\\s*$`, "m").test(text));
        cx.notify();
      } catch (e) { this.notInstalled = []; console.warn(`my-tabs: modules: ${e?.message ?? e}`); }
    });
    if (!checking()) { watchAgents(cx); watchNames(cx); }   // blocked agents; F2 names into my.name (name-watch.js)
    if (!checking()) watchPlan(this, cx);   // Claude plan usage (plan.js)
    if (!checking()) watchServices(this, cx);    // this PC's ports per space (services.js)
    if (!checking()) watchResources(this, cx);   // CPU, RAM and disk, and notices (resources.js)
    if (!checking()) watchGrant(this, cx);       // the publish grant and when it ends (grant.js)
    if (!checking()) watchCodex(this, cx);       // Codex usage per account (codex.js)
    if (!checking()) watchAgy(this, cx);         // Antigravity usage per account, every 5 min (agy.js)
    if (!checking()) cx.timer.every(60000, (cx) => { if (window()?.visible !== false) cx.notify(); });   // ages and passed resets move on (not while hidden)
    if (!checking()) watchGithub(this, cx);      // repo news for the GitHub dots (github.js)
    // Windows do not survive a restart: a stored "Watch agents open" mark is stale.
    if (!checking() && shared("my-watch.overlay")) setShared("my-watch.overlay", null);
    // Keyboard commands (keys.json): "my-tabs.<panel>" opens or closes that panel.
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        // An exception must not kill the loop: without it, the mod has no shortcuts until a reload.
        try {
          const body = find(layout(), "panel-body"), shownNow = !find(layout(), "panel")?.hidden;
          if (c === "viewer-pick") { // palette: "Files: Open document…"
            toggle("files", false);
            setShared("my-files.pick", Date.now());
          } else if (c === "watch") { // watch mode: the focused agent's children in a grid (open/close)
            toggleWatch();
          } else if (c === "watch-all") { // notice of several blocked: all live agents
            openWatch(null);
          } else if (c === "paste-suggested-command") { // the agent's last "! cmd" into its prompt, never Enter
            await pasteSuggested(cx);
          } else if (c === "paste-command") { // the my-commands dialog's pick (bang.js), never Enter
            pastePicked(cx);
          } else if (c === "watch-refresh") { // the window's Refresh: same parent, new list
            openWatch(shared("my-watch.parent") ?? null);
          } else if (PANELS.some(p => p.id === c) && !this.notInstalled?.includes(c)) {
            toggle(c, shownNow && body?.active === c);
          }
        } catch (e) {
          console.error(`my-tabs: command "${c}" failed: ${e?.stack ?? e}`);
        }
        cx.notify();
      }
    });
  }

  // The side panel is remembered per space: on a space change the one it had is shown
  // (closed if it never had one), and opening or closing it records it.
  syncPanel(space, panel, body, enabled) {
    if (!space || !panel) return;
    const now = panel.hidden ? null : body?.active ?? null;
    if (space.id !== this.space) {
      const first = this.space === undefined;
      this.space = space.id; this.pending = null;
      if (!(first && !(space.id in this.panels))) {
        const raw = this.panels[space.id] ?? null;
        // old stored ids (archivos, file-preview, visor) → the unified panel
        const stored = ["archivos", "file-preview", "visor"].includes(raw) ? "files" : raw, want = enabled.includes(stored) ? stored : null;
        if (want !== now) {
          this.pending = { want, until: Date.now() + 1000 };
          if (want) { run("layout.select", { stack: "panel-body", child: want }); run("layout.show", { id: "panel" }); }
          else run("layout.hide", { id: "panel" });
          return;
        }
      }
    }
    // Until the restore is applied (or something else wins), the old state is not a choice.
    if (this.pending) {
      if (this.pending.want !== now && Date.now() < this.pending.until) return;
      this.pending = null;
    }
    if (this.panels[space.id] === now) return;
    this.panels[space.id] = now;
    localStorage.setItem("panels", JSON.stringify(this.panels));
  }

  render() {
    const t = theme();
    if (!checking()) this.publishBoxes();
    const space = spaces().find(p => p.active);
    const shown = space?.tabs ?? [];
    const active = shown.findIndex(tab => tab.active);
    const selected = shown[active]?.id;
    if (selected !== this.selected || active !== this.selectedIndex) {
      this.selected = selected;
      this.selectedIndex = active;
      if (active >= 0) this.scroll.scroll_to_item(active);
    }
    const stop = (_e, cx) => cx.stop_propagation();
    const button = (id, label, action) => div().id(id).size(26).flex_none().flex().items_center().justify_center().rounded(6).text_color(t.dim).hover(s => s.bg(t.hover).text_color(t.foreground))
      .on_mouse_down("left", stop).on_click(action).child(label);
    const terms = terminals();
    const item = (c, i) => {
      const agentPane = panes().find(p => p.tab === c.id && p.program?.agent);
      const program = agentPane?.program ?? panes().find(p => p.tab === c.id)?.program;
      // A tab without a name of its own (the default: its number or its id): the session name of the agent inside
      // it (names.js: label my.name, hc's name, the pane's name, the title Claude Code gives its terminal). A name
      // set by hand is respected.
      const auto = /^tb\d+$/.test(c.name) || /^\d+$/.test(c.name);
      const term = agentPane?.terminal ? terms.find(x => x.address === agentPane.terminal) : null;
      const resolved = term ? resolveName({ ...term, name: term.name || agentPane?.name, title: agentPane?.title || term.title }) : "";
      const agentTitle = term ? (resolved === term.address ? "" : resolved)   // never a bare address: the program's name instead
        : (agentPane?.name || agentPane?.title || "").replace(/^#+\s*/, "").trim();
      const name = auto ? (agentTitle || program?.name || "Terminal") : c.name;
      return h_flex().id(`tab-${c.id}`).h(29).px(10).gap(7).rounded(7).items_center().flex_none().text_size(12.8)
        // Renaming, or a status dot on this tab or an earlier one, can push the active one out of view.
        .when(i <= active, el => el.on_size_change((_size, cx) => { this.scroll.scroll_to_item(active); cx.notify(); }))
        .border(1).border_color(c.active ? t.border : t.chrome).bg(c.active ? t.raised : t.chrome).text_color(c.active ? t.foreground : t.muted)
        .hover(s => s.bg(t.hover))
        .on_mouse_down("left", (e, cx) => { cx.stop_propagation(); this.pressed = i; if (e.click_count === 2) run("tab.rename", { id: c.id }); })
        .on_mouse_up("left", () => {
          const from = this.pressed; this.pressed = null;
          if (from !== null && from !== i) run("tab.move", { id: shown[from].id, index: space.tabs.findIndex(x => x.id === c.id) + 1 });
          else run("tab.select", { id: c.id });
        })
        .on_mouse_down("right", (_e, cx) => { cx.stop_propagation(); openOverlay({ mod: "menu", kind: "popup", width: 200, props: { tab: "tab", target: { id: c.id, space: space.id } } }); })
        .when(Boolean(program?.icon), el => el.child(program.tint ? svg(program.icon).size(14).text_color(t.muted) : image(program.icon).size(14)))
        .when(auto && Boolean(agentTitle), el => el.tooltip(agentTitle))
        .child(div().max_w(170).truncate().child(c.zoomed ? `${name} Z` : name))
        .when(c.status === "working", el => el.child(svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900)))
        .when(c.status === "blocked" || c.status === "done", el => el.child(div().size(6).rounded(3).bg(t[c.status])))
        .when(c.active, el => el.child(div().id(`close-${c.id}`).text_color(t.dim).on_mouse_down("left", stop).on_click((_e, cx) => { cx.stop_propagation(); run("tab.close", { id: c.id }); }).child(svg("mods/pane/close.svg").size(12))));
    };
    const root = /** @type {any} */ (layout()), sidebar = find(root, "sidebar"), w = window();
    // Old stored rails or a narrow sidebar can be smaller than the window buttons.
    const lightsPadding = w?.platform === "macos" && w.titlebar === "none" && !w.fullscreen && root?.traffic_lights
      ? Math.max(10, (root.traffic_lights[0] + 64) / /** @type {number} */ (settings().zoom) - (sidebar?.hidden ? 0 : sidebar?.size?.px ?? 0))
      : 10;
    const panel = find(root, "panel"), body = find(root, "panel-body");
    // Available panels: those that exist in the layout. Settings (workspace.panels) only knows
    // Files and Changes; if one of those two is turned off there, it is respected.
    const off = ["changes"].filter(id => !(/** @type {any} */ (shared("workspace.panels")) ?? ["files", "changes"]).includes(id));
    const enabled = PANELS.map(p => p.id).filter(id => find(root, id) && !off.includes(id) && !this.notInstalled?.includes(id));
    this.syncPanel(space, panel, body, enabled);
    const panelButton = (p) => {
      const on = Boolean(panel && !panel.hidden && body?.active === p.id);
      const badge = p.id === "ports" && (/** @type {any} */ (shared("ports.unseen")) ?? 0) > 0; // new port not seen yet
      // GitHub: red if the last Actions run failed, blue if there are new issues or PRs (mod github).
      const gh = p.id === "github" ? buttonDot(/** @type {any} */ (this).githubRepo) : null;
      const ghColor = gh === "red" ? t.blocked : gh === "new" ? t.ansi4 : null;   // the theme's blue (the accent may be yellow)
      return h_flex().id(`panel-${p.id}`).relative().h(26).px(8).gap(5).flex_none().items_center().rounded(6)
        .text_size(12).bg(on ? t.selected : t.chrome).text_color(on ? t.foreground : t.muted)
        .hover(s => s.bg(t.hover)).on_mouse_down("left", stop)
        .on_click(() => toggle(p.id, on))
        .child(svg(p.icon).size(14)).child(p.label)
        .when(badge && !on, el => el.child(div().absolute().top(4).right(3).size(6).rounded(3).bg(t.working)))
        .when(Boolean(ghColor), el => el.child(div().absolute().top(4).right(3).size(6).rounded(3).bg(ghColor)));
    };
    return h_flex().size_full().min_w(0).px(10).pl(lightsPadding).gap(3).items_center().bg(t.chrome).border_b(1).border_color(t.border)
      .on_mouse_up("left", () => { this.pressed = null; })
      .on_scroll_wheel(e => { if (Math.abs(e.delta.y) >= 1) run(e.delta.y > 0 ? "tab.prev" : "tab.next"); })
      .child(h_flex().id("tab-scroll").flex_1().min_w(0).h_full().items_center().gap(3).overflow_x_scrollbar().track_scroll(this.scroll)
        .on_size_change((_size, cx) => { if (active >= 0) { this.scroll.scroll_to_item(active); cx.notify(); } })
        .children(shown.map(item)))
      .child(button("tab-new", "+", () => openOverlay({ mod: "new-menu", kind: "popup", width: 250, height: 512 })))
      .children(PANELS.filter(p => enabled.includes(p.id) && (this.notInstalled || !PANEL_MODULE[p.id])).map(panelButton))
      // Watch mode (my-watch): the live terminals of the focused agent's children.
      .child(h_flex().id("watch-agents").h(26).px(8).gap(5).flex_none().items_center().rounded(6)
        .text_size(12).bg(shared("my-watch.overlay") ? t.selected : t.chrome).text_color(shared("my-watch.overlay") ? t.foreground : t.muted)
        .hover(s => s.bg(t.hover)).on_mouse_down("left", stop)
        .on_click(() => toggleWatch())
        .child(svg("mods/my-watch/agents.svg").size(14)).child("Agents"))
      .when(w?.buttons, el => el.child(button("minimize", w.platform === "windows" ? svg("mods/my-tabs/win-min.svg").size(16) : "−", () => run("window.minimize")))
        .child(button("maximize", w.platform === "windows" ? svg(`mods/my-tabs/${w.maximized ? "win-restore" : "win-max"}.svg`).size(16) : "□", () => run("window.maximize")))
        .child(button("close-window", w.platform === "windows" ? svg("mods/my-tabs/win-close.svg").size(16) : svg("mods/pane/close.svg").size(13), () => run("window.close"))));
  }
}
