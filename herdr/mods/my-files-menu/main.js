// Context menu of the Files panel (right click on the tree). Opened by ops.js of
// herdr/mods/my-files with props { from, path, dir, name, isRoot, canPaste, local };
// choosing publishes shared("my-files.op") = { op, path, dir, from, t }, handled only by the
// panel copy whose copyId is `from` (common.js → runOp). ↑/↓ move, Enter chooses, Esc closes.
import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { props, closeOverlay, theme, setShared } from "herdr";

/** [label, op, enabled, shortcut] or "-" (separator). */
function items(p) {
  const item = !p.isRoot;   // a row (not the tree's background, which is the root)
  return [
    ["New file", "new-file", true, ""],
    ["New folder", "new-folder", true, ""],
    "-",
    ["Rename", "rename", item, "F2"],
    ["Duplicate", "duplicate", item, ""],
    "-",
    ["Copy", "copy", item, "Ctrl+C"],
    ["Cut", "cut", item, "Ctrl+X"],
    ["Paste", "paste", Boolean(p.canPaste), "Ctrl+V"],
    "-",
    ["Copy path", "copy-path", true, ""],
    ["Open outside", "open-outside", Boolean(p.local), ""],
    "-",
    ["Delete", "delete", item, "Del"],
  ];
}

export default class FilesMenu extends View {
  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.handle.focus();
    this.at = -1;
  }

  enabled() { return items(props() ?? {}).filter((it) => it !== "-" && it[2]); }

  choose(it) {
    const p = props() ?? {};
    if (!it || !it[2]) return;
    closeOverlay(p.overlay);
    setShared("my-files.op", { op: it[1], path: p.path, dir: p.dir, from: p.from, t: Date.now() });
  }

  render() {
    const t = theme();
    const p = props() ?? {};
    const list = items(p), live = this.enabled();
    const current = live[this.at] ?? null;
    return v_flex().id("my-files-menu").track_focus(this.handle)
      .w_full().min_h(0).p(5).bg(t.popover).text_color(t.foreground).text_size(12.8)
      .on_key_down((e, cx) => {
        const n = live.length;
        if (!n) return;
        if (e.key === "down") this.at = (this.at + 1) % n;
        else if (e.key === "up") this.at = this.at < 0 ? n - 1 : (this.at + n - 1) % n;
        else if (e.key === "enter") { this.choose(live[this.at]); return; }
        else if (e.key === "escape") { closeOverlay(p.overlay); return; }
        else return;
        cx.stop_propagation();
        cx.notify();
      })
      .child(div().px(8).pt(2).pb(4).text_size(11).text_color(t.dim).truncate().child(p.name ?? ""))
      .children(list.map((it, i) => it === "-"
        ? div().mx(7).my(4).h(1).bg(t.border)
        : h_flex().id(`am-${i}`).h(28).px(8).gap(9).rounded(7).items_center().justify_between()
          .when(it === current, (el) => el.bg(t.hover))
          .when(it[2], (el) => el.cursor_pointer().hover((s) => s.bg(t.hover)).on_click(() => this.choose(it)))
          .text_color(it[2] ? (it[1] === "delete" ? t.ansi1 : t.foreground) : t.dim)
          .child(div().child(it[0]))
          .child(div().text_size(11).text_color(t.dim).child(it[3]))));
  }
}
