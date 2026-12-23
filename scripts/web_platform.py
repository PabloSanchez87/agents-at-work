"""What my-web (scripts/my_web.py) needs from each platform. WSL here: the server and the proxy are in WSL, tailscale and
Chrome are the Windows ones. Native Windows: everything is in the same system; its own calls are in web_windows.py.

Two sides in WSL: listeners() looks at WSL (where the server is), tailnet_listeners() at Windows (where the tailnet
address is, so only a program there can be reached from the other computer)."""
import collections, csv, ctypes, hashlib, io, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

WINDOWS = os.name == "nt"
if WINDOWS:
    import web_windows as win

Listener = collections.namedtuple("Listener", "address port pid program")       # pid, program: None if unreadable
Identity = collections.namedtuple("Identity", "program command_hash cwd container")     # None: could not be read

SYSTEM32 = "/mnt/c/Windows/System32"
# ProgramW6432: the 64-bit folder, also seen from a 32-bit Python.
PROGRAM_FILES = (os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
                 if WINDOWS else "/mnt/c/Program Files")
TAILSCALE = os.path.join(PROGRAM_FILES, "Tailscale", "tailscale.exe")
# Windows keeps ranges from its dynamic ports (49152 on) for itself; a WSL port in one is not reachable from Windows.
PROXY_PORT_BELOW = 65536 if WINDOWS else 49152
DOCKER_PROGRAMS = {"docker-proxy", "com.docker.backend", "wslrelay"}


def _run(argv, timeout=10):
    """stdout of a command, or None if it fails. From C: in WSL: Windows programs warn about a \\\\wsl.localhost folder."""
    try:
        r = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout,
                           cwd="/mnt/c" if os.path.isdir("/mnt/c") else None)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def _system32(name):
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", name) if WINDOWS else f"{SYSTEM32}/{name}"


def _program(path):
    """The name of a program from its path, the same on both platforms: no folder, no .exe."""
    b = re.split(r"[\\/]", path.replace(" (deleted)", ""))[-1]
    return b[:-4] if b.lower().endswith(".exe") else b


# ---------- who listens here ----------

def _proc_address(text, v6):
    """'0100007F:1435' of /proc/net/tcp -> ('127.0.0.1', 5173)."""
    import socket
    addr, port = text.split(":")
    raw = b"".join(bytes.fromhex(addr[i:i + 8])[::-1] for i in range(0, len(addr), 8))
    return socket.inet_ntop(socket.AF_INET6 if v6 else socket.AF_INET, raw), int(port, 16)


def _listening(port, proc):
    """[(address, inode)] of the sockets listening on port."""
    out = []
    for name, v6 in (("tcp", False), ("tcp6", True)):
        try:
            lines = Path(proc, "net", name).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            f = line.split()
            if len(f) > 9 and f[3] == "0A":
                address, p = _proc_address(f[1], v6)
                if p == port:
                    out.append((address, f[9]))
    return out


def _owners(inodes, proc):
    """{inode: pid}: the process that has each socket. Several share one (a server and its workers): the one whose
    parent does not have it, so a worker that comes and goes does not change the answer."""
    have = collections.defaultdict(set)
    for pid in (d for d in os.listdir(proc) if d.isdigit()):
        try:
            for fd in os.scandir(f"{proc}/{pid}/fd"):
                m = re.match(r"socket:\[(\d+)\]", os.readlink(fd.path))
                if m and m.group(1) in inodes:
                    have[m.group(1)].add(int(pid))
        except OSError:
            continue        # it ended, or it is another user's
    return {i: min((p for p in pids if _parent(p, proc) not in pids), default=min(pids)) for i, pids in have.items()}


