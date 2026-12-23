// Folder browser of the my-files-prompt dialog (kind "folder"): opened by "Go to folder…" of the
// Files panel (herdr/mods/my-files/main.js, gotoFolder) with props
//   { id, kind: "folder", title, value (initial folder), on (the space's machine or null),
//     root (the current root), recent: [paths] (the last roots opened on that machine) }
// and answers with the real (absolute) path chosen, or null.
// Lists with exec("sh", …, { on }): works on the space's remote machine.
// Keys: ↑/↓ select; → or double click enter; ← or Backspace (outside the field) go up;
// Enter / Open choose the selected row, or the current folder if none is selected.
// A path can be typed in the field at the top (absolute, ~/… or relative): Enter goes there.
import { div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, v_virtual_list, VirtualListScrollHandle, Scrollbar } from "gpui-base";
import { exec } from "herdr";

const ROW = 24, MAX = 5000;

// $1 current folder (for relative paths), $2 requested path. Prints: real path, $HOME,
// y|n (does /mnt/c exist?) and one subfolder per line.
const LIST = 'b=$1; p=$2; case "$p" in "~") p=$HOME;; "~/"*) p=$HOME/${p#"~/"};; esac; ' +
  'case "$p" in /*) ;; *) cd -- "${b:-/}" 2>/dev/null || cd /;; esac; ' +
  '[ -z "$p" ] || cd -- "$p" 2>/dev/null || { echo "Not a folder, or no access: $2" >&2; exit 4; }; ' +
  'pwd -P; printf "%s\\n" "$HOME"; if [ -d /mnt/c ]; then echo y; else echo n; fi; ' +
  'for d in * .[!.]* ..?*; do [ -d "$d" ] && printf "%s\\n" "$d"; done; exit 0';

/** What the dialog needs for folder mode (view = the FilesPrompt view). */
export function installFolder(view, p, cx) {
  const f = view.folder = {
    on: p.on ?? null, cur: null, dirs: [], sel: -1, loading: false, error: null,
    home: null, mntC: false, hidden: false, lastClick: null, seq: 0,
    scroll: VirtualListScrollHandle.new(),
    input: InputState.new({ value: p.value ?? "" }),
    inputFocused: true,
  };
  f.input.on("submit", (_e, cx) => {
    const typed = f.input.value().trim();
    if (!typed || typed === shown(f, f.cur)) choose(view);
    else go(view, typed, cx);
  });
  f.input.on("focus", (_e, cx) => { f.inputFocused = true; cx.notify(); });
  f.input.on("blur", (_e, cx) => { f.inputFocused = false; cx.notify(); });
  f.input.focus();
  cx.timer.after(600, () => f.input.focus());
  go(view, p.value || p.root || "~", cx);
}

const shown = (f, path) => (path && f.home && (path === f.home || path.startsWith(f.home + "/")) ? "~" + path.slice(f.home.length) : path ?? "");
const join = (dir, name) => (dir === "/" ? "/" : dir + "/") + name;
const parentOf = (p) => (p && p !== "/" ? p.slice(0, p.lastIndexOf("/")) || "/" : null);
const baseName = (p) => (p === "/" ? "/" : p.split("/").pop());

/** Goes to path (resolved on the space's machine) and lists its subfolders. */
function go(view, path, cx, select = null) {
  const f = view.folder, n = ++f.seq;
  f.loading = true; f.error = null;
  cx.notify();
  cx.spawn(async (cx) => {
    let r;
    try { r = await exec("sh", ["-c", LIST, "fp", f.cur ?? "", path], { on: f.on, timeout: 15000 }); }
    catch (e) { r = { code: -1, stdout: "", stderr: String(e?.message ?? e) }; }
    if (n !== f.seq || view.done) return;
    f.loading = false;
    if (r.code !== 0) {
      f.error = (r.stderr || "").trim().split("\n").pop() || "Can't open " + path;
      cx.notify();
      return;
    }
    const [cur, home, mnt, ...names] = r.stdout.split("\n");
    f.cur = cur; f.home = home || null; f.mntC = mnt === "y";
    const all = names.filter((s) => s && s !== "." && s !== "..");
    const cmp = (a, b) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });
    f.all = [...all.filter((s) => !s.startsWith(".")).sort(cmp), ...all.filter((s) => s.startsWith(".")).sort(cmp)].slice(0, MAX);
    f.more = all.length > MAX;
    filter(f);
    f.sel = select ? f.dirs.indexOf(select) : -1;
    if (f.sel >= 0) f.scroll.scroll_to_item(f.sel, "center");
    else f.scroll.scroll_to_item(0);
    f.input.set_value(shown(f, f.cur));
    cx.notify();
  });
}

