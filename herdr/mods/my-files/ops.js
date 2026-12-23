// File operations of the Files panel.
//
// - view.runOp(req, cx): called by common.js on shared("my-files.op") = { op, path, dir,
//   from, t } (from the my-files-menu menu) and by the shortcuts (opsKey). op: new-file, new-folder,
//   rename, duplicate, copy, cut, paste, delete, copy-path, open-outside. path: the item (the root if
//   the background was clicked); dir: the target folder (the folder itself, or the file's folder).
// - view.opsKey(e, cx, where): F2, Del, Ctrl+C/X/V with the tree focused.
// - view.opsMenu(rel, cx): opens the menu (rel null = the tree's background, the root).
// - view.opsDrop(paths, cx): files dropped from outside onto the tree → copy.
// - view.opsDrag(el, row): makes the row a native drag source (a path for terminals).
// Everything goes through exec("sh", ["-c", SCRIPT, "fp", ...paths]): paths always as arguments, "--"
// before them, and the result is checked in the same script. Internal clipboard in
// shared(CLIP_KEY); "Copy path" uses the system one. Delete = freedesktop Trash by hand
// (Trash/info/<name>.trashinfo with X-MyHerdr=1, then Trash/files/<name>); the side copy
// purges once a day what this Trash put there more than TRASH_DAYS days ago.
import { exec, shared, setShared, openOverlay, checking } from "herdr";
import { openOutside } from "./pages.js";
import { localHome, execPath } from "./wsl.js";

export const CLIP_KEY = "my-files.clipboard";   // { op: "copy" | "cut", paths, on, t }
const PURGE_KEY = "my-files.trash.purged";      // ms of the last purge (any copy)
export const TRASH_DAYS = 30;
const DAY = 86400000;
const TIMEOUT = 600000;                          // a copy to /mnt/c can take a while
const MENU_W = 220, MENU_H = 352;

const EX = 'ex() { [ -e "$1" ] || [ -L "$1" ]; }; ';
// Portability: the scripts run on the space's machine, which may not be GNU.
// - DEV: device number; GNU/BusyBox `stat -c %d`, BSD/macOS `stat -f %d`.
// - TS: seconds of a DeletionDate (YYYY-MM-DDThh:mm:ss, local time); GNU `date -d`, BusyBox
//   with a space instead of T, BSD/macOS `date -j -f`. Empty and an error if none understands it.
// - CPP: cp options to keep mode and timestamps: GNU --preserve=mode,timestamps; otherwise -p.
// - mv -T (never move into an existing folder with that name) has no safe substitute:
//   the Trash first checks whether mv supports it and, if not, exits with a clear error touching nothing.
// On Linux (GNU) the first form always works: the behaviour does not change.
const DEV = 'dev() { stat -c %d -- "$1" 2>/dev/null || stat -f %d -- "$1"; }; ';
const TS = 'ts() { date -d "$1" +%s 2>/dev/null || date -d "$(printf %s "$1" | tr T " ")" +%s 2>/dev/null || date -j -f %Y-%m-%dT%H:%M:%S "$1" +%s 2>/dev/null; }; ';
const CPP = 'if cp --help 2>&1 | grep -q -e --preserve; then CPP=--preserve=mode,timestamps; else CPP=-p; fi; ';
// Trash folder: aborts if it ends up empty (neither XDG_DATA_HOME nor HOME).
const TRASH_DIR = 'D=${XDG_DATA_HOME:-${HOME:+$HOME/.local/share}}; [ -n "$D" ] || { echo "No Trash folder (HOME is not set)" >&2; exit 2; }; TRASH=$D/Trash; ';

// $1 path, $2 f|d. Creates exclusively (set -C) and checks.
const NEW = EX + 'ex "$1" && { echo "Already exists" >&2; exit 5; }; if [ "$2" = d ]; then mkdir -- "$1" || exit 1; else ( set -C; : > "$1" ) || exit 1; fi; ex "$1" || { echo "Not created" >&2; exit 1; }';

