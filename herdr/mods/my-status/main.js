// my-status: copy of Herdr 0.1.20's status bar (mods/workspace-status/main.js; the original in
// herdr/upstream/mods/workspace-status) for the `my` layout. Changes: on the right it draws the boxes my-tabs
// publishes in shared "my-tabs.pills.data" (my-tabs/providers.js: grant, System, Claude, Codex, Antigravity), two
// rows at most, one column per account (a mod cannot import another mod's files: the boxes come as data); the
// palette hint takes two rows; in a narrow window boxes leave whole and the left labels truncate (fit.js).

import { View, div, svg, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { spaces, agents, theme, run, window, keys, shared, settings } from "herdr";
import { fit, PAD, GAP, BOX_GAP, HINT_MAX } from "./fit.js";

function formatShortcut(keys, mac) {
  const labels = mac
    ? { control: "⌃", alt: "⌥", shift: "⇧", platform: "⌘", function: "Fn" }
    : { control: "Ctrl", alt: "Alt", shift: "⇧", platform: "Super", function: "Fn" };
  const modifier = new Map([
    ["ctrl", "control"], ["alt", "alt"], ["shift", "shift"], ["fn", "function"],
    ["cmd", "platform"], ["super", "platform"], ["win", "platform"],
    ["secondary", mac ? "platform" : "control"],
  ]);
  const keyLabels = new Map([...Object.entries(labels), ["escape", "Esc"], ["pageup", "Page Up"], ["pagedown", "Page Down"]]);
  const lowerAscii = text => text.replace(/[A-Z]/g, letter => letter.toLowerCase());

  return (keys ?? "").split(/\p{White_Space}+/u).filter(Boolean).map(stroke => {
    const parts = stroke.split("-");
    const held = new Set();
    let key;
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      const lower = lowerAscii(part);
      const mod = modifier.get(lower);
      if (mod) {
        held.add(mod);
      } else if (i === parts.length - 1) {
        if (/^[A-Z]$/.test(part)) held.add("shift");
        key = lower;
      } else if (parts[i + 1] === "" && stroke.endsWith("-")) {
        key = "-";
        break;
      } else if (parts[i + 1].length > 1 && parts[i + 1].startsWith(">")) {
        key = part;
        i++;
      } else {
        return stroke;
      }
    }
    // A modifier-only stroke presses the first held key in GPUI's priority order.
    if (key === undefined) {
      key = ["shift", "control", "alt", "platform", "function"].find(mod => held.has(mod));
      if (key === undefined) return stroke;
      held.delete(key);
    }
    const first = [...key][0] ?? "";
    const label = keyLabels.get(key) ?? first.toUpperCase() + key.slice(first.length);
    return [...Object.keys(labels).filter(mod => held.has(mod)).map(mod => labels[mod]), label].join(mac ? "" : " ");
  }).join(", ");
}

