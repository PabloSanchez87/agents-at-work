// Editing in Raw.
//
// A text (doc.kind "text": code, or Markdown/HTML in Raw) opens editable only if it is local,
// not truncated and not a commit's view. State on the view:
//   view.dirty     the editor's text differs from view.doc.text (the last one read or saved)
//   view.conflict  { missing } when the disk changed while there were unsaved changes
// main.js only calls these functions from its hook points (build, refont, patch, show,
// setRaw, openPath, follow, onKey, codeView, viewBar, previewPane, statusBar).
import { div } from "gpui-kit";
import { h_flex, EditorState } from "gpui-base";
import { writeTextFile, readTextFile, closeOverlay, exec } from "herdr";

/** The real path (no symlinks; -m also resolves a link whose target no longer exists, D2-4): writeTextFile replaces the file atomically, and on
 *  a link it would turn it into a plain file (the repo would stop getting the changes). D1-3. */
/** The text to save, with the final newline the file had: the editor may return it
 *  without one, and every save would change the end of the file (phantom diffs in git). */
export function withEol(text, original) {
  const nl = typeof original === "string" && /\r?\n$/.test(original);
  if (!nl || /\n$/.test(text)) return text;
  return text + (original.endsWith("\r\n") ? "\r\n" : "\n");
}

async function realPath(abs) {
  const r = await exec("realpath", ["-m", "--", abs]).catch(() => null);
  const p = r?.code === 0 ? r.stdout.replace(/\n$/, "") : "";
  return p.startsWith("/") ? p : abs;
}

/** A file's permissions (octal, e.g. "755"), or null if they cannot be read (GNU or BSD stat). */
async function modeOf(path) {
  const r = await exec("sh", ["-c", 'stat -c %a -- "$1" 2>/dev/null || stat -f %Lp -- "$1"', "fp", path]).catch(() => null);
  const m = r?.code === 0 ? r.stdout.trim() : "";
  return /^[0-7]{3,4}$/.test(m) ? m : null;
}

/**
 * Saves like the editor (Ctrl+S and "Keep mine"): to the real path, only if the disk still has
 * `expected` (otherwise writeTextFile refuses and nothing is written), and with the permissions it had.
 * writeTextFile replaces the file atomically (a new one), so the mode could change
 * (a script would lose its execute bit); if it changes, it is restored.
 * Returns { before, written, after }: the modes before, after writing and at the end (null = not read).
 */
export async function saveText(abs, text, expected) {
  const path = await realPath(abs);
  const before = await modeOf(path);
  await writeTextFile(path, text, expected);
  const written = before ? await modeOf(path) : null;
  let after = written;
  if (before && written && written !== before) {
    await exec("chmod", [before, "--", path]).catch(() => null);
    after = await modeOf(path);
  }
  return { before, written, after };
}


export const EDIT_CONTEXT = "MyFilesEdit", EDIT_ESCAPE = "my_files_edit_escape";
const PAUSED = "Following paused: unsaved changes";

// Copied from rowCount() in herdr-file-preview (MIT).
function lines(text) {
  let n = 1;
  for (let i = text.indexOf("\n"); i >= 0; i = text.indexOf("\n", i + 1)) n++;
  return n;
}

const saveKey = (e) => {
  const m = e.modifiers;
  return (m.control || m.platform) && !m.alt && !m.shift && (e.key === "s" || e.key === "S");
};

