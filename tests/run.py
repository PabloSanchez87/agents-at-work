#!/usr/bin/env python3
"""Runs the Python test suite in parallel, with a time limit per test and a short summary.

    python3 -I tests/run.py [options] [filter ...]

Each test class runs in its own process (up to -j at a time); classes marked @serial (tests/_marks.py) run
alone at the end. A test that runs longer than --limit seconds is stopped: it fails as TIMEOUT with its name
and the stack where it hung, and the rest of its class goes on in a new process. The full output goes to the
log file (--log); the screen gets counts, failing tests and the log's path. Exit 1 if anything failed.
node for the JS mod tests is looked for on PATH, then in $NVM_BIN and ~/.nvm/versions/node/*/bin; tests skipped
because node is missing (reason "node [or X] [is] not installed") turn the summary's mark into ⚠ with their count, never ✔.

  filter        run only tests whose id contains one of these (test_fric, test_fric.Fric.test_push)
  --fast        leave out tests marked @slow (before each commit; the full suite before a PR)
  -j N          processes at a time (default: CPU count; on native Windows at most 8)
  --limit S     seconds per test (default 300: a busy Git Bash makes a spawn-child test take ~2 min)
  --log PATH    full log (default: <temp>/my-herdr-tests-<pid>.log)
  --chunk N     tests per process at most (default 4): big classes spread over several processes
  -q            only the summary line and the failing tests

One run at a time per machine: a run holds a lock on ~/.cache/my-herdr/tests.lock (an OS lock, so a
run that dies leaves nothing to clean); a second run prints who holds it and waits, instead of both crawling.
"""
import argparse, faulthandler, glob, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, unittest, zlib
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _marks import marked  # noqa: E402
import _platform  # noqa: E402,F401  (native Windows: Git Bash's usr/bin on PATH)

TAG = "@@my-tests "  # lines the child prints for the parent


def flat(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flat(t)
        else:
            yield t


# ---------------------------------------------------------------- child: runs some tests of one class
class _Result(unittest.TextTestResult):
    limit = 300  # set by child() from --limit

    # Each outcome is printed as it happens, so the parent still counts it if a later test hangs.
    def _tag(self, kind, test):
        print(TAG + kind + " " + test.id(), file=self.stream, flush=True)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._tag("fail", test)

    def addError(self, test, err):
        super().addError(test, err)
        self._tag("error", test)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            print(file=self.stream)     # "test_x ... " is still open: the parent looks for the tag at the start of a line
            self._tag("fail" if issubclass(err[0], test.failureException) else "error", test)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._tag("skip", test)
        # A JS mod test that did not run for lack of node: "node is not installed", "node not installed",
        # "node or sh is not installed". Other skips that only name node (a posix_only reason) do not count.
        if re.search(r"\bnode (or \w+ )?(is )?not installed\b", reason):
            self._tag("nodeskip", test)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._tag("fail", test)

    def startTest(self, test):
        print(TAG + "start " + test.id(), file=self.stream, flush=True)
        faulthandler.dump_traceback_later(self.limit, exit=True)  # a hang: the stack, then the process ends
        self._t0 = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        faulthandler.cancel_dump_traceback_later()
        super().stopTest(test)
        print(TAG + f"time {time.monotonic() - self._t0:.2f} {test.id()}", file=self.stream, flush=True)


def child(ids, limit):
    _Result.limit = limit
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    suite = unittest.defaultTestLoader.loadTestsFromNames(ids)
    r = unittest.TextTestRunner(stream=sys.stdout, verbosity=2, resultclass=_Result).run(suite)
    out = {"run": r.testsRun, "skip": len(r.skipped),
           "fail": [t.id() for t, _ in r.failures] + [t.id() for t in r.unexpectedSuccesses],
           "error": [t.id() for t, _ in r.errors]}
    print(TAG + "result " + json.dumps(out), flush=True)
    return 0 if r.wasSuccessful() else 1


# ---------------------------------------------------------------- parent
def discover(top, filters, fast, chunk):
    """Jobs as (serial, ids): each class cut in pieces of at most chunk tests (a @serial class stays whole);
    plus the number of tests left out as slow."""
    suite = unittest.defaultTestLoader.discover(top, top_level_dir=top)
    groups, left_out = {}, 0
    for t in flat(suite):
        tid = t.id()
        if type(t).__name__ == "_FailedTest":  # a module that does not import: the child reports why
            tid = tid.rsplit(".", 1)[1]
            key = tid
        else:
            key = tid.rsplit(".", 1)[0]
        if filters and not any(f in tid for f in filters):
            continue
        if fast and marked(t, "slow"):
            left_out += 1
            continue
        groups.setdefault(key, [False, []])
        groups[key][0] |= marked(t, "serial")
        groups[key][1].append(tid)
    jobs = []
    for s, ids in groups.values():
        step = len(ids) if s else chunk
        jobs += [(s, ids[i:i + step]) for i in range(0, len(ids), step)]
    return jobs, left_out


def kill_tree(p):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=30)
    else:
        p.kill()


