// The Peers panel's model, group boxes and a conversation list:
// who is in which group, who is in none, and the conversations split by state. Pure: no herdr calls, so
// tests/test_my_peers.py runs it in node.

import { sessionName, parseValue, ORCHESTRATOR, DEFAULTS } from "./peers.js";

/** The machine of an address: "" for this computer (a bare address), else what comes before the last "/". */
export const columnOf = (addr) => (addr.includes("/") ? addr.slice(0, addr.lastIndexOf("/")) : "");

const order = (x, y) => (x < y ? -1 : x > y ? 1 : 0);

/** Who sent a link's last message (for the conversation's tooltip): of the two ends' own entries (link.keys → that
 *  end's label in terms), the newest one; on a tie, an entry with d=o wins. d=o → its end sent it, d=i → the far end
 *  did. Entries that still disagree, or no readable entry: null. `link`: one of peers.js peerLinks; `terms`: Map
 *  address → terminal. */
export function lastSender(link, terms) {
  const es = [];
  for (const [addr, key] of Object.entries(link?.keys ?? {})) {
    const e = parseValue(terms.get(addr)?.labels?.[key]);
    if (e && (addr === link.a || addr === link.b)) es.push({ ...e, sender: e.d === "o" ? addr : addr === link.a ? link.b : link.a });
  }
  if (!es.length) return null;
  const newest = Math.max(...es.map((e) => e.last));
  let top = es.filter((e) => e.last === newest);
  if (top.some((e) => e.d === "o")) top = top.filter((e) => e.d === "o");
  const who = new Set(top.map((e) => e.sender));
  return who.size === 1 ? [...who][0] : null;
}

/** "<1 min ago", "N min ago", "N h ago", "N d ago": how long ago a Unix-minute time was (peers.js ago() stays as
 *  it is: its three copies are twins and other mods use it). */