const DATA = "my-tabs.pills.data";
// Frame and % colours: amber from 70 %, red from 90 % (as the Claude status line).
const subtle = (c) => (/^#[0-9a-fA-F]{6}$/.test(c ?? "") ? c + "8c" : c);
const color = (t, p) => (p >= 90 ? t.blocked : p >= 70 ? t.working : t.muted);

// One row: "5h → 42%" (name, arrow, %), "CPU 42%" without the arrow (arrow = false, the System box), or only
// the text (in its tone's colour) when it has no %.
function drawRow(r, t, arrow) {
  if (r.pct == null) return div().id(r.id).text_color(r.tone ? t[r.tone] ?? t.foreground : t.foreground).child(r.txt);
  return h_flex().id(r.id).gap(arrow ? 3 : 2).items_center()
    .child(div().text_color(t.dim).child(r.txt))
    .when(arrow, (el) => el.child(div().text_color(t.dim).child("→")))
    .child(div().min_w(18).text_color(color(t, r.pct)).child(`${Math.round(r.pct)}%`));
}

// One box: the provider's full-colour icon (herdr's own, as in the + menu; its name in the tooltip), then its
// columns side by side; a stale column is dimmed. System: tighter, no arrows.
function drawBox(b, t) {
  const head = b.kind === "provider"
    ? [b.icon ? div().id(`${b.id}-icon`).flex_none().tooltip(b.title).child(image(b.icon).size(14)) : div().text_color(t.dim).child(b.title)]
    : [];
  const system = b.kind === "system";
  const columns = b.columns.map((c) => h_flex().id(c.id).gap(6).items_center().tooltip(c.tooltip)
    .when(c.stale, (el) => el.opacity(0.5))
    .when(Boolean(c.label), (el) => el.child(div().text_color(t.dim).child(c.label)))
    .child(v_flex().gap(2).when(b.kind === "grant", (el) => el.items_center()).children(c.rows.slice(0, 2).map((r) => drawRow(r, t, !system)))));
  return h_flex().id(b.id).h(40).px(system ? 6 : 8).gap(system ? 5 : 8).flex_none().items_center().justify_center().rounded(6).text_size(10.5)
    .border_1().border_color(b.kind === "grant" ? t.working : subtle(t.border))
    .children([...head, ...columns]);
}

export default class WorkspaceStatus extends View {
  constructor() {
    super();
    // Natural widths, in the px a mod writes (window px / zoom), measured off-screen (measure layer in render): they
    // never depend on what fit() hides, so a hidden box is measured with its current content and nothing oscillates.
    this.m = { width: undefined, hint: undefined, agents: undefined, machine: undefined, branch: undefined, box: {} };
  }

  // The palette key as actually bound, not a hardcoded one; without a
  // binding the hint stays useful ("commands") instead of lying. Two rows (the bar is two rows high), centered:
  // the key on top, "commands" under it, so the hint stays narrow.
  hint(t, max) {
    const b = keys().find((k) => k.section === "global" && k.action === "app.palette");
    const key = formatShortcut(b?.keys, window()?.platform === "macos");
    const row = (text, color) => div().when(max != null, (el) => el.max_w(max).truncate()).text_color(color).child(text);
    return v_flex().items_center().gap(1).text_size(10.5).whitespace_nowrap()
      .when(Boolean(key), (el) => el.child(row(key, t.muted)))
      .child(row("commands", t.dim));
  }

  // A size handler storing width / zoom under this.m[key] (or this.m.box[id]).
  measure(key, id) {
    return (size, cx) => {
      const w = Math.round(size.width / (Number(settings()?.zoom) || 1));
      const store = id == null ? this.m : this.m.box;
      const k = id == null ? key : id;
      if (store[k] !== w) { store[k] = w; cx.notify(); }
    };
  }

  render() {
    const t = theme();
    const space = spaces().find(s => s.active);
    const list = agents();
    const needs = list.filter(a => a.status === "blocked").length;
    const boxes = (/** @type {any} */ (shared(DATA)) ?? []).filter((b) => b?.columns);
    const branch = space?.branch || null;
    const f = fit({ width: this.m.width, hint: this.m.hint, agents: this.m.agents, machine: this.m.machine,
      branch: branch ? this.m.branch : null, boxes: boxes.map((b) => ({ id: b.id, kind: b.kind, w: this.m.box[b.id] })) });
    const shown = new Set(f.boxes);

    const label = (id, icon, text, max) => h_flex().id(id).gap(6).items_center().flex_none().when(max != null, (el) => el.max_w(max))
      .child(svg(`mods/workspace-chrome/${icon}.svg`).size(13).flex_none()).child(div().min_w(0).truncate().child(text));
    const machine = () => label("st-machine", space?.machine ? "server" : "monitor", space?.machine ?? "This computer", f.machine);
    const branchLabel = () => label("st-branch", "branch", branch, f.branch);
    const count = () => h_flex().id("st-agents").gap(6).items_center().flex_none().child(div().size(6).rounded(3).bg(t.dim).flex_none())
      .child(div().child(`${list.length} ${list.length === 1 ? "agent" : "agents"}`))
      .when(needs > 0, el => el.child(div().flex_none().text_color(t.blocked).child(`· ${needs} ${needs === 1 ? "needs" : "need"} you`)));

    // Off-screen and invisible: every part at its natural width, whatever is shown.
    const measures = h_flex().id("st-measure").absolute().top_0().left_0().invisible().gap(8).items_center().whitespace_nowrap()
      .child(div().id("m-machine").flex_none().on_size_change(this.measure("machine")).child(label("mm-machine", space?.machine ? "server" : "monitor", space?.machine ?? "This computer", null)))
      .when(Boolean(branch), (el) => el.child(div().id("m-branch").flex_none().on_size_change(this.measure("branch")).child(label("mm-branch", "branch", branch, null))))
      .child(div().id("m-agents").flex_none().on_size_change(this.measure("agents")).child(count()))
      .child(div().id("m-hint").flex_none().on_size_change(this.measure("hint")).child(this.hint(t, null)))
      .children(boxes.map((b) => div().id(`m-${b.id}`).flex_none().on_size_change(this.measure(null, b.id)).child(drawBox(b, t))));

    return h_flex().id("status-root").size_full().px(PAD).gap(GAP).items_center().bg(t.chrome).border_t(1).border_color(t.border).text_size(11.8).text_color(t.muted)
      .on_size_change(this.measure("width"))
      .child(measures)
      // Left side: fit() gives the branch, then the machine, a max width (ellipsis); the agents count never shrinks.
      .child(h_flex().flex_1().min_w(0).overflow_hidden().gap(GAP).items_center().whitespace_nowrap()
        .child(machine())
        .when(Boolean(branch) && f.branch !== 0, el => el.child(branchLabel()))
        .child(count()))
      // Boxes leave whole (fit()), so they never overlap or push the hint.
      .when(shown.size > 0, (el) => el.child(h_flex().flex_none().gap(BOX_GAP).items_center().children(boxes.filter((b) => shown.has(b.id)).map((b) => drawBox(b, t)))))
      .child(div().id("palette").flex_none().max_w(HINT_MAX).on_click(() => run("app.palette")).child(this.hint(t, HINT_MAX)));
  }
}
