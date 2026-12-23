// Self-test of the Files panel: command `my-files.selftest` (run by scripts/selftest.sh).
// Exercises the seams without touching the screen or the user's files:
// - ops.js's scripts in a temporary folder of its own (mktemp -d), with XDG_DATA_HOME inside it
//   (the Trash is temporary too);
// - Trash across file systems: a source in /dev/shm (tmpfs) and the Trash in /tmp;
// - names with spaces, a leading dash, accents and quotes in create, rename, paste and Trash;
// - ask() → answer, and runOp (new-file, rename, delete) calling ask() from common.js's loop,
//   on a fake view with the root and the Trash in the temporary folder (no dialog: silentAsk)
//   and with its OWN shared keys (TEST_OP / TEST_ANSWER), never the real my-files.op /
//   my-files.answer, in case the user has a menu or a dialog open;
// - saving from the editor (saveText and editor.js's editSave/editKeepMine on a fake view):
//   writes, keeps the permissions (a 755 stays 755) and, if the disk changed since it was
//   opened, overwrites nothing and raises the conflict warning;
// - ask() with a short timeout: with no answer it resolves null and the operation releases opBusy;
// - the scripts on a "non-GNU" machine: fake stat, date, mv and cp on the PATH that reject GNU
//   options: the fallbacks work and the Trash without mv -T touches nothing;
// - the editor's withEol and the drafts (drafts.js: running, on close, banner, restore,
//   discard and "the file changed afterwards") in the temporary folder.
// Result: appHome()/selftest-my-files.json = { ok, t, results: [{ name, ok, detail }] }.
// Never during `herdr-app check` (main.js checks it with checking()).
import { exec, appHome, shared, setShared, readTextFile, writeTextFile } from "herdr";
import { installCommon } from "./common.js";
import { installOps, SCRIPTS, urlPath } from "./ops.js";
import { withEol, saveText, installEditor } from "./editor.js";
import { writeDraft, readDraft, dropDraft, draftPath, installDrafts } from "./drafts.js";

const LOCK = "my-files.selftest.lock";
const TEST_OP = "my-files.selftest.op", TEST_ANSWER = "my-files.selftest.answer";
const SHM_RE = /^\/dev\/shm\/my-files-selftest\.[A-Za-z0-9]+$/;
export const RESULT = () => appHome() + "/selftest-my-files.json";

/** One copy at a time (every visible copy gets the command). */
export function selftestClaim() {
  const t = Number(shared(LOCK)) || 0;
  if (Date.now() - t < 3000) return false;   // the copies get the command within milliseconds
  setShared(LOCK, Date.now());
  return true;
}

