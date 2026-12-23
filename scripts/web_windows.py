"""Native Windows for my-web (scripts/web_platform.py): who listens, what a process is, and the life of its children.
All with the system's own calls (ctypes): starting PowerShell to ask takes 1.6 s, and share looks every 5 s."""
import ctypes, socket, struct, subprocess, sys
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
iphlpapi = ctypes.WinDLL("iphlpapi")

P = ctypes.c_void_p
for f, result, args in (
        (k32.OpenProcess, w.HANDLE, (w.DWORD, w.BOOL, w.DWORD)),
        (k32.CloseHandle, w.BOOL, (w.HANDLE,)),
        (k32.GetCurrentProcess, w.HANDLE, ()),
        (k32.GetExitCodeProcess, w.BOOL, (w.HANDLE, ctypes.POINTER(w.DWORD))),
        (k32.QueryFullProcessImageNameW, w.BOOL, (w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))),
        (k32.ReadProcessMemory, w.BOOL, (w.HANDLE, P, P, ctypes.c_size_t, P)),
        (k32.IsWow64Process, w.BOOL, (w.HANDLE, ctypes.POINTER(w.BOOL))),
        (k32.CreateJobObjectW, w.HANDLE, (P, w.LPCWSTR)),
        (k32.SetInformationJobObject, w.BOOL, (w.HANDLE, ctypes.c_int, P, w.DWORD)),
        (k32.AssignProcessToJobObject, w.BOOL, (w.HANDLE, w.HANDLE)),
        (ntdll.NtQueryInformationProcess, ctypes.c_long, (w.HANDLE, ctypes.c_int, P, w.ULONG, ctypes.POINTER(w.ULONG))),
        (iphlpapi.GetExtendedTcpTable, w.DWORD, (P, ctypes.POINTER(w.DWORD), w.BOOL, w.ULONG, ctypes.c_int, w.ULONG))):
    f.restype, f.argtypes = result, args

VM_READ, LIMITED = 0x10, 0x1000                 # rights over a process: its memory; its name and command line
KILL_ON_JOB_CLOSE, BREAKAWAY_OK = 0x2000, 0x800


# ---------- who listens ----------

def listening(port):
    """[(address, PID)] of the sockets listening on port, IPv4 first."""
    out = []
    for family, size, row in ((socket.AF_INET, 24, "<4x4sI8xI"), (socket.AF_INET6, 56, "<16s4xI28xI")):
        table = _tcp_table(family)
        for i in range(struct.unpack_from("<I", table)[0] if table else 0):
            address, p, pid = struct.unpack_from(row, table, 4 + i * size)
            if socket.ntohs(p & 0xFFFF) == port:
                out.append((socket.inet_ntop(family, address), pid))
    return out


def _tcp_table(family):
    size = w.DWORD(16384)
    for _ in range(5):          # it may grow between two calls
        buf = ctypes.create_string_buffer(size.value)
        got = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, family, 3, 0)    # 3: listeners, with their PID
        if got != 122:          # ERROR_INSUFFICIENT_BUFFER: size has what it needs
            break
    if got:
        raise OSError(f"Windows does not say who listens (error {got})")
    return buf.raw


# ---------- what a process is ----------

class Process:
    """with Process(pid) as p: p.path(), p.command(), p.folder(); each one None if it cannot be read."""

    def __init__(self, pid):
        self.pid = pid

    def __enter__(self):
        self.memory = k32.OpenProcess(VM_READ | LIMITED, False, self.pid)
        self.handle = self.memory or k32.OpenProcess(LIMITED, False, self.pid)
        return self

    def __exit__(self, *_):
        if self.handle:
            k32.CloseHandle(self.handle)

    def path(self):
        buf, n = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
        ok = self.handle and k32.QueryFullProcessImageNameW(self.handle, 0, buf, ctypes.byref(n))
        return buf.value if ok else None

    def command(self):
        buf, n = ctypes.create_string_buffer(66000), w.ULONG()
        if not self.handle or ctypes.sizeof(P) != 8 or ntdll.NtQueryInformationProcess(self.handle, 60, buf, len(buf), ctypes.byref(n)):
            return None
        length, pointer = struct.unpack_from("<H6xQ", buf)      # a UNICODE_STRING whose text is in the same buffer
        start = pointer - ctypes.addressof(buf)
        if not 16 <= start <= start + length <= len(buf):
            return None
        return buf.raw[start:start + length].decode("utf-16-le", "replace")

    def folder(self):
        """The working folder. No call gives it: it is read where every 64-bit process keeps it."""
        wow = w.BOOL()
        if (not self.memory or ctypes.sizeof(P) != 8 or not k32.IsWow64Process(self.memory, ctypes.byref(wow)) or wow.value):
            return None
        info, n = ctypes.create_string_buffer(48), w.ULONG()
        if ntdll.NtQueryInformationProcess(self.memory, 0, info, 48, ctypes.byref(n)):
            return None
        try:
            peb, = struct.unpack_from("<Q", info, 8)
            params, = struct.unpack("<Q", self._read(peb + 0x20, 8))
            length, text = struct.unpack("<H6xQ", self._read(params + 0x38, 16))
            return self._read(text, length).decode("utf-16-le") or None
        except (OSError, UnicodeDecodeError):
            return None

    def _read(self, at, size):
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t()
        if not at or not k32.ReadProcessMemory(self.memory, at, buf, size, ctypes.byref(n)) or n.value != size:
            raise OSError("unreadable")
        return buf.raw


# ---------- the life of the children ----------

class _Limits(ctypes.Structure):        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sizes", ctypes.c_size_t * 2), ("active", w.DWORD),
                ("affinity", ctypes.c_size_t), ("classes", w.DWORD * 2), ("io", ctypes.c_uint64 * 6),
                ("memory", ctypes.c_size_t * 4)]


_job = None


def enter_job(flags=KILL_ON_JOB_CLOSE):
    """This process, and what it starts from now on, in a job that ends them all when this process ends, however it
    ends: nobody else has the job's handle, and Windows closes it."""
    global _job
    job, limits = k32.CreateJobObjectW(None, None), _Limits(flags=flags)
    if (not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            or not k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())):
        raise ctypes.WinError(ctypes.get_last_error())
    _job = job                  # never closed by hand: that would end this process


def in_job():
    return _job is not None


def launch_detached(argv):
    """herdr ends what is in a terminal's job with the terminal: the program has to leave it."""
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    std = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **std)
    except PermissionError:     # a job that does not let anyone out
        p = subprocess.Popen(argv, creationflags=flags, **std)
        print("my-web: this terminal does not let Chrome leave it: it will close with the terminal", file=sys.stderr)
        return p
