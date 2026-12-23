// Peer links: which sessions
// talk to each other with hc send outside their tree. Each session keeps one label per peer on its own terminal,
// my.peer.<core8>.<t> or my.peer.@<host>.<t>, valued "1.<d>.<since>.<last>.<n>.<turn>.<cut>" (Unix minutes, "-" =
// unknown or none). The hooks write them; this file reads them. parseKey, parseValue, thresholds and links are a
// twin of claude/hooks/peers.py: the same rules and cases (tests/fixtures/peer-links-cases.json, its `rules`),
// and the same answers (tests/test_peer_links_js.py). Identical copies in my-agents and my-spaces (a mod cannot
// import another mod's files), kept equal by that test.
import { exec, hc, checking, window as appWindow } from "herdr";

export const PREFIX = "my.peer.";
export const VERSION = "1";
export const DEFAULTS = { active_minutes: 10, resting_hours: 2, purge_hours: 24 };
export const ORCHESTRATOR = "my.orchestrator";   // my-orchestrator writes it; a link with it is kept until the purge
export const CUT_MARGIN = 2;   // minutes: a message counts as after a cut only past this margin (two machines' clocks)
const T = /^t[0-9][0-9a-z]*$/;
const CORE8 = /^[0-9a-f]{8}$/;
const HOST = /^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$/;
const INT = /^[0-9]{1,12}$/;

/** [end, t] of a my.peer.* key (end: a core8 or "@<host>"), else null. Never lower-cases. */
export function parseKey(k) {
  if (typeof k !== "string" || !k.startsWith(PREFIX)) return null;
  const rest = k.slice(PREFIX.length);
  const dot = rest.lastIndexOf(".");
  const end = dot < 0 ? "" : rest.slice(0, dot), t = dot < 0 ? rest : rest.slice(dot + 1);
  if (!T.test(t)) return null;
  return (end.startsWith("@") && HOST.test(end.slice(1))) || CORE8.test(end) ? [end, t] : null;
}

const num = (x, emptyOk) => (x === "-" && emptyOk ? null : INT.test(x) ? Number(x) : false);

/** {d, since, last, n, turn, cut} (turn and cut may be null), else null. */
export function parseValue(v) {
  if (typeof v !== "string") return null;
  const f = v.split(".");
  if (f.length !== 7 || f[0] !== VERSION || (f[1] !== "o" && f[1] !== "i")) return null;
  const [since, last, n] = f.slice(2, 5).map((x) => num(x, false));
  const turn = num(f[5], true), cut = num(f[6], true);
  if ([since, last, n, turn, cut].includes(false)) return null;
  // Every field is a number (or null) from here on; tsc does not narrow through includes().
  const e = /** @type {{d: string, since: number, last: number, n: number, turn: number, cut: number}} */ ({ d: f[1], since, last, n, turn, cut });
  return e.n < 1 ? null : e;
}

/** Remove link's new value for the local end: its own value with the cut set to `cut` (Unix minutes); with no
 *  usable value of its own, the far end's mirrored (o ↔ i, no turn), so the entry is still a valid one. */
export function withCut(value, cut, far = null) {
  const own = parseValue(value), v = own ?? parseValue(far);
  if (!v) return null;
  const s = (x) => (x == null ? "-" : String(x));
  const d = own ? v.d : v.d === "o" ? "i" : "o";
  return [VERSION, d, s(v.since), s(v.last), s(v.n), own ? s(v.turn) : "-", String(cut)].join(".");
}

/** ~/.config/my-herdr/peers.json's text (null: no file) → the thresholds. A key whose value is not a finite number
 *  above 0 uses its default; a text that is not a JSON object uses every default. A UTF-8 BOM is fine. */
export function thresholds(text) {
  let d = null;
  try { d = typeof text === "string" ? JSON.parse(text.replace(/^\uFEFF+/, "")) : null; } catch { d = null; }
  const out = { ...DEFAULTS };
  if (!d || typeof d !== "object" || Array.isArray(d)) return out;
  for (const k of Object.keys(DEFAULTS)) {
    const v = d[k];
    if (typeof v === "number" && Number.isFinite(v) && v > 0) out[k] = v;
  }
  return out;
}

