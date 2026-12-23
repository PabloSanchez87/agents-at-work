// Links a tab's name and its lead agent's own session name, both ways:
// - tab → agent: the user names a tab (F2, TabInfo.named) and its lead agent can rename itself: the agent's rename
//   command is typed into it (hc send, a plain paste + Enter), only while it is idle with an empty prompt, never
//   mid-turn or over typed text, and only if its name differs.
// - agent → tab: the agent renames itself (its terminal title shows a new session name) and that name is explicit
//   (not a default or generated title): the tab is renamed, and name-watch.js copies it into my.name (owner user).
// Only changes are acted on: the first time a tab is seen (window start, mod reload) is the baseline, so a mismatch
// that already existed is left alone. Local tabs only, like name-watch.js. Every write compares first, one per
// terminal at a time; a typed rename that does not show is warned once and dropped until the tab name changes again.
// "In sync" is one notion everywhere (inSync): the agent's name, as its title shows it, is the tab's name (names.js
// cleanTitle drops leading symbols from titles, and the tab keeps the first NAME_MAX characters).
import { exec, notify, panes, run, spaces, terminalRows, terminals } from "herdr";
import { cleanTitle, NAME_MAX, userName } from "./names.js";
import { rowsToLines, ROWS } from "./bang.js";

// ---- Per agent: one entry each (key: the agent's app id, OSC 7501 / PaneInfo.app) ----
// rename(name): the text typed (pasted, then Enter) to rename the session, or null if it cannot rename itself.
// nameOf(title): the session name shown in its terminal title (status glyphs already stripped), or null; null
// instead of a function: its name cannot be seen, so a rename is typed once per tab name and not confirmed.
// explicit: how a new name in the title is told apart from a default or generated one:
//   "transcript": the agent's own record of a user-set name must match (Claude Code: custom-title, read below);
//   "synced": only a change away from a name that was in sync with the tab (Codex also names unnamed threads by
//   itself, stored like a /rename, but never renames a named thread: so a change from a synced name is the user's);
//   null: never copied.
// prompt: its input line; empty: what that line may hold and still be empty (placeholders); boxed: the input sits
// between two "─" rules (or in a "╭…╰" box), so the lines under it up to the rule must be empty too.
export const AGENTS = {
  "claude-code": {   // Claude Code 2.1.337: /rename sets custom-title and the terminal title; unnamed: "Claude Code", then an AI title
    rename: (n) => `/rename ${n}`,
    nameOf: (title) => title || null,
    explicit: "transcript",
    prompt: /^[│|]?\s*❯(?:\s|$)/,
    empty: [/^$/, /^Try ".*"$/],
    boxed: true,
  },
  codex: {   // codex-cli 0.174.0: /rename sets the thread name; default title "<thread name> | <project>", unnamed: "<project>"
    rename: (n) => `/rename ${n}`,
    nameOf: (title) => { const p = title.split(" | "); return p.length > 1 ? p.slice(0, -1).join(" | ").trim() || null : null; },
    explicit: "synced",
    prompt: /^›(?:\s|$)/,
    empty: [/^$/, /^Ask Codex to do anything$/, /^Ask a follow-up question$/],
    boxed: false,
  },
  antigravity: {   // agy 1.5.25: /rename names the conversation, but it sets no terminal title (an opt-in setting) and resumes by id only
    rename: (n) => `/rename ${n}`,
    nameOf: null,
    explicit: null,
    prompt: /^>(?:\s|$)/,
    empty: [/^$/, /\(shift\+tab to cycle\)$/],
    boxed: true,
  },
};

// Control characters (C0, C1, line/paragraph separators) and bidi overrides could submit or hide part of the typed
// text, and a trailing backslash turns Enter into a new line in Claude Code (the text would stay in the prompt): such
// a name is never typed.
const CONTROL = /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/;
export const typable = (n) => typeof n === "string" && n.length > 0 && !CONTROL.test(n) && !n.endsWith("\\");

/** Does the agent's name, as its title shows it (seen), match the tab's name? The title drops leading symbols
 *  (cleanTitle), and a tab name of NAME_MAX characters may hold only the start of a longer agent name. */
export function inSync(seen, tabName) {
  if (seen == null || tabName == null) return false;
  const c = cleanTitle(tabName);
  if (!c) return false;
  return seen === c || ([...tabName].length >= NAME_MAX && seen.startsWith(c));
}

/** Is the agent's input line empty? lines: the screen's logical lines (bang.js rowsToLines), oldest first.
 *  The input line is the last line that looks like a prompt; unknown text there counts as typed. */
