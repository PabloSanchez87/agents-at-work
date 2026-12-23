// my-spaces: the sound mode, like a phone's (layout prop `part: "sound"`). Layout my has two such blocks: SIDE, a
// narrow column right of the sidebar footer (herdr's sheet-side `part: "foot"`: machine picker and Settings gear),
// so the icon sits right after the gear; and RAIL, under the footer, for the rail (44 px leaves no room beside it). Whichever is shown swaps them when the sidebar narrows or widens.
// The same row carries the Commands button (mod my-commands: our commands, pasted into the focused terminal),
// left of the sound icon; on the rail the two stack.
// Clicking the sound icon cycles all → do-not-disturb → muted → all.
// - all: every sound (herdr's and ours).
// - do-not-disturb: only when an agent needs you: herdr's "done" plays mods/my-spaces/silent.mp3, our own
//   notices (my-tabs/resources.js) stay quiet, agent-blocked ones (my-tabs/blocked-watch.js) still sound.
// - muted: nothing (herdr's sounds.enabled = false; ours check the mode too).
// The mode is the shared key my-spaces.sound-mode (absent = all), read by my-tabs. Herdr's own sounds are set in
// the app's settings.json (appHome(), applied live): read-modify-write with writeTextFile's snapshot check, only
// sounds.enabled and sounds.done change, every other key stays. Toasts never change.
import { div, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { appHome, checking, layout, nextCommand, notify, readTextFile, run, shared, setShared, theme, writeTextFile } from "herdr";

export const SOUND_KEY = "my-spaces.sound-mode";
export const MODES = ["all", "do-not-disturb", "muted"];
// silent.mp3: 0.13 s of digital silence, 522 bytes, made reproducibly with
//   ffmpeg -f lavfi -i anullsrc=r=44100:cl=mono -t 0.1 -c:a libmp3lame -b:a 32k -map_metadata -1 \
//     -id3v2_version 0 -write_xing 0 -fflags +bitexact -flags:a +bitexact silent.mp3
export const SILENT = "mods/my-spaces/silent.mp3";
export const TITLES = { all: "Sounds: All", "do-not-disturb": "Sounds: Do not disturb", muted: "Sounds: Muted" };
const ICONS = { all: "bell", "do-not-disturb": "moon", muted: "bell-off" };
const ABOUT = {
  all: "Every sound plays.",
  "do-not-disturb": "Only when an agent needs you.",
  muted: "No sounds.",
};
// The user's own sounds.done, set aside while do-not-disturb replaces it. localStorage is per mod + props: both
// sound blocks of layout my must keep exactly the props {part: "sound"} so they share it.
const STASH = "sound.done";

export const modeOf = (v) => (MODES.includes(/** @type {string} */ (v)) ? /** @type {string} */ (v) : "all");
export const nextMode = (m) => MODES[(MODES.indexOf(modeOf(m)) + 1) % MODES.length];

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** settings.json's text → { text, stash } for `mode`. `text` is null when nothing changes; `stash` is the
 *  user's own sounds.done kept aside while do-not-disturb puts silent.mp3 there (null: none). Throws if the file
 *  is not a JSON object (it is never overwritten then). Only a done that is ours is ever removed. */
export function soundSettings(text, mode, stash = null) {
  const blank = text == null || !text.trim();
  const s = blank ? {} : JSON.parse(text);
  if (!isObject(s)) throw new Error("settings.json is not a JSON object");
  if (s.sounds !== undefined && !isObject(s.sounds)) throw new Error("settings.json: sounds is not an object");
  const sounds = { ...(s.sounds ?? {}) };
  let keep = stash ?? null;
  if (mode === "do-not-disturb") {
    if (sounds.done !== SILENT) {
      keep = sounds.done ?? null;
      sounds.done = SILENT;
    }
  } else if (sounds.done === SILENT) {
    if (keep != null) sounds.done = keep;
    else delete sounds.done;
    keep = null;
  } else if (sounds.done != null) keep = null; // the user set their own meanwhile: theirs wins
  if (mode === "muted") sounds.enabled = false;
  else if (sounds.enabled === false) sounds.enabled = true;
  const out = { ...s };
  if (s.sounds !== undefined || Object.keys(sounds).length) out.sounds = sounds;
  const same = JSON.stringify(out) === JSON.stringify(s);
  return { text: same ? null : JSON.stringify(out, null, 2) + "\n", stash: keep };
}

export function settingsPath(home) {
  const h = String(home ?? "").replace(/[\\/]+$/, "");
  return h + (h.includes("\\") && !h.includes("/") ? "\\" : "/") + "settings.json";
}

/** The mode settings.json really gives herdr's sounds: muted if sounds.enabled is false, do-not-disturb if
 *  sounds.done is our silent.mp3, else all; null if the file can't be read as an object. */
export function modeFromSettings(text) {
  let s;
  try { s = text == null || !text.trim() ? {} : JSON.parse(text); } catch { return null; }
  if (!isObject(s)) return null;
  const sounds = isObject(s.sounds) ? s.sounds : {};
  return sounds.enabled === false ? "muted" : sounds.done === SILENT ? "do-not-disturb" : "all";
}

/** Writes `mode` into settings.json (retrying if the file changed between read and write), then publishes it.
 *  `cx` must be an async context (cx.spawn's): it is used after the awaits. A mode asked for meanwhile is applied
 *  next, in this same call. `io`: the file and storage functions (tests pass fakes). */
export async function apply(view, mode, cx, io = { appHome, readTextFile, writeTextFile, storage: () => localStorage }) {
  if (checking()) return;
  if (view.applying) { view.queued = mode; return; }
  view.applying = true;
  const store = io.storage();
  try {
    for (let want = mode; want; ) {
      const path = settingsPath(io.appHome());
      for (let tries = 0; ; tries++) {
        const before = await io.readTextFile(path);
        const { text, stash } = soundSettings(before, want, store.getItem(STASH));
        // The user's own done is set aside BEFORE it is replaced, and forgotten only once the write is done:
        // a failed or interrupted write never loses it.
        if (stash != null) store.setItem(STASH, stash);
        try {
          if (text != null) await io.writeTextFile(path, text, before);
        } catch (e) {
          if (tries < 3) continue; // someone else wrote it meanwhile: read again
          throw e;
        }
        if (stash == null) store.removeItem(STASH);
        break;
      }
      setShared(SOUND_KEY, want);
      view.appliedAt = Date.now();
      want = view.queued && view.queued !== want ? view.queued : null;
      view.queued = null;
    }
  } catch (e) {
    view.queued = null;
    notify({ title: "Couldn't change the sounds", body: String(e?.message ?? e), level: "error" });
  } finally {
    view.applying = false;
    cx.notify();
  }
}

// Settings > Alerts (or a hand edit, or a reset shared.json) can leave the shared mode saying something herdr no
// longer does: the button shows what settings.json really gives. Not while a change of ours is being written.
async function reconcile(view, cx) {
  if (checking() || view.applying || Date.now() - (view.appliedAt ?? 0) < 3000) return;
  const real = modeFromSettings(await readTextFile(settingsPath(appHome())));
  if (real && !view.applying && real !== modeOf(shared(SOUND_KEY))) { setShared(SOUND_KEY, real); cx.notify(); }
}

// The layout's sound blocks (layout my); without them nothing is swapped.
export const SIDE = "sidebar-sound", RAIL = "sidebar-sound-rail";
// Stack only on the rail (44 px wide): well under SIDE's 62 px, so a block a hair narrower (rounding, display
// scale on Windows) stays side by side instead of stacking into the 46 px footer row.
export const STACK_BELOW = 50;

/** What to run so that only SIDE shows on a wide sidebar and only RAIL on the rail: [command, args] pairs. */
export function placement(tree, narrow) {
  const find = (node, id) => {
    if (node?.id === id) return node;
    for (const child of node?.children ?? []) { const f = find(child, id); if (f) return f; }
    return null;
  };
  const side = find(tree, SIDE), rail = find(tree, RAIL);
  if (!side || !rail) return [];
  /** @type {[string, Record<string, unknown>][]} */
  const out = [];
  if (Boolean(side.hidden) !== narrow) out.push([narrow ? "layout.hide" : "layout.show", { id: SIDE }]);
  if (Boolean(rail.hidden) === narrow) out.push([narrow ? "layout.show" : "layout.hide", { id: RAIL }]);
  return out;
}

/** init() of a sound copy: palette commands my-spaces.sounds-<mode>, and the SIDE/RAIL swap. */
export function initSound(view, cx, narrow) {
  if (!checking()) cx.timer.every(300, () => { for (const [c, args] of placement(layout(), narrow())) run(c, args); });
  // The shown mode follows settings.json: at start and every few seconds (a read off the UI thread).
  cx.spawn(async (cx) => {
    for (;;) {
      try { await reconcile(view, cx); } catch {}
      await cx.sleep(5000);
    }
  });
  cx.spawn(async (cx) => {
    for (;;) {
      const c = await nextCommand();
      const mode = /^sounds-(.+)$/.exec(c)?.[1];
      if (MODES.includes(mode)) await apply(view, mode, cx);
    }
  });
}

/** Two icon buttons, Commands then sound, sized and styled like sheet-side's footer buttons (the Settings gear):
 *  26 px, rounded 7, dim, hover background. No background of their own, like that footer. Wide: SIDE, right of the
 *  footer, side by side with its top hairline and right padding so the row reads as one (62 px = 26 + 2 + 26 + 8).
 *  Rail: RAIL, stacked and centered under the footer's two icons (76 px tall = 26 + 4 + 26 + room). Side by side or
 *  stacked follows the block's own width, not the sidebar's: the SIDE/RAIL swap runs on a 300 ms timer, and a SIDE
 *  still shown in a narrowed sidebar must not stack into its 46 px. */
export function soundRow(view, collapsed) {
  const t = theme();
  const mode = modeOf(shared(SOUND_KEY));
  const tip = `${TITLES[mode]} · ${ABOUT[mode]}\nClick: ${TITLES[nextMode(mode)].replace("Sounds: ", "")} · Right-click: alert settings`;
  const button = h_flex().id("sound-mode").size(26).flex_none().justify_center().items_center().rounded(7)
    .tooltip(tip)
    .text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground)).cursor_pointer()
    // apply() awaits file I/O: it gets cx.spawn's async context, not the click's (stale after an await).
    .on_click((_e, cx) => { cx.spawn((cx) => apply(view, nextMode(mode), cx)); })
    .on_mouse_down("right", (_e, cx) => { cx.stop_propagation(); run("app.settings", { section: "alerts" }); })
    .child(svg(`mods/my-spaces/${ICONS[mode]}.svg`).size(15));
  const commands = h_flex().id("my-commands-open").size(26).flex_none().justify_center().items_center().rounded(7)
    .tooltip("Commands… (Ctrl+Shift+H)\nOur commands: pick one to paste it into the focused terminal")
    .text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground)).cursor_pointer()
    .on_click(() => { run("mod.open", { name: "my-commands" }); })
    .child(svg("mods/my-spaces/command.svg").size(15));
  const stack = (view.slotWidth ?? (collapsed ? 0 : Infinity)) < STACK_BELOW;
  const row = stack
    ? v_flex().size_full().gap(4).items_center().justify_center()
    : h_flex().size_full().pr(collapsed ? 0 : 8).gap(2).items_center().when(!collapsed, (e) => e.justify_end().border_t(1).border_color(t.border))
      .when(collapsed, (e) => e.justify_center());
  return row.id("sound-row").on_size_change((size, cx) => { if (view.slotWidth !== size.width) { view.slotWidth = size.width; cx.notify(); } })
    .child(commands).child(button);
}
