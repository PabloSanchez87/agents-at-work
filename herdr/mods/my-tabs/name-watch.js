// Copies a tab name the user set (F2: TabInfo.named) into the label my.name of the tab's lead agent, with
// my.name-owner=user, so my-name refuses to change it; clearing the tab's name removes both labels. Local tabs only: each machine writes its own. Runs while a
// window draws my-tabs; with no window, a rename is copied when one opens.
import { hc, panes, spaces, terminals } from "herdr";
import { LABEL, OWNER, userName } from "./names.js";
import { newLink, syncLinks } from "./session-link.js";

export function ownerUpdates(allSpaces, allPanes, terms) {
  const byAddr = new Map(terms.map((t) => [t.address, t]));
  const out = [];
  for (const sp of allSpaces) {
    if (sp.machine != null) continue;
    for (const tab of sp.tabs ?? []) {
      const lead = allPanes.find((p) => p.tab === tab.id && p.terminal && p.program?.agent);
      const t = lead && byAddr.get(lead.terminal);
      if (!t) continue;
      const labels = t.labels ?? {};
      if (tab.named) {
        const n = userName(tab.name);
        if (n && (labels[LABEL] !== n || labels[OWNER] !== "user")) out.push({ terminal: t.address, labels: { [LABEL]: n, [OWNER]: "user" } });
      } else if (labels[OWNER] === "user") {   // the user cleared it: back to the default name (hc's, the title)
        out.push({ terminal: t.address, labels: { [LABEL]: "", [OWNER]: "" } });
      }
    }
  }
  return out;
}

// Writing them: one `hc label` per update, one in flight per update. A write that fails, or that succeeds but the
// next passes still ask for after GRACE_MS (the label did not change: say, a name that does not survive the trip),
// is warned once and dropped until the update changes. Without this it would run hc once a second for ever.
export const GRACE_MS = 5000;
export const newSync = () => ({ inFlight: new Set(), wrote: new Map(), gaveUp: new Set() });

// Which updates to write now ({key, u}), and which to warn about ({u, why}), at time now (ms).
export function pick(st, updates, now) {
  const send = [], warn = [], keys = new Set();
  for (const u of updates) {
    const key = JSON.stringify(u);
    keys.add(key);
    if (st.inFlight.has(key) || st.gaveUp.has(key)) continue;
    const at = st.wrote.get(key);
    if (at != null) {
      if (now - at >= GRACE_MS) { st.gaveUp.add(key); warn.push({ u, why: "the label did not change" }); }
      continue;
    }
    st.inFlight.add(key);
    send.push({ key, u });
  }
  for (const k of [...st.wrote.keys()]) if (!keys.has(k)) st.wrote.delete(k);   // done: it stuck
  for (const k of [...st.gaveUp]) if (!keys.has(k)) st.gaveUp.delete(k);       // no longer asked for
  return { send, warn };
}

// A write ended (ok: hc exited 0). Returns the warning for a failure, or null.
export function settled(st, key, ok, now) {
  st.inFlight.delete(key);
  if (ok) { st.wrote.set(key, now); return null; }
  st.gaveUp.add(key);
  return "hc label failed";
}

const warnOf = (u, why) => console.warn(`my-tabs name-watch: ${why} for ${u.terminal} (${JSON.stringify(u.labels)}); not retrying`);

export function syncNames(st) {
  const r = pick(st, ownerUpdates(spaces(), panes(), terminals()), Date.now());
  for (const w of r.warn) warnOf(w.u, w.why);
  for (const { key, u } of r.send) {
    hc(["label", u.terminal, ...Object.entries(u.labels).map(([k, v]) => k + "=" + v)])
      .then((res) => res?.code === 0, () => false)
      .then((ok) => { const why = settled(st, key, ok, Date.now()); if (why) warnOf(u, why); });
  }
}

// The observer: one pass a second, like blocked-watch.js (it reads the rename's result, it does not catch F2).
// The same pass links the tab name and the lead agent's own session name (session-link.js).
export function watchNames(cx) {
  const st = newSync(), link = newLink();
  cx.spawn(async (cx) => {
    for (;;) {
      await cx.sleep(1000);
      try { syncNames(st); } catch (e) { console.warn(`my-tabs name-watch: ${e?.message ?? e}`); }
      try { syncLinks(link); } catch (e) { console.warn(`my-tabs session-link: ${e?.message ?? e}`); }
    }
  });
}
