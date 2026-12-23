#!/usr/bin/env python3
"""Task queue for an agent: "when you finish, do this". Tasks are sent one at a time, each time it
ends its turn.

  my-queue <terminal> "text"     adds a task (and starts the dispatcher if it is not running)
  my-queue <terminal>            lists the queue
  my-queue <terminal> --clear    empties it
  my-queue serve <terminal>      the dispatcher (the add command starts it as queue-<terminal>)

The dispatcher runs as an hc terminal (`queue-<terminal>`, no parent: it notifies nobody) and, while
there are tasks: waits for the agent to end its turn (status done or idle), sends it the next one with
`hc send` (which waits if the user has a half-written draft) and waits for the turn to start.
- Agent blocked or in error: wait; dialogs are answered by the user, never by the queue.
- Terminal finished or gone: stop and keep the queue.
Tasks are stored in ~/.cache/my-herdr/queue/<terminal>.json (local: they may carry work text).
"""
import json, os, re, subprocess, sys, time
try:
    import fcntl   # Linux and macOS
except ImportError:   # Windows: missing; a lock file with O_EXCL is used instead
    fcntl = None

DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr", "queue")
NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")
POLL = 3          # seconds between looks at the agent (only if hc wait does not work)
CAP = 60          # maximum seconds inside one `hc wait` before looking at the state again
STALE_LOCK = 30   # a lock file older than this (seconds) belongs to a dead process
START = 60        # maximum seconds waiting for a sent task to start being worked on


# ---- storage (locked: add and dispatch may overlap) ----

class lock:
    """Inter-process exclusion on `path`: flock where fcntl exists; otherwise (Windows), a file
    created with O_EXCL that is removed on exit (and treated as abandoned after STALE_LOCK seconds)."""
    def __init__(self, path, use_fcntl=None):
        self.path = path
        self.fcntl = fcntl if use_fcntl is None else use_fcntl

    def __enter__(self):
        if self.fcntl:
            self.f = open(self.path, "w")
            self.fcntl.flock(self.f, self.fcntl.LOCK_EX)
            return self
        self.f = None
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > STALE_LOCK:
                        os.unlink(self.path)   # from a process that died holding it
                        continue
                except OSError:
                    continue
                time.sleep(0.05)

    def __exit__(self, *_):
        if self.f:
            self.f.close()   # closing releases the flock
        else:
            try:
                os.unlink(self.path)
            except OSError:
                pass

class Queue:
    def __init__(self, terminal):
        if not NAME.fullmatch(terminal or ""):
            raise SystemExit(f"queue: invalid terminal: {terminal!r}")
        self.terminal = terminal
        self.path = os.path.join(DIR, f"{terminal}.json")
        self.use_fcntl = None   # None = the system's; tests may force False

    def _edit(self, change):
        os.makedirs(DIR, mode=0o700, exist_ok=True)
        with lock(self.path + ".lock", self.use_fcntl):
            try:
                with open(self.path, encoding="utf-8") as f:
                    items = json.load(f)
            except (OSError, ValueError):
                items = []
            result, items = change(list(items))
            tmp = f"{self.path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False)
            os.replace(tmp, self.path)
            return result

    def add(self, text):
        return self._edit(lambda xs: (len(xs) + 1, xs + [text]))

    def pop(self):
        return self._edit(lambda xs: (xs[0], xs[1:]) if xs else (None, xs))

    def push_back(self, text):   # a failed send goes back to the front
        return self._edit(lambda xs: (None, [text] + xs))

    def items(self):
        return self._edit(lambda xs: (list(xs), xs))

    def clear(self):
        return self._edit(lambda xs: (len(xs), []))


# ---- the agent ----

def hc(*args, timeout=30):
    return subprocess.run(["hc", *args], capture_output=True, text=True, timeout=timeout)


def look(terminal):
    """(terminal state, agent state, turn) or (None, None, None) if it does not exist."""
    r = hc("get", terminal, "--json")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None, None, None
    if not isinstance(d, dict) or "error" in d:
        return None, None, None
    st = d.get("status") if isinstance(d.get("status"), dict) else {}
    return d.get("state"), st.get("state"), d.get("turn")


def decide(state, agent):
    """What to do with the agent in this state: 'send', 'wait' or 'stop'."""
    if state != "live":
        return "stop"
    if agent in ("done", "idle"):
        return "send"
    return "wait"   # working, blocked, error or no state: wait (dialogs belong to the user)


def wait(terminal, sleep=time.sleep, run=None):
    """Waits for the agent to change state with `hc wait <t>` (it returns when the agent stops working,
    gets blocked or exits), capped at CAP s; then the loop looks again. If hc wait fails or returns
    instantly without waiting, falls back to sleeping POLL s (never a busy loop)."""
    run = run or (lambda *a, **k: hc(*a, **k))
    t0 = time.time()
    try:
        r = run("wait", terminal, "--timeout", str(CAP), timeout=CAP + 15)
        ok = r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok or time.time() - t0 < 1:
        sleep(POLL)


def serve(terminal, sleep=time.sleep, waiter=None):
    waiter = waiter or (lambda t: wait(t, sleep))
    queue = Queue(terminal)
    while queue.items():
        state, agent, turn = look(terminal)
        action = decide(state, agent)
        if action == "stop":
            print(f"queue: {terminal} is no longer live; leaving {len(queue.items())} task(s) in the queue")
            return 1
        if action == "wait":
            waiter(terminal)
            continue
        text = queue.pop()
        if text is None:
            break
        print(f"queue: → {terminal}: {text[:80]}", flush=True)
        r = hc("send", terminal, text, timeout=600)   # waits if the user has a half-written draft
        if r.returncode != 0:
            queue.push_back(text)
            print(f"queue: sending failed ({(r.stderr or r.stdout).strip()[:120]}); retrying", flush=True)
            sleep(POLL * 3)
            continue
        # Let the turn start before looking again (otherwise it would see the old "done" and send the next one now).
        deadline = time.time() + START
        while time.time() < deadline:
            sleep(POLL)
            s2, a2, t2 = look(terminal)
            if s2 != "live" or a2 not in ("done", "idle") or t2 != turn:
                break
    print(f"queue: {terminal} has no pending tasks")
    return 0


def ensure_dispatcher(terminal):
    name = f"queue-{terminal}"
    state, _, _ = look(name)
    if state == "live":
        return False
    hc("rm", name)   # leftovers of a previous dispatcher that already finished
    r = hc("run", "--bg", "--rm", "--no-parent", "--name", name, "--",
           "python3", "-I", os.path.realpath(__file__), "serve", terminal)
    if r.returncode != 0:
        raise SystemExit(f"queue: could not start the dispatcher: {(r.stderr or r.stdout).strip()[:200]}")
    return True


def main(a):
    if len(a) >= 2 and a[0] == "serve":
        return serve(a[1])
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stdout if a else sys.stderr)
        return 0 if a else 2
    queue = Queue(a[0])
    if len(a) == 1:
        xs = queue.items()
        print("\n".join(f"{i}. {x}" for i, x in enumerate(xs, 1)) if xs else f"queue of {a[0]}: empty")
        return 0
    if a[1] == "--clear":
        print(f"queue of {a[0]}: removed {queue.clear()}")
        return 0
    text = " ".join(a[1:]).strip()
    if not text:
        return 2
    state, _, _ = look(a[0])
    if state != "live":
        raise SystemExit(f"queue: {a[0]} is not a live terminal")
    n = queue.add(text)
    started = ensure_dispatcher(a[0])
    print(f"queue of {a[0]}: {n} task(s)" + (" · dispatcher queue-" + a[0] + " started" if started else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
