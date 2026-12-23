// Machine resources in the my-tabs bar (CPU, RAM and disk) and notices when they run out.
// Module of my-tabs, like plan.js and services.js: the bar is always visible.
// - Linux/WSL (also the Windows app in WSL mode, where exec goes to the distro): that machine's, which on
//   WSL are the virtual machine's (/proc/stat, /proc/meminfo, df of the home folder). Every 5 s.
// - Native Windows: the PC's, through PowerShell (Win32_Processor, Win32_OperatingSystem, the system
//   disk). Every 15 s: it is more expensive to ask.
// With the window hidden or minimized nothing is asked. The data stays in the view (not in shared: no need to
// write it to disk every 5 s). It never breaks the bar.
import { appHome, exec, notify, playSound, window as appWindow } from "herdr";
import { tryName } from "./try-window.js";
import { mayPlay } from "./blocked-watch.js";

export const TICK = 5000;
export const WINDOWS_EVERY = 3;          // on Windows, one round out of 3 (15 s)
export const WARN = 90;                  // % from which a notice goes out (RAM, disk)
export const REARM = 85;                 // the notice can go out again once it drops below this
export const IN_A_ROW = 2;               // rounds in a row above before notifying (a spike does not notify)

// Git Bash on native Windows also has a /proc (Cygwin's, without MemAvailable: RAM would read 100 %): it
// exits 3 there, so the Windows probe answers instead.
export const LINUX_PROBE = 'case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) exit 3;; esac; head -1 /proc/stat; grep -E "^(MemTotal|MemAvailable):" /proc/meminfo; df -Pk "$HOME" | tail -1';
export const WINDOWS_PROBE = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " +
  "$c = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average; " +
  "$o = Get-CimInstance Win32_OperatingSystem; " +
  "$d = Get-CimInstance Win32_LogicalDisk -Filter (\"DeviceID='\" + $env:SystemDrive + \"'\"); " +
  "@{ cpu = $c; mem_total_kb = $o.TotalVisibleMemorySize; mem_free_kb = $o.FreePhysicalMemory; " +
  "disk = $env:SystemDrive; disk_total = $d.Size; disk_free = $d.FreeSpace } | ConvertTo-Json -Compress";

const pct = (used, total) => (total > 0 ? Math.max(0, Math.min(100, (100 * used) / total)) : null);

// LINUX_PROBE output → { cpu, ram, disk, cpuCount } with `previous` = cpuCount of the previous round
// (the CPU % comes from the difference between two reads of /proc/stat). Sizes in bytes.
export function readLinux(text, previous = null) {
  const l = String(text ?? "").split("\n");
  const cpuL = l.find((x) => x.startsWith("cpu "));
  let cpu = null, cpuCount = null;
  if (cpuL) {
    const n = cpuL.trim().split(/\s+/).slice(1).map(Number);
    const idle = (n[3] ?? 0) + (n[4] ?? 0);                    // idle + iowait
    const total = n.reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0);
    cpuCount = { total, idle };
    if (previous && total > previous.total) cpu = pct(total - previous.total - (idle - previous.idle), total - previous.total);
  }
  const kb = (k) => Number((l.find((x) => x.startsWith(k + ":")) ?? "").replace(/\D+/g, " ").trim().split(" ")[0]) || 0;
  const mt = kb("MemTotal"), ma = kb("MemAvailable");
  const ram = mt ? { used: (mt - ma) * 1024, total: mt * 1024, pct: pct(mt - ma, mt) } : null;
  const dfL = l.filter((x) => /^\S+\s+\d+\s+\d+\s+\d+/.test(x)).pop();
  let disk = null;
  if (dfL) {
    const f = dfL.trim().split(/\s+/);
    const total = Number(f[1]) * 1024, used = Number(f[2]) * 1024, free = Number(f[3]) * 1024;
    disk = { used, total, pct: pct(used, used + free), where: f.slice(5).join(" ") || "~" };
  }
  return { cpu, ram, disk, cpuCount };
}

// WINDOWS_PROBE JSON → { cpu, ram, disk }.
export function readWindows(text) {
  let d;
  try { d = JSON.parse(text); } catch { return null; }
  if (!d || typeof d !== "object") return null;
  const mt = Number(d.mem_total_kb) || 0, mf = Number(d.mem_free_kb) || 0;
  const dt = Number(d.disk_total) || 0, df = Number(d.disk_free) || 0;
  return {
    cpu: d.cpu == null ? null : Math.max(0, Math.min(100, Number(d.cpu))),
    ram: mt ? { used: (mt - mf) * 1024, total: mt * 1024, pct: pct(mt - mf, mt) } : null,
    disk: dt ? { used: dt - df, total: dt, pct: pct(dt - df, dt), where: d.disk || "C:" } : null,
    cpuCount: null,
  };
}

