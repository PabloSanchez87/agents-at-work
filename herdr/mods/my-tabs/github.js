// Silent GitHub dots (no sound): a module of my-tabs, which is always running (the GitHub panel only exists
// if it has been opened since herdr started).
// - Which repo: the one the GitHub panel shows in the active space (shared "github.repo" = { space: repo },
//   written by the panel: it respects its pin), and otherwise the focused terminal's (its origin remote). It is
//   checked again on a focus or space change (checked every TICK, cheap) and every EVERY ms in any case.
// - What is checked, with `gh`: the most recently updated open issue and PR, and the last finished run of
//   each Actions workflow (red if any failed). It goes to shared "my-github.latest"
//   ({ repo: { issues, prs, actions, failed, at } }, only when it changes; repos not checked in 30 days are pruned).
// - When you looked at each tab: shared "my-github.seen" ({ repo: { issues, prs, actions } }); the panel writes
//   it when you look at a tab, storing the mark of what was seen (not the local time: a clock that is behind
//   does not leave the dot on). A repo seen for the first time is stored as seen (no avalanche of dots).
// - Everything that changes counts, also your own (a comment, a PR by an agent with your account); closing an
//   issue or merging a PR lights nothing (only open ones are checked).
// The panel (mod github, copy of dotOf) draws the dots on its tabs; my-tabs, on the GitHub button.
import { exec, focused, panes, spaces, shared, setShared, window as appWindow } from "herdr";

export const EVERY = 120000, TICK = 5000, PRUNE = 30 * 864e5;
export const LATEST = "my-github.latest", SEEN = "my-github.seen", OLD_SEEN = "github.vistos", REPO = "github.repo";
const FAILURES = ["failure", "timed_out", "startup_failure"];

// "github.vistos" became "my-github.seen" (English migration): on read, if the new key is missing, copy the old
// one into it; never clear the old key (rollback needs it). Same helper in mods/github/main.js (a mod cannot
// import another mod's files): whichever runs first migrates.
export function readSeen() {
  const now = shared(SEEN);
  if (now != null) return now;
  const old = shared(OLD_SEEN);
  if (old != null) setShared(SEEN, old);
  return old ?? null;
}

export function slugOf(remote) {
  const m = /github\.com[:/]([^/\s]+)\/([^/\s]+?)(?:\.git)?\/?$/.exec(String(remote ?? "").trim());
  return m ? `${m[1]}/${m[2]}` : null;
}

// The latest of each tab (ms). issues/prs: lists (the most recent ones are enough); runs: runs with
// workflowName, status, conclusion and updatedAt. Per workflow, its last finished run: if any failed, red,
// with the time it finished (updatedAt: a run created before you looked that fails afterwards does notify).
// `previous`: the result of the previous round, to keep the part whose call failed (null).
export function latestOf(issues, prs, runs, previous = null) {
  const max = (xs) => (xs?.length ? Math.max(...xs.map((x) => Date.parse(x.updatedAt) || 0)) : 0);
  const out = { issues: issues ? max(issues) || null : previous?.issues ?? null, prs: prs ? max(prs) || null : previous?.prs ?? null };
  if (!runs) return { ...out, actions: previous?.actions ?? null, failed: previous?.failed ?? false };
  const last = new Map();
  for (const r of runs) {
    if (r.status !== "completed") continue;
    const k = r.workflowName ?? "";
    if (!last.has(k) || Date.parse(r.updatedAt) > Date.parse(last.get(k).updatedAt)) last.set(k, r);
  }
  const lastRuns = [...last.values()];
  const bad = lastRuns.filter((r) => FAILURES.includes(String(r.conclusion).toLowerCase()));
  const time = (xs) => (xs.length ? Math.max(...xs.map((r) => Date.parse(r.updatedAt) || 0)) || null : null);
  return { ...out, actions: bad.length ? time(bad) : time(lastRuns), failed: bad.length > 0 };
}

// A tab's dot: "new" (issues/PRs with something later than when you looked at it), "red" (Actions: a
// workflow whose last run, finished after you looked at it, failed) or null. (Copy in mods/github/main.js.)
export function dotOf(u, v, tab) {
  if (!u || !v || v[tab] == null) return null;
  if (tab === "actions") return u.actions && u.failed && u.actions > v.actions ? "red" : null;
  if (tab === "issues" || tab === "prs") return u[tab] && u[tab] > v[tab] ? "new" : null;
  return null;
}

// A repo's "seen" mark: the latest there was, or now if that is later (a clock that is behind does not leave it
// behind what was seen).
export function seenMark(u, now = Date.now()) {
  return { issues: Math.max(now, u?.issues ?? 0), prs: Math.max(now, u?.prs ?? 0), actions: Math.max(now, u?.actions ?? 0) };
}

