// "Commands…" (ctrl-shift-h, palette, the sidebar footer button): a searchable list of our commands
// (commands.json) whose Enter or click pastes the chosen form into the terminal that had the focus, never Enter:
// "! <cmd>" when it runs an agent (its shell escape), "<cmd>" in a plain shell. The paste itself is my-tabs'
// (command my-tabs.paste-command, bang.js pastePicked, handed over in the shared key my-commands.paste): it lives
// in the layout, so the clipboard restore 500 ms later is not cancelled with this dialog.
// Dialog base: my-fric (Esc closes); list: the git mod's branch picker (arrows + Enter, virtual list).
import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, v_virtual_list, VirtualListScrollHandle } from "gpui-base";
import { props, closeOverlay, theme, focused, terminals, agents, run, notify, appHome, readTextFile, setShared, layout, exec, checking } from "herdr";
import { commandsPath, parseCommands, installedOnly, filterCommands, rowsOf, targetState, pasteFor, hasMod } from "./commands.js";

const MONO = "JetBrains Mono";
// The accounts' names, written by scripts/preferences.py. With exec: in the Windows app in WSL mode fs does not reach
// the distro's home (as in my-watch).
const READ_LABELS = 'cat "${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/account-labels.json" 2>/dev/null';
const READ_MODULES = 'cat "${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/modules" 2>/dev/null';
const HEADER_H = 46, FORM_H = 30;

export default class Commands extends View {
  init(_props, cx) {
    // The terminal to paste into: the one focused when the dialog opens. What it runs is read again at pick time.
    const f = focused();
    this.term = f?.shown ?? f?.terminal ?? null;
    this.agent = this.term ? targetState(this.term, terminals(), agents()).agent : false;
    this.commands = null; this.error = null; this.q = ""; this.selected = 0; this.done = false;
    this.scroll = VirtualListScrollHandle.new();
    this.handle = cx.focus_handle();
    this.input = InputState.new({ placeholder: "Search our commands…" });
    this.input.on("change", (_e, cx) => { this.q = this.input.value(); this.selected = 0; this.scroll.scroll_to_item(0); cx.notify(); });
    this.input.on("submit", (_e, cx) => this.pick(this.choices()[this.selected], cx));
    this.input.focus();
    cx.timer.after(600, () => this.input.focus());
    cx.spawn(async (cx) => {
      let labels = null, modules = "";
      if (!checking()) {
        try { labels = JSON.parse((await exec("sh", ["-c", READ_LABELS])).stdout); } catch { /* not written yet: the identifiers */ }
        try { modules = (await exec("sh", ["-c", READ_MODULES])).stdout; } catch { /* everything is listed */ }
      }
      try { this.commands = installedOnly(parseCommands(await readTextFile(commandsPath(appHome())) ?? "", labels), modules); }
      catch (e) { this.error = `Can't read the list: ${e?.message ?? e}`; }
      cx.notify();
    });
  }

  // Not close(): herdr calls a view's close(cx) as its teardown hook.
  dismiss() { closeOverlay(props()?.overlay); }
  /** @returns {any[]} headers and commands */
  rows() { return rowsOf(filterCommands(this.commands ?? [], this.q)); }
  choices() { return this.rows().filter((r) => !r.header); }

  pick(row, cx) {
    if (!row || row.header || this.done) return;
    this.done = true;
    const term = this.term;
    // What it runs now, not when the dialog opened (the agent may have exited back to its shell).
    const r = term ? pasteFor(row, targetState(term, terminals(), agents())) : null;
    this.dismiss();
    if (!term) return notify({ title: "No terminal focused", body: "Focus a terminal, then open Commands again.", level: "warning", timeout: 2500 });
    if (r.problem === "blocked") return notify({ title: "Not pasted", body: "The agent is waiting on a question: answer it first.", level: "warning", timeout: 3000 });
    if (r.problem === "shell") return notify({ title: "Run it in a plain shell", body: `${row.cmd.trim()} needs a terminal of its own, not an agent's prompt.`, level: "warning", timeout: 3500 });
    // my-tabs checks the focus again once this dialog is gone, then pastes and restores the clipboard. Its command
    // only reaches a copy in the layout (layout my): without one, say so instead of doing nothing.
    if (!hasMod(layout(), "my-tabs")) return notify({ title: "Not pasted", body: "This layout has no my-tabs, which does the paste: use layout my.", level: "warning", timeout: 3500 });
    setShared("my-commands.paste", { text: r.text, terminal: term, at: Date.now() });
    run("my-tabs.paste-command");
  }

