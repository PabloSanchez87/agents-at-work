// Paths between the mod and render.sh. In the Windows app in WSL mode, exec() runs in the distro
// but appHome() stays on Windows (C:\…): render.sh translates the cache to /mnt/c/… and returns the
// pages as C:/…; appRel() makes them relative to appHome() for image().
import { appHome } from "herdr";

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