function filter(f) { f.dirs = (f.all ?? []).filter((s) => f.hidden || !s.startsWith(".")); }

function up(view, cx) {
  const f = view.folder, p = parentOf(f.cur);
  if (p) go(view, p, cx, baseName(f.cur));
}

function enter(view, cx) {
  const f = view.folder;
  if (f.cur && f.sel >= 0 && f.sel < f.dirs.length) go(view, join(f.cur, f.dirs[f.sel]), cx);
}

/** Enter / Open: the selected row, or the current folder. */
function choose(view) {
  const f = view.folder;
  if (!f.cur || f.loading) return;
  view.answer(f.sel >= 0 && f.sel < f.dirs.length ? join(f.cur, f.dirs[f.sel]) : f.cur);
}

function move(view, d, cx) {
  const f = view.folder;
  if (!f.dirs.length) return;
  f.sel = f.sel < 0 ? (d > 0 ? 0 : f.dirs.length - 1) : Math.max(0, Math.min(f.dirs.length - 1, f.sel + d));
  f.scroll.scroll_to_item(f.sel);
  cx.notify();
}

/** Dialog keys in folder mode. True: handled. */
export function folderKey(view, e, cx) {
  const f = view.folder, m = e.modifiers ?? {};
  if (m.control || m.platform || m.alt) return false;
  switch (e.key) {
    case "up": move(view, -1, cx); return true;
    case "down": move(view, 1, cx); return true;
    case "pageup": move(view, -10, cx); return true;
    case "pagedown": move(view, 10, cx); return true;
    case "enter": if (f.inputFocused) return false; choose(view); return true;   // in the field, "submit" handles it
    case "right": if (f.inputFocused || f.sel < 0) return false; enter(view, cx); return true;
    case "left": case "backspace": if (f.inputFocused) return false; up(view, cx); return true;
    default: return false;
  }
}

export function folderRelease(view) {
  view.folder?.scroll.release();
  view.folder?.input.release();
}

