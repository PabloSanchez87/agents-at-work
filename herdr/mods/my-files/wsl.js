// Paths between the app and the commands. In the Windows app in WSL mode, exec() runs in the distro
// but appHome() (and maybe home()) stay on Windows (C:\…), and the Windows links of appHome()/mods/*
// (pointing to \\wsl.localhost\…) are not followed from the distro. Minimal copy of
// mods/my-viewer/paths.js (a mod cannot import from another) plus execPath() and localHome().
import { exec, appHome, home } from "herdr";

// render.sh by name (my-herdr-render, in ~/.local/bin via scripts/link.sh): in the Windows app
// in WSL mode, exec runs in the distro and does not follow the Windows link of appHome()/mods/my-viewer.
// Fallback: the old path inside the app folder ($0).
const RUN = 'c=$(command -v my-herdr-render 2>/dev/null) || c="$HOME/.local/bin/my-herdr-render"; [ -r "$c" ] || c=$0; exec sh "$c" "$@"';
export const runRender = (...args) => ["-c", RUN, appHome() + "/mods/my-viewer/render.sh", ...args];

/** Path relative to appHome() (what image() wants), with / or \\ and case-insensitive on Windows; null if outside. */
export function appRel(p) {
  const h = String(appHome()).replace(/\\/g, "/").replace(/\/+$/, "") + "/", s = String(p ?? "").replace(/\\/g, "/");
  const win = /^[A-Za-z]:\//.test(h);
  return (win ? s.toLowerCase().startsWith(h.toLowerCase()) : s.startsWith(h)) ? s.slice(h.length) : null;
}

export const isWinPath = (p) => /^[A-Za-z]:[\\/]/.test(p ?? "");

// $1 = path, $2 = appHome(). Anything under appHome()/mods/<mod>/… goes to the distro's app folder
// (scripts/link.sh links the same mods there); the rest goes through wslpath (C:\… → /mnt/c/…).
const TO_LINUX = 'command -v wslpath >/dev/null 2>&1 || { printf %s "$1"; exit 0; }; ' +
  'P=$(printf %s "$1" | tr "\\\\" /); H=$(printf %s "$2" | tr "\\\\" / | sed "s#/*\$##"); ' +
  'case "$P" in "$H"/mods/*) printf %s "${HERDR_APP_HOME:-$HOME/.config/herdr-app}/mods/${P#"$H"/mods/}"; exit 0;; esac; ' +
  'wslpath -u "$P"';
const memo = new Map();

/** The (app) path `p` as seen by a command run with exec(); unchanged if it is not a Windows path. */
export async function execPath(p, on = null) {
  if (on || !isWinPath(p)) return p;
  if (!memo.has(p)) memo.set(p, exec("sh", ["-c", TO_LINUX, "fp", p, appHome()]).then((r) => {
    const out = r.code === 0 ? r.stdout.trim() : "";
    return !out ? p : /[\\/]$/.test(p) && !out.endsWith("/") ? out + "/" : out;
  }, () => p));
  return memo.get(p);
}

// Windows home() in WSL mode: the distro's $HOME (asked once, on load). Not Git Bash's /c/Users/… (native Windows).
let distroHome = null;
const homeProbe = isWinPath(home()) ? exec("sh", ["-c", 'printf %s "$HOME"']).then((r) => { if (r.code === 0 && r.stdout.startsWith("/") && !/^\/[a-z](\/|$)/i.test(r.stdout)) distroHome = r.stdout; }, () => {}) : Promise.resolve();
/** Home folder for local commands: home(), or the distro's $HOME if home() is a Windows path. */
export const localHome = () => (isWinPath(home()) ? distroHome ?? "" : home());
export const localHomeReady = () => homeProbe;
