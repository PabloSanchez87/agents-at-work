// "Log friction" (palette): a dialog with the note and its type that calls `fric`.
// Base: Herdr's "prompt" dialog. Enter saves, Esc cancels. With the notes off (`fric --mode`), it says so and how to
// turn them on, instead of taking a note that would not be recorded.
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { props, closeOverlay, theme, exec, notify, checking } from "herdr";

// `fric -t` types (they are also the chip labels).
const TYPES = ["missing", "annoying", "slow", "unneeded", "good", "note"];

// fric by name (scripts/link.sh links it in ~/.local/bin); fallback: the shell's $HOME/.local/bin/fric,
// not home() (in the Windows app in WSL mode, home() is the Windows folder).
const fric = (...args) => exec("sh", ["-c", 'c=$(command -v fric 2>/dev/null) || c="$HOME/.local/bin/fric"; exec "$c" "$@"', "fric", ...args])
  .catch((e) => ({ code: 1, stdout: "", stderr: String(e) }));

export default class Fric extends View {
  init(_props, cx) {
    this.text = "";
    this.type = "annoying";
    this.saving = false;
    this.where = "";     // fric's own line: where the notes go
    this.off = false;    // nothing would be recorded: off, or a choice fric cannot read
    if (!checking()) cx.spawn(async (cx) => {
      const r = await fric("--mode");
      this.where = (r.stdout || r.stderr || "").trim().split("\n")[0].slice(0, 300);
      this.off = r.code !== 0 || this.where.startsWith("fric is off");
      cx.notify();
    });
    this.acx = cx; // async context: saving waits for fric
    this.input = InputState.new({ value: "" });
    this.input.on("change", (_e, cx) => { this.text = this.input.value(); cx.notify(); });
    this.input.on("submit", () => this.acx.spawn((cx) => this.submit(cx)));
    this.focused = true;
    this.input.on("focus", (_e, cx) => { this.focused = true; cx.notify(); });
    this.input.on("blur", (_e, cx) => { this.focused = false; cx.notify(); });
    this.input.focus();
    cx.timer.after(600, () => this.input.focus());
    this.handle = cx.focus_handle();
  }

  close() { closeOverlay(props()?.overlay); }

  async submit(cx) {
    const note = this.text.trim();
    if (!note || this.saving || this.off) return;
    this.saving = true; cx.notify();
    const r = await fric("-t", this.type, note);
    this.close();
    if (r.code === 0) notify({ title: "Friction logged", body: `[${this.type}] ${note}`, level: "success", timeout: 3000 });
    else notify({ title: "Could not log it", body: (r.stderr || r.stdout || "").trim().slice(0, 200), level: "error" });
  }

  render() {
    const t = theme();
    const chip = (type) => {
      const on = type === this.type;
      return div().id(`fric-${type}`).h(26).px(10).flex().items_center().rounded(13).text_size(12).cursor_pointer()
        .border_1().border_color(on ? t.accent : t.input).bg(on ? t.selected : t.raised).text_color(on ? t.foreground : t.muted)
        .hover(s => s.bg(t.hover)).on_click((_e, cx) => { this.type = type; this.input.focus(); cx.notify(); }).child(type);
    };
    const button = (id, text, primary, action) => h_flex().id(id).h(32).px(14).items_center().rounded(8)
      .border_1().border_color(primary ? t.solid : t.input).bg(primary ? t.solid : t.raised)
      .text_color(primary ? t.solid_foreground : t.foreground).text_size(12.5).font_medium().cursor_pointer()
      .hover(s => s.opacity(0.88)).on_click(action).child(text);
    const panel = v_flex().id("my-fric").track_focus(this.handle)
      .on_key_down((e, cx) => { if (e.key === "escape") { this.close(); cx.stop_propagation(); } })
      .w_full().min_h(0).p(18).gap(12).bg(t.popover).text_color(t.foreground)
      .child(h_flex().items_center().child(div().flex_1().text_size(15).font_semibold().child("Log friction"))
        .child(div().text_size(11).text_color(t.dim).child("Esc")));
    if (this.off) return panel
      .child(div().text_size(12.8).text_color(t.muted).child(this.where))
      .child(div().text_size(12.8).child("To keep notes in a folder of this computer, run in a terminal:"))
      .child(div().px(10).py(8).rounded(8).bg(t.background).font_family("JetBrains Mono").text_size(12.8).child("fric --mode local"))
      .child(h_flex().justify_end().child(button("fric-close", "Close", true, () => this.close())));
    return panel
      .child(Input.new(this.input).h(36).px(10).rounded(9).border_1().border_color(this.focused ? t.accent : t.input)
        .bg(t.background).text_size(12.8).text_color(t.foreground))
      .child(h_flex().gap(6).flex_wrap().children(TYPES.map(chip)))
      .child(div().text_size(11.5).text_color(t.dim).child("One line. Saved with context (layout and agents), never paths or repo names." + (this.where ? ` ${this.where}` : "")))
      .child(h_flex().gap(8).justify_end()
        .child(button("fric-cancel", "Cancel", false, () => this.close()))
        .child(button("fric-save", this.saving ? "Saving…" : "Save", true, () => this.acx.spawn((cx) => this.submit(cx)))));
  }
}