export function installEditor(view, cx) {
  view.dirty = false;
  view.conflict = null;
  view.codeRO = true;       // readonly with which this.code was made (it is fixed at creation)
  let asking = false;       // a Save / Discard / Cancel dialog is open
  let saving = false;
  try { cx.bind_keys([{ keystroke: "escape", action: EDIT_ESCAPE, context: EDIT_CONTEXT }]); } catch {}

  /** Can the shown text be edited? Local, whole, and not as of a commit. */
  view.editable = () => {
    const d = view.doc;
    return Boolean(view.file && d && d.kind === "text" && !d.truncated && !view.ctx?.on && !view.atCommit);
  };

  /** Why a text stays read-only (status bar), or null. */
  const whyNot = () => {
    const d = view.doc;
    if (!view.file || !d || d.kind !== "text" || view.atCommit) return null;
    if (view.ctx?.on) return "Editing on remote machines: coming soon";
    if (d.truncated) return "Too large to edit";
    return null;
  };

  /** The state of a text to keep across a rebuild: always (refont) or only with edits (theme). */
  view.editKeep = (always = false) => {
    const c = view.code;
    if (!c || !(always || view.dirty)) return null;
    return { text: c.value(), sel: c.selected_range() };
  };

  /** The EditorState of a text, editable when it can be, with what kept held. */
  view.codeState = (opts, kept = null) => {
    const ro = !view.editable();
    const s = EditorState.new({ ...opts, readonly: ro });
    view.codeRO = ro;
    if (kept) {
      if (kept.text !== opts.value) s.set_value(kept.text);
      try { s.set_selected_range(kept.sel); } catch {}
    }
    s.on("change", (_e, cx) => {
      if (s !== view.code) return;
      const d = !view.codeRO && view.editable() && s.value() !== view.doc.text;
      if (d || view.draftOwn) view.draftTouch?.();   // drafts.js: running draft
      if (d !== view.dirty) { view.dirty = d; if (!d) clearPaused(); cx.notify(); }
    });
    if (kept) view.dirty = !ro && view.editable() && s.value() !== view.doc?.text;
    return s;
  };

  /** patch() may reuse this.code only when its readonly still fits. */
  view.codeFits = () => view.codeRO === !view.editable();

  const clearPaused = () => { if (view.note === PAUSED) view.note = null; };

  const clean = () => {
    view.dirty = false;
    view.conflict = null;
    clearPaused();
  };

  /** Back to the text last read or saved. */
  view.editDiscard = () => {
    const had = view.dirty;
    if (view.code && view.doc?.kind === "text" && view.code.value() !== view.doc.text) view.code.set_value(view.doc.text);
    clean();
    if (had && view.file) view.draftDrop?.(view.tree.abs(view.file));   // drafts.js: discarding deletes the draft
  };

  /** After a write: the document is what was written; cursor and scroll stay. */
  const written = (text, cx) => {
    const d = view.doc;
    d.text = text;
    d.lines = lines(text);
    clean();
    view.stamp = null;            // polled files: no reread of our own write
    view.loadedAt = Date.now();
    view.note = "Saved";
    if (view.file) view.draftDrop?.(view.tree.abs(view.file));   // drafts.js: saving deletes the draft
    if (cx) {
      view.refreshMarks(cx);
      if (view.ctx) view.gitRefresh(view.ctx, cx);
    }
  };

  /** Ctrl+S: writes only if the disk still holds what was read; else, the conflict banner. */
  view.editSave = async (cx) => {
    if (!view.code || !view.editable() || saving) return false;
    if (!view.dirty) return true;
    const file = view.file, doc = view.doc, abs = view.tree.abs(file), text = withEol(view.code.value(), view.doc?.text);
    saving = true;
    try {
      await saveText(abs, text, doc.text);
    } catch (e) {
      saving = false;
      if (view.file !== file || view.doc !== doc) return false;
      let disk;
      try { disk = await readTextFile(abs); } catch { disk = undefined; }
      if (view.file !== file || view.doc !== doc) return false;
      if (disk !== undefined && disk !== doc.text) view.conflict = { missing: disk === null };
      else view.note = `Can't save: ${String(e?.message ?? e)}`;
      cx?.notify();
      return false;
    }
    saving = false;
    if (view.file !== file || view.doc !== doc) return true;
    // Typed meanwhile: what was written is the new base; the rest is still unsaved.
    const now = withEol(view.code.value(), text);
    written(text, cx);
    if (now !== text) view.dirty = true;
    cx?.notify();
    return true;
  };

  /** "Keep mine": overwrites what is on disk now (read again, so it is the expected text). */
  view.editKeepMine = async (cx) => {
    if (!view.code || !view.editable()) return;
    const file = view.file, doc = view.doc, abs = view.tree.abs(file), text = withEol(view.code.value(), view.doc?.text);
    try {
      const disk = await readTextFile(abs);
      if (view.file !== file || view.doc !== doc) return;
      await saveText(abs, text, disk);
    } catch (e) {
      if (view.file === file) view.note = `Can't overwrite: ${String(e?.message ?? e)}`;
      cx.notify();
      return;
    }
    if (view.file !== file || view.doc !== doc) return;
    written(text, cx);
    cx.notify();
  };

  /** "Reload": drops the edits and reads the file again. */
  view.editReload = (cx) => {
    view.editDiscard();
    view.show(view.file, cx, { quiet: true });
    cx.notify();
  };

  /**
   * In show(), when a reread lands with unsaved edits: the same text as the last read or
   * saved (our own save's echo, or no change) is ignored; anything else raises the banner.
   * True: show() keeps what is on screen.
   */
  view.editHold = (doc) => {
    if (!view.dirty) return false;
    if (doc.kind === "text" && !doc.truncated && doc.text === view.doc?.text) return true;
    view.conflict = { missing: doc.kind === "missing" };
    return true;
  };

  /** Save / Discard / Cancel. Resolves true when the edits are out of the way. */
  const settle = async (cx, title) => {
    if (!view.ask) return false;
    asking = true;
    let v;
    try {
      v = await view.ask({ kind: "choice", title, hint: "Your changes will be lost if you don't save them.",
        options: [{ label: "Discard", value: "discard", danger: true }, { label: "Save", value: "save", primary: true }] });
    } finally { asking = false; }
    if (v === "save") return view.editSave(cx);
    if (v === "discard") { view.editDiscard(); return true; }
    return false;
  };
  const name = () => (view.file ?? "").split("/").pop();

  /**
   * Leaving the edited text (another file, a commit, Preview, another root): with unsaved edits,
   * asks first and repeats the navigation after Save/Discard. True: the caller stops.
   */
  view.leaveEdit = (resume, cx) => {
    if (!view.dirty || !cx) return false;
    if (asking) return true;
    cx.spawn(async (cx) => {
      if (await settle(cx, `Save changes to ${name()}?`)) resume(cx);
      cx.notify();
    });
    return true;
  };

  /** follow(): no new root while there are unsaved edits; it resumes once they are saved or gone. */
  view.editPaused = () => {
    if (!view.dirty) return false;
    view.note = PAUSED;
    return true;
  };

  /** What Esc does in the view: closes the popup, or (stacked) goes back to the list. */
  const escape = () => {
    if (view.overlay) closeOverlay(view.overlay);
    else if (view.viewShown()) view.toList();
  };

  /** Esc with unsaved edits in the popup asks first. True: handled here. */
  view.editEscape = (cx) => {
    if (!view.dirty || !view.overlay) return false;
    if (!asking) cx.spawn(async (cx) => { if (await settle(cx, `Save changes to ${name()}?`)) escape(); cx.notify(); });
    return true;
  };

  /** Panel keys (from onKey): Ctrl+S saves when the text can be edited. */
  view.editorKey = (e, cx) => {
    if (!saveKey(e) || !view.editable()) return false;
    cx.spawn(async (cx) => { await view.editSave(cx); cx.notify(); });
    return true;
  };

  /**
   * The editable Editor, wrapped: Ctrl+S saves; every other key is the editor's, so the pane's
   * shortcuts (/, n, + − 0, Tab, r, b, Backspace) leave it alone; Esc has its own binding.
   */
  view.editWrap = (el) => {
    if (view.codeRO) return el;
    return div().size_full().key_context(EDIT_CONTEXT)
      .on_action(EDIT_ESCAPE, (_e, cx) => { if (!view.editEscape(cx)) escape(); cx.notify(); })
      .on_key_down((e, cx) => {
        if (saveKey(e)) { cx.stop_propagation(); view.editorKey(e, cx); return; }
        view.inInput = true;
      })
      .child(el);
  };

  /** "● unsaved" in the view's header. */
  view.editBadge = (t) => div().flex_none().text_size(11.5).text_color(t.ansi3).child("● unsaved");

  /** Status bar: unsaved, or why the text is read-only. */
  view.editStatus = () => (view.dirty ? "● unsaved" : whyNot());

  /** The banner of a change on disk under unsaved edits. */
  view.conflictBar = (t) => h_flex().h(30).flex_none().px(10).gap(8).items_center().border_b(1).border_color(t.border).bg(t.chrome)
    .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.ansi3)
      .child(view.conflict?.missing ? "Deleted on disk" : "Changed on disk"))
    .child(view.textButton("fp-edit-reload", "Reload (discard)", t, (_e, cx) => view.editReload(cx)))
    .child(view.textButton("fp-edit-keep", view.conflict?.missing ? "Keep mine (save again)" : "Keep mine (overwrite)", t,
      (_e, cx) => { cx.spawn(async (cx) => { await view.editKeepMine(cx); cx.notify(); }); }));

  // ---- contract with the file operations ----

  const absOf = (p) => (typeof p === "string" && p.startsWith("/") ? p : view.tree.abs(p));
  const under = (abs, p) => abs === p || abs.startsWith(p.endsWith("/") ? p : p + "/");

  /** Before renaming, moving or deleting paths: the open file with edits, or a folder holding it, asks. */
  view.beforeOp = async (paths, cx) => {
    if (!view.dirty || !view.file) return "ok";
    const abs = view.tree.abs(view.file);
    const list = (Array.isArray(paths) ? paths : [paths]).filter(Boolean).map(absOf);
    if (!list.some((p) => under(abs, p))) return "ok";
    if (asking) return "cancel";
    return (await settle(cx, `Save changes to ${name()}?`)) ? "ok" : "cancel";
  };

  /** After a rename or move: the open file (or the folder it is in) gets its new path. */
  view.afterRename = (from, to) => {
    if (!view.file || typeof from !== "string" || typeof to !== "string") return;
    const old = absOf(from), next = absOf(to), abs = view.tree.abs(view.file);
    if (!under(abs, old)) return;
    const moved = next + abs.slice(old.length);
    const rel = view.tree.rel(moved);
    const was = view.file;
    view.seq++;                   // a load of the old path that lands late is dropped
    if (!rel) { clean(); view.show(null); return; }
    view.file = rel;
    if (view.cursor === was) view.cursor = rel;
  };
}