// $1 source, $2 target, $3 "1" if only the case changes (case-insensitive file systems).
const RENAME = EX + 'ex "$1" || { echo "No longer exists" >&2; exit 4; }; ' +
  'if [ "$3" = 1 ] && [ "$1" -ef "$2" ]; then t="$2.my-herdr-$$"; mv -n -- "$1" "$t" && mv -n -- "$t" "$2" || exit 1; ' +
  'elif ex "$2"; then echo "Already exists" >&2; exit 5; else mv -n -- "$1" "$2" || exit 1; fi; ' +
  'ex "$2" || { echo "Not renamed" >&2; exit 1; }; [ "$3" = 1 ] || ! ex "$1" || { echo "The original is still there" >&2; exit 1; }';

// $1 cp|mv, $2 source, $3 target folder, $4 base, $5 extension ("" for folders).
// First free name: base+ext, "base (copy)ext", "base (copy 2)ext"…; prints the chosen one.
const PLACE = EX + 'm=$1; s=$2; d=$3; b=$4; e=$5; ex "$s" || { echo "No longer exists: $s" >&2; exit 4; }; ' +
  '[ -d "$d" ] || { echo "Not a folder: $d" >&2; exit 4; }; c=$b$e; i=1; ' +
  'while ex "$d/$c"; do i=$((i+1)); if [ $i -eq 2 ]; then c="$b (copy)$e"; else c="$b (copy $((i-1)))$e"; fi; [ $i -gt 1000 ] && { echo "No free name" >&2; exit 1; }; done; ' +
  't=$d/$c; if [ "$m" = mv ]; then mv -n -- "$s" "$t" || exit 1; else cp -RPn -- "$s" "$t" || exit 1; fi; ' +
  'ex "$t" || { echo "Not created: $t" >&2; exit 1; }; if [ "$m" = mv ] && ex "$s"; then echo "The original is still there" >&2; exit 1; fi; printf %s "$c"';

// $1 path. "same" | "other": is it on the same file system as the Trash?
const PROBE = DEV + TRASH_DIR + 't=$TRASH; while [ ! -e "$t" ]; do t=$(dirname -- "$t"); done; ' +
  'a=$(dev "$(dirname -- "$1")") && b=$(dev "$t") || exit 1; [ "$a" = "$b" ] && echo same || echo other';

// $1 path, $2 Path= URL-encoded. Creates the .trashinfo exclusively BEFORE moving; if the
// name is taken it tries <name>.2, .3…
// - Same file system: `mv -n` is atomic; if it fails, the target is NOT ours and is left alone.
// - Other file system (e.g. /mnt/c): copies to a temporary of ours, renames it to the final name and
//   only then deletes the source. If the copy fails, the copy is removed (the source is intact). If
//   deleting the source partly fails, the complete copy IS KEPT in the Trash (exit 6).
const TRASH = EX + DEV + CPP + TRASH_DIR + 'mkdir -p -- "$TRASH/files" "$TRASH/info" || exit 2; s=$1; ex "$s" || { echo "No longer exists" >&2; exit 4; }; ' +
  // Does mv support -nT? Tried on a temporary of ours, before reserving anything or touching the source.
  'p="$TRASH/files/.my-herdr-tmp.$$.mvT"; rm -rf -- "$p"; mkdir -- "$p" || { echo "Could not prepare the Trash" >&2; exit 2; }; ok=0; : > "$p/a" && mv -nT -- "$p/a" "$p/b" 2>/dev/null && [ -e "$p/b" ] && ok=1; rm -rf -- "$p"; ' +
  '[ "$ok" = 1 ] || { echo "Delete needs mv -T (GNU coreutils), which this machine lacks: nothing was moved" >&2; exit 7; }; ' +
  'base=${s##*/}; name=$base; i=1; now=$(date +%Y-%m-%dT%H:%M:%S); ' +
  'while :; do info="$TRASH/info/$name.trashinfo"; ' +
  'if ! ex "$TRASH/files/$name" && ( set -C; printf "[Trash Info]\\nPath=%s\\nDeletionDate=%s\\nX-MyHerdr=1\\n" "$2" "$now" > "$info" ) 2>/dev/null; then break; fi; ' +
  'i=$((i+1)); [ $i -gt 9999 ] && { echo "No free name in the Trash" >&2; exit 3; }; name="$base.$i"; done; ' +
  'f="$TRASH/files/$name"; sd=$(dev "$(dirname -- "$s")") && td=$(dev "$TRASH/files") || { rm -f -- "$info"; echo "Could not check the drive" >&2; exit 1; }; ' +
  'if [ "$sd" = "$td" ]; then ' +
    'if mv -nT -- "$s" "$f" && ex "$f" && ! ex "$s"; then printf %s "$name"; exit 0; fi; ' +
    // The name is ours (the info file was reserved exclusively): if the target exists, mv got to
    // copy (bind mounts: rename gives EXDEV and mv copies and deletes). It is kept, not deleted.
    'if ex "$f"; then printf %s "$name"; ex "$s" || exit 0; echo "Partly moved to the Trash: a copy is in the Trash, but some items could not be removed from the original" >&2; exit 6; fi; ' +
    'rm -f -- "$info"; echo "Could not move it to the Trash" >&2; exit 1; fi; ' +
  'tmp="$TRASH/files/.my-herdr-tmp.$$.$i"; ' +
  'if ex "$tmp" || ! cp -RP $CPP -- "$s" "$tmp"; then rm -rf -- "$tmp"; rm -f -- "$info"; echo "Could not copy it to the Trash (the original is untouched)" >&2; exit 1; fi; ' +
  'if ! mv -nT -- "$tmp" "$f" || ex "$tmp"; then rm -rf -- "$tmp"; rm -f -- "$info"; echo "Could not move it to the Trash (the original is untouched)" >&2; exit 1; fi; ' +
  'if rm -rf -- "$s" && ! ex "$s"; then printf %s "$name"; exit 0; fi; ' +
  'printf %s "$name"; echo "Partly moved to the Trash: a complete copy is in the Trash, but some items could not be removed from the original" >&2; exit 6';