// Notices with hysteresis: { ram, disk } → each { inARow, warned }. Returns this round's notices.
// One goes out when the % is above WARN for IN_A_ROW rounds; it does not go out again until it drops below REARM.
export function notices(state, data) {
  const out = [];
  for (const k of ["ram", "disk"]) {
    const e = (state[k] ??= { inARow: 0, warned: false });
    const p = data?.[k]?.pct;
    if (p == null) continue;
    if (p >= WARN) {
      e.inARow++;
      if (!e.warned && e.inARow >= IN_A_ROW) { e.warned = true; out.push(notice(k, data[k])); }
    } else {
      e.inARow = 0;
      if (p < REARM) e.warned = false;
    }
  }
  return out;
}

export const gb = (b) => (b >= 10 * 2 ** 30 ? `${Math.round(b / 2 ** 30)} GB` : `${(b / 2 ** 30).toFixed(1)} GB`);

function notice(k, d) {
  const p = Math.round(d.pct);
  return k === "ram"
    ? { title: `Memory at ${p}%`, body: `${gb(d.used)} of ${gb(d.total)} in use. Agents and services may slow down or be killed.`, level: /** @type {const} */ ("warning") }
    : { title: `Disk at ${p}%`, body: `Only ${gb(d.total - d.used)} free on ${d.where}. Builds and agents can fail when it fills up.`, level: /** @type {const} */ ("warning") };
}

export function watchResources(view, cx) {
  view.resources = null;
  let mode = null, previous = null, tick = 0, busy = false;
  const state = {};
  const round = (cx) => {
    if (busy) return;
    busy = true;
    cx.spawn(async (cx) => {
      try {
        let d = null;
        if (mode !== "windows") {
          try {
            const r = await exec("sh", ["-c", LINUX_PROBE]);
            if (r.code === 0 && r.stdout.includes("cpu ")) {
              d = readLinux(r.stdout, previous);
              previous = d.cpuCount;
              mode = "linux";
            }
          } catch {}
        }
        if (!d && mode !== "linux" && appWindow()?.platform === "windows") {
          const r = await exec("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", WINDOWS_PROBE], { timeout: 20000 });
          d = r.code === 0 ? readWindows(r.stdout) : null;
          if (d) mode = "windows";
        }
        if (d) {
          for (const n of notices(state, d)) if (!tryName(appHome())) { if (mayPlay("notice")) playSound("blocked"); notify(n); }   // quiet in a my-try window; sound per my-spaces' sound mode
          const before = JSON.stringify(summary(view.resources));
          view.resources = { ...d, mode };
          if (JSON.stringify(summary(view.resources)) !== before) cx.notify();
        }
      } catch (e) {
        console.error(`my-tabs: resources: ${e?.message ?? e}`);
      } finally {
        busy = false;
      }
    });
  };
  const step = (cx) => {
    if (appWindow()?.visible === false) return;
    const t = tick++;
    if (mode !== "windows" || t % WINDOWS_EVERY === 0) round(cx);
  };
  step(cx);
  cx.timer.every(TICK, step);
}

// What is drawn (rounded): it only repaints if it changes.
const summary = (r) => r && [r.cpu, r.ram?.pct, r.disk?.pct].map((x) => (x == null ? null : Math.round(x)));

/** The System box of the bottom bar (see providers.js): one column each for CPU, RAM and disk, or null if there is
 *  no data yet. */
export function systemBox(view) {
  const r = view.resources;
  if (!r) return null;
  const where = r.mode === "windows" ? "this PC" : "WSL/Linux";
  const tips = {
    CPU: `CPU of ${where}`,
    RAM: r.ram ? `RAM of ${where}: ${gb(r.ram.used)} of ${gb(r.ram.total)}` : "",
    Disk: r.disk ? `Disk ${r.disk.where}: ${gb(r.disk.total - r.disk.used)} free of ${gb(r.disk.total)}` : "",
  };
  const columns = [["res-cpu", "CPU", r.cpu], ["res-ram", "RAM", r.ram?.pct], ["res-disk", "Disk", r.disk?.pct]]
    .filter(([, , p]) => p != null)
    .map(([id, txt, p]) => ({ id, label: null, stale: false, tooltip: tips[txt], rows: [{ id: `${id}-row`, txt, pct: Math.round(p) }] }));
  return columns.length ? { id: "system", kind: "system", title: null, icon: null, columns } : null;
}
