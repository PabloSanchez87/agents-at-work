// my-services: the "Services" panel of the `my` layout (top half of the Ports panel). Which services are
// listening on THIS PC, grouped by space (and worktree, which in my-herdr is a space). It does not probe:
// my-tabs/services.js does, always running, and leaves it in shared "my-services" with `visible` and
// `stoppable` already decided for each row.
// Click on ↗ opens the service in the browser; on the port, copies the URL; ■ stops it (with confirmation):
// only the process, or the container. The agent or shell that launched it keeps running (and the agent is
// told); a terminal whose program was that server closes with it.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { spaces, theme, shared, exec, run, hc } from "herdr";

// Same avatar colors as the space list (mods/spaces and my-spaces): copied from Herdr 0.1.20, Apache-2.0.
const MARK = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };
const CONFIRM = 4000;     // ms to confirm "Stop?"
const DEBOUNCE = 400;     // ms during which a second click does not confirm (a double click stops nothing)

// What is shown without asking for "all" (decided by services.js; fallback for older data).
export function visible(r) {
  return r.visible ?? (!!r.docker || !!r.pid);
}

// A row's identity: port and process (or container). Confirmation goes by it, not only by the port: if
// another process takes the port between the two clicks, the new one is not stopped.
export const rowKey = (r) => `${r.port}:${r.docker ? r.id : r.pid}`;

// A command's text fit for a message: only ordinary characters and short (the command line is written by
// whoever launched the process; it must not reach an agent as-is in the user's voice).
export function clean(text, max = 40) {
  const s = String(text ?? "").replace(/[^\w./:@ -]+/g, "").replace(/\s+/g, " ").trim();
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

// The message an agent receives when the user stops one of its services from here.
export function agentNotice(r) {
  const what = clean(summary(r));
  return `[herdr] The user stopped your service on :${Number(r.port)} (${what || "process"}, pid ${Number(r.pid)}) from the Services panel. ` +
    "Don't restart it unless they ask; take it into account in what you're doing.";
}

// Exit code of the stop command when the process no longer owns the port.
export const NOT_OWNER = 3;

// The command to stop a row, or null if it cannot (no valid pid, infrastructure, hidden ports) or if it no
// longer owns that port according to the last probe. On top of that, the command itself checks again right
// before stopping (exits with NOT_OWNER if not): the data on screen may be a while old (minimized window)
// and Windows reuses pids soon.
// Windows: taskkill /T /F (the tree: `npm run dev` leaves its node alive if only the parent is stopped).
export function stopCommand(r, st) {
  if (!r?.stoppable) return null;
  const still = (st?.items ?? []).some((x) => x.stoppable && rowKey(x) === rowKey(r));
  if (!still) return null;
  if (r.docker) return /^[0-9a-f]{6,64}$/i.test(r.id ?? "") ? { cmd: st.docker || "docker", args: ["stop", r.id] } : null;
  if (!Number.isInteger(r.pid) || r.pid <= 1 || !Number.isInteger(r.port) || r.port < 1) return null;
  const pid = String(r.pid), port = String(r.port);
  return st.mode === "windows"
    ? { cmd: "powershell.exe", args: ["-NoProfile", "-NonInteractive", "-Command",
        `$o = @(Get-NetTCPConnection -LocalPort ${port} -State Listen -ErrorAction SilentlyContinue).OwningProcess; ` +
        `if ($o -contains ${pid}) { taskkill.exe /PID ${pid} /T /F; exit $LASTEXITCODE } else { exit ${NOT_OWNER} }`] }
    : { cmd: "sh", args: ["-c", `ss -tlnpH "sport = :$1" | grep -q "pid=$2," && exec kill "$2" || exit ${NOT_OWNER}`, "stop", port, pid] };
}

// A service's URL: localhost if it listens on every address or locally; if it only listens on one specific
// address, that one (on localhost it would not load).
export function urlOf(r) {
  const all = ["0.0.0.0", "::", "*", "127.0.0.1", "::1", "localhost", ""];
  const hosts = r.docker ? [] : (r.hosts ?? []);
  const h = hosts.length && hosts.every((x) => !all.includes(x)) ? hosts[0] : "localhost";
  return `http://${h.includes(":") ? `[${h}]` : h}:${r.port}`;
}

// What is read from a container: its image without registry or version, and the compose service.
export function dockerSummary(r) {
  const img = String(r.image ?? r.name ?? "?").split("/").pop().replace(/:[^:]*$/, "");   // the version, in the tooltip
  return r.service ? `${img} (${r.service})` : img;
}

// What is read from a process: the script or command that matters, not the interpreter's path.
export function summary(r) {
  const cmd = (r.cmd ?? "").trim();
  if (!cmd) return r.name ?? "?";
  // Windows: the program may be quoted and contain spaces ("C:\Program Files\…\node.exe" x).
  const win = /^"?([^"]*?\.exe)"?(?:\s+(.*))?$/i.exec(cmd);
  const [prog0, args] = win ? [win[1], win[2] ?? ""] : [cmd.split(/\s+/)[0], cmd.split(/\s+/).slice(1).join(" ")];
  const base = (x) => x.replace(/\\/g, "/").split("/").pop();
  const prog = base(prog0).replace(/\.exe$/i, "");
  // No options, numbers or bare addresses (the port already shows in its column).
  const rest = args.split(/\s+/).filter((x) => x && !x.startsWith("-") && !/^\d+$/.test(x) && !/^[\d.]+$|^\[?[0-9a-f:]+\]?$/i.test(x)).map(base).slice(0, 2).join(" ");
  return rest ? `${prog} ${rest}` : prog;
}