  key(e, cx) {
    const k = e.key;
    if (k === "escape") { cx.stop_propagation(); this.dismiss(); return; }
    // Enter also when the Input lost the focus (a click on a header); this.done stops a second paste.
    if (k === "enter") { cx.stop_propagation(); this.pick(this.choices()[this.selected], cx); return; }
    if (k !== "up" && k !== "down") return;
    cx.stop_propagation();
    const rows = this.rows(), choices = rows.filter((r) => !r.header);
    if (!choices.length) return;
    this.selected = Math.max(0, Math.min(choices.length - 1, this.selected + (k === "down" ? 1 : -1)));
    const i = rows.indexOf(choices[this.selected]);
    // The first form brings its command's header into view too.
    if (i >= 0) this.scroll.scroll_to_item(rows[i - 1]?.header ? i - 1 : i, "center");
    cx.notify();
  }

  render() {
    const t = theme();
    const rows = this.rows(), choices = rows.filter((r) => !r.header), selected = choices[this.selected];
    const mark = (text, color) => div().flex_none().px(6).h(18).flex().items_center().rounded(9).text_size(10.5)
      .border_1().border_color(color).text_color(color).child(text);
    const where = !this.term ? "No terminal focused: nothing will be pasted."
      : this.agent ? "Enter pastes it as ! <command> into the agent's prompt, never runs it; \"shell\" ones only go to a plain shell."
      : "Enter pastes it into the shell, never runs it.";
    const body = this.error || !this.commands || !rows.length
      ? div().px(8).py(6).text_size(12.5).text_color(this.error ? t.ansi1 : t.muted)
          .child(this.error ?? (this.commands ? "No matching commands" : "Reading the list…"))
      : v_virtual_list("commands-list", rows.length, rows.map((r) => (r.header ? HEADER_H : FORM_H)), (i) => rows[i].key, (range) =>
          rows.slice(range.start, range.end).map((r) => {
            if (r.header) {
              return v_flex().h(HEADER_H).flex_none().px(8).pt(8).gap(1)
                .child(h_flex().gap(6).items_center()
                  .child(div().font_family(MONO).text_size(12.5).font_semibold().text_color(t.foreground).child(r.name))
                  .when(r.user_only, (e) => e.child(mark("you only", t.ansi3 ?? t.accent)))
                  .when(r.posix_only, (e) => e.child(mark("Linux/WSL", t.dim))))
                .child(div().text_size(11.5).text_color(t.muted).truncate().child(r.about));
            }
            // Rows take no handlers inside a virtual list: the list's on_item_click picks by key.
            return h_flex().h(FORM_H).flex_none().pl(18).pr(8).gap(10).items_center().rounded(6).cursor_pointer()
              .when(r === selected, (e) => e.bg(t.selected)).hover((s) => s.bg(t.hover))
              .child(div().flex_none().font_family(MONO).text_size(12).text_color(t.foreground).child(r.cmd.trimEnd() + (r.cmd.endsWith(" ") ? " …" : "")))
              .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.dim).child(r.about))
              .when(r.shell_only, (e) => e.child(mark("shell", t.dim)));
          })).flex_1().min_h(0).w_full().track_scroll(this.scroll)
          .on_item_click((key, cx) => this.pick(rows.find((r) => r.key === key), cx));
    return v_flex().id("my-commands").track_focus(this.handle).on_key_down((e, cx) => this.key(e, cx))
      .size_full().min_h(0).p(14).gap(10).bg(t.popover).text_color(t.foreground)
      .child(h_flex().items_center().child(div().flex_1().text_size(15).font_semibold().child("Commands"))
        .child(div().text_size(11).text_color(t.dim).child("↑↓ Enter · Esc")))
      .child(div().h(34).flex_none().px(10).flex().items_center().rounded(9).border_1().border_color(t.accent).bg(t.background)
        .child(Input.new(this.input).w_full().text_size(12.8)))
      .child(body)
      .child(div().flex_none().text_size(11.5).text_color(t.dim).child(where));
  }
}