// $1 days. Only what this Trash put there (X-MyHerdr=1, or X-MiHerdr=1 written before the rename to
// my-herdr: kept on purpose so those items still expire), with its pair in files/ and older.
const PURGE = TS + TRASH_DIR + '[ -d "$TRASH/info" ] || exit 0; lim=$(( $(date +%s) - $1 * 86400 )); n=0; ' +
  'for f in "$TRASH/info"/*.trashinfo; do [ -f "$f" ] || continue; name=${f##*/}; name=${name%.trashinfo}; ' +
  'case "$name" in ""|*/*|*..*) continue;; esac; ' +
  'grep -qx -e "X-MyHerdr=1" -e "X-MiHerdr=1" -- "$f" || continue; { [ -e "$TRASH/files/$name" ] || [ -L "$TRASH/files/$name" ]; } || continue; ' +
  'd=$(sed -n "s/^DeletionDate=//p" -- "$f" | head -n 1); s=$(ts "$d") || continue; [ "$s" -lt "$lim" ] || continue; ' +
  'rm -rf -- "$TRASH/files/$name" && rm -f -- "$f" && n=$((n+1)); done; ' +
  // Leftovers of interrupted copies (D2-4): our temporaries older than a day (also the .mi-herdr-tmp.*
  // prefix used before my-herdr, kept on purpose) and our info files with no file.
  '[ -d "$TRASH/files" ] && find "$TRASH/files" -maxdepth 1 \\( -name ".my-herdr-tmp.*" -o -name ".mi-herdr-tmp.*" \\) -mmin +1440 -exec rm -rf -- {} + 2>/dev/null; ' +
  'for f in "$TRASH/info"/*.trashinfo; do [ -f "$f" ] || continue; name=${f##*/}; name=${name%.trashinfo}; ' +
  'case "$name" in ""|*/*|*..*) continue;; esac; grep -qx -e "X-MyHerdr=1" -e "X-MiHerdr=1" -- "$f" || continue; ' +
  '{ [ -e "$TRASH/files/$name" ] || [ -L "$TRASH/files/$name" ]; } && continue; ' +
  'd=$(sed -n "s/^DeletionDate=//p" -- "$f" | head -n 1); s=$(ts "$d") || continue; ' +
  '[ "$s" -lt "$(( $(date +%s) - 86400 ))" ] && rm -f -- "$f"; done; echo "$n"';