// Groups: each repo followed by its worktrees (`tree` = { worktree: repo }, published by my-spaces), in the
// order of the space list; those without a space at the end. A worktree is indented under its repo and, if
// the repo has no services, its header shows anyway (empty) so you can read whom it hangs from.
export function group(items, spcs, all, tree = {}) {
  const list = items.filter((r) => all || visible(r));
  const ids = new Set(spcs.map((s) => s.id));
  const isWt = (s) => !!tree[s.id] && ids.has(tree[s.id]) && tree[s.id] !== s.id;
  const order = [];
  for (const s of spcs) {
    if (isWt(s)) continue;
    order.push([s, false]);
    for (const k of spcs) if (isWt(k) && tree[k.id] === s.id) order.push([k, true]);
  }
  const groups = [];
  for (let i = 0; i < order.length; i++) {
    const [s, wt] = order[i];
    const own = list.filter((r) => r.space === s.id);
    // A repo without services shows (empty) if one of its worktrees, which come right after it, has some.
    let childWithServices = false;
    for (let j = i + 1; !wt && j < order.length && order[j][1]; j++) if (list.some((r) => r.space === order[j][0].id)) childWithServices = true;
    if (own.length || childWithServices) groups.push({ space: s, items: own, worktree: wt });
  }
  const loose = list.filter((r) => !r.space || !ids.has(r.space));
  if (loose.length) groups.push({ space: null, items: loose, worktree: false });
  return { groups, hidden: items.length - list.length };
}

export default class Services extends View {
  init(_props, _cx) {
    this.all = false;
    this.copied = null;        // key of the row whose URL was just copied ("Copied" tooltip)
    this.confirming = null;    // key waiting for "Stop?" confirmation
    this.confirmingSince = 0;
    this.stopping = new Set(); // keys already told to stop (until they disappear)
    this.error = null;
  }

