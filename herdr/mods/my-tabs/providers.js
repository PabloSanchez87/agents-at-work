// Provider boxes for the bottom bar (drawn by my-status): System, Claude, Codex, Antigravity and the publish grant.
// Every provider module (plan.js, codex.js, agy.js) gives a list of accounts with the same shape:
//   { provider: "claude"|"codex"|"agy", account, label, plan, meters: [{ group, name: "5h"|"7d", pct, resets }], updated }
// (account: the identifier; label: what the person sees, without it the identifier)
// and this file turns them into drawable boxes. Pure functions (no herdr calls): tests/test_my_tabs_providers.py.
// (an account may carry labeled: true when the provider knows of more accounts than those with data).
// A box: { id, kind: "system"|"provider"|"grant", title, icon,
//          columns: [{ id, label, stale, tooltip, rows: [{ id, txt, pct, tone? }] }] }, at most two rows per column
// (the bar never grows past two rows: more accounts = more columns).

export const STALE_S = 3600;   // data older than this: column dimmed, age in the tooltip
// The account of each provider's default folder (docs/english/glossary.md): it goes first.
export const DEFAULT_ACCOUNT = "main";
export const PROVIDERS = {
  claude: { title: "Claude", icon: "icons/claude.svg" },
  codex: { title: "Codex", icon: "icons/codex.svg" },
  agy: { title: "Antigravity", icon: "icons/antigravity.svg" },
};

/** The % now: a window whose reset time has passed since the reading is at 0. */
export const current = (pct, resets, nowS) => (pct == null ? null : resets && nowS > resets ? 0 : pct);
export const isStale = (updated, nowS) => updated == null || nowS - updated > STALE_S;
const ago = (s) => (s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : `${Math.round(s / 3600)} h`);
const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
/** A reset time for the tooltip, local: "16:31" today, "Sat 11:31" another day (weekly windows). */
export function resetText(s, nowS) {
  const d = new Date(s * 1000), today = new Date(nowS * 1000);
  return d.toDateString() === today.toDateString() ? hhmm(d) : `${d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })} ${hhmm(d)}`;
}

function tooltip(provider, a, meters, nowS) {
  const parts = [`${PROVIDERS[provider].title} account ${a.label ?? a.account}`, a.plan ? `plan ${a.plan}` : null];
  for (const m of meters) if (m.resets && m.resets > nowS) parts.push(`${m.group ? m.group + " " : ""}${m.name} resets ${resetText(m.resets, nowS)}`);   // a passed reset: already at 0 %
  parts.push(a.updated == null ? "no data yet" : `last data ${ago(nowS - a.updated)} ago`);
  return parts.filter(Boolean).join(" · ");
}

/** One provider's box: one column per account, default account first; account labels only with two or more
 *  accounts. An account with several meter groups (Antigravity: Gemini, then Claude/GPT) draws only the first
 *  group; the others go to the column's tooltip. No accounts → null (no box). */
export function providerBox(provider, accounts, nowS) {
  if (!accounts?.length) return null;
  const sorted = [...accounts].sort((x, y) => (x.account === DEFAULT_ACCOUNT ? -1 : y.account === DEFAULT_ACCOUNT ? 1 : String(x.account).localeCompare(String(y.account))));
  const labeled = sorted.length > 1 || sorted.some((a) => a.labeled);   // labeled: more accounts exist (no data yet)
  const columns = [];
  for (const a of sorted) {
    const groups = [...new Set(a.meters.map((m) => m.group ?? null))];
    if (!groups.length) continue;
    const of = (g) => a.meters.filter((m) => (m.group ?? null) === g).slice(0, 2);
    const ms = of(groups[0]), id = `${provider}-${a.account}`;
    const others = groups.slice(1).map((g) => `${g} ${of(g).map((m) => `${m.name} ${Math.round(current(m.pct, m.resets, nowS) ?? 0)}%`).join(" ")}`);
    columns.push({
      id,
      label: labeled ? a.label ?? a.account : null,
      stale: isStale(a.updated, nowS),
      tooltip: [tooltip(provider, a, ms, nowS), ...others].join(" · "),
      rows: ms.map((m) => ({ id: `${id}-${m.name}`, txt: m.name, pct: current(m.pct, m.resets, nowS) })),
    });
  }
  return columns.length ? { id: provider, kind: "provider", title: PROVIDERS[provider].title, icon: PROVIDERS[provider].icon, columns } : null;
}

/** Every box, in the bar's order: grant, System, Claude, Codex, Antigravity (missing ones dropped). */
export function buildBoxes({ system, claude, codex, agy, grant }, nowS) {
  return [grant, system, providerBox("claude", claude, nowS), providerBox("codex", codex, nowS), providerBox("agy", agy, nowS)].filter(Boolean);
}