/** The scripts, for the self-test (selftest.js); they run just as here, with "fp" as $0. */
export const SCRIPTS = { NEW, RENAME, PLACE, PROBE, TRASH, PURGE };

/** data: another XDG_DATA_HOME (the self-test's Trash, view.trashData); null = the user's. */
async function sh(script, args, on, data = null) {
  const argv = ["-c", script, "fp", ...args];
  try { return await (data ? exec("env", ["XDG_DATA_HOME=" + data, "sh", ...argv], { on: on ?? null, timeout: TIMEOUT })
    : exec("sh", argv, { on: on ?? null, timeout: TIMEOUT })); }
  catch (e) { return { code: -1, stdout: "", stderr: String(e?.message ?? e) }; }
}

const why = (r, what) => (r.stderr || "").trim().split("\n").pop() || what + " failed (exit " + r.code + ")";
const nameOf = (abs) => abs.slice(abs.lastIndexOf("/") + 1);
const dirOf = (abs) => abs.slice(0, abs.lastIndexOf("/")) || "/";
const join = (dir, name) => (dir === "/" ? "/" : dir + "/") + name;
/** abs is root or inside it. */
const within = (abs, root) => abs === root || abs.startsWith(root === "/" ? "/" : root + "/");
/** abs is strictly inside root (never the root itself). */
const inside = (abs, root) => abs !== root && within(abs, root);
const tilde = (p) => { const h = localHome(); return p === h || p.startsWith(h + "/") ? "~" + p.slice(h.length) : p; };

function badName(n) {
  if (!n) return "The name is empty";
  if (n.includes("/")) return "A name can't contain /";
  if (n === "." || n === "..") return "Invalid name: " + n;
  if (/[\x00-\x1f\x7f]/.test(n)) return "A name can't contain control characters";
  return null;
}

/** "base" and ".ext" of a file (folders and names starting with a dot have no ext). */
function split(name, dir) {
  const dot = dir ? -1 : name.lastIndexOf(".");
  return dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
}