  // Two clicks: the first asks for confirmation for CONFIRM ms; the second, if it comes after DEBOUNCE ms,
  // stops. Then, if it belonged to an agent, the agent is told.
  stop(r, cx) {
    const k = rowKey(r);
    if (this.confirming !== k) {
      this.confirming = k;
      this.confirmingSince = Date.now();
      cx.timer.after(CONFIRM, (cx) => { if (this.confirming === k) { this.confirming = null; cx.notify(); } });
      cx.notify();
      return;
    }
    if (Date.now() - this.confirmingSince < DEBOUNCE) return;   // double click: does not confirm
    this.confirming = null;
    const st = shared("my-services");
    const command = stopCommand(r, st);
    if (!command) { this.error = `:${r.port} changed since you clicked; nothing was stopped.`; cx.notify(); return; }
    this.stopping.add(k);
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const res = await exec(command.cmd, command.args);
        if (res.code === NOT_OWNER && !r.docker) this.error = `:${r.port} is no longer pid ${r.pid}'s; nothing was stopped.`;
        else if (res.code !== 0) this.error = `:${r.port}: ${(res.stderr || res.stdout || "couldn't stop it").trim().slice(0, 120)}`;
        else if (r.notifyTo) {
          // Let the agent know (otherwise it may think it crashed and start it again): the terminal's own or
          // the one that launched the server with `hc run --bg`. hc send does not type if the agent is in a
          // dialog (blocked): then the user is told here, it is not forced.
          const sent = await hc(["send", r.notifyTo, agentNotice(r)]);
          if (sent.code !== 0) this.error = `Stopped :${r.port}, but couldn't tell agent ${r.notifyTo} (it may be waiting on a dialog).`;
        }
      } catch (e) { this.error = `:${r.port}: ${String(e?.message ?? e).slice(0, 120)}`; }
      cx.timer.after(6000, (cx) => { this.stopping.delete(k); cx.notify(); });
      cx.notify();
    });
  }

  // Browser: on native Windows with explorer.exe; on Linux/WSL with my-herdr-render (repo scripts).
  open(r, cx) {
    const url = urlOf(r);
    const st = /** @type {any} */ (shared("my-services"));
    const [cmd, args] = st?.mode === "windows" ? ["explorer.exe", [url]] : ["my-herdr-render", ["open", url]];
    cx.spawn(async (cx) => {
      try {
        const res = await exec(cmd, args);
        // explorer.exe returns 1 even when it opens fine: it only counts as a failure outside Windows.
        if (res.code !== 0 && st?.mode !== "windows") { this.error = `Couldn't open ${url}: ${(res.stderr || "").trim().slice(0, 100)}`; cx.notify(); }
      } catch (e) { this.error = `Couldn't open ${url}: ${String(e?.message ?? e).slice(0, 100)}`; cx.notify(); }
    });
  }

  row(r, t, indent = 0) {
    const k = rowKey(r), url = urlOf(r), id = k.replace(/[^\w]/g, "-");
    const who = r.docker ? (r.project ? `compose ${r.project}` : "docker run")
      : r.terminal ? (r.agent ? `agent ${r.terminalName ?? r.terminal}` : (r.terminalName ?? r.terminal)) : r.via === "folder" ? "by folder" : "";
    const what = r.docker ? dockerSummary(r) : summary(r);
    const hint = r.docker ? `container ${r.name} · ${r.image}` : (r.cmd ?? r.name ?? "");
    const confirming = this.confirming === k;
    return h_flex().id(`srv-${id}`).h(28).pl(8 + indent).pr(8).gap(8).items_center().rounded(6).hover((s) => s.bg(t.hover))
      .child(div().id(`srv-copy-${id}`).flex_none().min_w(52).font_family("JetBrains Mono").text_size(12.5).font_semibold()
        .text_color(t.accent).cursor_pointer().tooltip(this.copied === k ? "Copied" : `Copy ${url}`)
        .on_click((_e, cx) => {
          cx.write_to_clipboard(url);
          this.copied = k;
          cx.timer.after(1500, (cx) => { if (this.copied === k) { this.copied = null; cx.notify(); } });
          cx.notify();
        })
        .child(`:${r.port}`))
      .when(Boolean(r.docker), (el) => el.child(div().flex_none().px(4).rounded(3).border_1().border_color(t.border)
        .text_size(10).text_color(t.ansi4).child("docker")))
      .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(t.foreground).tooltip(hint).child(what))
      .when(Boolean(who), (el) => el.child(div().flex_none().text_size(11).text_color(t.dim).child(who)))
      // ■ only where it can be stopped: no processes without a pid, infrastructure (herdr-core, claude) or hidden.
      .when(!!r.stoppable && this.stopping.has(k), (el) => el.child(div().flex_none().text_size(11).text_color(t.dim).child("stopping…")))
      .when(!!r.stoppable && !this.stopping.has(k), (el) => el.child(
        div().id(`srv-stop-${id}`).flex_none().px(5).rounded(4).text_size(confirming ? 11 : 12).cursor_pointer()
          .text_color(confirming ? t.blocked : t.muted)
          .when(confirming, (x) => x.bg(t.raised).font_semibold())
          .hover((s) => s.bg(t.raised).text_color(t.blocked))
          .tooltip(confirming ? `Click again to stop ${what}` : r.docker ? `Stop container ${r.name} (docker stop)`
            : `Stop this process (pid ${r.pid}). An agent or shell that started it keeps running${r.notifyTo ? ` (agent ${r.notifyTo} is told)` : ""}; a terminal that only ran this server closes`)
          .on_click((_e, cx) => { cx.stop_propagation(); this.stop(r, cx); })
          .child(confirming ? "Stop?" : "■")))
      .child(div().id(`srv-open-${id}`).flex_none().px(5).rounded(4).text_size(12).text_color(t.muted).cursor_pointer()
        .hover((s) => s.bg(t.raised).text_color(t.foreground)).tooltip(`Open ${url}`)
        .on_click((_e, cx) => { cx.stop_propagation(); this.open(r, cx); }).child("↗"));
  }

  header(s, t, worktree = false) {
    if (!s) return h_flex().h(26).px(8).gap(8).items_center().text_size(11.5).text_color(t.dim).child("Not in a space");
    const colors = shared("space.colors") ?? {};
    const c = colors[s.id] ?? "ansi6";
    const fill = c.startsWith("#") ? c : (MARK[c] ?? t[c]);
    return h_flex().id(`srv-space-${s.id}`).h(26).px(8).gap(8).items_center().rounded(6).cursor_pointer()
      .hover((x) => x.bg(t.hover)).tooltip("Go to this space")
      .on_click(() => run("space.select", { id: s.id }))
      .when(worktree, (el) => el.pl(22).child(svg("mods/workspace-chrome/branch.svg").size(12).flex_none().text_color(t.dim)))
      .child(div().size(8).rounded(4).flex_none().bg(fill))
      .child(div().flex_initial().min_w(0).truncate().text_size(12.5).font_semibold().text_color(t.foreground).child(s.name))
      .when(Boolean(s.branch) && !(worktree && s.branch.toLowerCase() === s.name.toLowerCase()),
        (el) => el.child(div().flex_initial().min_w(0).truncate().text_size(11).text_color(fill).child(s.branch)))
      .when(worktree, (el) => el.child(div().flex_none().text_size(11).text_color(t.dim).child("worktree")));
  }

  render() {
    const t = theme();
    const st = /** @type {any} */ (shared("my-services"));
    const { groups, hidden } = group(st?.items ?? [], spaces(), this.all, shared("my-spaces.tree") ?? {});
    const body = !st
      ? [div().p(12).text_size(12).text_color(t.dim).child("Looking…")]
      : st.error && !st.items?.length
        ? [div().p(12).text_size(12).text_color(t.blocked).child(st.error)]
        : !groups.length
          ? [v_flex().p(12).gap(6).text_size(12).text_color(t.dim)
              .child(div().text_color(t.muted).child("Nothing listening on this computer"))
              .child(div().child("Servers you or your agents start show up here, grouped by space."))]
          : groups.flatMap((g) => [this.header(g.space, t, g.worktree), ...g.items.map((r) => this.row(r, t, g.worktree ? 22 : 0))]);
    // A card like Ports' (and Files', Changes'): rounded, with a border and a 42 px header.
    return v_flex().size_full().min_h(0).bg(t.background).rounded(10).overflow_hidden().border_1().border_color(t.border).text_size(13)
      .child(h_flex().h(42).flex_none().px(12).items_center().justify_between().border_b_1().border_color(t.border)
        .child(h_flex().gap(6).items_center().text_size(13).font_semibold().text_color(t.foreground)
          .child("Services").child(div().text_size(11.5).font_normal().text_color(t.dim).child("this computer")))
        .when(hidden > 0 || this.all, (el) => el.child(div().id("srv-all").px(6).rounded(4).text_size(11).text_color(t.dim)
          .cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground))
          .tooltip("System processes and high ports (editors, MCP servers…). They can't be stopped from here.")
          .on_click((_e, cx) => { this.all = !this.all; cx.notify(); })
          .child(this.all ? "Hide system" : `${hidden} hidden`))))
      .when(Boolean(st?.error && st?.items?.length), (el) => el.child(div().px(12).py(4).text_size(11).text_color(t.blocked).child(st.error)))
      .when(Boolean(this.error), (el) => el.child(div().id("srv-error").px(12).py(4).text_size(11).text_color(t.blocked).cursor_pointer()
        .tooltip("Click to dismiss").on_click((_e, cx) => { this.error = null; cx.notify(); }).child(this.error)))
      .child(v_flex().flex_1().min_h(0).px(6).py(6).gap(1).overflow_y_scrollbar().children(body));
  }
}
