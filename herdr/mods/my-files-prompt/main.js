// Dialog of the Files panel: asks for a name (kind "name"), a choice (kind "choice") or a
// folder (kind "folder": folder browser, see folder.js).
// Opened by view.ask() of herdr/mods/my-files/common.js with props { id, kind, title, value?,
// hint?, ok?, options? }; answers with shared("my-files.answer") = { id, value, t }
// (value null = cancelled). Enter accepts, Esc cancels. Based on Herdr's "prompt" dialog.
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { props, closeOverlay, theme, setShared } from "herdr";
import { installFolder, folderKey, folderBody, folderRelease, folderChoose } from "./folder.js";

export default class FilesPrompt extends View {
  init(_props, cx) {
    const p = props() ?? {};
    this.done = false;
    this.handle = cx.focus_handle();
    if (p.kind === "folder") {
      installFolder(this, p, cx);
    } else if (p.kind === "name") {
      this.text = p.value ?? "";
      this.focused = true;
      this.input = InputState.new({ value: this.text });
      // Selects the name without the extension, as a file explorer does.
      const dot = this.text.lastIndexOf(".");
      const end = dot > 0 ? dot : this.text.length;
      if (end) this.input.set_selected_range({ start: 0, end });
      this.input.on("change", (_e, cx) => { this.text = this.input.value(); cx.notify(); });
      this.input.on("submit", () => this.answer(this.value()));
      this.input.on("focus", (_e, cx) => { this.focused = true; cx.notify(); });
      this.input.on("blur", (_e, cx) => { this.focused = false; cx.notify(); });
      this.input.focus();
      cx.timer.after(600, () => this.input.focus());
    } else {
      this.handle.focus();
    }
  }

  answer(value) {
    if (this.done) return;
    this.done = true;
    const p = props() ?? {};
    setShared("my-files.answer", { id: p.id, value, t: Date.now() });
    closeOverlay(p.overlay);
  }

  /** The field's text when accepting (the change event may not have arrived yet). */
  value() { return (this.input?.value() ?? this.text ?? "").trim() || null; }

  close() { this.answer(null); folderRelease(this); }

  render() {
    const t = theme();
    const p = props() ?? {};
    const button = (id, text, kind, action) => {
      const primary = kind === "primary", danger = kind === "danger";
      const bg = danger ? t.ansi1 : primary ? t.solid : t.raised;
      return h_flex().id(id).h(32).px(14).items_center().rounded(8)
        .border_1().border_color(primary || danger ? bg : t.input).bg(bg)
        .text_color(primary ? t.solid_foreground : danger ? t.background : t.foreground).text_size(12.5).font_medium().cursor_pointer()
        .hover(s => s.opacity(0.88)).on_click(action).child(text);
    };
    const buttons = p.kind === "folder"
      ? [button("fp-cancel", "Cancel", null, () => this.close()), button("fp-ok", p.ok ?? "Open", "primary", () => folderChoose(this))]
      : p.kind === "name"
      ? [button("fp-cancel", "Cancel", null, () => this.close()), button("fp-ok", p.ok ?? "OK", "primary", () => this.answer(this.value()))]
      : [button("fp-cancel", "Cancel", null, () => this.close()),
         ...(p.options ?? []).map((o, i) => button(`fp-opt-${i}`, o.label, o.danger ? "danger" : o.primary ? "primary" : null, () => this.answer(o.value)))];
    return v_flex().id("my-files-prompt").track_focus(this.handle)
      .on_key_down((e, cx) => {
        if (e.key === "escape") { this.close(); cx.stop_propagation(); }
        else if (p.kind === "folder") { if (folderKey(this, e, cx)) cx.stop_propagation(); }
        else if (e.key === "enter" && p.kind !== "name") {
          const def = (p.options ?? []).find((o) => o.primary) ?? null;
          if (def) { this.answer(def.value); cx.stop_propagation(); }
        }
      })
      .w_full().min_h(0).p(18).gap(12).bg(t.popover).text_color(t.foreground)
      .child(h_flex().items_center().child(div().flex_1().text_size(15).font_semibold().child(p.title ?? ""))
        .child(div().text_size(11).text_color(t.dim).child("Esc")))
      .when(p.kind === "folder", el => el.flex_1().size_full().child(folderBody(this, t, p)))
      .when(p.kind === "name", el => el.child(Input.new(this.input).h(36).px(10).rounded(9).border_1()
        .border_color(this.focused ? t.accent : t.input).bg(t.background).text_size(12.8).text_color(t.foreground)))
      .when(Boolean(p.hint), el => el.child(div().text_size(11.5).text_color(t.dim).child(p.hint)))
      .child(h_flex().gap(8).justify_end().children(buttons));
  }
}