class Run:
    def __init__(self, limit, log, top):
        self.limit, self.log, self.top = limit, log, top
        self.lock = threading.Lock()
        self.ran = self.skipped = self.node_skipped = 0
        self.failed, self.errors, self.timeouts, self.crashes, self.broken = [], [], [], [], []
        self.times = {}  # class: seconds, adding up its pieces
        self.test_times = {}  # test id: seconds, for the order of the next run

    def job(self, ids):
        t0, label = time.monotonic(), ids_label(ids[0])
        while ids:
            ids = self._one(ids)
        with self.lock:
            self.times[label] = self.times.get(label, 0) + time.monotonic() - t0

    def _one(self, ids):
        """Runs ids in one child; returns the ids still to run after a timeout ([] otherwise)."""
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        with tempfile.TemporaryDirectory(prefix="my-herdr-tests-") as d:
            argf, outf = os.path.join(d, "ids"), os.path.join(d, "out")
            with open(argf, "w", encoding="utf-8") as f:
                f.write("\n".join(ids))
            with open(outf, "wb") as out:
                p = subprocess.Popen([sys.executable, "-I", "-X", "utf8", os.path.abspath(__file__), "--child", argf,
                                      "--limit", str(self.limit), "--top", self.top], cwd=self.top, env=env, stdout=out, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL)
                try:  # backstop: the per-test limit stops a hang first
                    p.wait(timeout=self.limit * len(ids) + 120)
                except subprocess.TimeoutExpired:
                    kill_tree(p)
                    p.wait(timeout=60)
            with open(outf, encoding="utf-8", errors="replace") as f:
                text = f.read()
        started, result, seen = [], None, {"fail": [], "error": [], "skip": [], "nodeskip": []}
        for line in text.splitlines():
            if line.startswith(TAG + "start "):
                started.append(line[len(TAG) + 6:])
            elif line.startswith(TAG) and line[len(TAG):].split(" ", 1)[0] in seen:
                kind, tid = line[len(TAG):].split(" ", 1)
                if tid not in seen[kind]:
                    seen[kind].append(tid)
            elif line.startswith(TAG + "time "):
                secs, tid = line[len(TAG) + 5:].split(" ", 1)
                self.test_times[tid] = float(secs)
            elif line.startswith(TAG + "result "):
                result = json.loads(line[len(TAG) + 7:])
        with self.lock:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(f"\n===== {ids_label(ids[0])} ({len(ids)} tests, exit {p.returncode})\n")
                f.write("\n".join(x for x in text.splitlines() if not x.startswith(TAG)) + "\n")
            self.failed += seen["fail"]; self.errors += seen["error"]; self.skipped += len(seen["skip"])
            self.node_skipped += len(seen["nodeskip"])
            if result:
                self.ran += result["run"]
                if p.returncode and not seen["fail"] and not seen["error"]:     # never green when unittest says it failed
                    self.broken.append(f"{ids_label(ids[0])}: exit {p.returncode}, see the log")
                return []
            if started:  # the child died inside a test: the per-test limit, or a crash
                hung = started[-1]
                self.ran += len(started)
                # faulthandler prints "Timeout (h:mm:ss)!" when the limit stops a test; anything else is a crash.
                tail = text[text.rfind(TAG + "start " + hung):]
                (self.timeouts if "Timeout (" in tail else self.crashes).append(
                    hung if "Timeout (" in tail else f"{hung} (exit {p.returncode})")
                return ids[ids.index(hung) + 1:] if hung in ids else []
            self.broken.append(f"{ids_label(ids[0])}: exit {p.returncode}, no test started")
            return []


