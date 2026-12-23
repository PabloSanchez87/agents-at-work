// The publish grant in the bottom bar: one warning-coloured box "23:11" (on another day: "02:42" over
// "tomorrow") while agents may merge PRs and
// push to main/master without asking (my-grant, scripts/my_grant.py), and nothing when there is no grant.
// Source of truth: the grant's state file, grant_file() in claude/hooks/publish_gate.py
// (${XDG_STATE_HOME:-~/.local/state}/my-herdr/publish-grant.json, {"from": epoch, "until": epoch}), with the
// same validity checks as active_grant() there: a link, not a regular file, another user's file, unreadable,
// expired or longer than 12 h → no grant. Read with exec (sh), like plan.js: in the Windows app in WSL mode exec
// runs in the distro (its ~); on native Windows it is Git Bash, where HOME = USERPROFILE, the same ~ as Python's
// there, and there is no owner check (Python skips it too: no os.getuid). Every 20 s, only while the window is
// visible. Read only: this mod never writes the file and never runs the grant command.
import { exec, window as appWindow } from "herdr";

export const EVERY = 20000;
export const MAX_S = 12 * 3600;   // publish_gate.py MAX_S
// Prints the file (at most 4 KB) only if it is a regular file, not a link and (outside Git Bash) ours.
export const READ = 'f="${XDG_STATE_HOME:-$HOME/.local/state}/my-herdr/publish-grant.json"; ' +
  '{ [ -f "$f" ] && [ ! -L "$f" ]; } || exit 0; ' +
  'case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ;; *) [ -O "$f" ] || exit 0;; esac; ' +
  'head -c 4096 "$f"';

/** The state file's text → its "until" (epoch seconds) if the grant is active at `now` (ms), else null.
 *  Same rule as active_grant(): from <= now < until and until - from <= 12 h. */
export function grantUntil(text, now = Date.now()) {
  let d;
  try { d = JSON.parse(text); } catch { return null; }
  if (!d || typeof d !== "object") return null;
  const from = Number(d.from), until = Number(d.until), s = now / 1000;
  if (!Number.isFinite(from) || !Number.isFinite(until)) return null;
  return from <= s && s < until && until - from <= MAX_S ? until : null;
}

const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;

/** "23:11", or "23:11 tomorrow" (or the date, never with the 12 h limit) when it ends on another day. Local time. */
export function endText(until, now = Date.now()) {
  const end = new Date(until * 1000), today = new Date(now);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(end) - day(today)) / 86400000);
  return days === 0 ? hhmm(end) : days === 1 ? `${hhmm(end)} tomorrow` : `${hhmm(end)} ${end.toLocaleDateString()}`;
}

export function watchGrant(view, cx) {
  view.grantUntil = null;
  cx.spawn(async (cx) => {
    for (;;) {
      if (appWindow()?.visible !== false) {
        try {
          const r = await exec("sh", ["-c", READ]);
          const until = r.code === 0 ? grantUntil(r.stdout) : null;
          if (until !== view.grantUntil) { view.grantUntil = until; cx.notify(); }
        } catch (e) {
          console.error(`my-tabs: grant: ${e?.message ?? e}`);
        }
      }
      await cx.sleep(EVERY);
    }
  });
}

/** The grant box of the bottom bar (see providers.js): only the end time, with "tomorrow" (or the date) on a
 *  second row when it ends on another day; null with no active grant (also once it has expired, without waiting
 *  for the next read). */
export function grantBox(view, now = Date.now()) {
  const until = view.grantUntil;
  if (until == null || now / 1000 >= until) return null;
  const end = endText(until, now);
  const tooltip = `Publish grant active until ${end}: agents merge PRs and push to main/master without asking ` +
    "(force pushes still ask) · Revoke: ! my-grant revoke at a Claude prompt, or my-grant revoke in a terminal";
  const [time, ...day] = end.split(" ");
  const rows = [time, day.join(" ")].filter(Boolean).map((txt, i) => ({ id: `grant-${i + 1}`, txt, pct: null, tone: "working" }));
  return { id: "grant", kind: "grant", title: null, icon: null, columns: [{ id: "grant-c", label: null, stale: false, tooltip, rows }] };
}