/** The dialog's body: path field, shortcuts and recent roots, and the list. */
export function folderBody(view, t, p) {
  const f = view.folder;
  const small = (id, label, tip, action, disabled = false) => h_flex().id(id).h(28).px(10).flex_none().items_center().rounded(7)
    .border_1().border_color(t.input).bg(t.raised).text_size(12).cursor_pointer()
    .text_color(disabled ? t.dim : t.foreground).hover((s) => s.opacity(0.88)).tooltip(tip)
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click((_e, cx) => { if (!disabled) action(cx); }).child(label);
  const place = (id, label, path, tip) => div().id(id).h(24).px(8).flex_none().flex().items_center().rounded(5)
    .text_size(12).truncate().cursor_pointer()
    .when(f.cur === path, (el) => el.bg(t.hover)).hover((s) => s.bg(t.hover)).tooltip(tip ?? path)
    .on_click((_e, cx) => go(view, path, cx)).child(label);
  const heading = (text) => div().pt(6).pb(2).px(8).text_size(10.5).text_color(t.dim).font_medium().child(text);

  const places = [];
  if (f.home) places.push(place("ff-home", "Home", f.home, shown(f, f.home)));
  if (p.root) places.push(place("ff-root", "Current root", p.root, shown(f, p.root)));
  if (f.mntC) places.push(place("ff-mntc", "C: (/mnt/c)", "/mnt/c"));
  places.push(place("ff-slash", "/", "/"));
  const recent = (p.recent ?? []).filter((r) => typeof r === "string" && r.startsWith("/")).slice(0, 8);

  const side = v_flex().id("ff-side").w(170).flex_none().min_h(0).overflow_y_scrollbar().py(4).pr(6)
    .border_r(1).border_color(t.border)
    .child(heading("PLACES")).children(places)
    .when(recent.length > 0, (el) => el.child(heading("RECENT"))
      .children(recent.map((r, i) => place("ff-recent-" + i, baseName(r) || r, r, shown(f, r)))));

  let list;
  if (f.error) list = v_flex().flex_1().p(12).gap(6).child(div().text_size(12).text_color(t.ansi1).child(f.error))
    .child(div().text_size(11.5).text_color(t.dim).child(f.cur ? "Still in " + shown(f, f.cur) : ""));
  else if (!f.cur) list = div().flex_1().p(12).text_size(12).text_color(t.dim).child("Loading…");
  else if (!f.dirs.length) list = div().flex_1().p(12).text_size(12).text_color(t.dim)
    .child(f.loading ? "Loading…" : (f.all?.length ? "Only hidden folders here" : "No folders here"));
  else list = div().flex_1().w_full().min_h(0).relative()
    .child(v_virtual_list("ff-list", f.dirs.length, ROW, (i) => f.dirs[i], (range) => f.dirs.slice(range.start, range.end).map((name, k) => {
      const i = range.start + k, on = i === f.sel;
      return h_flex().id("ff-row-" + i).h(ROW).w_full().px(8).gap(6).items_center().text_size(12.5)
        .when(on, (el) => el.bg(t.accent).text_color(t.solid_foreground ?? t.background))
        .when(!on, (el) => el.hover((s) => s.bg(t.hover)).text_color(name.startsWith(".") ? t.muted : t.foreground))
        .child(div().flex_none().text_color(on ? (t.solid_foreground ?? t.background) : t.dim).child("▸"))
        .child(div().flex_1().min_w(0).truncate().child(name));
    })).track_scroll(f.scroll).on_item_click((key, cx) => {
      const i = f.dirs.indexOf(key);
      if (i < 0) return;
      const now = Date.now(), dbl = f.lastClick?.key === key && now - f.lastClick.t < 450;
      f.lastClick = dbl ? null : { key, t: now };
      f.sel = i;
      if (dbl) enter(view, cx);
      cx.notify();
    }).size_full())
    .child(Scrollbar.vertical("ff-list").viewport_from_layout().absolute().inset_0());

  const target = f.cur ? (f.sel >= 0 && f.sel < f.dirs.length ? join(f.cur, f.dirs[f.sel]) : f.cur) : null;
  return v_flex().flex_1().min_h(0).gap(8)
    .child(h_flex().gap(6).items_center()
      .child(small("ff-up", "↑ Up", "Parent folder (← or Backspace)", (cx) => up(view, cx), !parentOf(f.cur)))
      .child(Input.new(f.input).flex_1().h(32).px(10).rounded(8).border_1()
        .border_color(f.inputFocused ? t.accent : t.input).bg(t.background).text_size(12.5).text_color(t.foreground)))
    .child(h_flex().flex_1().min_h(0).rounded(8).border_1().border_color(t.border).bg(t.background).overflow_hidden()
      .child(side).child(v_flex().flex_1().h_full().min_w(0).min_h(0).child(list)))
    .child(h_flex().gap(8).items_center()
      .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.dim)
        .child(target ? "Open: " + shown(f, target) + (f.more ? " · first " + MAX + " folders" : "") : ""))
      .child(small("ff-hidden", f.hidden ? "Hide hidden" : "Show hidden", "Folders whose name starts with a dot",
        (cx) => { const name = f.dirs[f.sel]; f.hidden = !f.hidden; filter(f); f.sel = name ? f.dirs.indexOf(name) : -1; cx.notify(); })));
}

export { choose as folderChoose };