def find_node():
    """node for the JS mod tests: PATH first, then nvm's places (in WSL agent shells node comes only from nvm,
    which is not on PATH). A node found in nvm goes on PATH, so the tests' shutil.which("node") sees it.
    Returns its path, or None."""
    found = shutil.which("node")
    if found:
        return found
    dirs = [os.environ["NVM_BIN"]] if os.environ.get("NVM_BIN") else []

    def version(d):  # .../versions/node/v22.18.0/bin -> (22, 18, 0)
        return tuple(int(x) for x in re.findall(r"\d+", os.path.basename(os.path.dirname(d))))
    dirs += sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".nvm", "versions", "node", "*", "bin")),
                   key=version, reverse=True)
    for d in dirs:
        found = shutil.which("node", path=d)
        if found:
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return found
    return None


def times_file(top):
    """Per-test times of the last runs, one file per tests folder (several worktrees do not mix)."""
    key = zlib.crc32(os.path.normcase(top).encode("utf-8"))
    return os.path.join(tempfile.gettempdir(), f"my-herdr-tests-times-{key:08x}.json")


def load_times(top):
    try:
        with open(times_file(top), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_times(top, old, new):
    try:
        tmp = times_file(top) + f".{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(old, **new), f)
        os.replace(tmp, times_file(top))
    except OSError:
        pass


LOCK_AT = 4096  # the byte that is locked: past the holder's JSON, so a waiter can still read it (Windows locks are mandatory)


def lock_path():
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(cache, "my-herdr", "tests.lock")


def _try_lock(fd):
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, LOCK_AT)
        return True
    except OSError:
        return False


def suite_lock(args, poll=2.0):
    """Waits until no other run.py on this machine holds the lock, then takes it and writes who holds it.
    Returns the open fd (the lock lasts while it is open, and ends with the process), or None if the cache
    folder cannot be written (the run goes on unlocked rather than not at all)."""
    path = lock_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as e:
        print(f"suite lock: cannot open {path} ({e}); running without it", flush=True)
        return None
    told = False
    while not _try_lock(fd):
        if not told:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    who = json.loads(f.read() or "{}")
            except (OSError, ValueError):
                who = {}
            since = time.strftime("%H:%M:%S", time.localtime(who["started"])) if isinstance(who.get("started"), (int, float)) else "?"
            print(f"suite lock held by pid {who.get('pid', '?')} on {who.get('host', '?')} since {since} "
                  f"(args: {' '.join(who.get('args') or []) or '-'}): waiting for it to end ({path})", flush=True)
            told = True
        time.sleep(poll)
    data = json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "started": int(time.time()), "args": list(args)})
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, data.encode("utf-8"))
    if told:
        print("suite lock taken", flush=True)
    return fd


def ids_label(tid):
    return tid.rsplit(".", 1)[0] if tid.count(".") >= 2 else tid