/** Path= of a .trashinfo: each segment URL-encoded (also !'()*). */
export function urlPath(abs) {
  return abs.split("/").map((s) => encodeURIComponent(s).replace(/[!'()*]/g, (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase())).join("/");
}

function clip(view) {
  const c = /** @type {any} */ (shared(CLIP_KEY));
  if (!c || !Array.isArray(c.paths) || !c.paths.length) return null;
  return (c.on ?? null) === (view.ctx?.on ?? null) ? c : null;
}

export function installOps(view, cx) {
  view.runOp = (req, cx) => runOp(view, req, cx);
  view.opsKey = (e, cx, where) => opsKey(view, e, cx, where);
  view.opsMenu = (rel, cx) => openMenu(view, rel, cx);
  view.opsDrop = (paths, cx) => drop(view, paths, cx);
  view.opsDrag = (el, row) => drag(view, el, row);
  if (view.mode === "side" && !checking()) cx.spawn(async (cx) => purgeLoop(view, cx));
}

// ---- menu, keys, drag ---------------------------------------------------------

function openMenu(view, rel, cx) {
  const tree = view.tree;
  if (!tree?.root || !tree.loaded || !view.copyId) return;
  // A right click on a row also reaches the panel (bubbling): the background opens no second menu.
  if (rel == null && Date.now() - (view.menuAt ?? 0) < 300) return;
  const row = rel == null ? null : tree.rows().find((r) => r.path === rel);
  if (rel != null && !row) return;
  view.menuAt = Date.now();
  if (row) { view.cursor = row.path; view.treeFocus?.focus(); cx.notify(); }
  const abs = row ? tree.abs(row.path) : tree.root;
  const dir = !row || row.dir ? abs : dirOf(abs);
  openOverlay({ mod: "my-files-menu", kind: "popup", width: MENU_W, height: MENU_H,
    props: { from: view.copyId, path: abs, dir, name: row ? row.name : tilde(tree.root), 
      isRoot: !row, canPaste: Boolean(clip(view)), local: !view.ctx?.on } });
}

function opsKey(view, e, cx, where) {
  if (where !== "tree" || view.ts || !view.tree?.root || !view.copyId) return false;
  const m = e.modifiers, cmd = (m.control || m.platform) && !m.alt && !m.shift;
  const plain = !m.control && !m.platform && !m.alt && !m.shift;
  let op = null;
  if (plain && e.key === "f2") op = "rename";
  else if (plain && e.key === "delete") op = "delete";
  else if (cmd && e.key === "c") op = "copy";
  else if (cmd && e.key === "x") op = "cut";
  else if (cmd && e.key === "v") op = "paste";
  if (!op) return false;
  const tree = view.tree, row = view.cursor == null ? null : tree.rows().find((r) => r.path === view.cursor);
  if (!row && op !== "paste") return false;
  const path = row ? tree.abs(row.path) : tree.root;
  const dir = !row || row.dir ? path : dirOf(path);
  spawnOp(view, { op, path, dir, from: view.copyId, t: Date.now() }, cx);
  return true;
}

function spawnOp(view, req, cx) {
  cx.spawn(async (cx) => {
    try { await runOp(view, req, cx); }
    catch (e) { view.note = String(e?.message ?? e); }
    cx.notify();
  });
}

/** Row → native drag source towards the terminals [⚠️ UNVERIFIED in virtual lists]. */
function drag(view, el, row) {
  if (view.noDrag || !view.tree?.root) return el;
  try { return el.id("fp-row-" + row.path).drag_paths([view.tree.abs(row.path)], { on: view.ctx?.on ?? null }); }
  catch (e) { view.noDrag = true; console.warn("drag_paths:", String(e?.message ?? e)); return el; }
}

/** Files dropped from outside (Explorer, another program): copied into the chosen folder. */
function drop(view, paths, cx) {
  const tree = view.tree;
  if (!tree?.root || !Array.isArray(paths) || !paths.length) return;
  if (view.ctx?.on) { view.note = "Dropping files onto a remote folder isn't supported"; cx.notify(); return; }
  // A drag from the tree itself: on_drop does not say which row it was dropped on, so moving by
  // dragging is unreliable; moving is done with Cut and Paste.
  if (paths.every((p) => inside(p, tree.root))) { view.note = "To move items inside the tree, use Cut and Paste"; cx.notify(); return; }
  const row = view.cursor == null ? null : tree.rows().find((r) => r.path === view.cursor);
  const dir = !row ? tree.root : row.dir ? tree.abs(row.path) : dirOf(tree.abs(row.path));
  cx.spawn(async (cx) => {
    // Windows app in WSL mode: Explorer gives C:\… paths; the commands run in the distro (/mnt/c/…).
    try { const local = await Promise.all(paths.map((p) => execPath(p)));
          await pasteInto(view, { op: "copy", paths: local, on: null }, dir, cx, "Dropped"); }
    catch (e) { view.note = String(e?.message ?? e); }
    cx.notify();
  });
}

// ---- operations ----------------------------------------------------------------

async function runOp(view, req, cx) {
  const tree = view.tree, root = tree?.root;
  if (!root || !req?.op) return;
  if (view.opBusy) { view.note = "Another file operation is still running"; return; }
  const path = typeof req.path === "string" && req.path.startsWith("/") ? req.path : root;
  const dir = typeof req.dir === "string" && req.dir.startsWith("/") ? req.dir : root;
  const env = { view, ctx: view.ctx, root, on: view.ctx?.on ?? null, cx };
  // opBusy is always released in the finally: ask() always resolves (answer, cancel or
  // timeout, common.js), so no operation waits forever.
  view.opBusy = true;
  try {
    switch (req.op) {
      case "new-file": return await create(env, dir, "f");
      case "new-folder": return await create(env, dir, "d");
      case "rename": return await rename(env, path);
      case "duplicate": return await duplicate(env, path);
      case "copy": case "cut": return toClipboard(env, req.op, path);
      case "paste": {
        const c = clip(view);
        if (!c) { view.note = shared(CLIP_KEY) ? "Can't paste between machines" : "Nothing to paste"; return; }
        return await pasteInto(view, c, dir, cx);
      }
      case "delete": return await trash(env, path);
      case "copy-path": cx.write_to_clipboard(path); view.note = "Copied path: " + tilde(path); return;
      case "open-outside":
        if (env.on) { view.note = "Open outside: only on this computer"; return; }
        await openOutside(path); return;
      default: view.note = "Unknown operation: " + req.op;
    }
  } finally {
    view.opBusy = false;
  }
}

/** Refreshes the tree and selects abs (expanding its folders). */
function select(env, abs) {
  const { view, ctx, cx } = env;
  if (view.ctx !== ctx) return;
  const rel = abs ? view.tree.rel(abs) : null;
  if (rel) {
    const parts = rel.split("/");
    for (let i = 1; i < parts.length; i++) view.tree.expanded.add(parts.slice(0, i).join("/"));
    view.cursor = rel;
  }
  view.refreshTree(ctx, null, cx, true);
  if (!rel) return;
  cx.spawn(async (cx) => {
    for (let i = 0; i < 100 && view.ctx === ctx && (ctx.busy || ctx.queued !== undefined); i++) await cx.sleep(50);
    if (view.ctx !== ctx) return;
    const i = view.tree.rows().findIndex((r) => r.path === rel);
    if (i >= 0) { view.cursor = rel; view.scroll.scroll_to_item(i, "center"); }
    cx.notify();
  });
}

function guard(env, abs, what) {
  if (!inside(abs, env.root)) { env.view.note = abs === env.root ? "The root folder can't be " + what : "Outside " + tilde(env.root) + ": " + tilde(abs); return false; }
  return true;
}

async function create(env, dir, kind) {
  const { view } = env;
  if (!within(dir, env.root)) { view.note = "Outside " + tilde(env.root) + ": " + tilde(dir); return; }
  const n = await view.ask({ kind: "name", title: kind === "d" ? "New folder" : "New file", value: "", hint: "In " + tilde(dir), ok: "Create" });
  if (n == null) return;
  const bad = badName(n);
  if (bad) { view.note = bad; return; }
  const target = join(dir, n);
  const r = await sh(NEW, [target, kind], env.on);
  if (r.code !== 0) { view.note = (kind === "d" ? "New folder: " : "New file: ") + why(r, "Create"); select(env, null); return; }
  view.note = (kind === "d" ? "Created folder " : "Created ") + n;
  select(env, target);
}

async function rename(env, path) {
  const { view } = env;
  if (!guard(env, path, "renamed")) return;
  const old = nameOf(path);
  const n = await view.ask({ kind: "name", title: "Rename", value: old, hint: "In " + tilde(dirOf(path)), ok: "Rename" });
  if (n == null) return;
  if (n === old) { view.note = "Rename: the name is the same"; return; }
  const bad = badName(n);
  if (bad) { view.note = bad; return; }
  const dst = join(dirOf(path), n);
  if ((await view.beforeOp([path], env.cx)) === "cancel") { view.note = "Cancelled: unsaved changes in the open file"; return; }
  const r = await sh(RENAME, [path, dst, n.toLowerCase() === old.toLowerCase() ? "1" : "0"], env.on);
  if (r.code !== 0) { view.note = "Rename: " + why(r, "Rename"); select(env, path); return; }
  view.afterRename(path, dst);
  view.note = "Renamed to " + n;
  select(env, dst);
}

async function isFolder(path, on) {
  return (await sh('[ -d "$1" ] && [ ! -L "$1" ]', [path], on)).code === 0;
}

async function duplicate(env, path) {
  const { view } = env;
  if (!guard(env, path, "duplicated")) return;
  const [b, e] = split(nameOf(path), await isFolder(path, env.on));
  const r = await sh(PLACE, ["cp", path, dirOf(path), b, e], env.on);
  if (r.code !== 0) { view.note = "Duplicate: " + why(r, "Duplicate"); select(env, null); return; }
  view.note = "Duplicated as " + r.stdout;
  select(env, join(dirOf(path), r.stdout));
}

function toClipboard(env, op, path) {
  const { view } = env;
  if (!guard(env, path, op === "cut" ? "moved" : "copied")) return;
  setShared(CLIP_KEY, { op, paths: [path], on: env.on, t: Date.now() });
  view.note = (op === "cut" ? "Cut: " : "Copied: ") + nameOf(path) + " · paste it into a folder (Ctrl+V)";
}

/**
 * Pastes c = { op, paths, on } into dir. Copying accepts sources outside the root; moving does not.
 * After a Cut with no errors, the clipboard is emptied.
 */
async function pasteInto(view, c, dir, cx, verb = null) {
  const ctx = view.ctx, root = view.tree.root, on = ctx?.on ?? null;
  const env = { view, ctx, root, on, cx };
  const move = c.op === "cut";
  if (!within(dir, root)) { view.note = "Outside " + tilde(root) + ": " + tilde(dir); return; }
  const todo = [];
  for (const src of c.paths) {
    if (typeof src !== "string" || !src.startsWith("/") || src === "/") continue;
    if (dir === src || dir.startsWith(src + "/")) { view.note = "Can't put a folder inside itself: " + nameOf(src); return; }
    if (move && !inside(src, root)) { view.note = "Only items inside " + tilde(root) + " can be moved here"; return; }
    if (move && dirOf(src) === dir) continue;   // already there
    todo.push(src);
  }
  if (!todo.length) { if (move) setShared(CLIP_KEY, null); view.note = move ? "Already in this folder" : "Nothing to paste"; return; }
  if (move && (await view.beforeOp(todo, cx)) === "cancel") { view.note = "Cancelled: unsaved changes in the open file"; return; }
  const errors = [];
  let last = null;
  for (const src of todo) {
    const [b, e] = split(nameOf(src), await isFolder(src, on));
    const r = await sh(PLACE, [move ? "mv" : "cp", src, dir, b, e], on);
    if (r.code !== 0) { errors.push(nameOf(src) + ": " + why(r, move ? "Move" : "Copy")); continue; }
    last = join(dir, r.stdout);
    if (move) view.afterRename(src, last);
  }
  if (move && !errors.length) setShared(CLIP_KEY, null);
  const done = todo.length - errors.length;
  view.note = errors.length ? errors.join(" · ")
    : (verb ?? (move ? "Moved" : "Pasted")) + " " + (done === 1 ? nameOf(last) : done + " items") + " into " + (dir === root ? tilde(root) : nameOf(dir));
  select(env, last);
}

async function trash(env, path) {
  const { view } = env;
  if (!guard(env, path, "deleted")) return;
  const name = nameOf(path);
  const probe = await sh(PROBE, [path], env.on, view.trashData);
  const other = probe.code === 0 && probe.stdout.trim() === "other";
  const ok = await view.ask({ kind: "choice", title: 'Move "' + name + '" to the Trash?',
    hint: other ? "It is on another drive: it will be copied to the Trash and then removed, which can take a while."
      : "You can restore it from the Trash for " + TRASH_DAYS + " days.",
    options: [{ label: "Move to Trash", value: "trash", danger: true, primary: true }] });
  if (ok !== "trash") return;
  if ((await view.beforeOp([path], env.cx)) === "cancel") { view.note = "Cancelled: unsaved changes in the open file"; return; }
  let enc;
  try { enc = urlPath(path); } catch { view.note = "Delete: the name can't be written in the Trash"; return; }
  const r = await sh(TRASH, [path, enc], env.on, view.trashData);
  if (r.code === -1) { view.note = "Delete: no answer after " + TIMEOUT / 60000 + " min; the result is uncertain. Refresh the tree (r) in a while."; select(env, null); return; }
  if (r.code === 6) { view.note = "Delete: " + why(r, "Delete"); select(env, null); return; }   // a complete copy in the Trash; the source, partly removed
  if (r.code !== 0) { view.note = "Delete: " + why(r, "Delete"); select(env, null); return; }
  view.note = "Moved to the Trash: " + name;
  const parent = dirOf(path);
  select(env, parent === env.root ? null : parent);
}

// ---- Trash purge ---------------------------------------------------------------

async function purgeLoop(view, cx) {
  await cx.sleep(60000);   // not at startup
  for (;;) {
    if (view.closed) return;
    const last = Number(shared(PURGE_KEY)) || 0;
    if (Date.now() - last >= DAY) {
      setShared(PURGE_KEY, Date.now());
      const r = await sh(PURGE, [String(TRASH_DAYS)], null);
      if (r.code !== 0) console.warn("trash purge:", why(r, "Purge"));
    }
    for (let i = 0; i < 60; i++) { if (view.closed) return; await cx.sleep(60000); }
  }
}