// Adapted from duration() in Herdr 0.1.20's mods (Apache-2.0).
export function agoWords(min, now) {
  const m = Math.max(0, now - min);
  if (m < 1) return "<1 min ago";
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h ago` : `${Math.floor(h / 24)} d ago`;
}

const rgb = (c) => (typeof c === "string" && /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(c)
  ? [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)) : null);
export const CLOSE = 64;   // RGB distance under which two colours read as the same

/** Whether two theme colours read alike: the same string, or #rrggbb[aa] less than CLOSE apart. */
export function alike(a, b) {
  if (a === b) return true;
  const [x, y] = [rgb(a), rgb(b)];
  return Boolean(x && y) && Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) < CLOSE;
}

/** The colour of a live conversation's dot: the accent, unless it reads like the orchestrator's gold (a yellow
 *  accent), then t.working, else ansi4, so gold stays the ★'s own. */
export function activeInk(t) {
  if (!alike(t.accent, t.ansi3 ?? t.accent)) return t.accent;
  return [t.working, t.ansi4].find((c) => c && !alike(c, t.ansi3)) ?? t.accent;
}

/** The panel's model, group boxes and a conversation list, of what
 *  peers.js peerLinks gives (`links`) over terminals() (`terms`: Map address → terminal); the order of computers
 *  comes from the addresses:
 *  {groups: [{orchestrator, members: [address], children: {parent: [address]}}], others: [{address, role}],
 *  conversations: {live, quiet, offline},
 *  sessions: [address], alone: [address]}.
 *  - Shown sessions: those with a shown (not hidden) link, plus every live orchestrator (label my.orchestrator = "1").
 *  - A group per orchestrator; members = the main sessions (no parent) with a shown link straight to it. Groups of
 *    this computer first, then by the orchestrator's name; members by computer (this one first, then A→Z), then by
 *    name. A session linked to two orchestrators is in both; an orchestrator linked to another is a member there.
 *  - children: the live children of the orchestrator and of each member (and theirs, down the tree), linked or
 *    not, as parent → [child] by place; they are in the group, so never in others. Only agent sessions (a status) or
 *    linked terminals: a notice terminal, a my-try window or an `hc run` build is no session; a session below such a
 *    terminal shows under its nearest shown ancestor.
 *  - others: shown sessions that are no orchestrator and no member; role "child of <parent's name>" for a child, else
 *    "". By computer, then by name.
 *  - conversations: each shown link once, as {link, a, b, sender}, in live (state active), quiet (resting) or offline;
 *    newest message first, then by names. a is the orchestrator when there is one, else the end on this computer, else
 *    the first by name. sender: lastSender().
 *  - alone: the live main sessions (an agent status, no parent) that are not shown. */
export function groups(links, terms) {
  const shown = links.filter((l) => l.state !== "hidden");
  const star = (a) => terms.get(a)?.labels?.[ORCHESTRATOR] === "1";
  const name = (a) => (terms.has(a) ? sessionName(terms.get(a)) : a);
  const isMain = (a) => terms.has(a) && !terms.get(a).parent;
  // By computer ("" = this one sorts first, then A→Z), then by name.
  const byPlace = (x, y) => order(columnOf(x), columnOf(y)) || order(name(x), name(y)) || order(x, y);
  const orchestrators = [...terms.values()].filter((x) => x?.state === "live" && star(x.address)).map((x) => x.address);
  const ends = new Set(shown.flatMap((l) => [l.a, l.b]));
  for (const o of orchestrators) ends.add(o);
  const peersOf = (a) => shown.filter((l) => l.a === a || l.b === a).map((l) => (l.a === a ? l.b : l.a));
  const gs = [...new Set([...ends].filter(star))]
    .sort((x, y) => Number(columnOf(y) === "") - Number(columnOf(x) === "") || order(name(x), name(y)) || order(x, y))
    .map((o) => ({ orchestrator: o, members: peersOf(o).filter(isMain).sort(byPlace), children: {} }));
  const live = [...terms.values()].filter((x) => x?.state === "live");
  const session = (x) => (typeof x.status === "string" && x.status) || ends.has(x.address);
  const kidsOf = (p) => live.filter((x) => x.parent === p);
  for (const g of gs) {
    // Walk every live descendant; a session shows under its nearest shown ancestor (a plain terminal in between,
    // such as an `hc run` shell, is skipped, not its agents).
    const todo = [g.orchestrator, ...g.members].map((a) => [a, a]), seen = new Set(todo.map(([a]) => a));
    while (todo.length) {
      const [p, shownAt] = todo.shift();
      for (const k of kidsOf(p)) {
        if (seen.has(k.address)) continue;
        seen.add(k.address);
        if (session(k)) (g.children[shownAt] ??= []).push(k.address);
        todo.push([k.address, session(k) ? k.address : shownAt]);
      }
    }
    for (const ks of Object.values(g.children)) ks.sort(byPlace);
  }
  const inGroup = new Set(gs.flatMap((g) => [g.orchestrator, ...g.members, ...Object.values(g.children).flat()]));
  const others = [...ends].filter((a) => !inGroup.has(a)).sort(byPlace).map((a) => {
    const parent = terms.get(a)?.parent;
    return { address: a, role: parent ? `child of ${name(parent)}` : "" };
  });
  const pair = (l) => {
    const rank = (e) => [star(e) ? 0 : 1, columnOf(e) === "" ? 0 : 1, name(e), e];
    const [ra, rb] = [rank(l.a), rank(l.b)];
    for (let i = 0; i < 4; i++) if (ra[i] !== rb[i]) return ra[i] < rb[i] ? [l.a, l.b] : [l.b, l.a];
    return [l.a, l.b];
  };
  const conversations = { live: [], quiet: [], offline: [] };
  for (const l of shown) {
    const [a, b] = pair(l);
    const c = { link: l, a, b, sender: lastSender(l, terms) };
    (l.state === "active" ? conversations.live : l.state === "offline" ? conversations.offline : conversations.quiet).push(c);
  }
  for (const xs of Object.values(conversations)) {
    xs.sort((x, y) => (y.link.last ?? 0) - (x.link.last ?? 0) || order(name(x.a), name(y.a)) || order(name(x.b), name(y.b))
      || order(x.a + x.b, y.a + y.b));
  }
  const alone = [...terms.values()].filter((x) => x?.state === "live" && typeof x.status === "string" && x.status
    && !x.parent && !ends.has(x.address)).map((x) => x.address).sort(byPlace);
  return { groups: gs, others, conversations, sessions: [...ends].sort(byPlace), alone };
}

/** The tooltips that explain the boxes, the roles and the sections to a newcomer (the same texts as in
 *  docs/english/glossary.md), with the minutes and hours from the peers.json thresholds (th, as thresholds() gives
 *  them; null: the defaults). */
export function explainTips(th) {
  const min = th?.active_minutes ?? DEFAULTS.active_minutes, hours = th?.resting_hours ?? DEFAULTS.resting_hours;
  return {
    group: "A coordinator is a session the user marked to hand out and merge work. Its group is every session that messages it directly.",
    coordinator: "Marked by the user. Hands out and merges the group's work; grants no permissions.",
    member: "Messages the coordinator directly.",
    others: "These sessions talk to others, but not directly to a coordinator.",
    sessions: "Sessions that message each other. None is marked as coordinator.",
    live: `A message in the last ${min} min, or the other session is still working on the last one`,
    quiet: `No message for ${min} min or more. It disappears after ${hours} h.`,
  };
}