/** Map peer id → {e, key} of one terminal's labels; hosts: {host: core8}, to read "@<host>" keys as that core. With
 *  two keys for one peer, the one with the newest last. A key to the terminal itself is ignored. */
function entries(tid, labels, hosts) {
  const out = new Map();
  for (const [key, v] of Object.entries(labels ?? {})) {
    const kt = parseKey(key), e = parseValue(v);
    if (!kt || !e) continue;
    let [end, t] = kt;
    if (end.startsWith("@") && hosts?.[end.slice(1)]) end = hosts[end.slice(1)];
    const pid = `${end}.${t}`;
    if (pid !== tid && (!out.has(pid) || e.last > out.get(pid).e.last)) out.set(pid, { e, key });
  }
  return out;
}

const coreOf = (pid) => {
  const end = pid.slice(0, pid.lastIndexOf("."));
  return end.startsWith("@") ? null : end;
};
const has = (o, k) => k != null && Object.prototype.hasOwnProperty.call(o, k);

/** Every pair the terminals' labels describe, with both sides: [{a, b (code-point order), state, since, last, n,
 *  held: {tid: key}}]. Same input and rules as peers.py links(): terminals {"<core8>.<t>": {labels, status, turn}}
 *  (the live terminals seen), cores {core8: connected?} (this core true), hosts {host: core8}. */
export function pairs(terminals, now, th = DEFAULTS, cores = {}, hosts = {}) {
  th = { ...DEFAULTS, ...th };
  const sides = new Map();
  for (const [tid, t] of Object.entries(terminals)) {
    for (const [pid, { e, key }] of entries(tid, t?.labels, hosts)) {
      const [a, b] = [tid, pid].sort();
      const id = `${a}|${b}`;
      if (!sides.has(id)) sides.set(id, { a, b, held: new Map() });
      sides.get(id).held.set(tid, { pid, e, key });
    }
  }
  const out = [];
  for (const { a, b, held } of sides.values()) {
    const es = [...held.values()].map(({ pid, e }) => ({ ...e, since: Math.min(e.since, now), last: Math.min(e.last, now),
      cut: e.cut == null ? null : Math.min(e.cut, now), target: pid }));
    const last = Math.max(...es.map((e) => e.last));
    const cuts = es.map((e) => e.cut).filter((c) => c != null);
    const age = now - last;
    const ended = [a, b].some((x) => has(cores, coreOf(x)) && !!cores[coreOf(x)] && !has(terminals, x));
    const offline = [a, b].some((x) => has(cores, coreOf(x)) && !cores[coreOf(x)]);
    const kept = [a, b].some((x) => terminals[x]?.labels?.[ORCHESTRATOR] === "1");
    let state;
    if (ended || (cuts.length && Math.max(...cuts) >= last - CUT_MARGIN) || age >= th.purge_hours * 60) state = "hidden";
    else if (offline) state = "offline";
    else if (age >= th.resting_hours * 60 && !kept) state = "hidden";
    else if (age < th.active_minutes || es.some((e) => busyOnOurTurn(e, terminals[e.target]))) state = "active";
    else state = "resting";
    out.push({ a, b, state, since: Math.min(...es.map((e) => e.since)), last, n: Math.max(...es.map((e) => e.n)),
      held: Object.fromEntries([...held].map(([tid, s]) => [tid, s.key])) });
  }
  return out;
}

/** peers.py links(): {"<a>|<b>": {state, since, last, n}}. */
export function links(terminals, now, th = DEFAULTS, cores = {}, hosts = {}) {
  return Object.fromEntries(pairs(terminals, now, th, cores, hosts).map((p) => [`${p.a}|${p.b}`,
    { state: p.state, since: p.since, last: p.last, n: p.n }]));
}

function busyOnOurTurn(e, target) {
  return e.d === "o" && e.turn != null && !!target && target.status === "working" && target.turn === e.turn;
}

/** The links of what herdr shows: terms = terminals() (addresses "t5", "desktop/t5"), ctx = {own: {id, host},
 *  machines: hc machine ls's list, th}, now in Unix minutes. Builds pairs()'s input (only live terminals of a known
 *  core; cores from the machines' states; hosts from this core's name and each machine's host, target and name)
 *  and gives each pair back with addresses: [{a, b, state, since, last, n, openable, keys: {address: label key}}].
 *  An end of an unknown core or an "@<host>" reads "<core8>/<t>" or "<host>/<t>" and is not openable. */