export function promptEmpty(agent, lines) {
  const a = AGENTS[agent];
  if (!a || !Array.isArray(lines)) return false;
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i].replace(/^\s*[│|]\s?/, "").replace(/\s*[│|]\s*$/, "");
    if (!a.prompt.test(line.trimStart())) continue;
    const rest = line.trimStart().replace(a.prompt, "").trim();
    if (!a.empty.some((re) => re.test(rest))) return false;
    if (a.boxed) for (let j = i + 1; j < lines.length && !/^\s*[─╰]/.test(lines[j]); j++) if (lines[j].trim()) return false;
    return true;
  }
  return false;
}

/** What is seen now: one entry per local tab whose lead agent has an entry in AGENTS. */
export function observe(allSpaces, allPanes, terms) {
  const byAddr = new Map(terms.map((t) => [t.address, t]));
  const out = [];
  for (const sp of allSpaces) {
    if (sp.machine != null) continue;
    for (const tab of sp.tabs ?? []) {
      const lead = allPanes.find((p) => p.tab === tab.id && p.terminal && p.program?.agent);
      const t = lead && byAddr.get(lead.terminal);
      const a = lead && AGENTS[lead.app];
      if (!t || !a) continue;
      const status = typeof t.status === "string" ? t.status : t.status?.state ?? null;
      out.push({ addr: t.address, agent: lead.app, tab: tab.id, tabName: tab.named ? userName(tab.name) || null : null,
                 name: a.nameOf ? a.nameOf(cleanTitle(t.title ?? lead.title ?? "")) : null, status });
    }
  }
  return out;
}

// ---- The decisions (pure): state per lead terminal ----
// tabId: the tab it leads (another tab = first sight again); tab / name: the tab name and agent name last seen;
// want: a name to type, base: the tab name before it; sent: when it was typed (ms); idleSince / told: how long it has
// waited while idle (a prompt that holds text), and whether the user was told; echo / echoAt: a tab name this module
// set (seeing it is not the user's F2), dropped after ECHO_MS; mine: the last name this module typed (the agent showing
// it is not the user's rename); check: {name, tries}, a transcript check still owed; busy: a write or a check in flight.
export const GRACE_MS = 10000;   // after typing, how long the agent's title may take to show the name
export const WAIT_MS = 20000;    // idle with a rename owed this long (its prompt holds text): tell the user once
export const ECHO_MS = 5000;     // our own tab rename shows within this, or it failed
export const CHECKS = 5;         // transcript checks per new name (one a pass): the record may lag the title
export const newLink = () => ({ terms: new Map() });

const first = (o) => ({ agent: o.agent, tabId: o.tab, tab: o.tabName, name: o.name, want: null, base: null, sent: null,
                         idleSince: null, told: false, echo: null, echoAt: 0, mine: null, check: null, busy: false });
const setWant = (s, name, base) => { s.want = name; s.base = name == null ? null : base; s.sent = null; s.idleSince = null; s.told = false; };
const owed = (s) => s.want != null && s.sent == null && !s.busy;   // a rename not typed yet (a newer agent rename wins)

/** One pass. Returns actions: {kind: "type", addr, agent, text, name} (only candidates: the caller checks the
 *  prompt is empty first), {kind: "check", addr, tab, name} (ask the agent's transcript for its user-set name),
 *  {kind: "tab", addr, tab, name} (rename the tab), {kind: "warn", addr, why} (dropped), {kind: "wait", addr, tab,
 *  name} (still owed: its prompt holds text). */