def main():
    ap = argparse.ArgumentParser(add_help=True, usage=__doc__)
    ap.add_argument("filters", nargs="*")
    ap.add_argument("--fast", action="store_true")
    # Native Windows: Git Bash's bash forks slowly and does not scale. Measured on a clean
    # machine (full suite, 32 threads): -j 4 153-314 s, -j 8 108-183 s, -j 16 98 s, -j 32 109 s, all green; past 8 each
    # timed spawn-child/fric class gets 2-5x slower for no gain in total, so the cap is 8 for both modes.
    ap.add_argument("-j", type=int)
    ap.add_argument("--limit", type=float, default=300)
    ap.add_argument("--log")
    ap.add_argument("--chunk", type=int, default=4)
    ap.add_argument("-q", action="store_true")
    ap.add_argument("--child")
    ap.add_argument("--top", default=HERE)  # another tests folder: tests/test_run.py only
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # before --help: its text is not ASCII
    os.environ["MY_HERDR_NO_DECISION_LOG"] = "1"   # no test writes the user's decision log
    a = ap.parse_args()
    if os.name == "nt":     # a long user name comes shortened there (LONGNA~1), and git and the scripts write it whole
        os.environ["TEMP"] = os.environ["TMP"] = os.path.realpath(tempfile.gettempdir())
        tempfile.tempdir = None
    if a.j is None:
        a.j = min(os.cpu_count() or 4, 8) if os.name == "nt" else (os.cpu_count() or 4)
    a.top = os.path.abspath(a.top)
    sys.path.insert(0, a.top)
    if a.child:
        with open(a.child, encoding="utf-8") as f:
            return child(f.read().split("\n"), a.limit)

    suite_lock(sys.argv[1:])  # held until this process ends
    t0 = time.monotonic()
    node = find_node()
    log = a.log or os.path.join(tempfile.gettempdir(), f"my-herdr-tests-{os.getpid()}.log")
    open(log, "w").close()
    jobs, left_out = discover(a.top, a.filters, a.fast, max(1, a.chunk))
    if not jobs:
        print("no tests match", " ".join(a.filters))
        return 1
    run = Run(a.limit, log, a.top)
    # Longest first, by the times of earlier runs (a hint only; unknown tests count as 1 s).
    known = load_times(a.top)
    par = sorted((ids for s, ids in jobs if not s), key=lambda ids: sum(known.get(t, 1.0) for t in ids), reverse=True)
    with ThreadPoolExecutor(max_workers=max(1, a.j)) as ex:
        list(ex.map(run.job, par))
    for s, ids in jobs:
        if s:
            run.job(ids)
    save_times(a.top, known, run.test_times)
    secs = time.monotonic() - t0
    bad = len(run.failed) + len(run.errors) + len(run.timeouts) + len(run.crashes) + len(run.broken)
    print(f"{'✘' if bad else '⚠' if run.node_skipped else '✔'} Python tests: {run.ran} ran, {len(run.failed)} failed, {len(run.errors)} errors, "
          f"{len(run.timeouts)} timeouts, " + (f"{len(run.crashes)} crashed, " if run.crashes else "") + f"{run.skipped} skipped" + (f", {left_out} slow left out" if left_out else "")
          + f" in {secs:.0f}s ({len(jobs)} pieces, -j {a.j})")
    if run.node_skipped:  # never read a missing node as green
        print(f"  ⚠ {run.node_skipped} JS mod tests SKIPPED: "
              + ("node not found (PATH, $NVM_BIN, ~/.nvm/versions/node/*/bin)" if not node else f"node at {node}, see the log"))
    for kind, xs in (("FAIL", run.failed), ("ERROR", run.errors), (f"TIMEOUT >{a.limit:g}s", run.timeouts), ("CRASH", run.crashes), ("BROKEN", run.broken)):
        for x in xs:
            print(f"  {kind} {x}")
    if not a.q:
        slowest = sorted(((s, n) for n, s in run.times.items()), reverse=True)[:5]
        print("  slowest: " + ", ".join(f"{n} {s:.0f}s" for s, n in slowest))
    print(f"  full log: {log}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