export function peerLinks(terms, ctx) {
  const own8 = String(ctx.own?.id ?? "").slice(0, 8).toLowerCase();
  if (!CORE8.test(own8)) return [];
  const cores = { [own8]: true }, hosts = {}, nameOf = {}, coreOfName = {};
  const host = (h, c) => { if (typeof h === "string" && h) hosts[h.toLowerCase()] ??= c; };
  host(ctx.own?.host, own8);
  for (const m of ctx.machines ?? []) {
    const c = String(m?.id ?? "").slice(0, 8).toLowerCase();
    if (!CORE8.test(c) || !m.name || c === own8) continue;
    cores[c] = m.state === "connected";
    nameOf[c] = m.name;
    coreOfName[m.name] = c;
    for (const h of [m.host, m.target, m.name]) host(h, c);
  }
  const terminals = {}, addrOf = {};
  for (const x of terms ?? []) {
    if (x?.state !== "live" || typeof x.address !== "string") continue;
    const slash = x.address.lastIndexOf("/");
    const c = slash < 0 ? own8 : coreOfName[x.address.slice(0, slash)];
    const tid = c && `${c}.${x.address.slice(slash + 1)}`;
    if (!tid) continue;
    terminals[tid] = { labels: x.labels ?? {}, status: x.status, turn: x.turn };
    addrOf[tid] = x.address;
  }
  const where = (id) => {
    if (addrOf[id]) return { address: addrOf[id], openable: true };
    const end = id.slice(0, id.lastIndexOf(".")), t = id.slice(id.lastIndexOf(".") + 1);
    if (end === own8) return { address: t, openable: true };
    if (nameOf[end]) return { address: `${nameOf[end]}/${t}`, openable: true };
    return { address: `${end.replace(/^@/, "")}/${t}`, openable: false };
  };
  const cmp = (x, y) => (x < y ? -1 : x > y ? 1 : 0);
  return pairs(terminals, ctx.now, ctx.th, cores, hosts).map((p) => {
    const [x, y] = [where(p.a), where(p.b)].sort((u, v) => cmp(u.address, v.address));
    const keys = Object.fromEntries(Object.entries(p.held).map(([tid, k]) => [where(tid).address, k]));
    return { a: x.address, b: y.address, state: p.state, since: p.since, last: p.last, n: p.n,
      openable: x.openable && y.openable, keys };
  }).sort((u, v) => cmp(u.a, v.a) || cmp(u.b, v.b));
}

/** The shown links of one session (not hidden), with the far end as `peer`, newest message first. */
export function linksOf(links, address) {
  return links.filter((l) => l.state !== "hidden" && (l.a === address || l.b === address))
    .map((l) => ({ ...l, peer: l.a === address ? l.b : l.a }))
    .sort((x, y) => (y.last ?? 0) - (x.last ?? 0));
}

/** Remove link: the label to write so a shown link of `address` hides, always on an end that lives on this
 *  computer (a bare address), never on another machine's terminal: {terminal, peerKey, value}, or null when neither
 *  end is here. It cuts that end's own entry; with no entry of its own there, it writes a new one for the far end
 *  (my.peer.<core8>.<t>) with the far side's value mirrored (withCut). `link`: one of linksOf(..., address);
 *  `terms`: Map address → terminal; `ctx`: {own, machines}; `now`: Unix minutes. */
export function removeLinkLabel(link, address, terms, ctx, now) {
  const ends = [address, link.peer].filter((e) => !e.includes("/"));
  const local = ends.find((e) => link.keys[e]) ?? (link.openable ? ends[0] : undefined);
  if (!local) return null;
  const far = local === address ? link.peer : address;
  let peerKey = link.keys[local];
  if (!peerKey) {
    const id = far.includes("/") ? (ctx.machines ?? []).find((m) => m.name === far.split("/")[0])?.id : ctx.own?.id;
    if (typeof id !== "string" || !/^[0-9a-f]{8}/i.test(id)) return null;
    peerKey = `${PREFIX}${id.slice(0, 8).toLowerCase()}.${far.split("/").pop()}`;
  }
  const value = withCut(terms.get(local)?.labels?.[link.keys[local]], now, terms.get(far)?.labels?.[link.keys[far]]);
  return value ? { terminal: local, peerKey, value } : null;
}

