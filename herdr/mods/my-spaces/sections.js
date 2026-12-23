// my-spaces machine sections. With more than one machine the list is one section per machine under
// a band (upstream's machine header, restyled from main.js), with its pinned spaces first, a thin line, then the
// rest; one machine keeps the flat list. Here: this computer's name (my-name, as Agents names it), a section's
// body, the band's title with its "needs you" count, and the pills in the fixed title row for machines with a
// space waiting for you out of sight. main.js calls these from lines marked // my-herdr:. The pure part
// (sectionItems, waitingMachines) is in pins.js, tested with node.
import { div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { exec, checking, run, spaces } from "herdr";
import { sectionItems, waitingMachines } from "./pins.js";

// Twin of my-agents' OWN_MACHINE (a mod cannot import another mod's files): my-name's name for this machine.
const OWN_MACHINE = 'c=$(command -v my-name 2>/dev/null) || c="$HOME/.local/bin/my-name"; exec "$c" --show t0';

const alpha = (hex, aa) => (/^#[0-9a-fA-F]{6}$/.test(hex ?? "") ? hex + aa : hex);

// Sets view.ownMachine ("desktop · …" → "desktop") once my-name answers; until then, or without it, null.
export function loadOwnMachine(view, cx) {
  view.ownMachine = null;
  if (checking()) return;
  cx.spawn(async (cx) => {
    try {
      const r = await exec("sh", ["-c", OWN_MACHINE], { timeout: 20000 });
      const word = r.code === 0 ? r.stdout.trim().split(/\s+/)[0] : "";
      if (/^[a-z0-9-]+$/.test(word)) { view.ownMachine = word; cx.notify(); }
    } catch (e) {
      console.warn(`my-spaces: my-name: ${e?.message ?? e}`);
    }
  });
}

// A machine's name: a linked one's own; this computer's as Agents names it, else "This computer".
export function machineName(view, m) {
  return m ?? view.ownMachine ?? "This computer";
}

// How many of a machine's spaces wait for you (null: this computer).
export function waitingCount(m) {
  return spaces().filter((s) => (s.machine ?? null) === m && s.status === "blocked").length;
}

// The band's look, over upstream's header (later calls win): taller, raised, a gap above every band but the first.
export function band(el, t, first) {
  return el.h(30).mt(first ? 2 : 12).rounded(6).bg(t.raised).text_size(12).text_color(t.muted);
}

// The band's title: the name in bold, "this computer" after this computer's own name, "● n" when n of its spaces
// need you (shown folded too).
export function machineTitle(view, m, t) {
  const n = waitingCount(m);
  return h_flex().flex_1().min_w(0).gap(6).items_center()
    .child(div().min_w(0).truncate().font_semibold().text_color(t.foreground).child(machineName(view, m)))
    .when(m === null && Boolean(view.ownMachine), (el) => el.child(div().flex_none().text_size(11).text_color(t.dim).child("this computer")))
    .when(n > 0, (el) => el.child(div().flex_none().text_size(11).text_color(t.blocked).tooltip(`${n} waiting for you`).child(`● ${n}`)));
}

// A linked machine on the rail: its mark (railMarks() in pins.js: unique among the machines shown) instead of the
// shared server icon, so machines differ.
export function railMark(mark) {
  return div().flex_none().text_size(10.5).font_bold().child(mark);
}

// One machine's rows: { items, active }, `active` the active space's place among items (-1 when not there).
// Pins first (an open one drawn as usual, a closed one as a thin row, or a cell on the rail), then the rest.
export function sectionBody(view, m, all, t, collapsed, draw) {
  const items = [];
  let active = -1;
  for (const it of sectionItems(all, view.pins, m)) {
    if (it.row) {
      if (it.row.w.active) active = items.length;
      items.push(draw(it.row));
    } else if (it.closed != null) {
      const pin = view.pins[it.closed];
      items.push(collapsed ? view.pinCell(pin, it.closed, t) : view.pinRow(pin, it.closed, t));
    } else if (!collapsed) items.push(div().h(1).flex_none().mx(12).mt(6).mb(3).bg(t.border));
  }
  return { items, active };
}

// For the fixed title row: a pill per machine with a space that needs you out of sight (another machine than the
// active space's, or folded). Click: unfold it and select its first waiting space; the list scrolls to it.
// None with a single machine (the flat list) or on the rail.
export function waitPills(view, t) {
  if (!view.sectioned) return [];
  return waitingMachines(spaces(), view.folded).map(({ machine, ids }) => {
    const name = machineName(view, machine);
    return h_flex().id(`machine-waiting-${machine ?? "local"}`).flex_initial().min_w(0).h(18).px(6).gap(4).items_center().rounded(9)
      .text_size(11).bg(alpha(t.blocked, "33")).text_color(t.blocked).cursor_pointer().hover((s) => s.bg(alpha(t.blocked, "55")))
      .tooltip(`${ids.length === 1 ? "A space needs" : `${ids.length} spaces need`} you on ${name}`)
      .on_click((_e, cx) => {
        if (view.folded.delete(machine)) localStorage.setItem("machines.folded", JSON.stringify([...view.folded]));
        run("space.select", { id: ids[0] });
        cx.notify();
      })
      .child("●").child(div().min_w(0).truncate().child(name)).child("↓");
  });
}