export async function runSelftest(cx) {
  const results = [];
  const check = (name, ok, detail = "") => { results.push({ name, ok: Boolean(ok), detail: String(detail) }); };
  const mk = await exec("mktemp", ["-d", "/tmp/my-files-selftest.XXXXXX"]);
  const base = mk.stdout.trim();
  if (mk.code !== 0 || !/^\/tmp\/my-files-selftest\.[A-Za-z0-9]+$/.test(base)) {
    check("tmp-dir", false, mk.stderr || base);
    return finish(results);
  }
  const T = base + "/root", D = base + "/data";
  let shm = null;   // temporary folder in /dev/shm (another file system)
  await exec("mkdir", ["-p", "--", T, D]);
  const sh = (script, args) => exec("env", ["XDG_DATA_HOME=" + D, "sh", "-c", script, "fp", ...args], { timeout: 30000 })
    .catch((e) => ({ code: -1, stdout: "", stderr: String(e?.message ?? e) }));
  const ex = async (p) => (await exec("sh", ["-c", '[ -e "$1" ] || [ -L "$1" ]', "fp", p])).code === 0;
  const ls = async (d) => (await exec("ls", ["-A", "--", d])).stdout.split("\n").filter(Boolean);
  const safe = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, "threw: " + String(e?.message ?? e)); } };

  try {
    // ---- ops.js: create ----
    await safe("new-file", async () => {
      const r = await sh(SCRIPTS.NEW, [T + "/a.txt", "f"]);
      check("new-file", r.code === 0 && await ex(T + "/a.txt"), "exit " + r.code + " " + r.stderr);
      const again = await sh(SCRIPTS.NEW, [T + "/a.txt", "f"]);
      check("new-file-exists", again.code === 5, "exit " + again.code + " (5 expected)");
    });
    await safe("new-folder", async () => {
      const r = await sh(SCRIPTS.NEW, [T + "/dir", "d"]);
      const isDir = (await exec("test", ["-d", T + "/dir"])).code === 0;
      check("new-folder", r.code === 0 && isDir, "exit " + r.code + " " + r.stderr);
    });
    // ---- rename (also case only) ----
    await safe("rename", async () => {
      const r = await sh(SCRIPTS.RENAME, [T + "/a.txt", T + "/b.txt", "0"]);
      check("rename", r.code === 0 && await ex(T + "/b.txt") && !(await ex(T + "/a.txt")), "exit " + r.code + " " + r.stderr);
      const c = await sh(SCRIPTS.RENAME, [T + "/b.txt", T + "/B.txt", "1"]);
      const names = await ls(T);
      check("rename-case", c.code === 0 && names.includes("B.txt") && !names.includes("b.txt"), "exit " + c.code + " · " + names.join(","));
      await sh(SCRIPTS.NEW, [T + "/c.txt", "f"]);
      const k = await sh(SCRIPTS.RENAME, [T + "/B.txt", T + "/c.txt", "0"]);
      check("rename-conflict", k.code === 5 && await ex(T + "/B.txt") && await ex(T + "/c.txt"), "exit " + k.code + " (5 expected)");
    });
    // ---- pegar: conflicto → (copy), (copy 2); mover ----
    await safe("paste", async () => {
      const a = await sh(SCRIPTS.PLACE, ["cp", T + "/B.txt", T, "B", ".txt"]);
      const b = await sh(SCRIPTS.PLACE, ["cp", T + "/B.txt", T, "B", ".txt"]);
      check("paste-copy-conflict", a.code === 0 && a.stdout === "B (copy).txt" && b.stdout === "B (copy 2).txt",
        JSON.stringify([a.stdout, b.stdout, a.stderr]));
      const m = await sh(SCRIPTS.PLACE, ["mv", T + "/c.txt", T + "/dir", "c", ".txt"]);
      check("paste-move", m.code === 0 && m.stdout === "c.txt" && await ex(T + "/dir/c.txt") && !(await ex(T + "/c.txt")),
        "exit " + m.code + " " + m.stdout + " " + m.stderr);
    });
    // ---- Trash on the same file system ----
    await safe("trash", async () => {
      const p = await sh(SCRIPTS.PROBE, [T + "/B.txt"]);
      check("trash-probe-same", p.code === 0 && p.stdout.trim() === "same", p.stdout + p.stderr);
      const r = await sh(SCRIPTS.TRASH, [T + "/B.txt", urlPath(T + "/B.txt")]);
      const info = await readTextFile(D + "/Trash/info/B.txt.trashinfo").catch(() => null);
      check("trash-same-fs", r.code === 0 && r.stdout === "B.txt" && await ex(D + "/Trash/files/B.txt") && !(await ex(T + "/B.txt"))
        && /X-MyHerdr=1/.test(info ?? "") && (info ?? "").includes("Path=" + urlPath(T + "/B.txt")), "exit " + r.code + " " + r.stdout + " " + r.stderr);
      await sh(SCRIPTS.NEW, [T + "/B.txt", "f"]);
      const r2 = await sh(SCRIPTS.TRASH, [T + "/B.txt", urlPath(T + "/B.txt")]);
      check("trash-name-taken", r2.code === 0 && r2.stdout === "B.txt.2" && await ex(D + "/Trash/files/B.txt.2"), "exit " + r2.code + " " + r2.stdout);
    });
    // ---- Trash across file systems (/dev/shm → /tmp): copies, renames and deletes the source ----
    await safe("trash-cross-fs", async () => {
      const m = await exec("mktemp", ["-d", "/dev/shm/my-files-selftest.XXXXXX"]);
      shm = m.stdout.trim();
      if (m.code !== 0 || !SHM_RE.test(shm)) { shm = null; check("trash-cross-fs", false, "no /dev/shm: " + m.stderr); return; }
      const dev = async (p) => (await exec("stat", ["-c", "%d", "--", p])).stdout.trim();
      if (await dev(shm) === await dev(D)) { check("trash-cross-fs", false, "/dev/shm is on the same drive as /tmp here: can't test"); return; }
      const f = shm + "/cross file é.txt", dir = shm + "/cross dir";
      await exec("sh", ["-c", 'printf "hello\\n" > "$1" && mkdir -- "$2" && printf x > "$2/in.txt"', "fp", f, dir]);
      const p = await sh(SCRIPTS.PROBE, [f]);
      check("trash-probe-other", p.code === 0 && p.stdout.trim() === "other", p.stdout + p.stderr);
      const r = await sh(SCRIPTS.TRASH, [f, urlPath(f)]);
      const name = r.stdout, info = await readTextFile(D + "/Trash/info/" + name + ".trashinfo").catch(() => null);
      const body = await readTextFile(D + "/Trash/files/" + name).catch(() => null);
      check("trash-cross-fs-file", r.code === 0 && name === "cross file é.txt" && body === "hello\n" && !(await ex(f))
        && (info ?? "").includes("Path=" + urlPath(f)), "exit " + r.code + " " + name + " " + r.stderr);
      const r2 = await sh(SCRIPTS.TRASH, [dir, urlPath(dir)]);
      check("trash-cross-fs-folder", r2.code === 0 && await ex(D + "/Trash/files/" + r2.stdout + "/in.txt") && !(await ex(dir)),
        "exit " + r2.code + " " + r2.stdout + " " + r2.stderr);
      const left = (await ls(D + "/Trash/files")).filter((n) => n.startsWith(".my-herdr-tmp"));
      check("trash-cross-fs-no-temp", left.length === 0, left.join(","));
    });
    // ---- hard names: spaces, leading dash, accents, quotes ----
    await safe("odd-names", async () => {
      const names = ["with space.txt", "-dash.txt", "ñandú é.txt", "q\"uo'te.txt", "--", "$(echo no).txt"];
      const bad = [];
      for (const n of names) {
        const a = T + "/" + n, b = T + "/" + n + " 2";
        const c = await sh(SCRIPTS.NEW, [a, "f"]);
        if (c.code !== 0 || !(await ex(a))) { bad.push("new " + n + ": " + c.stderr); continue; }
        const r = await sh(SCRIPTS.RENAME, [a, b, "0"]);
        if (r.code !== 0 || !(await ex(b)) || await ex(a)) { bad.push("rename " + n + ": " + r.stderr); continue; }
        const dot = n.lastIndexOf(".");
        const [base, ext] = dot > 0 ? [n.slice(0, dot), n.slice(dot)] : [n, ""];
        const pc = await sh(SCRIPTS.PLACE, ["cp", b, T + "/dir", base, ext]);
        if (pc.code !== 0 || pc.stdout !== n || !(await ex(T + "/dir/" + n))) { bad.push("paste " + n + ": " + pc.stdout + " " + pc.stderr); continue; }
        const tr = await sh(SCRIPTS.TRASH, [b, urlPath(b)]);
        const info = await readTextFile(D + "/Trash/info/" + tr.stdout + ".trashinfo").catch(() => null);
        if (tr.code !== 0 || tr.stdout !== n + " 2" || await ex(b) || !(await ex(D + "/Trash/files/" + tr.stdout)) || !(info ?? "").includes("Path=" + urlPath(b)))
          bad.push("trash " + n + ": exit " + tr.code + " " + tr.stdout + " " + tr.stderr);
      }
      const odd = (await ls(T)).filter((x) => x === "no.txt" || x === "no.txt 2");   // $(…) never runs
      check("odd-names", bad.length === 0 && odd.length === 0, bad.join(" · ") || names.length + " names");
    });
    // ---- purge: only our own and old (also the marker written before my-herdr) ----
    await safe("purge", async () => {
      const old = "DeletionDate=2000-01-01T00:00:00";
      const seed = 'cd "$1/Trash" && : > files/old-mine && : > files/old-legacy && : > files/old-foreign && : > files/new-mine' +
        ' && printf "[Trash Info]\\nPath=/x/old-mine\\n%s\\nX-MyHerdr=1\\n" "$2" > info/old-mine.trashinfo' +
        ' && printf "[Trash Info]\\nPath=/x/old-legacy\\n%s\\nX-MiHerdr=1\\n" "$2" > info/old-legacy.trashinfo' +
        ' && printf "[Trash Info]\\nPath=/x/old-foreign\\n%s\\n" "$2" > info/old-foreign.trashinfo' +
        ' && printf "[Trash Info]\\nPath=/x/new-mine\\nDeletionDate=%s\\nX-MyHerdr=1\\n" "$(date +%Y-%m-%dT%H:%M:%S)" > info/new-mine.trashinfo';
      const s = await exec("sh", ["-c", seed, "fp", D, old]);
      if (s.code !== 0) { check("purge", false, "seed: " + s.stderr); return; }
      const r = await sh(SCRIPTS.PURGE, ["30"]);
      const files = await ls(D + "/Trash/files"), infos = await ls(D + "/Trash/info");
      check("purge-own-old", r.code === 0 && r.stdout.trim() === "2" && !files.includes("old-mine") && !infos.includes("old-mine.trashinfo")
        && !files.includes("old-legacy") && !infos.includes("old-legacy.trashinfo"),
        "exit " + r.code + " removed " + r.stdout.trim() + " · " + files.join(","));
      check("purge-keeps-foreign", files.includes("old-foreign") && infos.includes("old-foreign.trashinfo"), files.join(","));
      check("purge-keeps-recent", files.includes("new-mine") && files.includes("B.txt"), files.join(","));
      // our info files with no file: only those older than a day
      const s2 = await exec("sh", ["-c", 'cd "$1/Trash/info" && printf "[Trash Info]\\nPath=/x/o\\n%s\\nX-MyHerdr=1\\n" "$2" > orphan-old.trashinfo' +
        ' && printf "[Trash Info]\\nPath=/x/o\\nDeletionDate=%s\\nX-MyHerdr=1\\n" "$(date +%Y-%m-%dT%H:%M:%S)" > orphan-new.trashinfo', "fp", D, old]);
      const r2 = await sh(SCRIPTS.PURGE, ["30"]);
      const infos2 = await ls(D + "/Trash/info");
      check("purge-orphans", s2.code === 0 && r2.code === 0 && !infos2.includes("orphan-old.trashinfo") && infos2.includes("orphan-new.trashinfo"), infos2.join(","));
    });
    // ---- saving from the editor: permissions and conflict ----
    await safe("editor-save", async () => {
      const f = T + "/run me.sh";
      await exec("sh", ["-c", 'printf "old\\n" > "$1" && chmod 755 "$1"', "fp", f]);
      const mode = async () => (await exec("stat", ["-c", "%a", "--", f])).stdout.trim();
      const m = await saveText(f, "new\n", "old\n");
      const body = await readTextFile(f);
      // detail: whether the mode was lost on write (written) and whether it was restored (after)
      check("editor-save-mode", body === "new\n" && await mode() === "755",
        "before=" + m.before + " written=" + m.written + " after=" + m.after + " now=" + await mode() + " body=" + JSON.stringify(body));
      let threw = false;
      try { await saveText(f, "stale\n", "old\n"); } catch { threw = true; }
      check("editor-save-conflict", threw && await readTextFile(f) === "new\n" && await mode() === "755", "threw=" + threw + " body=" + JSON.stringify(await readTextFile(f)));
      // the editor's whole path: Ctrl+S (editSave), change on disk → conflict, "Keep mine"
      const v = editorView(T, "run me.sh", "new\n");
      installEditor(v, { bind_keys() {} });
      const fcx = { notify() {} };
      v.code.set_value("edited\n"); v.dirty = true;
      const ok1 = await v.editSave(fcx);
      check("editor-save-ok", ok1 && !v.dirty && v.doc.text === "edited\n" && await readTextFile(f) === "edited\n" && await mode() === "755",
        "ok=" + ok1 + " dirty=" + v.dirty + " note=" + v.note + " mode=" + await mode());
      await exec("sh", ["-c", 'printf "outside\\n" > "$1"', "fp", f]);   // another program changes it
      v.code.set_value("mine\n"); v.dirty = true;
      const ok2 = await v.editSave(fcx);
      check("editor-save-changed-on-disk", !ok2 && v.conflict && v.conflict.missing === false && v.dirty && await readTextFile(f) === "outside\n",
        "ok=" + ok2 + " conflict=" + JSON.stringify(v.conflict) + " body=" + JSON.stringify(await readTextFile(f)));
      await v.editKeepMine(fcx);
      check("editor-keep-mine", !v.dirty && !v.conflict && await readTextFile(f) === "mine\n" && await mode() === "755",
        "dirty=" + v.dirty + " note=" + v.note + " mode=" + await mode());
    });
    // ---- "non-GNU" machine: fake stat/date/mv/cp that reject GNU options ----
    await safe("portable", async () => {
      const bin = base + "/bsd-bin", D2 = base + "/data-bsd";
      const real = async (c) => (await exec("sh", ["-c", 'command -v "$1"', "fp", c])).stdout.trim();
      const [rstat, rdate, rmv, rcp] = [await real("stat"), await real("date"), await real("mv"), await real("cp")];
      const fakes = {
        stat: '#!/bin/sh\ncase " $* " in *" -c "*) echo "stat: illegal option -- c" >&2; exit 1;; esac\n' +
          'if [ "$1" = -f ] && [ "$2" = %d ]; then shift 2; [ "$1" = -- ] && shift; exec "' + rstat + '" -c %d -- "$1"; fi\nexit 1\n',
        date: '#!/bin/sh\n[ "$1" = -d ] && { echo "date: illegal option -- d" >&2; exit 1; }\n' +
          'if [ "$1" = -j ] && [ "$2" = -f ]; then exec "' + rdate + '" -d "$(printf %s "$4" | tr T " ")" "$5"; fi\nexec "' + rdate + '" "$@"\n',
        mv: '#!/bin/sh\nfor a; do case "$a" in --) break;; --*) ;; -*T*) echo "mv: illegal option -- T" >&2; exit 64;; esac; done\nexec "' + rmv + '" "$@"\n',
        cp: '#!/bin/sh\nfor a; do case "$a" in --) break;; --help|--preserve*) echo "usage: cp [-R [-H | -L | -P]] [-fi | -n] [-alpsvx] source target" >&2; exit 64;; esac; done\nexec "' + rcp + '" "$@"\n',
      };
      await exec("mkdir", ["-p", "--", bin, D2 + "/Trash/files", D2 + "/Trash/info"]);
      for (const [n, body] of Object.entries(fakes)) await writeTextFile(bin + "/" + n, body, null);
      await exec("chmod", ["755", "--", ...Object.keys(fakes).map((n) => bin + "/" + n)]);
      const path = (await exec("sh", ["-c", 'printf %s "$PATH"'])).stdout;
      const bsd = (script, args) => exec("env", ["PATH=" + bin + ":" + path, "XDG_DATA_HOME=" + D2, "sh", "-c", script, "fp", ...args], { timeout: 30000 })
        .catch((e) => ({ code: -1, stdout: "", stderr: String(e?.message ?? e) }));
      // the fakes really reject the GNU forms
      const sane = (await bsd('stat -c %d -- /', [])).code !== 0 && (await bsd('date -d 2000-01-01 +%s', [])).code !== 0;
      const f = T + "/bsd file.txt";
      await sh(SCRIPTS.NEW, [f, "f"]);
      const p = await bsd(SCRIPTS.PROBE, [f]);
      check("portable-probe", sane && p.code === 0 && p.stdout.trim() === "same", "fakes=" + sane + " exit " + p.code + " " + p.stdout + p.stderr);
      const seed = await exec("sh", ["-c", 'cd "$1/Trash" && : > files/old && printf "[Trash Info]\\nPath=/x/old\\nDeletionDate=2000-01-01T00:00:00\\nX-MyHerdr=1\\n" > info/old.trashinfo' +
        ' && : > files/new && printf "[Trash Info]\\nPath=/x/new\\nDeletionDate=%s\\nX-MyHerdr=1\\n" "$(date +%Y-%m-%dT%H:%M:%S)" > info/new.trashinfo', "fp", D2]);
      const r = await bsd(SCRIPTS.PURGE, ["30"]);
      const left = await ls(D2 + "/Trash/files");
      check("portable-purge", seed.code === 0 && r.code === 0 && r.stdout.trim() === "1" && !left.includes("old") && left.includes("new"),
        "exit " + r.code + " removed " + r.stdout.trim() + " · " + left.join(",") + " " + r.stderr);
      const t = await bsd(SCRIPTS.TRASH, [f, urlPath(f)]);
      const infos = await ls(D2 + "/Trash/info"), files = await ls(D2 + "/Trash/files");
      check("portable-trash-no-mv-T", t.code === 7 && /mv -T/.test(t.stderr) && await ex(f) && !infos.includes("bsd file.txt.trashinfo")
        && !files.some((n) => n.startsWith(".my-herdr-tmp")), "exit " + t.code + " " + t.stderr + " · " + files.join(","));
    });
    // ---- withEol ----
    await safe("with-eol", async () => {
      const cases = [["a", "a\n", "a\n"], ["a", "a\r\n", "a\r\n"], ["a\n", "x\n", "a\n"], ["a", "x", "a"], ["a", null, "a"], ["a\nb", "x\r\ny\r\n", "a\nb\r\n"]];
      const bad = cases.filter(([t, o, want]) => withEol(t, o) !== want);
      check("with-eol", bad.length === 0, bad.length ? "failed: " + JSON.stringify(bad) : cases.length + " cases");
    });
    // ---- borradores ----
    await safe("drafts", async () => {
      const dd = base + "/drafts", f = T + "/dir/c.txt";
      await writeDraft(f, "draft text", dd);
      const d = await readDraft(f, dd);
      check("draft-write-read", d?.text === "draft text" && d?.path === f && d.t > 0, JSON.stringify(d));
      await writeDraft(f, "second", dd);
      check("draft-replace", (await readDraft(f, dd))?.text === "second", "");
      await dropDraft(f, dd);
      check("draft-drop", !(await ex(draftPath(f, dd))) && (await readDraft(f, dd)) === null, "");
    });
    // ---- drafts on a fake view: close → banner → restore / discard / stale ----
    await safe("draft-view", async () => {
      const dd = base + "/drafts2", f = T + "/draft.txt";
      await exec("sh", ["-c", 'printf "disk\\n" > "$1" && touch -d "2000-01-01" "$1"', "fp", f]);
      const v = draftView(T, "draft.txt", "disk\n");
      installDrafts(v, dd);
      const fcx = { notify() {} };
      v.code.set_value("mine"); v.dirty = true;
      await v.draftKeep();
      check("draft-on-close", (await readDraft(f, dd))?.text === "mine\n", JSON.stringify(await readDraft(f, dd)));
      const w = draftView(T, "draft.txt", "disk\n");
      installDrafts(w, dd);
      await w.draftLoaded(f, w.doc, fcx);
      check("draft-banner", w.draftShown(), "draft=" + JSON.stringify(w.draft));
      w.draftRestore(fcx);
      await cx.sleep(200);
      check("draft-restore", w.code.value() === "mine\n" && w.dirty && !w.draft && !(await ex(draftPath(f, dd))), "value=" + JSON.stringify(w.code.value()) + " dirty=" + w.dirty);
      await writeDraft(f, "mine\n", dd);
      const x = draftView(T, "draft.txt", "disk\n");
      installDrafts(x, dd);
      await x.draftLoaded(f, x.doc, fcx);
      x.draftDiscard(fcx);
      await cx.sleep(200);
      check("draft-discard", !x.draftShown() && x.code.value() === "disk\n" && !(await ex(draftPath(f, dd))), "");
      await writeDraft(f, "mine\n", dd);
      await exec("touch", ["-d", "2100-01-01", "--", f]);   // the file is newer than the draft
      const y = draftView(T, "draft.txt", "disk\n");
      installDrafts(y, dd);
      await y.draftLoaded(f, y.doc, fcx);
      check("draft-stale-offered", y.draftShown() && y.draft?.stale === true && await ex(draftPath(f, dd)), "draft=" + JSON.stringify(y.draft));
      await writeDraft(f, "mine\n", dd);
      await y.draftDrop(f);
      check("draft-dropped-on-save", !(await ex(draftPath(f, dd))), "");
      // running draft: nothing before the pause; written after it; deleted when back to the disk's text
      const z = draftView(T, "draft.txt", "disk\n");
      installDrafts(z, dd);
      z.code.set_value("typing"); z.dirty = true; z.draftTouch();
      await z.draftTick();
      const early = await ex(draftPath(f, dd));
      await z.draftTick(Date.now() + 5000);
      check("draft-continuous", !early && (await readDraft(f, dd))?.text === "typing\n", "early=" + early + " " + JSON.stringify(await readDraft(f, dd)));
      z.code.set_value("disk\n"); z.dirty = false; z.draftTouch();
      await z.draftTick(Date.now() + 5000);
      check("draft-continuous-undone", !(await ex(draftPath(f, dd))), "");
      // discarding the changes (editor) deletes the draft: the editor calls draftDrop
      z.code.set_value("again"); z.dirty = true; z.draftTouch();
      await z.draftTick(Date.now() + 5000);
      await z.draftDrop(f);
      await z.draftTick(Date.now() + 5000);
      check("draft-dropped-on-discard", !(await ex(draftPath(f, dd))), "");
    });
    // ---- ask() and runOp on a fake view rooted in the temporary folder ----
    await safe("ask", async () => {
      const fake = fakeView(T, D);
      installCommon(fake, cx);
      installOps(fake, cx);
      try {
        const wait = async (fn, ms = 4000) => { for (let i = 0; i < ms / 50; i++) { if (await fn()) return true; await cx.sleep(50); } return false; };
        // an answer to another question does not resolve it; its own does
        let got;
        const p = fake.ask({ kind: "name", title: "Selftest" }).then((v) => { got = v; });
        const id = fake.lastAsk?.id;
        setShared(TEST_ANSWER, { id: id + "-other", value: "nope", t: Date.now() });
        await cx.sleep(400);
        const early = got;
        setShared(TEST_ANSWER, { id, value: "hello", t: Date.now() });
        await wait(() => got !== undefined);
        check("ask-answer", id && early === undefined && got === "hello", "early=" + early + " got=" + got);
        let got2;
        fake.ask({ kind: "choice", title: "Selftest", options: [] }).then((v) => { got2 = v; });
        setShared(TEST_ANSWER, { id: fake.lastAsk.id, value: null, t: Date.now() });
        await wait(() => got2 !== undefined);
        check("ask-cancel", got2 === null, "got " + got2);
        await p;
        // runOp through shared("my-files.op") → create() → ask() → answer: without blocking
        const before = fake.lastAsk.id;
        setShared(TEST_OP, { op: "new-file", path: T, dir: T, from: fake.copyId, t: Date.now() });
        const asked = await wait(() => fake.lastAsk.id !== before);
        if (asked) setShared(TEST_ANSWER, { id: fake.lastAsk.id, value: "via-op.txt", t: Date.now() });
        const made = asked && await wait(() => ex(T + "/via-op.txt"));
        check("runop-ask-new-file", made, "asked=" + asked + " note=" + fake.note);
        // a case-only rename the same way
        const b2 = fake.lastAsk.id;
        await wait(() => !fake.opBusy, 2000);
        setShared(TEST_OP, { op: "rename", path: T + "/via-op.txt", dir: T, from: fake.copyId, t: Date.now() });
        const asked2 = await wait(() => fake.lastAsk.id !== b2);
        if (asked2) setShared(TEST_ANSWER, { id: fake.lastAsk.id, value: "VIA-op.txt", t: Date.now() });
        const renamed = asked2 && await wait(async () => (await ls(T)).includes("VIA-op.txt"));
        const names = await ls(T);
        check("runop-ask-rename-case", renamed && !names.includes("via-op.txt"), "asked=" + asked2 + " note=" + fake.note + " · " + names.join(","));
        // delete through runOp: asks, answered "trash" → into the test's Trash (trashData)
        await sh(SCRIPTS.NEW, [T + "/del me é.txt", "f"]);
        const b3 = fake.lastAsk.id;
        await wait(() => !fake.opBusy, 2000);
        setShared(TEST_OP, { op: "delete", path: T + "/del me é.txt", dir: T, from: fake.copyId, t: Date.now() });
        const asked3 = await wait(() => fake.lastAsk.id !== b3);
        const kind3 = fake.lastAsk.spec?.kind;
        if (asked3) setShared(TEST_ANSWER, { id: fake.lastAsk.id, value: "trash", t: Date.now() });
        const gone = asked3 && await wait(async () => !(await ex(T + "/del me é.txt")));
        await wait(() => !fake.opBusy, 2000);
        check("runop-delete", gone && kind3 === "choice" && await ex(D + "/Trash/files/del me é.txt"), "asked=" + asked3 + " note=" + fake.note);
        // timeout: an unanswered question is cancelled and the operation releases opBusy
        const slow = fakeView(T, D);
        slow.askTimeout = 400;
        installCommon(slow, cx);
        installOps(slow, cx);
        try {
          let got3;
          slow.ask({ kind: "name", title: "Selftest timeout" }).then((v) => { got3 = v; });
          const timedOut = await wait(() => got3 !== undefined, 3000);
          check("ask-timeout", timedOut && got3 === null && /No answer/.test(slow.note ?? ""), "got=" + got3 + " note=" + slow.note);
          await sh(SCRIPTS.NEW, [T + "/keep me.txt", "f"]);
          slow.note = null;
          await slow.runOp({ op: "delete", path: T + "/keep me.txt", dir: T, from: slow.copyId, t: Date.now() }, cx);
          check("ask-timeout-frees-op", !slow.opBusy && await ex(T + "/keep me.txt"), "busy=" + slow.opBusy + " note=" + slow.note);
        } finally { slow.closed = true; }
        // the real keys are never touched
        check("own-shared-keys", /** @type {any} */ (shared("my-files.op"))?.from !== fake.copyId && !String(/** @type {any} */ (shared("my-files.answer"))?.id ?? "").startsWith(fake.copyId), "");
      } finally {
        fake.closed = true;
      }
    });
  } finally {
    if (/^\/tmp\/my-files-selftest\.[A-Za-z0-9]+$/.test(base)) await exec("rm", ["-rf", "--", base]).catch(() => null);
    if (shm && SHM_RE.test(shm)) await exec("rm", ["-rf", "--", shm]).catch(() => null);
  }
  return finish(results);
}

