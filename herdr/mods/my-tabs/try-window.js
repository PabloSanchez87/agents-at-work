// Module of my-tabs: tells whether this window is a my-try test window (scripts/try.sh), whose app folder is
// ~/.cache/my-herdr/try/<worktree folder name>/. There the background sounds and notices stay quiet (the
// user's window already gives them for the same agents) and the title says which worktree it tests.

// The worktree folder name if `home` (appHome()) is a test window's app folder; otherwise null.
export function tryName(home) {
  const m = /[\\/]\.cache[\\/]my-herdr[\\/]try[\\/]([^\\/]+)[\\/]?$/.exec(home ?? "");
  return m ? m[1] : null;
}