export function step(st, seen, now) {
  const out = [], live = new Set();
  for (const o of seen) {
    live.add(o.addr);
    const a = AGENTS[o.agent];
    let s = st.terms.get(o.addr);
    if (!s || s.agent !== o.agent || s.tabId !== o.tab) {   // first sight (or now the lead of another tab): the baseline
      st.terms.set(o.addr, first(o));
      continue;
    }
    if (s.echo != null && now - s.echoAt >= ECHO_MS) s.echo = null;   // our tab rename never showed
    const tabChanged = o.tabName !== s.tab, nameChanged = o.name !== s.name;
    const prevName = s.name, prevTab = s.tab;
    s.tab = o.tabName; s.name = o.name;
    if (tabChanged) {
      if (s.echo != null && o.tabName === s.echo) s.echo = null;   // our own rename of the tab arrived
      else {
        s.echo = null;
        const base = s.want != null ? s.base : prevTab;
        setWant(s, o.tabName && a.rename && typable(o.tabName) && !inSync(o.name, o.tabName) ? o.tabName : null, base);
      }
    } else if (nameChanged && prevName != null && o.name && !inSync(o.name, o.tabName) && !inSync(o.name, s.mine) &&
               (s.want == null || owed(s))) {
      // The agent shows a new name (the first one after a blank title is a baseline: a resumed session's old name).
      if (a.explicit === "synced" && typable(o.name) &&
          (inSync(prevName, prevTab) || (s.want != null && inSync(prevName, s.base)))) {
        setWant(s, null, null);
        s.echo = userName(o.name); s.echoAt = now;
        out.push({ kind: "tab", addr: o.addr, tab: o.tab, name: s.echo });
      } else if (a.explicit === "transcript" && typable(o.name)) s.check = { name: o.name, tries: 0 };
    }
    if (s.check && (s.check.name !== o.name || inSync(o.name, o.tabName))) s.check = null;
    if (s.check && !s.busy && s.check.tries < CHECKS) {
      s.check.tries++; s.busy = true;
      out.push({ kind: "check", addr: o.addr, tab: o.tab, name: o.name });
    }
    if (s.want != null) {
      if (inSync(o.name, s.want)) setWant(s, null, null);   // done (or the user typed it)
      else if (s.sent != null) {
        if (!a.nameOf) setWant(s, null, null);   // its name cannot be seen: typed once, done
        else if (now - s.sent >= GRACE_MS) {
          out.push({ kind: "warn", addr: o.addr, why: `the agent's name did not change to ${JSON.stringify(s.want)}` });
          setWant(s, null, null);
        }
      } else if (o.status === "idle") {
        if (!s.busy) out.push({ kind: "type", addr: o.addr, agent: o.agent, text: a.rename(s.want), name: s.want });
        if (s.idleSince == null) s.idleSince = now;
        else if (!s.told && now - s.idleSince >= WAIT_MS) { s.told = true; out.push({ kind: "wait", addr: o.addr, tab: o.tab, name: s.want }); }
      } else s.idleSince = null;
    }
  }
  for (const k of [...st.terms.keys()]) if (!live.has(k)) st.terms.delete(k);
  return out;
}

/** The caller is typing a "type" action (it checked the prompt): mark it in flight. */
export function typing(st, addr) { const s = st.terms.get(addr); if (s) s.busy = true; }

/** A typed rename of name ended. result: "ok", "later" (not idle any more, or held by a draft and cancelled: try
 *  again), or "failed". Returns a warning or null. */
export function typed(st, addr, result, now, name) {
  const s = st.terms.get(addr);
  if (!s) return null;
  s.busy = false;
  if (result === "ok") { s.mine = name; s.sent = s.want === name ? now : null; return null; }   // the tab changed meanwhile: type the new name
  if (result === "later" || s.want !== name) return null;
  const why = `typing the rename failed (${JSON.stringify(s.want)})`;
  setWant(s, null, null);
  return why;
}

/** The transcript answered for a "check" of seen (the name in the title): custom is the agent's user-set name, or
 *  null. It is explicit if the title shows it. Returns the tab action if it still applies (the title still shows
 *  it, the tab does not, no rename of ours typed and unconfirmed), else null; a newer agent rename wins over an owed one. */
export function checked(st, addr, seen, custom, tab, now) {
  const s = st.terms.get(addr);
  if (!s) return null;
  s.busy = false;
  const name = custom == null ? "" : userName(custom);
  if (!name || !typable(name) || !inSync(seen, name) || s.name !== seen || inSync(s.name, s.tab)) return null;
  if (s.want != null && s.sent != null) return null;
  setWant(s, null, null);
  s.check = null;
  s.echo = name; s.echoAt = now;
  return { kind: "tab", addr, tab, name };
}

// ---- Doing it ----
// $1: terminal id → the last custom-title record of its Claude Code session (the user-set name: /rename, --name),
// found through the session_id the status line stores (claude/statusline.py), like bang.js. Claude Code writes the
// record when renamed and repeats it with the session's metadata, so the transcript's tail holds it.
export const READ_CUSTOM_TITLE = 'c="${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/cc/$1.json"; ' +
  'sid=$(sed -n \'s/.*"session_id": *"\\([0-9A-Za-z-]*\\)".*/\\1/p\' "$c" 2>/dev/null); [ -n "$sid" ] || exit 3; ' +
  'for f in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/projects/*/"$sid.jsonl" "$HOME"/.claude*/projects/*/"$sid.jsonl"; do ' +
  '[ -f "$f" ] && { tail -c 1000000 "$f" | grep -F \'"type":"custom-title"\' | tail -n 1; exit 0; }; done; exit 4';