/** The bare view drafts.js uses: an open editable text. */
function draftView(root, file, text) {
  let value = text;
  return {
    file, dirty: false, note: null, ctx: { on: null },
    tree: { root, abs: (rel) => root + "/" + rel },
    doc: { kind: "text", text, truncated: false },
    code: { value: () => value, set_value: (s) => { value = s; } },
    editable: () => true, dual: () => false, textButton: () => null,
  };
}

/** The bare view editor.js uses to save: an open, local, editable text. */
function editorView(root, file, text) {
  let value = text;
  return {
    file, dirty: false, note: null, ctx: { on: null }, seq: 0,
    tree: { root, abs: (rel) => root + "/" + rel, rel: (abs) => (abs.startsWith(root + "/") ? abs.slice(root.length + 1) : null) },
    doc: { kind: "text", text, lines: 1, truncated: false },
    code: { value: () => value, set_value: (s) => { value = s; } },
    refreshMarks() {}, gitRefresh() {}, show() {},
  };
}

/** The bare view common.js and ops.js use, rooted at root. */
function fakeView(root, data) {
  return {
    mode: "selftest", silentAsk: true, closed: false, note: null,
    opKey: TEST_OP, answerKey: TEST_ANSWER, trashData: data,
    ctx: { on: null },
    tree: {
      root, loaded: true, expanded: new Set(),
      rel: (abs) => (abs === root ? "" : abs.startsWith(root + "/") ? abs.slice(root.length + 1) : null),
      abs: (rel) => (rel ? root + "/" + rel : root),
      rows: () => [],
    },
    refreshTree() {},
    scroll: { scroll_to_item() {} },
  };
}

async function finish(results) {
  setShared(LOCK, null);
  const out = { ok: results.length > 0 && results.every((r) => r.ok), t: Date.now(), results };
  const path = RESULT();
  try {
    const old = await readTextFile(path).catch(() => null);
    await writeTextFile(path, JSON.stringify(out, null, 2) + "\n", old);
  } catch (e) { out.writeError = String(e?.message ?? e); }
  return out;
}
