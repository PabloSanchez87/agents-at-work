// Module of my-tabs (not a separate mod): it lives here and not in my-watch because it has to run
// always, and only the code of a visible mod runs; my-watch is only drawn inside the grid.
// The tab bar is always in the "my" layout, so it starts it.
import { agents, appHome, focused, notify, playSound, setWindowTitle, shared, terminals } from "herdr";
import { tryName } from "./try-window.js";

// Agent watcher: the red "blocked" mark in the sidebar is silent.
// When agents become blocked → one sound and one notice per batch (those blocked within
// GROUP_MS are grouped: "3 agents need your approval"); and the window title (visible in the
// Windows taskbar) sums up how many are waiting and working.
export const GROUP_MS = 5000;

// The sound mode of the my-spaces button (my-spaces/sound.js; a mod cannot import another mod's files, so the key
// is read here directly): "all" (absent or unknown too), "do-not-disturb" or "muted". kind "agent": an agent
// needs you, sounds unless muted; kind "notice": anything else, sounds only with "all". Toasts never change.
export const SOUND_KEY = "my-spaces.sound-mode";
export function soundOn(mode, kind) {
  if (mode === "muted") return false;
  if (mode === "do-not-disturb") return kind === "agent";
  return true;
}
export const mayPlay = (kind) => soundOn(shared(SOUND_KEY), kind);

export function agentName(a) {
  return a.pane_name || (a.tab_name && !/^tb[0-9a-f]+$/.test(a.tab_name) ? a.tab_name : null) || a.name || a.title || a.address;
}

// Every live agent the person must hear about: agents() lists only those with a pane; terminals() (like
// `hc ls --json`) lists every core terminal, so this computer's spawn-child children (no pane of their own) come
// from there.
// focused: the user is looking at it (its pane, or the terminal focused()
// names: a peek or an agent block). herdrRings: herdr itself rings and toasts for it (a pane and no parent, as
// alert_for in herdr-app's model.rs), so ours stays quiet for it to avoid a double alert; it still counts in the title.
// fake: a `my-try agent` (scripts/try.sh) for testing agent panels: never a notice (it shows in every window).
// terminals() names the program in `agent` (as hc ls); agents() in `app`.
export const FAKE_APP = "my-try-fake";
const isFake = (...xs) => xs.some((x) => x && (x.app === FAKE_APP || x.agent === FAKE_APP));
export function merge(withPane, terms, focus) {
  const looked = new Set([focus?.terminal, focus?.shown, focus?.agent].filter(Boolean));
  const byAddr = new Map(terms.map((t) => [t.address, t]));
  const out = withPane.map((a) => {
    const t = byAddr.get(a.address);
    return { ...a, name: t?.name ?? null, parent: t?.parent || null,
      focused: !!a.focused || looked.has(a.address), herdrRings: !t?.parent, fake: isFake(a, t) };
  });
  const have = new Set(withPane.map((a) => a.address));
  for (const t of terms) {
    if (have.has(t.address) || t.state !== "live" || typeof t.status !== "string" || !t.status) continue;
    // Only this computer's children: a paneless top-level agent (another machine's, another app's) or a remote
    // one is not the person's business here, and herdr mutes it on purpose too.
    if (!t.parent || t.address.includes("/")) continue;
    // terminals() gives the raw word; herdr and agents() treat "error" as blocked.
    out.push({ address: t.address, status: t.status === "error" ? "blocked" : t.status, name: t.name || null, title: t.title || null,
      parent: t.parent || null, focused: looked.has(t.address), herdrRings: false, fake: isFake(t) });
  }
  return out;
}

export function newBatcher() {
  return { known: new Set(), pending: new Map(), since: 0, first: true };
}

// A batch's notice: just one → Peek of that agent; several → the Watch agents window with all of them.
export function message(pending) {
  const names = [...pending.values()];
  if (names.length === 1) {
    const [address] = pending.keys();
    return { title: `${names[0]} needs your approval`, body: "Click to see it.", level: /** @type {const} */ ("warning"),
      action: { name: "terminal.peek", args: { terminal: address } } };
  }
  const shown = names.slice(0, 4).join(", ") + (names.length > 4 ? ` and ${names.length - 4} more` : "");
  return { title: `${names.length} agents need your approval`, body: `${shown}. Click to watch them.`, level: /** @type {const} */ ("warning"),
    action: { name: "my-tabs.watch-all" } };
}

// One round: adds the newly blocked to the batch and, if the batch is already GROUP_MS old,
// returns its notice. Those already blocked at start or reload do not notify (no avalanche);
// neither does the one you are looking at; and one that stops being blocked, or that you look
// at before the notice goes out, leaves the batch. One herdr already rings for (herdrRings), or a fake, is only counted.
export function step(st, list, now) {
  const cur = new Set();
  for (const a of list) {
    if (a.status !== "blocked") continue;
    cur.add(a.address);
    if (st.first || st.known.has(a.address) || a.focused || a.herdrRings || a.fake) continue;
    if (!st.pending.size) st.since = now;
    st.pending.set(a.address, agentName(a));
  }
  for (const k of [...st.pending.keys()]) {
    const a = list.find((x) => x.address === k);
    if (!a || a.status !== "blocked" || a.focused || a.fake) st.pending.delete(k);
  }
  st.known = cur; st.first = false;
  let out = null;
  if (st.pending.size && now - st.since >= GROUP_MS) { out = message(st.pending); st.pending.clear(); }
  return { notice: out, blocked: cur.size, working: list.filter((a) => a.status === "working").length };
}

export function watchAgents(cx) {
  const st = newBatcher();
  let lastTitle;
  const trying = tryName(appHome());   // a my-try test window: no sound or notice, and its name in the title
  cx.spawn(async (cx) => {
    for (;;) {
      await cx.sleep(1000);
      try { // a failure in one round must not stop the watcher
        const r = step(st, merge(agents(), terminals(), focused()), Date.now());
        if (r.notice && !trying) { if (mayPlay("agent")) playSound("blocked"); notify(r.notice); }
        const parts = [];
        if (r.blocked) parts.push(`${r.blocked} blocked`);
        if (r.working) parts.push(`${r.working} working`);
        if (trying) parts.unshift(`try ${trying}`);
        const title = parts.length ? `Herdr · ${parts.join(" · ")}` : null;
        if (title !== lastTitle) { setWindowTitle(title); lastTitle = title; }
      } catch (e) {
        console.warn(`my-tabs blocked-watch: ${e?.message ?? e}`);
      }
    }
  });
}