// The color of the GitHub button's dot for a repo: "red" if Actions failed, "new" if there is news, or null.
export function buttonDot(repo, latest = shared(LATEST), seen = readSeen()) {
  if (!repo) return null;
  const u = latest?.[repo], v = seen?.[repo];
  if (dotOf(u, v, "actions")) return "red";
  return ["issues", "prs"].some((k) => dotOf(u, v, k)) ? "new" : null;
}

// Drops the repos not checked for PRUNE ms (from latest and from seen).
export function prune(latest, seen, now = Date.now()) {
  const stale = Object.keys(latest ?? {}).filter((r) => now - (latest[r]?.at ?? 0) > PRUNE);
  if (!stale.length) return null;
  const u = { ...latest }, v = { ...(seen ?? {}) };
  for (const r of stale) { delete u[r]; delete v[r]; }
  return { latest: u, seen: v };
}

const json = async (args) => {
  const r = await exec("gh", args, { timeout: 30000 });
  return r.code === 0 ? JSON.parse(r.stdout) : null;
};

// The place that decides the repo: the active space and the focused terminal's folder.
function place() {
  const f = focused(), sp = spaces().find((s) => s.active);
  if (!sp || sp.machine) return null;                                 // another machine: no
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  return { space: sp.id, cwd: pane?.cwd || f?.cwd || sp.folder || null };
}

const repoOfFolder = new Map();   // cwd → repo (or null), so git is not asked every TICK
async function repoOf(s) {
  if (!s) return null;
  const fromPanel = shared(REPO)?.[s.space];                          // what the panel shows (respects its pin)
  if (fromPanel) return fromPanel;
  if (!s.cwd) return null;
  if (!repoOfFolder.has(s.cwd)) {
    const r = await exec("git", ["remote", "get-url", "origin"], { cwd: s.cwd }).catch(() => null);
    repoOfFolder.set(s.cwd, r?.code === 0 ? slugOf(r.stdout) : null);
  }
  return repoOfFolder.get(s.cwd);
}

export function watchGithub(view, cx) {
  let busy = false, lastTime = 0;
  const checkedAt = new Map();   // repo → when it was checked (switching spaces quickly does not repeat queries)
  const check = (cx, repo) => {
    busy = true;
    lastTime = Date.now();
    checkedAt.set(repo, lastTime);
    cx.spawn(async (cx) => {
      try {
        const search = ["--state", "open", "--search", "sort:updated-desc", "--limit", "1", "--json", "updatedAt"];
        const [is, ps, rs] = await Promise.all([
          json(["issue", "list", "-R", repo, ...search]), json(["pr", "list", "-R", repo, ...search]),
          json(["run", "list", "-R", repo, "--limit", "30", "--json", "workflowName,status,conclusion,updatedAt"]),
        ].map((p) => p.catch(() => null)));
        if (!is && !ps && !rs) return;                                // no gh, no network or no permission: nothing
        const latest = { ...(/** @type {any} */ (shared(LATEST)) ?? {}) };
        const fresh = { ...latestOf(is, ps, rs, latest[repo]), at: Date.now() };
        const changed = (a, b) => JSON.stringify({ ...a, at: 0 }) !== JSON.stringify({ ...b, at: 0 });
        // `at` is for pruning: it is refreshed at most once a day so it is not written every round.
        if (!latest[repo] || changed(latest[repo], fresh) || fresh.at - (latest[repo].at ?? 0) > 864e5) {
          latest[repo] = fresh;
          const p = prune(latest, readSeen());
          setShared(LATEST, p ? p.latest : latest);
          if (p) setShared(SEEN, p.seen);
        }
        const seen = /** @type {any} */ (readSeen()) ?? {};
        if (!seen[repo]) setShared(SEEN, { ...seen, [repo]: seenMark(fresh) });
      } catch (e) {
        console.error(`my-tabs: github: ${e?.message ?? e}`);
      } finally {
        busy = false;
        cx.notify();
      }
    });
  };
  // Every TICK: did the repo change (focus, space, panel pin)? If it changed, or EVERY ms have passed, check.
  const tick = (cx) => {
    if (busy || appWindow()?.visible === false) return;
    cx.spawn(async (cx) => {
      const repo = await repoOf(place()).catch(() => null);
      const switched = repo !== view.githubRepo;
      view.githubRepo = repo;
      if (switched) cx.notify();
      const recent = Date.now() - (checkedAt.get(repo) ?? 0) < 30000;
      if (repo && !busy && ((switched && !recent) || Date.now() - lastTime >= EVERY)) check(cx, repo);
    });
  };
  cx.timer.after(3000, tick);
  cx.timer.every(TICK, tick);
}
