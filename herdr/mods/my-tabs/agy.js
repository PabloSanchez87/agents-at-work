// Antigravity (agy) usage per account for the bottom bar (providers.js draws it). Accounts by folder
// (docs/english/glossary.md): HOME=~ (its ~/.gemini) = "main", and every ~/.agy-<account> used as HOME of agy.
// Runs "agy usage" (it asks Google; nothing else is read) every 5 min, only while the window is visible. agy gives
// "% remaining" per model group (Gemini; Claude and GPT) and window (five hour, weekly): kept as "% used".
// No agy, or no session: no accounts, so no box. Read with exec (sh), like codex.js.
import { exec, window as appWindow } from "herdr";

export const EVERY = 300000;
export const TICK = 20000;           // how often visibility is checked: a window shown again refreshes within ~20 s
export const PER_ACCOUNT_S = 30;     // "timeout" per agy call
export const MAX_ACCOUNTS = 10;      // folders asked per round, so the round fits in exec's 10 min cap
// Per account: "#account <name>" (for main, a tab and its label, as in codex.js) and agy's raw output. The binary: on
// PATH, else ~/.local/bin/agy, else where the Windows installer puts it (%LOCALAPPDATA%\agy\bin\agy.exe: it adds that folder to the user PATH, which a window
// started before the install does not see); none → nothing.
// Each ~/.agy-<account> is passed as HOME and as USERPROFILE: agy is a Go binary, and Go's home on Windows is
// USERPROFILE (a Windows path: cygpath -w in Git Bash; elsewhere cygpath is missing and the path goes as is).
// "timeout" bounds each call where it exists; at most MAX_ACCOUNTS calls, so with it a round lasts at most
// MAX_ACCOUNTS × PER_ACCOUNT_S (5 min), under exec's own 10 min limit. Without "timeout" only exec's limit is left
// (herdr.d.ts does not say whether it also kills agy).
export const READ_AGY = 'b=$(command -v agy 2>/dev/null || true); [ -n "$b" ] || b="$HOME/.local/bin/agy"; ' +
  'if [ ! -x "$b" ] && [ -n "${LOCALAPPDATA:-}" ]; then b="$(cygpath -u "$LOCALAPPDATA" 2>/dev/null || printf "%s" "$LOCALAPPDATA")/agy/bin/agy.exe"; fi; ' +
  '[ -x "$b" ] || exit 0; ' +
  't=; command -v timeout >/dev/null 2>&1 && t="timeout ' + PER_ACCOUNT_S + '"; ' +
  `m=$(sed -n 's/.*"agy": "\\([a-z0-9-]*\\)".*/\\1/p' "\${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/account-labels.json" 2>/dev/null); ` +
  'printf "#account main\\t%s\\n" "${m:-main}"; $t "$b" usage </dev/null 2>/dev/null; ' +
  'i=1; for d in "$HOME"/.agy-*; do [ -d "$d" ] || continue; i=$((i + 1)); [ "$i" -le ' + MAX_ACCOUNTS + ' ] || break; echo "#account ${d##*/.agy-}"; u=$(cygpath -w "$d" 2>/dev/null || printf "%s" "$d"); HOME="$d" USERPROFILE="$u" $t "$b" usage </dev/null 2>/dev/null; done; true';

const GROUP = (s) => (/^gemini/i.test(s) ? "Gemini" : /claude/i.test(s) ? "Claude" : null);
const WINDOW = (s) => (/five hour/i.test(s) ? "5h" : /weekly/i.test(s) ? "7d" : null);

/** READ_AGY's output → every account asked (providers.js shape), meters [] when its call gave nothing usable;
 *  labeled with two or more. mergeAgy decides what to show for those. */
export function parseAgy(stdout, nowS) {
  const out = [];
  let cur = null;
  for (const line of String(stdout ?? "").split("\n")) {
    if (line.startsWith("#account ")) {
      const [account, label = account] = line.slice(9).trim().split("\t");
      cur = { provider: "agy", account, label, plan: null, updated: nowS, meters: [], labeled: false };
      out.push(cur);
      continue;
    }
    const f = line.split("\t");
    if (!cur || f.length < 4) continue;
    const group = GROUP(f[0]), name = WINDOW(f[1]), rem = Number(f[2].trim().replace("%", ""));
    if (!group || !name || !f[2].trim() || !Number.isFinite(rem)) continue;
    const t = Date.parse(f[3].trim()) / 1000;
    cur.meters.push({ group, name, pct: Math.max(0, Math.min(100, 100 - rem)), resets: t > 0 ? t : null });
  }
  const rank = (m) => (m.group === "Gemini" ? 0 : 2) + (m.name === "5h" ? 0 : 1);
  for (const a of out) { a.meters.sort((x, y) => rank(x) - rank(y)); a.labeled = out.length > 1; }
  return out.filter((a) => a.account);
}

/** This round's accounts → what the box shows: an account whose call failed this time (no network, timeout) keeps
 *  its last data, which ages into "stale"; one never seen with data is left out (but still labels the others). */
export function mergeAgy(prev, round) {
  return round.map((a) => (a.meters.length ? a : { ...(prev ?? []).find((p) => p.account === a.account), label: a.label, labeled: a.labeled }))
    .filter((a) => a.meters?.length);
}

export function watchAgy(view, cx) {
  view.agy = [];
  let last = 0;   // when the last round ran (ms); a round runs every EVERY while visible, checked every TICK
  cx.spawn(async (cx) => {
    for (;;) {
      if (appWindow()?.visible !== false && Date.now() - last >= EVERY) {
        last = Date.now();
        try {
          const r = await exec("sh", ["-c", READ_AGY], { timeout: 600000 });
          const next = r.code === 0 ? mergeAgy(view.agy, parseAgy(r.stdout, Math.round(Date.now() / 1000))) : view.agy;
          if (JSON.stringify(next) !== JSON.stringify(view.agy)) { view.agy = next; cx.notify(); }
        } catch (e) {
          console.error("my-tabs: agy: " + (e?.message ?? e));
        }
      }
      await cx.sleep(TICK);
    }
  });
}