def _parent(pid, proc):
    try:
        return int(Path(proc, str(pid), "stat").read_text().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def listeners(port, proc="/proc"):
    """The programs listening on port in this system (in WSL, not the ones of Windows). Cheap: called every 5 s."""
    if WINDOWS:
        return [_windows_listener(address, port, pid) for address, pid in win.listening(port)]
    socks = _listening(port, proc)
    if not socks:
        return []
    owner = _owners({i for _, i in socks}, proc)
    out = []
    for address, inode in socks:
        pid, program = owner.get(inode), None
        if pid:
            try:
                program = _program(os.readlink(f"{proc}/{pid}/exe"))
            except OSError:
                pass
        out.append(Listener(address, port, pid, program))
    return out


def _windows_listener(address, port, pid):
    with win.Process(pid) as p:
        path = p.path()
    return Listener(address, port, pid if path else None, _program(path) if path else None)     # None: the system's


def identity(listener, proc="/proc"):
    """What tells one server from another after a restart. Docker: the container, not the program in front of it."""
    if listener.pid is None or listener.program in DOCKER_PROGRAMS:
        c = container(listener.port, listener.address)
        if c or listener.pid:       # Docker's, also when it does not say which container (busy, stopped)
            return Identity("docker", None, None, c)
    program, command, cwd = listener.program, None, None
    if listener.pid and WINDOWS:
        with win.Process(listener.pid) as p:
            path, text, folder = p.path(), p.command(), p.folder()
        program = os.path.normcase(path) if path else program       # Windows does not tell A from a in a path
        command = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest() if text else None
        cwd = os.path.normcase(os.path.normpath(folder)) if folder else None
    elif listener.pid:
        try:
            program = re.sub(r" \(deleted\)$", "", os.readlink(f"{proc}/{listener.pid}/exe"))     # two may share a name
            command = hashlib.sha256(Path(proc, str(listener.pid), "cmdline").read_bytes()).hexdigest()
            cwd = os.readlink(f"{proc}/{listener.pid}/cwd")
        except OSError:
            pass
    return Identity(program, command, cwd, None)


def container(port, address):
    """The container that publishes port on address: its Compose project and service (they survive a rebuild), else its id."""
    docker = shutil.which("docker")
    out = docker and _run([docker, "ps", "--no-trunc", "--format", '{{.ID}}\t{{.Ports}}\t{{.Label "com.docker.compose.project"}}'
                           '\t{{.Label "com.docker.compose.service"}}'])
    rows = [x.split("\t") for x in (out or "").splitlines() if x.strip()]
    every = "::" if ":" in address else "0.0.0.0"       # of its own family: another program may have the other one
    # Read here, not with --filter publish=: that one looks at the port inside the container.
    rows = [r for r in rows if len(r) == 4 and any(
        int(a) <= port <= int(b or a) and host.strip("[]") in (address, every)
        for host, a, b in re.findall(r"([^\s,]+):([0-9]+)(?:-([0-9]+))?->[0-9-]+/tcp", r[1]))]
    if len(rows) != 1:
        return None
    cid, _, project, service = (x.strip() for x in rows[0])
    return f"{project}/{service}" if project and service else cid


def tailnet_listeners(ports):
    """{port: program} of what listens on the tailnet address (not only on loopback) for each of ports."""
    out = {}
    for line in (_run([_system32("netstat.exe"), "-ano"]) or "").splitlines():
        f = line.split()
        if len(f) == 5 and f[0] == "TCP" and f[2].rsplit(":", 1)[-1] == "0":    # a listener has no remote port
            address, _, p = f[1].rpartition(":")
            if p.isdigit() and int(p) in ports and not address.startswith("127.") and address != "[::1]":
                out[int(p)] = f[4]
    return {p: _windows_program(pid) for p, pid in out.items()}


def _windows_program(pid):
    out = _run([_system32("tasklist.exe"), "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]) or ""
    row = next(csv.reader(io.StringIO(out)), [])
    return _program(row[0]) if len(row) > 1 else f"PID {pid}"


# ---------- tailscale and the processes of share ----------

def tailscale():
    return [TAILSCALE]


def tie_children():
    """Called once, before starting anything. In WSL each child is tied on its own (spawn_tied)."""
    if WINDOWS:
        win.enter_job()


def spawn_tied(argv):
    """A child that dies with this process, even with SIGKILL (and tailscale.exe ends when its WSL side does)."""
    if WINDOWS:     # in this process's job already (tie_children); without a window, and out of reach of a Ctrl+C
        if not win.in_job():
            raise OSError("tie_children() was not called: the child would outlive this process")
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    libc, me = ctypes.CDLL(None), os.getpid()

    def tie():
        libc.prctl(1, signal.SIGKILL)       # PR_SET_PDEATHSIG
        if os.getppid() != me:              # it died before the line above
            os._exit(1)
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            preexec_fn=tie, cwd="/mnt/c" if os.path.isdir("/mnt/c") else None)


def stop_signals():
    return [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, n)]


def self_command(args):
    """How `hc run` starts my-web: no PATH and no shebang needed."""
    return [sys.executable, "-I", os.path.join(os.path.dirname(os.path.realpath(__file__)), "my_web.py"), *args]


# ---------- asked from Windows, where tailscale and Chrome are ----------

def _curl(args, seconds):
    return subprocess.run([_system32("curl.exe"), "-s", "--noproxy", "*", "--max-time", str(seconds), *args],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds + 10,
                          cwd="/mnt/c" if os.path.isdir("/mnt/c") else None)


def reaches_proxy(port, nonce, seconds=4):
    """Does 127.0.0.1:<port>, seen from Windows, lead to our proxy? WSL takes about a second to show a new port."""
    end = time.monotonic() + seconds
    while True:
        try:
            got = _curl([f"http://127.0.0.1:{port}/"], 2).stdout
        except (OSError, subprocess.SubprocessError):
            got = b""
        if got:
            return got == nonce
        if time.monotonic() > end:
            return False
        time.sleep(0.2)


def probe(ip, port, host, seconds=5):
    """HEAD / to ip:port with that Host: "alive" (an HTTP answer), "slow" (it accepted and has not answered yet),
    "silent" (it accepted and hung up: shared, with no server behind) or "closed" (refused, or no answer at all: how
    a port that is not shared looks through the tailnet)."""
    try:
        r = _curl(["-I", "-o", "NUL" if WINDOWS or os.path.isdir("/mnt/c") else os.devnull, "-H", f"Host: {host}",
                   "-w", "%{http_code} %{time_connect}", f"http://{ip}:{port}/"], seconds)
        code, connected = r.stdout.decode("ascii", "replace").split()
    except (OSError, ValueError, subprocess.SubprocessError):
        return "closed"
    if code != "000":
        return "alive"
    if float(connected.replace(",", ".")) == 0:
        return "closed"
    return "slow" if r.returncode == 28 else "silent"


# ---------- Chrome ----------

def temp_dir():
    """The temp folder of the Windows user, as a path of this system."""
    if WINDOWS:
        return Path(os.path.realpath(tempfile.gettempdir()))
    temp = (_run([_system32("cmd.exe"), "/d", "/c", "echo %TEMP%"]) or "").strip()
    out = _run(["wslpath", "-u", temp]) if re.match(r"[A-Za-z]:\\", temp) else None
    if not out or not os.path.isdir(out.strip()):
        raise OSError("the Windows temp folder was not found")
    return Path(out.strip())


def native(path):
    """path as Chrome needs it."""
    if WINDOWS:
        return str(path)
    out = _run(["wslpath", "-w", str(path)])
    if not out:
        raise OSError(f"no Windows path for {path}")
    return out.strip()


def chrome():
    """The command of Chrome for Windows, or None."""
    places = [PROGRAM_FILES, PROGRAM_FILES + " (x86)"]
    try:
        places.append(str(temp_dir().parent))       # %LOCALAPPDATA%: Chrome installed for one user
    except OSError:
        pass
    for p in places:
        exe = os.path.join(p, "Google", "Chrome", "Application", "chrome.exe")
        if os.path.isfile(exe):
            return [exe]
    return None


def chrome_alive(profile):
    """Chrome keeps `lockfile` in its profile while it runs; Windows deletes it when it ends, however it ends."""
    return os.path.exists(os.path.join(profile, "lockfile"))


def launch_detached(argv):
    """Starts Chrome so that it outlives the terminal (or the agent's command) that opened it."""
    if WINDOWS:
        win.launch_detached(argv)
        return
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, cwd="/mnt/c")
