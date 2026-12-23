// my-herdr: the Milestone menu of the Issues header. Pure logic (no herdr imports) so node can test it.
// list: the repository's open milestones (null while loading); picked: the milestone title in the filter, or null;
// error: why loading failed, if it did. Returns the menu rows, in order: { id, label, value, on, note } for a row
// that sets the filter (value null clears it), { id, label, disabled: true } for a line that only says something.
export function milestoneMenu(list, picked, error = null) {
  const rows = [{ id: "all", label: "All milestones", value: null, on: !picked }];
  const open = Array.isArray(list) ? list.filter((m) => typeof m?.title === "string" && m.title) : null;
  // Picked elsewhere (the Milestones tab shows closed ones too): still listed, and marked.
  if (picked && !open?.some((m) => m.title === picked)) rows.push({ id: "picked", label: picked, value: picked, on: true });
  if (!open) rows.push(error ? { id: "error", label: "Couldn't load milestones", disabled: true } : { id: "loading", label: "Loading milestones…", disabled: true });
  else if (!open.length) rows.push({ id: "none", label: "No open milestones in this repository", disabled: true });
  else rows.push(...open.map((m, n) => ({ id: `m${n}`, label: m.title, value: m.title, on: m.title === picked, note: `${m.open ?? 0} open` })));
  return rows;
}

// Whether the menu stays open: it was opened for repository openedFor and the panel still shows that one. On a
// repository change it closes (its rows would be the new repository's, never loaded: reopening loads them).
export function menuStaysOpen(open, openedFor, repo) {
  return Boolean(open) && openedFor === repo;
}
