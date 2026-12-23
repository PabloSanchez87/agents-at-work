"""hc helpers shared by the hooks and scripts/my_name.py: hc's JSON, machine names, which programs are agents."""
import json, os, re, subprocess

AGENTS = {"claude-code", "claude", "codex", "gemini", "opencode", "antigravity", "agy"}


def base(x):
    b = os.path.basename(x.replace("\\", "/")).lower()
    return b[:-4] if b.endswith(".exe") else b   # not removesuffix: Python 3.8 has none


def hc_json(*args):
    """`hc <args> --json` parsed, or None (no hc, no server, bad output)."""
    try:
        r = subprocess.run(["hc", *args, "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=5, stdin=subprocess.DEVNULL)   # utf-8: Windows paths in the JSON
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def machine_name(m, hc=None):
    """The hc machine name of m when m is the host or ssh target of a linked machine (the `from` of an <hc> tag
    carries the host), else m. hc: the hc_json to use (tests and remote_gate pass their own)."""
    d = (hc or hc_json)("machine", "ls")
    for x in (d or {}).get("machines", []) if isinstance(d, dict) else []:
        if not isinstance(x, dict) or not isinstance(x.get("name"), str) or not x["name"].strip():
            continue
        if m.lower() in {v.strip().lower() for v in (x.get("host"), x.get("target")) if isinstance(v, str)}:
            return x["name"].strip()
    return m


def is_agent(program):
    return isinstance(program, str) and base(program) in AGENTS


def live_agent(x):
    """Is x (an entry of `hc ls --json`) a live terminal running a known coding agent? None or no state: False.
    One rule for remote_gate.py, secrets_guard.py and peer_excluded."""
    return isinstance(x, dict) and x.get("state") == "live" and is_agent(x.get("agent"))


def find_terminal(t, terminals, machine_name):
    """The terminal of `hc ls --json` named or addressed t, else None. In `<m>/<t>`, m may be the machine's name,
    host or ssh target (machine_name maps it to the name). Shared by remote_gate.py and peer_links.py."""
    found = [x for x in terminals or [] if isinstance(x, dict)]
    names = [t]
    if "/" in t:
        m, rest = t.split("/", 1)
        alias = f"{machine_name(m)}/{rest}"
        if alias != t:
            names.append(alias)
    for n in names:
        for x in found:
            if n in (x.get("address"), x.get("name")):
                return x
    return None


# ---------- nested Claude Code ----------
def claude_above(pid, procs, depth=16):
    """True when a Claude Code process (claude / claude.exe) is among the ancestors of pid (pid itself left
    out). procs: {pid: (parent pid, program name)}."""
    seen = {pid}
    cur = procs.get(pid, (None, ""))[0]
    for _ in range(depth):
        if cur is None or cur in seen or cur not in procs:
            return False
        seen.add(cur)
        ppid, name = procs[cur]
        if base(name) == "claude":
            return True
        cur = ppid
    return False


def _windows_procs():
    """{pid: (parent pid, exe name)} of every process (Toolhelp snapshot: no process started)."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Entry)]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    snap = k32.CreateToolhelp32Snapshot(2, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return {}
    out, e = {}, Entry()
    e.dwSize = ctypes.sizeof(Entry)
    try:
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def nested(env=None):
    """True when this hook's Claude Code session was started by another one (a `claude -p` run from an agent's
    Bash): it inherits that agent's HC_TERMINAL_ID, but the terminal is the outer session's, not its own.
    Claude Code gives its hooks CLAUDE_PID = its own pid. Linux/WSL: that process started with CLAUDECODE in its
    environment (/proc/<pid>/environ), which only a Claude Code shell exports (`hc run` starts programs with a
    clean environment). Native Windows: a claude.exe among its ancestors (known limit: a dead parent whose pid
    Windows gave to an unrelated claude.exe would count; then the session's own-terminal hooks stay silent). Unknown (no CLAUDE_PID, no /proc, any
    error) → False: the session counts as in herdr, as before."""
    env = os.environ if env is None else env
    pid = str(env.get("CLAUDE_PID") or "")
    if not pid.isdigit():
        return False
    try:
        if os.name == "nt":
            return claude_above(int(pid), _windows_procs())
        with open(f"/proc/{pid}/environ", "rb") as f:
            return any(v.startswith(b"CLAUDECODE=") for v in f.read().split(b"\0"))
    except Exception:
        return False


def own_terminal(env=None):
    """This session's herdr terminal (HC_TERMINAL_ID), or None: outside herdr, or a nested Claude Code session
    (nested), which must not take the outer session's identity, labels or rules."""
    env = os.environ if env is None else env
    t = env.get("HC_TERMINAL_ID")
    return t if t and not nested(env) else None



# ---------- this machine's name (scripts/my_name.py, remote_gate.py) ----------
def conf_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "my-herdr")


