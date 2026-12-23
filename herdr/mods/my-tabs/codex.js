// Codex usage per account for the bottom bar (providers.js draws it). Accounts by folder (docs/english/glossary.md):
// ~/.codex = "main" and every ~/.codex-<account> (its CODEX_HOME). For each, the last "rate_limits" line of its newest
// session file that has one (sessions/**/*.jsonl): primary = 5h, secondary = 7d, and plan_type. Never reads auth.json or anything
// else. Read with exec (sh): in the Windows app in WSL mode it runs in the distro; on native Windows, Git Bash.
// Every 20 s, only while the window is visible; it never breaks the bar.
import { exec, window as appWindow } from "herdr";

export const EVERY = 20000;
// Output: "#account <name>" (for main, a tab and its label: scripts/preferences.py writes the file it is read from;
// no file yet: "main") for every account folder (so the box knows how many accounts exist even when one
// has no data yet), then, if one of its session files has a limits line, the JSON line and "#mtime <epoch of the
// file>". Session files: the last 20 paths by name (sessions/YYYY/MM/DD/rollout-<time>-…), newest by mtime first;
// the first one with a "rate_limits" object wins (a just-opened session has none yet). Only each file's tail is
// searched first (session files grow large). No session files: nothing more (never "ls" with no arguments).
export const READ_CODEX = `m=$(sed -n 's/.*"codex": "\\([a-z0-9-]*\\)".*/\\1/p' "\${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/account-labels.json" 2>/dev/null); ` +
  'for d in "$HOME/.codex" "$HOME"/.codex-*; do [ -d "$d/sessions" ] || continue; ' +
  'n=$(basename "$d"); case "$n" in .codex) printf "#account main\\t%s\\n" "${m:-main}";; *) echo "#account ${n#.codex-}";; esac; ' +
  'fs=$(find "$d/sessions" -name "*.jsonl" -type f 2>/dev/null | sort | tail -n 20); [ -n "$fs" ] || continue; ' +
  'printf "%s\\n" "$fs" | tr "\\n" "\\0" | xargs -0 ls -t 2>/dev/null | while IFS= read -r f; do ' +
  'l=$(tail -n 400 "$f" | grep -E "rate_limits.: ?[{]" | tail -n 1); ' +
  '[ -n "$l" ] || l=$(grep -E "rate_limits.: ?[{]" "$f" | tail -n 1); [ -n "$l" ] || continue; ' +
  'printf "%s\\n" "$l"; echo "#mtime $(date -r "$f" +%s 2>/dev/null || stat -c %Y "$f")"; break; done; done; true';

// The first value of key k anywhere in o (depth first).
const findKey = (o, k) => {
  if (!o || typeof o !== "object") return undefined;
  if (k in o) return o[k];
  for (const v of Object.values(o)) { const r = findKey(v, k); if (r !== undefined) return r; }
  return undefined;
};
const cap = (s) => (typeof s === "string" && s ? s[0].toUpperCase() + s.slice(1) : null);
const meter = (w, name) => (w && Number.isFinite(Number(w.used_percent))
  ? { group: null, name, pct: Number(w.used_percent), resets: Number(w.resets_at) || null } : null);

/** READ_CODEX's output → accounts with data (providers.js shape); an account without a usable line is left out,
 *  but still counts: with two or more account folders every column is labeled. */
export function parseCodex(stdout) {
  const out = [], lines = String(stdout ?? "").split("\n");
  const folders = lines.filter((l) => l.startsWith("#account ")).length;
  for (let i = 0; i < lines.length; i++) {
    if (!lines[i].startsWith("#account ")) continue;
    const [account, label = account] = lines[i].slice(9).trim().split("\t");
    const mt = (lines[i + 2] ?? "").startsWith("#mtime ") ? Number(lines[i + 2].slice(7)) : NaN;
    let o;
    try { o = JSON.parse(lines[i + 1]); } catch { continue; }
    const rl = findKey(o, "rate_limits");
    if (!rl || typeof rl !== "object") continue;
    const meters = [meter(rl.primary, "5h"), meter(rl.secondary, "7d")].filter(Boolean);
    if (!account || !meters.length) continue;
    out.push({ provider: "codex", account, label, plan: cap(findKey(o, "plan_type")), updated: Number.isFinite(mt) && mt > 0 ? mt : null, meters, labeled: folders > 1 });
  }
  return out;
}

export function watchCodex(view, cx) {
  view.codex = [];
  cx.spawn(async (cx) => {
    for (;;) {
      if (appWindow()?.visible !== false) {
        try {
          const r = await exec("sh", ["-c", READ_CODEX]);
          const next = r.code === 0 ? parseCodex(r.stdout) : [];
          if (JSON.stringify(next) !== JSON.stringify(view.codex)) { view.codex = next; cx.notify(); }
        } catch (e) {
          console.error("my-tabs: codex: " + (e?.message ?? e));
        }
      }
      await cx.sleep(EVERY);
    }
  });
}
