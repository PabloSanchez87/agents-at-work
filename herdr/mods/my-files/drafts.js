// Recovery drafts (unsaved changes that never reached the disk).
// - While editing: DRAFT_DELAY ms after the last change (editor.js → view.draftTouch),
//   { path, text, t } is saved to appHome()/my-files-drafts/<fnv1a(path)>.json; also on close().
//   So an abrupt close (the app dies, gets updated) does not lose what was typed.
// - When that file is opened later (any copy): if the draft differs from the content, a banner
//   "Unsaved changes from a draft: Restore · Discard". If the file changed AFTER the draft
//   (an agent touched it), it is offered anyway, warning that restoring overwrites that change (draft.stale).
// - The draft is deleted when the changes are saved or discarded (editor.js → view.draftDrop), when
//   the banner is restored or discarded, and when the text matches the disk again.
// - Expiry: drafts older than DRAFT_DAYS days are deleted automatically (pruneDrafts, once on
//   install), only inside a folder named my-files-drafts.
// main.js calls draftLoaded (after loading a document) and draftBar (view), and starts draftTick
// (polling); close() calls draftKeep.
import { div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { exec, appHome, readTextFile, writeTextFile } from "herdr";
import { fnv1a } from "./mermaid.js";
import { stamp } from "./source.js";
import { withEol } from "./editor.js";
import { execPath } from "./wsl.js";   // exec in the distro; appHome() may be C:\… (Windows app in WSL mode)

export const DRAFT_DELAY = 2000;   // ms after the last keystroke
export const DRAFT_DAYS = 30;      // older drafts are deleted automatically
export const draftsDir = () => appHome() + "/my-files-drafts";
export const draftPath = (abs, dir = draftsDir()) => dir + "/" + fnv1a(abs) + ".json";

/** Writes (or replaces) the draft of abs. */
export async function writeDraft(abs, text, dir = draftsDir()) {
  const r = await exec("mkdir", ["-p", "--", await execPath(dir)]);
  if (r.code !== 0) throw new Error((r.stderr || "mkdir failed").trim());
  const p = draftPath(abs, dir);
  const old = await readTextFile(p).catch(() => null);
  await writeTextFile(p, JSON.stringify({ path: abs, text, t: Date.now() }), old);
}

/** The draft of abs ({ path, text, t }) or null (none, unreadable or for another path). */
export async function readDraft(abs, dir = draftsDir()) {
  let raw;
  try { raw = await readTextFile(draftPath(abs, dir)); } catch { return null; }
  if (!raw) return null;
  try {
    const d = JSON.parse(raw);
    return d && d.path === abs && typeof d.text === "string" && typeof d.t === "number" ? d : null;
  } catch { return null; }
}

export async function dropDraft(abs, dir = draftsDir()) {
  await exec("rm", ["-f", "--", await execPath(draftPath(abs, dir))]).catch(() => null);
}

/** Deletes drafts (*.json) older than days days. Only acts if dir is a path whose last
 *  folder is "my-files-drafts" (never with an empty path, the root or the home). Returns true
 *  if it ran the deletion. */
export async function pruneDrafts(dir = draftsDir(), days = DRAFT_DAYS) {
  const d = String(dir ?? "").replace(/[\\/]+$/, "");
  if (!/^(\/|[A-Za-z]:[\\/]).*[\\/]my-files-drafts$/.test(d) || !(days > 0)) return false;
  try {
    const r = await exec("find", [await execPath(d), "-maxdepth", "1", "-type", "f", "-name", "*.json", "-mtime", "+" + Math.floor(days), "-delete"]);
    return r.code === 0;
  } catch { return false; }
}

/** dir: the drafts folder (the self-test uses a temporary one). */
export function installDrafts(view, dir = draftsDir()) {
  pruneDrafts(dir).catch(() => null);   // expiry on install; not awaited
  view.draft = null;          // { path, text, t } offered in the banner
  view.draftFor = null;       // the path whose draft was already checked for this opening
  view.draftPending = null;   // { path, text }: restore as soon as the editable Raw is loaded
  view.draftDue = 0;          // ms: when to write the running draft (0 = nothing pending)
  view.draftOwn = null;       // the path whose draft this copy wrote (to delete it if undone)

  /** close(): saves the unsaved changes of the open file. */
  view.draftKeep = async () => {
    view.draftDue = 0;
    if (!view.dirty || !view.code || !view.file || !view.tree || view.ctx?.on) return;
    const abs = view.tree.abs(view.file);
    try { await writeDraft(abs, withEol(view.code.value(), view.doc?.text), dir); view.draftOwn = abs; }
    catch (e) { console.warn("draft:", String(e?.message ?? e)); }
  };

  /** Each editor change: the draft is written DRAFT_DELAY ms after the last one. */
  view.draftTouch = () => { view.draftDue = Date.now() + DRAFT_DELAY; };

  /** Polling (main.js, every ~500 ms): writes the pending draft, or deletes our own if the text
   *  matches the disk again. now: for the self-test. */
  view.draftTick = async (now = Date.now()) => {
    if (!view.draftDue || now < view.draftDue) return;
    view.draftDue = 0;
    if (view.dirty) return view.draftKeep();
    if (view.draftOwn && view.file && view.tree && view.draftOwn === view.tree.abs(view.file)) {
      const abs = view.draftOwn;
      view.draftOwn = null;
      if (view.draft?.path !== abs) await dropDraft(abs, dir);   // a draft offered in the banner stays
    }
  };

  view.draftDrop = (abs) => {
    view.draftDue = 0;
    if (view.draftOwn === abs) view.draftOwn = null;
    if (view.draft?.path === abs) view.draft = null;
    return dropDraft(abs, dir);
  };

  /** After loading a document (show): applies a pending restore or checks for a draft. */
  view.draftLoaded = async (abs, doc, cx) => {
    if (view.ctx?.on || !doc || (doc.kind !== "text" && doc.kind !== "markdown") || doc.truncated) return;
    const pend = view.draftPending;
    if (pend && pend.path === abs && view.editable() && view.code) {
      view.draftPending = null;
      apply(pend.text);
      return;
    }
    if (view.draftFor === abs) return;
    view.draftFor = abs;
    const d = await readDraft(abs, dir);
    if (!d || view.tree?.abs(view.file ?? "") !== abs) return;
    if (d.text === doc.text) { await dropDraft(abs, dir); return; }
    // The file changed after the draft: offered anyway, with a warning (never deleted silently).
    const s = await stamp(abs, null).catch(() => "missing");
    const mtime = Number(s.split(" ")[0]);
    if (view.tree?.abs(view.file ?? "") !== abs) return;
    view.draft = { ...d, stale: Number.isFinite(mtime) && mtime * 1000 >= d.t };
    cx.notify();
  };

  const apply = (text) => {
    view.code.set_value(text);
    view.dirty = view.code.value() !== view.doc?.text;
    if (view.draft) dropDraft(view.draft.path, dir);
    view.draft = null;
    view.note = "Restored unsaved changes · Ctrl+S to save";
    view.draftTouch();   // the restored text is kept safe in a draft again
  };

  view.draftRestore = (cx) => {
    const d = view.draft;
    if (!d) return;
    if (view.code && view.editable()) apply(d.text);
    else if (view.dual?.()) { view.draftPending = { path: d.path, text: d.text }; view.draft = null; dropDraft(d.path, dir); view.setRaw(true, cx); }
    else { view.note = "Can't restore here: the file can't be edited"; }
    cx.notify();
  };

  view.draftDiscard = (cx) => {
    const d = view.draft;
    if (d) dropDraft(d.path, dir);
    view.draft = null;
    cx.notify();
  };

  /** The banner, if the open file has a draft. */
  view.draftShown = () => Boolean(view.draft && view.file && view.tree && view.draft.path === view.tree.abs(view.file));
  view.draftBar = (t) => h_flex().h(30).flex_none().px(10).gap(8).items_center().border_b(1).border_color(t.border).bg(t.chrome)
    .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.ansi3).child(view.draft?.stale
      ? "Unsaved changes from a draft · the file changed after it: Restore replaces that change"
      : "Unsaved changes from a draft (a closed or other window)"))
    .child(view.textButton("fp-draft-restore", "Restore", t, (_e, cx) => view.draftRestore(cx)))
    .child(view.textButton("fp-draft-discard", "Discard", t, (_e, cx) => view.draftDiscard(cx)));
}
