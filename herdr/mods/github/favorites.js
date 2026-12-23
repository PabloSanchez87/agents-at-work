// my-herdr: favorite repositories in the "Switch repository" picker. Pure logic (no herdr imports) so node can test it.
// A favorite is an "owner/name" string; the list keeps the order of starring. Stored in shared `github.favorites`
// (a popup's localStorage changes with its props, so it was never read again).

const same = (a, b) => a.toLowerCase() === b.toLowerCase();
// The stored list, without anything that is not an "owner/name" string (a hand-edited or old value).
const strings = (list) => (Array.isArray(list) ? list : []).filter((f) => typeof f === "string" && /^[\w.-]+\/[\w.-]+$/.test(f));

// Removes the repository if it is a favorite (any casing), else appends it as given.
export function toggleFavorite(list, name) {
  const favs = strings(list);
  return favs.some((f) => same(f, name)) ? favs.filter((f) => !same(f, name)) : [...favs, name];
}

// What the picker keeps of a loaded repository list (shared `github.picker-repos`): only what it draws.
export const pickerRepos = (list) => (Array.isArray(list) ? list : []).map((r) => ({ nameWithOwner: r.nameWithOwner, isPrivate: r.isPrivate, primaryLanguage: r.primaryLanguage?.name ? { name: r.primaryLanguage.name } : null, pushedAt: r.pushedAt }));

// The stored owner filter if it is still one of the owners (with their casing), else null (= All).
export function pickerOwner(stored, owners) {
  if (typeof stored !== "string") return null;
  return (Array.isArray(owners) ? owners : []).find((o) => typeof o === "string" && same(o, stored)) ?? null;
}

// The picker's rows: favorites first (the loaded repo when there is one, else { nameWithOwner, missing: true,
// pending }, pending = the list is still loading so it may yet turn up), then the other loaded repos. Both filtered
// by q (case-insensitive substring of "owner/name"; empty = all) and by owner (null = all owners).
export function pickerSections(repos, favorites, q = "", { owner = null, loading = false } = {}) {
  const query = String(q ?? "").trim().toLowerCase();
  const hit = (name) => (!query || name.toLowerCase().includes(query)) && (!owner || same(name.split("/")[0], owner));
  const favs = strings(favorites);
  const loaded = Array.isArray(repos) ? repos.filter((r) => typeof r?.nameWithOwner === "string") : [];
  const byName = new Map(loaded.map((r) => [r.nameWithOwner.toLowerCase(), r]));
  return {
    favorites: favs.filter(hit).map((f) => byName.get(f.toLowerCase()) ?? { nameWithOwner: f, missing: true, pending: Boolean(loading) }),
    rest: loaded.filter((r) => hit(r.nameWithOwner) && !favs.some((f) => same(f, r.nameWithOwner))),
  };
}
