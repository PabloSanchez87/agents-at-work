// The "by machine" view of my-agents: machine → main session → its children.
export const ICON = { working: "●", idle: "○", done: "○", blocked: "⚠", error: "⚠" };
const machineOf = (a) => (a.includes("/") ? a.split("/")[0] : null);
const urgent = (s) => s === "blocked" || s === "error";

export function byMachine(rows, ownMachine) {
  const groups = new Map();
  for (const r of rows) {
    const m = machineOf(r.address);
    if (!groups.has(m)) groups.set(m, []);
    groups.get(m).push(r);
  }
  const order = [...groups.keys()].sort((a, b) => (a === null ? -1 : b === null ? 1 : a.localeCompare(b)));
  return order.map((m) => {
    const list = groups.get(m);
    const full = (r) => (r.parent && m && !r.parent.includes("/") ? m + "/" + r.parent : r.parent);
    const have = new Set(list.map((r) => r.address));
    const node = (r) => {
      const kids = list.filter((k) => full(k) === r.address).map(node);
      return { row: r, kids, hot: urgent(r.status) || kids.some((k) => k.hot) };
    };
    const rank = (s) => (s.hot ? 0 : s.row.status === "working" ? 1 : 2);
    const sessions = list.filter((r) => !r.parent || !have.has(full(r))).map(node)
      .sort((a, b) => rank(a) - rank(b) || (a.row.tab_index ?? 0) - (b.row.tab_index ?? 0) || a.row.address.localeCompare(b.row.address));
    return { machine: m ?? ownMachine, sessions };
  });
}

// The session's name, twin of my-tabs/names.js resolveName (a mod cannot import another mod's files): label
// my.name, else hc's name, else the agent's own title, else the address. tests/test_my_tabs_names.py checks it.
const NAME_LABEL = "my.name";
const cleanTitle = (s) => (s ?? "").replace(/^[^\p{L}\p{N}_(\["'¿¡]+/u, "").trim();
export function resolveName(t) {
  for (const v of [t?.labels?.[NAME_LABEL], t?.name, cleanTitle(t?.title)]) if (typeof v === "string" && v.trim()) return v.trim();
  return t?.address || "?";
}

// byMachine's rows: agents() (in tab order) plus the live agents without a pane (spawn-child's) from terminals(),
// every machine's, as my-tabs/blocked-watch.js merge() does. agent: the agents() entry (null: no pane here);
// term: the terminals() entry; status: the raw word (error stays error: byMachine counts it as blocked).
export function rowsOf(list, terms) {
  const byAddr = new Map(terms.map((x) => [x.address, x]));
  const have = new Set(list.map((a) => a.address));
  const rows = list.map((a, i) => {
    const x = byAddr.get(a.address);
    return { address: a.address, parent: x?.parent || null, status: a.status, tab_index: i, agent: a, term: x ?? null,
      name: resolveName({ ...x, address: a.address, name: x?.name || a.pane_name, title: a.title || x?.title }) };
  });
  for (const x of terms) {
    if (have.has(x.address) || x.state !== "live" || typeof x.status !== "string" || !x.status) continue;
    rows.push({ address: x.address, parent: x.parent || null, status: x.status, tab_index: rows.length, agent: null, term: x, name: resolveName(x) });
  }
  return rows;
}

const sectionId = (g) => (g.sessions[0].row.address.includes("/") ? `mach-${g.machine}` : "mach-local");

// What the wide panel draws: per machine its header id and its items, depth first; folded (a Set of section ids
// and session addresses) hides a machine's sessions or a session's children. lines: the tree marks in front of a
// child ("├", "└", and "│" or "" for each level above).
export function sectionsOf(groups, folded) {
  const flat = (nodes, depth, lead) => nodes.flatMap((n, i) => {
    const last = i === nodes.length - 1;
    const lines = depth ? [...lead, last ? "└" : "├"] : [];
    const kids = folded.has(n.row.address) ? [] : flat(n.kids, depth + 1, depth ? [...lead, last ? "" : "│"] : []);
    return [{ n, depth, lines }, ...kids];
  });
  return groups.map((g) => {
    const id = sectionId(g);
    return { g, id, local: id === "mach-local", items: folded.has(id) ? [] : flat(g.sessions, 0, []) };
  });
}

// The order agent.next / agent.prev / agent.select follow (setAgentOrder): every row, depth first, folds ignored.
export function orderOf(groups) {
  const every = (nodes) => nodes.flatMap((n) => [n.row.address, ...every(n.kids)]);
  return groups.flatMap((g) => every(g.sessions));
}

// The narrow rail: like herdr's views it ignores folds and numbers only the agents with a pane here, so its numbers
// are the positions in orderOf once paneless rows drop out (as setAgentOrder drops them). A machine with no such
// row gets no section (no lone icon).
export function railOf(groups) {
  const every = (nodes) => nodes.flatMap((n) => [n.row, ...every(n.kids)]);
  let i = 0;
  return groups.map((g) => {
    const id = sectionId(g);
    return { id, local: id === "mach-local", machine: g.machine,
      rows: every(g.sessions).filter((r) => r.agent).map((r) => ({ agent: r.agent, number: ++i })) };
  }).filter((s) => s.rows.length);
}
