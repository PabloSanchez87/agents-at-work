// node mods/github/favorites.test.mjs
import { toggleFavorite, pickerSections, pickerOwner, pickerRepos } from "./favorites.js";
import assert from "assert";

// toggle
assert.deepEqual(toggleFavorite([], "o/a"), ["o/a"], "adds");
assert.deepEqual(toggleFavorite(["o/a", "o/b"], "o/c"), ["o/a", "o/b", "o/c"], "appends in starring order");
assert.deepEqual(toggleFavorite(["o/a", "o/b"], "o/a"), ["o/b"], "removes");
assert.deepEqual(toggleFavorite(["Owner/Repo"], "owner/repo"), [], "case-insensitive: no duplicate, removes");
assert.deepEqual(toggleFavorite(null, "o/a"), ["o/a"], "bad stored value");

const repos = [{ nameWithOwner: "me/alpha" }, { nameWithOwner: "me/beta" }, { nameWithOwner: "org/gamma" }];

// sections
let s = pickerSections(repos, ["org/gamma", "gone/old", "Me/Alpha"], "");
assert.deepEqual(s.favorites.map((r) => r.nameWithOwner), ["org/gamma", "gone/old", "me/alpha"], "starring order; loaded object when present");
assert.equal(s.favorites[0], repos[2], "the loaded repo object itself");
assert.deepEqual(s.favorites[1], { nameWithOwner: "gone/old", missing: true, pending: false }, "missing favorite");
assert.deepEqual(s.rest.map((r) => r.nameWithOwner), ["me/beta"], "rest without favorites");

// loading
s = pickerSections(null, ["me/alpha"], "");
assert.deepEqual(s.favorites, [{ nameWithOwner: "me/alpha", missing: true, pending: false }], "no list: favorites missing");
assert.deepEqual(s.rest, [], "loading: no rest");

// query
s = pickerSections(repos, ["org/gamma", "gone/old"], " A ");
assert.deepEqual(s.favorites.map((r) => r.nameWithOwner), ["org/gamma"], "query filters favorites");
assert.deepEqual(s.rest.map((r) => r.nameWithOwner), ["me/alpha", "me/beta"], "query filters the rest");
s = pickerSections(repos, [], "zzz");
assert.deepEqual([s.favorites.length, s.rest.length], [0, 0], "nothing matches");

// non-string stored entries are ignored
assert.deepEqual(toggleFavorite(["o/a", 3, null, { x: 1 }, ""], "o/b"), ["o/a", "o/b"], "toggle drops non-strings");
s = pickerSections(repos, [null, 7, "me/beta", { nameWithOwner: "me/alpha" }], "");
assert.deepEqual(s.favorites.map((r) => r.nameWithOwner), ["me/beta"], "sections ignore non-strings");
assert.deepEqual(s.rest.map((r) => r.nameWithOwner), ["me/alpha", "org/gamma"], "rest unaffected");

// missing while loading (a cached list shown, a fresh one on its way): pending, so no "not in your list"
s = pickerSections(repos, ["gone/old", "me/beta"], "", { loading: true });
assert.deepEqual(s.favorites[0], { nameWithOwner: "gone/old", missing: true, pending: true }, "pending while loading");
assert.equal(s.favorites[1], repos[1], "a loaded favorite is not pending");

// owner filter: favorites and rest, combined with the query, case-insensitive
s = pickerSections(repos, ["org/gamma", "gone/old", "me/beta"], "", { owner: "ORG" });
assert.deepEqual(s.favorites.map((r) => r.nameWithOwner), ["org/gamma"], "owner filters favorites");
assert.deepEqual(s.rest, [], "owner filters the rest");
s = pickerSections(repos, [], "alp", { owner: "me" });
assert.deepEqual(s.rest.map((r) => r.nameWithOwner), ["me/alpha"], "owner + query");
s = pickerSections(repos, [], "gam", { owner: "me" });
assert.deepEqual(s.rest, [], "owner + query: nothing");
s = pickerSections(repos, [], "", { owner: null });
assert.equal(s.rest.length, 3, "null owner = all");

// stored owner: still known → kept (owner's casing); gone or bad → All (null)
assert.equal(pickerOwner("org", ["me", "Org"]), "Org", "known owner");
assert.equal(pickerOwner("left", ["me", "org"]), null, "owner no longer listed falls back to All");
assert.equal(pickerOwner(null, ["me"]), null, "All");
assert.equal(pickerOwner(5, ["me"]), null, "bad stored value");
assert.equal(pickerOwner("me", null), null, "no owners known");

// bad stored repo list
s = pickerSections({ x: 1 }, ["me/alpha"], "");
assert.deepEqual(s.rest, [], "non-array list");
s = pickerSections([null, { nameWithOwner: 3 }, repos[0]], [], "");
assert.deepEqual(s.rest, [repos[0]], "entries without a name dropped");

// stored strings that are not "owner/name" are dropped
assert.deepEqual(toggleFavorite(["--web", "a b/c", "o/a"], "o/b"), ["o/a", "o/b"], "only owner/name strings kept");

// what is kept of a loaded list
assert.deepEqual(pickerRepos([{ nameWithOwner: "o/a", isPrivate: true, primaryLanguage: { name: "Go", x: 1 }, pushedAt: "t", description: "d" }, { nameWithOwner: "o/b", isPrivate: false, primaryLanguage: null, pushedAt: "u" }]),
  [{ nameWithOwner: "o/a", isPrivate: true, primaryLanguage: { name: "Go" }, pushedAt: "t" }, { nameWithOwner: "o/b", isPrivate: false, primaryLanguage: null, pushedAt: "u" }], "slim list");
assert.deepEqual(pickerRepos(null), [], "bad list");

console.log("favorites: ok");
