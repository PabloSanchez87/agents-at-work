// Module of my-tabs (not a separate mod), like blocked-watch.js: it has to run always, and only the code of
// a visible mod runs. The tab bar is always in the "my" layout.
//
// Services of THIS PC: which ports are listening and which space they belong to. Each round asks the system
// what is listening and which process opened it; it walks up the parent processes to the herdr terminal that
// launched it (agent or shell) and takes its space from there. If the process was orphaned (launched with
// nohup, &, setsid), it is assigned by its folder: the space whose folder contains it (the longest wins).
// Publishes the result in shared "my-services" for the Services panel (mod my-services) and the ports chip
// of my-spaces. Each item carries `visible` (what is shown without asking for "all") and `stoppable` (whether
// ■ can stop it): both mods use those fields, so the criterion lives only here.
//
// Linux/WSL: ss + ps + /proc every 5 s. Native Windows: PowerShell (Get-NetTCPConnection + Win32_Process)
// every 30 s, without the process folder (no folder fallback). Containers: `docker ps` (or docker.exe) every
// 30 s on its own, assigned by the folder of their docker-compose.
// With the window hidden or minimized nothing is probed.
import { exec, terminals, spaces, panes, setShared, window as appWindow } from "herdr";

export const TICK = 5000;                  // how often to check (Linux); Windows and Docker, every N ticks
export const EVERY = { windows: 6, docker: 6 };   // 30 s
export const DOCKER_TIMEOUT = 4000;
// From here on they are usually ports chosen by the system (editor helpers, MCP, debuggers).
export const HIGH = 32768;
// Processes that listen on their own and are not "your services" (nor offered to stop: killing herdr-core
// closes every terminal; killing claude kills an agent).
export const NOISE = new Set(["claude", "herdr-app", "hc", "herdr-core", "code", "code-server", "node_modules"]);   // lowercase
// Processes Docker publishes its containers' ports with (Docker Desktop, rootless): their row is the same
// port as the container, and stopping it would kill Docker as a whole.
export const DOCKER_INFRA = new Set(["com.docker.backend", "com.docker.vpnkit", "vpnkit", "wslrelay", "docker-proxy", "rootlesskit", "dockerd"]);
const MAX_RANGE = 64;                      // ports expanded from a range published by Docker

// The Linux probe. `@NOSS` only as the first line; commands and folders go without newlines or tabs (tr) so
// they do not sneak in as rows of the process table. The folder goes through $(…), which already strips
// readlink's trailing newline (a tr on the output would leave it as a space).
export const LINUX_PROBE = String.raw`command -v ss >/dev/null 2>&1 || { echo @NOSS; exit 0; }
echo "@DISTRO	$WSL_DISTRO_NAME"
S=$(ss -tlnpH 2>/dev/null); echo @SS; printf '%s\n' "$S"; echo @PS; ps -A -o pid= -o ppid=
for p in $(printf '%s\n' "$S" | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u); do
  d=$(readlink /proc/$p/cwd 2>/dev/null); printf '@P\t%s\t%s\t' "$p" "$(printf '%s' "$d" | tr '\n\t' '  ')"; tr '\0\n\t' '   ' < /proc/$p/cmdline 2>/dev/null | cut -c1-200; echo
done`;

// PowerShell 5.1 writes in the OEM code page: UTF-8 is forced so accented characters arrive intact.
// CreationDate: so as not to latch onto a dead parent whose pid Windows reused.
export const WINDOWS_PROBE = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " +
  "$c = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess; " +
  "$p = Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine,SessionId,@{n='Start';e={$_.CreationDate.ToFileTimeUtc()}}; " +
  "@{ c = @($c); p = @($p) } | ConvertTo-Json -Depth 3 -Compress";

export const DOCKER_FORMAT = '{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Label "com.docker.compose.project"}}\t' +
  '{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}';

// Of several pids on one port (nginx, gunicorn, uvicorn --workers): the one that is the ancestor of the
// others, the master. Stopping a worker is useless: the master relaunches it.
export function master(pids, parents) {
  const set = new Set(pids);
  const hasAncestor = (p) => { for (let q = parents.get(p), i = 0; q && i < 64; q = parents.get(q), i++) if (set.has(q)) return true; return false; };
  return pids.find((p) => !hasAncestor(p)) ?? pids[0] ?? null;
}