/** READ_CUSTOM_TITLE's output → the name, or null. */
export function customTitle(out) {
  try { const e = JSON.parse((out ?? "").trim()); return e?.type === "custom-title" && typeof e.customTitle === "string" ? e.customTitle.trim() : null; }
  catch { return null; }
}

// hc send without HC_TERMINAL_ID: from an agent's terminal (a window started there inherits it) the text would
// arrive wrapped as a message from another session, and the agent would not run it as a command.
// MSYS_NO_PATHCONV / MSYS2_ARG_CONV_EXCL: on native Windows (Git Bash) "/rename x" would reach hc.exe as a path.
// $3: seconds before hc send is killed (exit 128+). Why, measured live (herdr-core with Claude Code
// 2.1.337); NONE OF THIS IS IN reference/ (terminal.send only says it waits for a person's draft, at most 60 s since
// their last key), so it is core behaviour this module relies on and must be re-checked after a herdr update:
//  - --if idle is checked when the core delivers, not when asked: a send held by a draft that the person then
//    submitted returned status_mismatch and typed nothing (the agent was working by then).
//  - a send held by a draft for 60 s is pasted INTO the draft and submitted ("half written draft/rename x").
//  - killing the hc send client (SIGTERM or SIGKILL) while it is held cancels the delivery: nothing arrived when the
//    draft was then cleared, nor 60 s later.
// So a send not delivered within HOLD_S is killed and retried once the prompt is empty again: a held /rename never
// lands in a draft. With no person typing, the core delivers at once (under a second).
export const HOLD_S = 8;
export const SEND = 'unset HC_TERMINAL_ID; export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*"; ' +
  'hc send --if idle "$1" "$2" & p=$!; (sleep "$3"; kill $p) >/dev/null 2>&1 & k=$!; ' +
  'wait $p; r=$?; kill $k 2>/dev/null; exit $r';
/** SEND's result → "ok", "later" (status_mismatch, or killed while held) or "failed". */
export const sendResult = (r) => r.code === 0 ? "ok" : /status_mismatch/.test(r.stdout + r.stderr) || r.code > 128 ? "later" : "failed";

// Addresses go into a file path and a command line: local ones only (like bang.js).
const SAFE_ADDR = /^[\w-]+$/;

const warnOf = (addr, why) => {
  console.warn(`my-tabs session-link: ${why} for ${addr}; not retrying`);
  notify({ title: "Agent not renamed", body: `${why} (${addr}).`, level: "warning", timeout: 6000 });
};
const waitOf = (addr, name) => notify({ title: "Rename waits for an empty prompt",
  body: `${addr}: ${JSON.stringify(name)} is typed into the agent once its input line is empty. It holds text (a draft or a suggestion): clear it, or rename inside the agent.`,
  level: "info", timeout: 8000 });

function screenLines(addr) {
  const head = terminalRows(addr, 0, 0);
  if (!head) return null;   // no view here: wait until there is one
  const from = Math.max(0, head.total - ROWS);
  return rowsToLines(terminalRows(addr, from, head.total - from)?.rows ?? []);
}

export function syncLinks(st) {
  const now = Date.now();
  for (const act of step(st, observe(spaces(), panes(), terminals()), now)) {
    if (act.kind === "warn") warnOf(act.addr, act.why);
    else if (act.kind === "wait") waitOf(act.addr, act.name);
    else if (act.kind === "tab") run("tab.rename", { id: act.tab, name: act.name });
    else if (!SAFE_ADDR.test(act.addr)) continue;
    else if (act.kind === "type") {
      if (!promptEmpty(act.agent, screenLines(act.addr))) continue;
      typing(st, act.addr);
      exec("sh", ["-c", SEND, "sh", act.addr, act.text, String(HOLD_S)], { timeout: (HOLD_S + 10) * 1000 })
        .then(sendResult, () => "failed")
        .then((res) => { const why = typed(st, act.addr, res, Date.now(), act.name); if (why) warnOf(act.addr, why); });
    } else if (act.kind === "check") {
      exec("sh", ["-c", READ_CUSTOM_TITLE, "cc", act.addr])
        .then((r) => customTitle(r.stdout), () => null)
        .then((custom) => {
          const t = checked(st, act.addr, act.name, custom, act.tab, Date.now());
          if (t) run("tab.rename", { id: t.tab, name: t.name });
        });
    }
  }
}