MACHINE = re.compile(r"[a-z0-9]+\Z")


def machine_word(path):
    """The file's content when it is one a-z 0-9 word, else "". Read as bytes: Windows tools write UTF-16
    (PowerShell 5.1's `echo x > file`) or a UTF-8 BOM."""
    try:
        with open(path, "rb") as f:
            raw = f.read(256)
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    except (OSError, ValueError):
        return ""
    w = text.strip()
    return w if MACHINE.match(w) else ""


def configured_machine():
    """~/.config/my-herdr/machine-name, else fric's machine (~/.config/my-herdr/machine), else "" (no host name)."""
    return machine_word(os.path.join(conf_dir(), "machine-name")) or machine_word(os.path.join(conf_dir(), "machine"))


# ---------- peer links: one id per terminal across machines ----------
def cores(status, machines):
    """{"own": core8, "names": {lower name, host or ssh target: core8}, "connected": {core8: bool},
    "machine": {core8: machine name}} from `hc server status --json` and `hc machine ls --json` (both needed: a
    remote address read without the machines would get a second key), or None."""
    core = (status or {}).get("core") if isinstance(status, dict) else None
    own = core.get("id") if isinstance(core, dict) else None
    if not isinstance(own, str) or len(own) < 8 or not isinstance(machines, dict):
        return None
    out = {"own": own[:8].lower(), "names": {}, "connected": {own[:8].lower(): True}, "machine": {}}
    if isinstance(core.get("name"), str) and core["name"].strip():
        out["names"][core["name"].strip().lower()] = out["own"]
    for m in machines.get("machines") or []:
        mid = m.get("id") if isinstance(m, dict) else None
        if not isinstance(mid, str) or len(mid) < 8:
            continue
        c = mid[:8].lower()
        out["connected"][c] = m.get("state") == "connected"
        if isinstance(m.get("name"), str) and m["name"].strip():
            out["machine"][c] = m["name"].strip()
        for k in ("name", "host", "target"):
            v = m.get(k)
            if isinstance(v, str) and v.strip():
                out["names"].setdefault(v.strip().lower(), c)
    return out


def canon(address, cm):
    """"<core8>.<t>" of an hc address (`t5`, `<machine>/t5`, `<host>/t5`), "@<host>.<t>" when the machine is
    unknown, None when it is not an address."""
    if not isinstance(address, str) or not address.strip():
        return None
    m, _, t = address.strip().rpartition("/")
    if not m:
        return f"{cm['own']}.{t}"
    c = cm["names"].get(m.lower())
    return f"{c}.{t}" if c else f"@{m.lower()}.{t}"


def _lineage(cid, by_id, cm):
    """The canonical ids of cid's ancestors, walking `parent` (a parent without a machine is on the child's)."""
    out, cur = set(), by_id.get(cid)
    while isinstance(cur, dict) and isinstance(cur.get("parent"), str) and cur["parent"]:
        p, addr = cur["parent"], cur.get("address") or ""
        if "/" not in p and "/" in addr:
            p = f"{addr.rsplit('/', 1)[0]}/{p}"
        pid = canon(p, cm)
        if not pid or pid in out:
            break
        out.add(pid)
        cur = by_id.get(pid)
    return out


def peer_excluded(a, b, terminals, cm):
    """Whether a message between hc addresses a and b is not a peer link (used by the send and the
    receive hooks): the same terminal, an end that is not a live agent, or one an ancestor of the other.
    terminals: `hc ls --json`'s list. An end on a machine not linked here (`@<host>.<t>`, the one-way side of a
    received message) is not listed: it is only checked against the other end's ancestors, which stop at the
    first one not listed, so in practice its direct parent there that writes to its child here (a grandparent
    there counts as a peer)."""
    by_id = {}
    for x in terminals or []:
        if isinstance(x, dict):
            cid = canon(x.get("address"), cm)
            if cid:
                by_id[cid] = x
    ia, ib = canon(a, cm), canon(b, cm)
    if not ia or not ib or ia == ib:
        return True
    for i in (ia, ib):
        x = by_id.get(i)
        if not x and i.startswith("@"):
            continue
        if not live_agent(x):
            return True
    return ia in _lineage(ib, by_id, cm) or ib in _lineage(ia, by_id, cm)
