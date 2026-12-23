// Claude plan usage (5-hour and weekly windows) for the bottom bar's Claude box, one column per Claude Code account.
// Source: the Claude Code status line (claude/statusline.py) keeps, per account, the latest snapshot with plan
// limits in ~/.cache/my-herdr/accounts/<account>.json (main | second | profile folder name; numbers and the account's label).
// Those files outlive the sessions, so each column shows the account's last known usage. Read with exec (in
// the Windows app in WSL mode, fs does not reach the distro's home:
// https://github.com/herdrdev/herdr-app/issues/1735). Checked every 20 s; it
// never breaks the bar.
import { exec } from "herdr";

const EVERY = 20000;
// The snapshot format this reader understands (claude/statusline.py); other versions are ignored.
const VERSION = 4;
// Every account file (without the atomic-write temp files, which start with a dot), one per line (the status
// line writes each file as a single line), after a SECOND line if this machine has a second Claude account.
// Same rules as second_profile() in scripts/claude_account.py and claude/statusline.py: the first line of
// ~/.config/my-herdr/second-profile without a BOM, blanks and quotes; empty, relative or the default profile
// (~/.claude, $HOME/.claude) = single account.
const SECOND = "#second-profile";
const READ = 'c="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/second-profile"; ' +
  "l=$(head -n 1 \"$c\" 2>/dev/null | sed \"s/^$(printf '\\357\\273\\277')//\" | tr -d '\\r' | " +
  "sed 's/^[[:space:]]*//; s/[[:space:]]*$//; s/^\"*//; s/\"*$//; s/^[[:space:]]*//; s/[[:space:]]*$//'); " +
  'case "$l" in "~/.claude"|"~/.claude/"|"$HOME/.claude"|"$HOME/.claude/") ;; /*|"~"*) echo ' + `'${SECOND}'` + ' ;; esac; ' +
  'd="${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/accounts"; for f in "$d"/*.json; do [ -f "$f" ] && cat "$f" && echo; done; true';
// Known accounts first, in this order (docs/english/glossary.md); others after them, by name.
const ORDER = ["main", "second"];

// A snapshot the bar can use: version VERSION and at least one plan limit; otherwise null.
export const planSnapshot = (d) => (d && d.v === VERSION && (d.lim_5h_pct != null || d.lim_7d_pct != null) ? d : null);

/** From the snapshots' lines (newest first), the first usable one of each account, known accounts first.
 *  Snapshots without `account` are used only when no snapshot has one. */
export function latestByAccount(lines) {
  const byAccount = new Map();
  for (const l of lines) {
    let d = null;
    try { d = planSnapshot(JSON.parse(l)); } catch { /* half line, other junk */ }
    const a = d && (typeof d.account === "string" ? d.account : "");
    if (d && !byAccount.has(a)) byAccount.set(a, d);
  }
  if (byAccount.size > 1) byAccount.delete("");
  const rank = (a) => (ORDER.includes(a) ? ORDER.indexOf(a) : ORDER.length);
  return [...byAccount.values()].sort((x, y) => rank(x.account) - rank(y.account) || String(x.account).localeCompare(String(y.account)));
}

export function watchPlan(view, cx) {
  view.plan = [];
  view.planTwoAccounts = false;
  cx.spawn(async (cx) => {
    for (;;) {
      try {
        const r = await exec("sh", ["-c", READ]);
        const before = JSON.stringify([view.plan, view.planTwoAccounts]);
        const lines = r.code === 0 ? r.stdout.split("\n").filter(Boolean) : [];
        view.planTwoAccounts = lines.includes(SECOND);
        view.plan = latestByAccount(lines.filter((l) => l !== SECOND));
        if (JSON.stringify([view.plan, view.planTwoAccounts]) !== before) cx.notify();
      } catch (e) {
        console.error(`my-tabs: plan: ${e?.message ?? e}`);
      }
      await cx.sleep(EVERY);
    }
  });
}

/** The accounts with plan data, in the shape providers.js draws (one column each in the Claude box). A
 *  snapshot without `account` counts as "main" (the default profile). labeled: a second profile is configured, so
 *  the box names the account even while only one has data. The window reset since the reading goes to 0 there. */
export function claudeAccounts(view) {
  const labeled = !!view.planTwoAccounts;
  return (view.plan ?? []).map((p) => {
    const meters = [["5h", p.lim_5h_pct, p.lim_5h_reset], ["7d", p.lim_7d_pct, p.lim_7d_reset]]
      .filter(([, pct]) => pct != null).map(([name, pct, resets]) => ({ group: null, name, pct, resets: resets ?? null }));
    const account = typeof p.account === "string" && p.account ? p.account : "main";
    const label = typeof p.account_label === "string" && p.account_label ? p.account_label : account;
    return { provider: "claude", account, label, plan: null, updated: Number.isFinite(p.t) ? p.t : null, meters, labeled };
  }).filter((a) => a.meters.length);
}
