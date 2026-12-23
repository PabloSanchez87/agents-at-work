// my-files in the layout's side panel (the stack child "files" of the right column "panel"),
// for the launcher and the popup's Anchor button.
import { panes, focused, layout, run } from "herdr";

export const MOD = "my-files";
export const BLOCK = "files";   // the layout block that holds the side panel (herdr/layouts/my.json)
const PANEL = "panel", STACK = "panel-body";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

/** The shown layout has the side panel block (another layout falls back to the popup). */
export function sideAvailable() {
  return Boolean(find(layout(), BLOCK));
}

/** The side panel is open on my-files. */
export function sideShown() {
  const root = layout(), panel = find(root, PANEL), body = find(root, STACK);
  return Boolean(panel && !panel.hidden && body?.active === BLOCK);
}

/** Opens the side panel on my-files, which takes the keyboard. */
export function showSide() {
  run("layout.select", { stack: STACK, child: BLOCK });
  run("layout.show", { id: PANEL });
  run(`${MOD}.focus-side`);
}

export function hideSide() {
  run("layout.hide", { id: PANEL });
}

/** The launcher's toggle: the side panel, or the popup where the layout has none. */
export function toggle() {
  if (!sideAvailable()) return run("mod.open", { name: MOD });
  if (sideShown()) hideSide();
  else showSide();
}

/** A pane docked by an older version (mode "panel") in a tab, if any: its ✕ still closes it. */
export function panelOf(tab) {
  return panes().find((p) => p.tab === tab && p.mod === MOD && !p.terminal) ?? null;
}

/** The focused tab, for panelOf (null without a window). */
export function focusedTab() {
  return focused()?.tab ?? null;
}
