// The name of a session: label my.name
// (the user's or the agent's), else hc's name, else the agent's own title, else the address. Python twin:
// scripts/my_name.py resolve(); both are checked against tests/fixtures/session-names.json.
export const LABEL = "my.name";
export const OWNER = "my.name-owner";
// A tab name as the user's session name: its first line, at most NAME_MAX characters (code points, so an emoji is
// never cut in half). name-watch.js and session-link.js both use it.
export const NAME_MAX = 32;
export const userName = (s) => [...(((s ?? "").trim().split("\n")[0] ?? "").trim())].slice(0, NAME_MAX).join("");
export const cleanTitle = (s) => (s ?? "").replace(/^[^\p{L}\p{N}_(\["'¿¡]+/u, "").trim();
export function resolveName(t) {
  for (const v of [t?.labels?.[LABEL], t?.name, cleanTitle(t?.title)]) if (typeof v === "string" && v.trim()) return v.trim();
  return t?.address || "?";
}