// Adapted from duration() in Herdr 0.1.20's mods (Apache-2.0).
/** "3m", "1h 5m", "<1m": how long ago a Unix-minute time was. */
export function ago(min, now) {
  const m = Math.max(0, now - min);
  if (m < 1) return "<1m";
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h${m % 60 ? ` ${m % 60}m` : ""}` : `${Math.floor(h / 24)}d`;
}

export const nowMinutes = () => Math.floor(Date.now() / 60000);

/** "14:05": a Unix-minute time as local hours and minutes. */
export function clock(min) {
  const d = new Date(min * 60000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** A session's name, the same rule as my-tabs/names.js resolveName (twin, checked with the same cases): label
 *  my.name, else hc's name, else the agent's own title, else the address. */
const cleanTitle = (s) => (s ?? "").replace(/^[^\p{L}\p{N}_(\["'¿¡]+/u, "").trim();
export function sessionName(t) {
  for (const v of [t?.labels?.["my.name"], t?.name, cleanTitle(t?.title)]) if (typeof v === "string" && v.trim()) return v.trim();
  return t?.address || "?";
}

/** "preguntas · desktop": a peer's name and, when it is on another machine, which one; the bare address when
 *  no terminal is known for it. `terms`: Map address → terminal. */
export function peerName(addr, terms) {
  const x = terms.get(addr);
  if (!x) return addr;
  return addr.includes("/") ? `${sessionName(x)} · ${addr.split("/")[0]}` : sessionName(x);
}

// The thresholds file, read like my-tabs/grant.js reads its state file: through sh (Git Bash on native Windows,
// where HOME = USERPROFILE), at most 4 KB, only a regular file.
export const READ_THRESHOLDS = 'f="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/peers.json"; ' +
  '{ [ -f "$f" ] && [ ! -L "$f" ]; } || exit 0; head -c 4096 "$f"';
export const MACHINES_EVERY = 15000;
export const THRESHOLDS_EVERY = 60000;

/** Fills view.peerCtx = {own, machines, th}: this core's id and host once (hc server status), the machines every
 *  15 s (hc machine ls; machines: false when the mod already asks for them) and the thresholds at load and once a
 *  minute, only while the window shows and visible() says yes (a panel: only while it is open). Never in render. */
/** @param {any} view @param {any} cx @param {{machines?: boolean, visible?: () => boolean}} [opts] */
export function watchPeers(view, cx, { machines = true, visible = () => true } = {}) {
  view.peerCtx = { own: null, machines: [], th: { ...DEFAULTS } };
  if (checking()) return;
  const json = async (args) => {
    const r = await hc([...args, "--json"]);
    return r.code === 0 ? JSON.parse(r.stdout) : null;
  };
  cx.spawn(async (cx) => {
    let thAt = -Infinity;
    for (;;) {
      if (appWindow()?.visible !== false && visible()) {
        try {
          if (!view.peerCtx.own) {
            const core = (await json(["server", "status"]))?.core;
            if (core?.id) { view.peerCtx.own = { id: String(core.id), host: String(core.name ?? "") }; cx.notify(); }
          }
          const ms = machines ? (await json(["machine", "ls"]))?.machines : null;
          if (Array.isArray(ms)) {
            const next = ms.map((m) => ({ name: m.name, id: m.id, host: m.host, target: m.target, state: m.state }));
            if (JSON.stringify(next) !== JSON.stringify(view.peerCtx.machines)) { view.peerCtx.machines = next; cx.notify(); }
          }
        } catch (e) {
          console.warn(`peers: hc: ${e?.message ?? e}`);
        }
        if (Date.now() - thAt >= THRESHOLDS_EVERY) {
          thAt = Date.now();
          try {
            const r = await exec("sh", ["-c", READ_THRESHOLDS], { timeout: 10000 });
            const th = thresholds(r.code === 0 && r.stdout.trim() ? r.stdout : null);
            if (JSON.stringify(th) !== JSON.stringify(view.peerCtx.th)) { view.peerCtx.th = th; cx.notify(); }
          } catch (e) {
            console.warn(`peers: thresholds: ${e?.message ?? e}`);
          }
        }
      }
      await cx.sleep(MACHINES_EVERY);
    }
  });
}