// LINUX_PROBE output → { ports: [{port, pid, pids, name, hosts}], parents, cwd, cmd, distro } or null (@NOSS).
// One item per port and process: two different processes on the same port (IPv4 and IPv6) are two rows.
export function readLinux(text) {
  if (!text) return null;
  const lines = text.split("\n");
  if ((lines.find((l) => l.trim()) ?? "").trim() === "@NOSS") return null;
  const raw = [], parents = new Map(), cwd = new Map(), cmd = new Map();
  let section = null, distro = null;
  for (const line of lines) {
    if (line === "@SS" || line === "@PS") { section = line; continue; }
    if (line.startsWith("@DISTRO\t")) { distro = line.slice(8).trim() || null; continue; }
    if (line.startsWith("@P\t")) {
      const [, pid, dir, ...rest] = line.split("\t");
      if (dir) cwd.set(Number(pid), dir);
      cmd.set(Number(pid), rest.join(" ").trim());
      continue;
    }
    if (section === "@SS" && line.trim()) {
      const f = line.trim().split(/\s+/);
      const m = /^(.*):(\d+)$/.exec(f[3] ?? "");
      if (!m) continue;
      const host = m[1].replace(/^\[|\]$/g, "").replace(/%.*$/, "");
      const procs = [...f.slice(5).join(" ").matchAll(/\("([^"]*)",pid=(\d+)/g)].map((x) => ({ name: x[1], pid: Number(x[2]) }));
      raw.push({ port: Number(m[2]), host, procs });
    } else if (section === "@PS" && line.trim()) {
      const [pid, ppid] = line.trim().split(/\s+/).map(Number);
      if (pid) parents.set(pid, ppid);
    }
  }
  const ports = new Map();
  for (const { port, host, procs } of raw) {
    const pids = procs.map((x) => x.pid);
    const pid = master(pids, parents);
    const name = procs.find((x) => x.pid === pid)?.name ?? null;
    const key = `${port}:${pid ?? "-"}`;
    const p = ports.get(key) ?? { port, pid, pids: [], name, hosts: [] };
    for (const x of pids) if (!p.pids.includes(x)) p.pids.push(x);
    if (!p.hosts.includes(host)) p.hosts.push(host);
    ports.set(key, p);
  }
  return { ports: [...ports.values()], parents, cwd, cmd, distro };
}

// WINDOWS_PROBE JSON → the same as readLinux (without folders; with each process's start time).
export function readWindows(text) {
  let d;
  try { d = JSON.parse(text); } catch { return null; }
  if (!d || typeof d !== "object") return null;
  const list = (x) => (Array.isArray(x) ? x : x ? [x] : []);
  const ports = new Map(), parents = new Map(), cmd = new Map(), names = new Map(), start = new Map(), session = new Map();
  for (const p of list(d.p)) {
    parents.set(p.ProcessId, p.ParentProcessId);
    names.set(p.ProcessId, String(p.Name ?? "").replace(/\.exe$/i, ""));
    if (p.CommandLine) cmd.set(p.ProcessId, String(p.CommandLine).replace(/[\r\n\t]+/g, " ").slice(0, 200));
    if (p.Start != null) start.set(p.ProcessId, Number(p.Start));
    if (p.SessionId != null) session.set(p.ProcessId, Number(p.SessionId));
  }
  for (const c of list(d.c)) {
    const port = Number(c.LocalPort), pid = Number(c.OwningProcess) > 0 ? Number(c.OwningProcess) : null;
    if (!port) continue;
    const key = `${port}:${pid ?? "-"}`;
    const p = ports.get(key) ?? { port, pid, pids: pid ? [pid] : [], name: pid ? names.get(pid) ?? null : null, hosts: [] };
    if (!p.hosts.includes(c.LocalAddress)) p.hosts.push(c.LocalAddress);
    ports.set(key, p);
  }
  return { ports: [...ports.values()], parents, cwd: new Map(), cmd, start, session, distro: null };
}

// `docker ps --format DOCKER_FORMAT` → one item per published (TCP) port of each container.
// Labels are asked one by one (a folder with a comma is not cut) and ranges are expanded.
export function readDocker(text) {
  const out = [];
  for (const line of String(text ?? "").split("\n")) {
    const [id, name, image, ports, project, service, folder] = line.replace(/\r$/, "").split("\t");
    if (!id || !/^[0-9a-f]{6,64}$/i.test(id)) continue;
    const published = new Set();
    for (const m of String(ports ?? "").matchAll(/:(\d+)(?:-(\d+))?->[\d-]+\/(tcp|udp)/g)) {
      if (m[3] !== "tcp") continue;
      const a = Number(m[1]), b = m[2] ? Math.min(Number(m[2]), a + MAX_RANGE - 1) : a;
      for (let p = a; p <= b; p++) published.add(p);
    }
    for (const port of [...published].sort((x, y) => x - y)) out.push({
      port, pid: null, pids: [], name: name || null, hosts: [], docker: true, id, image: image || null,
      service: service || null, project: project || null, folder: folder || null,
    });
  }
  return out;
}

// A folder comparable with the spaces' ones: forward slashes and no trailing one. From WSL, Windows ones
// (C:\x) become /mnt/c/x and those of THIS distro seen from Windows (\\wsl.localhost\<distro>\x) become /x;
// those of another distro are not from here (null). On Windows, lowercase.
export function localPath(p, mode, distro = null) {
  if (!p) return null;
  let r = String(p);
  if (mode !== "windows") {
    const wsl = /^\\\\wsl(?:\.localhost|\$)\\([^\\]+)(\\.*)?$/i.exec(r);
    if (wsl) {
      if (distro && wsl[1].toLowerCase() !== distro.toLowerCase()) return null;
      r = wsl[2] ?? "/";
    } else {
      const win = /^([A-Za-z]):[\\/](.*)$/.exec(r);
      if (win) r = `/mnt/${win[1].toLowerCase()}/${win[2]}`;
    }
  }
  r = r.replace(/\\/g, "/").replace(/\/+$/, "") || "/";
  return mode === "windows" ? r.toLowerCase() : r;
}

const under = (dir, root) => !!dir && !!root && (dir === root || dir.startsWith(root.endsWith("/") ? root : root + "/"));

// Folders too general to assign by: the root, the home folder and what is above it (/home, /mnt/c,
// C:/Users…). A pane with `cd ~` does not claim everything in the home folder.
export function generalRoot(d) {
  const r = String(d ?? "").replace(/\/+$/, "").toLowerCase();
  if (!r || r === "/") return true;
  if (/^\/(home|root)(\/[^/]+)?$/.test(r) || r === "/root") return true;
  if (/^\/mnt\/[a-z](\/users(\/[^/]+)?)?$/.test(r)) return true;
  if (/^[a-z]:(\/users(\/[^/]+)?)?$/.test(r)) return true;
  return r.split("/").filter(Boolean).length < 2;
}

// What is shown without asking for "all". On Linux, ss only gives the pid of your processes and that already
// filters; on Windows the owner always comes, so pid 4 (System) and session 0 (services) are also out.
const nameOf = (r) => String(r.name ?? "").toLowerCase();
const visibleOf = (r) => !!r.docker || (!!r.pid && r.pid !== 4 && r.session !== 0 && r.port < HIGH
  && !NOISE.has(nameOf(r)) && !DOCKER_INFRA.has(nameOf(r)));

// Each port with its owner: { port, pid, pids, name, cmd, cwd, hosts, space, terminal, terminalName, agent,
// notifyTo, via, visible, stoppable } where `via` is "process" (walking up the parents to a terminal),
// "folder" (fallback) or "compose" (container by the folder of its compose).
export function assign(probe, { terms, spcs, pns }, docker = [], mode = "linux") {
  const byPid = new Map();   // this map and probe's process parents: from herdr-ports' mods/ports (Apache-2.0), adapted
  for (const t of terms) {
    if (String(t.address).includes("/") || t.state !== "live") continue;   // this PC only
    if (t.pid) byPid.set(t.pid, t);
    if (t.foreground?.pid) byPid.set(t.foreground.pid, t);
  }
  const spaceOfTab = new Map();
  for (const s of spcs) for (const tab of s.tabs ?? []) spaceOfTab.set(tab.id, s.id);
  const spaceOfTerm = new Map();
  for (const p of pns) if (p.terminal && spaceOfTab.has(p.tab)) spaceOfTerm.set(p.terminal, spaceOfTab.get(p.tab));
  // A terminal's space: its label, the pane it is shown in or, if it has none (an `hc run --bg` that an agent
  // launched for its server), its parent terminal's.
  const byAddress = new Map(terms.map((t) => [t.address, t]));
  // Whom to notify if it is stopped: the terminal itself if it is an agent or, if not (an `hc run --bg` with
  // the server), the first agent walking up its parents. Only program.agent (see below).
  const agentOf = (t) => {
    for (let x = t, i = 0; x && i < 8; x = byAddress.get(x.parent), i++) if (x.program?.agent === true) return x.address;
    return null;
  };
  const spaceOf = (t) => {
    for (let x = t, i = 0; x && i < 8; x = byAddress.get(x.parent), i++) {
      const s = x.labels?.["herdr.space"] ?? spaceOfTerm.get(x.address);
      if (s) return s;
    }
    return null;
  };
  // Folders of each space (its own and its panes') for the fallback, without the general ones.
  const roots = [];
  for (const s of spcs) {
    if (s.machine) continue;
    const tabs = new Set((s.tabs ?? []).map((x) => x.id));
    for (const d of new Set([s.folder, ...pns.filter((p) => tabs.has(p.tab)).map((p) => p.cwd)])) {
      const r = d ? localPath(d, mode) : null;
      if (r && !generalRoot(r)) roots.push([r, s.id]);
    }
  }
  const byFolder = (dir) => roots.filter(([d]) => under(dir, d)).sort((a, b) => b[0].length - a[0].length)[0]?.[1] ?? null;
  const start = probe.start ?? new Map();
  const containers = docker.map((d) => {
    const space = byFolder(localPath(d.folder, mode, probe.distro));
    return { ...d, cmd: null, cwd: d.folder, space, terminal: null, terminalName: null, agent: false, notifyTo: null, via: space ? "compose" : null };
  });
  // A container's port seen by ss/PowerShell without a process of yours is the same one: drop it. If there is
  // a process of yours with that number (another address, or Windows and WSL at once), it stays.
  const fromDocker = new Set(docker.map((d) => d.port));
  const isInfra = (p) => DOCKER_INFRA.has(String(p.name ?? "").toLowerCase());
  const sessions = probe.session ?? new Map();
  const own = probe.ports.filter((p) => !fromDocker.has(p.port) || (p.pid && !isInfra(p))).map((p) => {
    const r = { ...p, cmd: probe.cmd.get(p.pid) ?? null, cwd: probe.cwd.get(p.pid) ?? null, session: sessions.get(p.pid) ?? null,
      space: null, terminal: null, terminalName: null, agent: false, notifyTo: null, via: null };
    for (let q = p.pid, prev = null, i = 0; q && q > 1 && i < 64; prev = q, q = probe.parents.get(q), i++) {
      // Windows reuses pids: a "parent" that started after its child is another process.
      if (prev && start.has(q) && start.has(prev) && start.get(q) > start.get(prev)) break;
      const t = byPid.get(q);
      if (!t) continue;
      r.terminal = t.address;
      r.terminalName = t.name ?? null;
      // Only program.agent (herdr's program table): `t.agent` carries the program hc thinks it sees
      // ("python3") and would take a shell for an agent, which would receive the notice as an order.
      r.agent = t.program?.agent === true;
      r.notifyTo = agentOf(t);
      r.space = spaceOf(t);
      r.via = "process";
      break;
    }
    if (!r.space && r.cwd) {
      r.space = byFolder(localPath(r.cwd, mode));
      if (r.space) r.via = "folder";
    }
    return r;
  });
  return own.concat(containers).map((r) => {
    const visible = visibleOf(r);
    const stoppable = visible && (r.docker ? /^[0-9a-f]{6,64}$/i.test(r.id ?? "") : Number.isInteger(r.pid) && r.pid > 1);
    return { ...r, visible, stoppable };
  }).sort((a, b) => a.port - b.port || String(a.pid).localeCompare(String(b.pid)));
}

// Is PowerShell tried this round? Only on Windows and if `sh` has never worked: in the Windows app in WSL
// mode, a single sh failure must not switch the panel to the Windows ports.
export function tryPowershell(mode, platform) {
  return platform === "windows" && mode !== "linux";
}

// Starts the probing (my-tabs calls it in init). Publishes shared "my-services" (only when it changed):
// { at, mode: "linux"|"windows"|null, items, error, docker }.
export function watchServices(view, cx) {
  let mode = null, busy = false, last = null, tick = 0;
  let probe = null, error = null;
  // Docker goes apart and slower: it does not delay the ports and, without Docker, it retries less and less.
  let dockerCmd = null, containers = [], dockerBusy = false, dockerWait = 0, dockerFailures = 0;

  const publish = () => {
    let items = [];
    try {
      items = probe ? assign(probe, { terms: terminals(), spcs: spaces(), pns: panes() }, containers, mode) : [];
    } catch (e) {
      error = `services: ${String(e?.message ?? e).slice(0, 160)}`;
    }
    // shared is written to disk and repaints every mod: only when something changes.
    const fresh = JSON.stringify({ mode, items, error, dockerCmd });
    if (fresh !== last) { last = fresh; setShared("my-services", { at: Date.now(), mode, items, error, docker: dockerCmd }); }
  };

  const dockerRound = (cx) => {
    if (dockerBusy || dockerWait-- > 0) return;
    dockerBusy = true;
    cx.spawn(async () => {
      try {
        let ok = false;
        for (const cmd of dockerCmd ? [dockerCmd] : ["docker", "docker.exe"]) {
          try {
            const r = await exec(cmd, ["ps", "--format", DOCKER_FORMAT], { timeout: DOCKER_TIMEOUT });
            if (r.code === 0) { containers = readDocker(r.stdout); dockerCmd = cmd; ok = true; break; }
          } catch {}
        }
        if (ok) dockerFailures = 0;
        else {
          dockerFailures++;
          if (dockerFailures > 1) { containers = []; dockerCmd = null; }   // the first failure may be a busy Docker: kept
          dockerWait = Math.min(2 ** dockerFailures, 10);   // ×30 s: 1, 2, 4… up to 5 min
        }
        publish();
      } finally {
        dockerBusy = false;
      }
    });
  };

  const round = (cx) => {
    if (busy) return;
    busy = true;
    cx.spawn(async () => {
      try {
        let fresh = null;
        error = null;
        if (mode !== "windows") {
          try {   // on native Windows there may be no sh in the PATH: then, PowerShell
            const r = await exec("sh", ["-c", LINUX_PROBE]);
            fresh = r.code === 0 ? readLinux(r.stdout) : null;
            if (fresh) mode = "linux";
          } catch {}
        }
        if (!fresh && mode === "linux") {
          error = "Couldn't read this computer's ports this round (sh/ss failed); showing the last list.";
          fresh = probe;   // the previous list is kept
        } else if (!fresh && tryPowershell(mode, appWindow()?.platform)) {
          const r = await exec("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", WINDOWS_PROBE]);
          fresh = r.code === 0 ? readWindows(r.stdout) : null;
          if (fresh) mode = "windows";
          else error = (r.stderr || "PowerShell didn't answer").slice(0, 200);
        }
        if (!fresh && !error) error = "Can't find ss (Linux) or PowerShell (Windows) to list ports.";
        probe = fresh;
      } catch (e) {
        error = String(e?.message ?? e).slice(0, 200);
      } finally {
        try { publish(); } finally { busy = false; }
      }
    });
  };

  let hidden = false;
  const step = (cx) => {
    if (appWindow()?.visible === false) { hidden = true; return; }   // window hidden or minimized: nobody looks
    if (hidden) { hidden = false; tick = 0; }   // on return, everything this round (no data from before minimizing)
    const t = tick++;
    if (mode !== "windows" || t % EVERY.windows === 0) round(cx);
    if (t % EVERY.docker === 0) dockerRound(cx);
  };
  step(cx);
  cx.timer.every(TICK, step);
}
