#!/usr/bin/env python3
"""Agent log: listens to `hc events` and records every state change of the agents in
feedback/<machine>/agent-log.csv, to review later how an orchestration went (how long each
one worked, how long it was blocked, when it finished).

Columns: date, terminal, name, parent, state (live/finished), status
(working/blocked/done/idle…), app, duration_s (seconds the terminal spent in the previous
state/status). "state" belongs to the terminal; "status" belongs to the agent.

Each machine records only its own terminals: an address with "/" (`laptop/t5f`) belongs to the other
linked machine and is skipped, and a parent on the other machine is recorded as "remote" (the
work machine's terminals must never reach the repo).

Privacy: it only stores time, address, name (only for terminals with the my.owner label),
parent, state, status and app. NEVER paths, argv, titles or screens: on the work PC they would
be company data.
The name is stored as is only if it matches a known role (ROLES: impl-*, fix-*…); otherwise a
short hash with a local salt ("#a1b2c3"), which lets you follow the terminal without saying what
it was called. On a private machine (any but "personal" and "server", or MY_HERDR_PRIVATE=1),
not even the rest of a role is stored in clear: "fix-clientx" is recorded as "fix-#a1b2c3".

Writes to a LOCAL file outside the repo (default: $XDG_STATE_HOME/my-herdr/agent-log.csv, i.e.
~/.local/state/my-herdr/agent-log.csv), so the checkout never gets dirty. `my-retro mark` syncs the new
rows to feedback/<machine>/agent-log.csv and commits only that file (personal and server only).
For another path: environment variable MY_HERDR_AGENT_LOG_CSV.

Start-up (survives closing the window and the session that starts it; the start-up hook
claude/hooks/herdr_context.py starts it if it is not running):
  hc run --bg --keep --no-parent --name agent-log -- python3 -I ~/my-herdr/scripts/agent_log.py

At start-up it reads each terminal's last row from the CSV: the initial `hc events` snapshot only
records what changed while it was not running (it used to rewrite the whole snapshot and duplicate
rows). It declares its own resume with OSC 7577: with --keep, after a restart herdr relaunches it
(without that it got back an empty shell named "agent-log").

Peer-link audit (who talked with whom, never what they said): the
same process also writes peer-log.csv, next to agent-log.csv, with the changes of the my.peer.* labels and of
my.orchestrator on THIS machine's terminals only (an address "tNN", as peers.T). Columns: date, terminal, peer,
change (message, cut, purged, orchestrator-set, orchestrator-cleared), direction (o sent, i received: the last
message) and count. peer is "<core8>.<t>", or "@#<salted hash>.<t>" for an @<host> key (a host is a name).
Never names. `my-retro mark` copies its new rows to feedback/personal/peer-log.csv on `personal` only.
"""
import csv, fnmatch, hashlib, json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "claude", "hooks"))
import peers  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import preferences  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "my-herdr", "machine")
COLUMNS = ["date", "terminal", "name", "parent", "state", "status", "app", "duration_s"]
# Agent names stored in clear (fnmatch patterns, lowercase). The Spanish ones are kept: older
# briefs and habits still use them.
ROLES = ["impl-*", "fix-*", "revisor*", "revision-*", "bitacora*", "vigilar", "files-*", "retro*", "tanda-*", "triaje*", "prueba-*",
         "rev-*", "sintesis-*", "prep-*",
         "reviewer*", "review-*", "agent-log*", "watch", "batch-*", "triage*", "test-*", "synthesis-*", "probe-*"]
# issue-* is not there on purpose: at work, the issue number is company data.
_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
SALT = os.path.join(os.path.dirname(CONF), "agent-log-salt")


def machine():
    try:
        with open(CONF, encoding="utf-8") as f:
            return f.read().strip() or "unnamed"
    except OSError:
        return "unnamed"


def is_private():
    """The notes do not leave this computer on their own: then the log keeps no whole name either. The rule is
    preferences.py's, the same as fric's."""
    return preferences.here(machine()).push != "auto"


def local_salt():
    """Random salt of this machine (never pushed): without it, the hash of a short name could be
    guessed by trying client names."""
    try:
        s = open(SALT, "rb").read()
        if s:
            return s
    except OSError:
        pass
    s = os.urandom(16)
    try:
        os.makedirs(os.path.dirname(SALT), exist_ok=True)
        fd = os.open(SALT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(s)
    except FileExistsError:
        return open(SALT, "rb").read() or s
    except OSError:
        pass
    return s


def _hash(text, salt):
    return "#" + hashlib.sha256(salt + text.encode("utf-8", "replace")).hexdigest()[:6]


def safe_name(name, salt=b"", private=False):
    """A name that can be recorded: in clear if it is a known role; otherwise a short hash.
    On a private machine, only the fixed prefix of the role is kept (what comes before the "*")."""
    if not name:
        return ""
    n = str(name)
    if _SAFE_NAME.fullmatch(n):
        for pattern in ROLES:
            if fnmatch.fnmatchcase(n, pattern):
                prefix = pattern.split("*", 1)[0]
                if not private or "*" not in pattern or n == prefix:
                    return n
                return prefix + _hash(n, salt)
    return _hash(n, salt)


def role_of(name, salt=b""):
    """The fixed prefix of a known role (`review-`, `impl-`, `watch`…), else a short hash of the name."""
    n = str(name or "")
    if _SAFE_NAME.fullmatch(n):
        for pattern in ROLES:
            if fnmatch.fnmatchcase(n, pattern):
                return pattern.split("*", 1)[0]
    return _hash(n, salt)


def src(env=None, get=None, salt=b""):
    """Who runs fric, for the note's `src` field: `user` (no agent), `main` (an agent session with no
    parent) or `child:<role prefix>` (`child:#hash` when the name is not a role). Never the name itself."""
    env = os.environ if env is None else env
    if env.get("CLAUDECODE") != "1":
        return "user"
    t = env.get("HC_TERMINAL_ID", "")
    if not t:
        return "main"
    if get is None:
        def get(t):
            r = subprocess.run(["hc", "get", t, "--json"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=10, stdin=subprocess.DEVNULL)
            return json.loads(r.stdout) if r.returncode == 0 else {}
    try:
        x = get(t)
    except Exception:
        x = {}
    x = x if isinstance(x, dict) else {}
    return "child:" + role_of(x.get("name"), salt) if x.get("parent") else "main"


REMOTE = "remote"   # the parent column of a terminal whose parent is on the other linked machine


def is_remote(addr):
    """Addresses of the other linked machine carry a "/" (`<machine>/<t>`); ours never do."""
    return "/" in str(addr or "")


def _status(s):
    """status can be {"state","app",...}, a string or None -> (status, app)."""
    if isinstance(s, dict):
        return s.get("state"), s.get("app")
    return s, None


class AgentLog:
    """State of what has been seen so far. line() is pure: no I/O, the clock comes in as a parameter."""

    def __init__(self, salt=b"", private=False):
        self.salt = salt
        self.private = private
        self.info = {}    # address -> what we know about the terminal
        self.seen = {}    # address -> (state, status) already recorded
        self.since = {}   # address -> instant of the last recorded change

    def prime(self, previous):
        """Start from what is already recorded ({address: (state, status, instant)}, from last_state()):
        so the initial snapshot does not repeat rows of terminals that did not change."""
        for addr, (state, status, instant) in previous.items():
            self.seen[addr] = (state or "", status or "")
            if instant is not None:
                self.since[addr] = instant

    def line(self, text, now, date=""):
        """Process one line of `hc events --json`; returns the list of rows to write."""
        try:
            ev = json.loads(text)
        except ValueError:
            return []
        if not isinstance(ev, dict):
            return []
        rows = []
        # 1) Initial snapshot: {"terminals": [...]}
        for t in ev.get("terminals") or []:
            if isinstance(t, dict) and t.get("address"):
                self.info[t["address"]] = dict(t)
                self._record(t["address"], now, date, rows)
        # 2) Single events: {"method": "event", "params": {type, terminal, data}}
        p = ev.get("params") if ev.get("method") == "event" else None
        if not isinstance(p, dict):
            return rows
        data = p.get("data") if isinstance(p.get("data"), dict) else {}
        addr = p.get("terminal")
        if not addr:
            return rows
        kind = p.get("type")
        if kind == "removed":
            self.info.pop(addr, None)
            self.seen.pop(addr, None)
            self.since.pop(addr, None)
            return rows
        t = self.info.setdefault(addr, {"address": addr})
        if kind == "created":
            t.update(data)
        elif kind == "status":
            t["status"] = data.get("status")      # status of the AGENT (working, done…)
        elif kind == "labels":
            t["labels"] = data.get("labels") or {}
        elif kind == "finished":
            t["state"] = "finished"               # state of the TERMINAL
        else:
            return rows   # foreground, size, title, turn, heartbeat…: they do not change what we record
        self._record(addr, now, date, rows)
        return rows

    def _record(self, addr, now, date, rows):
        if is_remote(addr):
            return  # the other machine's terminal: it records its own
        t = self.info.get(addr) or {}
        status, app = _status(t.get("status"))
        if status is None and t.get("state") == "live" and addr not in self.seen:
            return  # terminal without an agent (plain shell): not interesting
        key = (t.get("state") or "", status or "")
        if self.seen.get(addr) == key:
            return
        before = self.since.get(addr)
        self.seen[addr] = key
        self.since[addr] = now
        ours = "my.owner" in (t.get("labels") or {})
        parent = t.get("parent") or ""
        rows.append([date, addr, safe_name(t.get("name"), self.salt, self.private) if ours else "", REMOTE if is_remote(parent) else parent,
                     t.get("state") or "", status or "", app or "",
                     "" if before is None else round(now - before)])


PEER_COLUMNS = ["date", "terminal", "peer", "change", "direction", "count"]
_PRIMED_CUT = -1   # primed from the CSV: the link was cut, at a minute the CSV does not keep


def _cut_after_last(e):
    """The cut that hides the link now (later than its last message, with the clocks' margin), or None."""
    return e["cut"] if e["cut"] is not None and e["cut"] >= e["last"] - peers.CUT_MARGIN else None


class PeerAudit:
    """Changes of the my.peer.* and my.orchestrator labels of this machine's terminals. line() is pure: no I/O."""

    def __init__(self, salt):
        self.salt = salt   # required: without it, a short host name could be guessed back from its hash
        self.known = {}   # address -> {peer: (direction, count, cut)}
        self.orch = {}    # address -> True if it carries my.orchestrator=1

    def prime(self, previous):
        """Start from what is already recorded (from last_peers()): a restart does not repeat old changes."""
        known, orch = previous
        self.known = {a: dict(p) for a, p in known.items()}
        self.orch = dict(orch)

    def peer(self, key):
        """The peer column of a my.peer.* key, or None: never a name (an @<host> becomes a salted hash)."""
        kt = peers.parse_key(key)
        if not kt:
            return None
        end, t = kt
        # "host:" keeps the hash of a host apart from the hash of an agent name equal to it (same salt).
        return peers.peer_id("@" + _hash("host:" + end[1:], self.salt) if end.startswith("@") else end, t)

    def line(self, text, date=""):
        """Process one line of `hc events --json`; returns the peer-log rows to write."""
        try:
            ev = json.loads(text)
        except ValueError:
            return []
        if not isinstance(ev, dict):
            return []
        rows = []
        for t in ev.get("terminals") or []:
            if isinstance(t, dict) and isinstance(t.get("address"), str):
                self._see(t["address"], t.get("labels"), date, rows)
        p = ev.get("params") if ev.get("method") == "event" else None
        if not isinstance(p, dict) or not isinstance(p.get("terminal"), str):
            return rows
        data = p.get("data") if isinstance(p.get("data"), dict) else {}
        if p.get("type") == "removed":
            self.known.pop(p["terminal"], None)
            self.orch.pop(p["terminal"], None)
        elif p.get("type") in ("labels", "created") and "labels" in data:
            self._see(p["terminal"], data.get("labels"), date, rows)
        return rows

    def _see(self, addr, labels, date, rows):
        if not peers.T.match(addr):
            return   # only this machine's terminals (tNN): another machine's ("<machine>/tNN") records its own
        labels = labels if isinstance(labels, dict) else {}
        now = {}
        for k, v in labels.items():
            pid, e = self.peer(k), peers.parse_value(v)
            if pid and e:
                now[pid] = (e["d"], e["n"], _cut_after_last(e))
        before = self.known.get(addr, {})
        for pid in sorted(now):
            d, n, cut = now[pid]
            old = before.get(pid)
            moved = old is None or old[:2] != (d, n)
            if moved:
                rows.append([date, addr, pid, "message", d, n])
            if cut is not None and (moved or old[2] not in (cut, _PRIMED_CUT)):
                # also after a message that the cut still hides (2 min margin): the last row of a pair says
                # whether it is cut, which is what prime() reads back after a restart
                rows.append([date, addr, pid, "cut", d, n])
        for pid in sorted(set(before) - set(now)):
            rows.append([date, addr, pid, "purged", "", ""])
        self.known[addr] = now
        orch = labels.get(peers.ORCHESTRATOR) == "1"
        if orch != self.orch.get(addr, False):
            rows.append([date, addr, "", "orchestrator-set" if orch else "orchestrator-cleared", "", ""])
        self.orch[addr] = orch


def last_peers(*paths):
    """({address: {peer: (direction, count, cut)}}, {address: orchestrator}) from the peer log's rows, file
    after file (the later one wins). A file it cannot read or parse is skipped: the audit never stops the log."""
    known, orch = {}, {}
    for path in paths:
        try:
            _read_peers(path, known, orch)
        except (OSError, ValueError, csv.Error):   # UnicodeDecodeError is a ValueError
            pass
    return known, orch


def _read_peers(path, known, orch):
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            addr, pid, change = r.get("terminal"), r.get("peer"), r.get("change")
            if not addr:
                continue
            if change in ("orchestrator-set", "orchestrator-cleared"):
                orch[addr] = change == "orchestrator-set"
            elif pid and change == "purged":
                known.get(addr, {}).pop(pid, None)
            elif pid and change in ("message", "cut") and peers.INT.match(r.get("count") or ""):
                known.setdefault(addr, {})[pid] = (r.get("direction") or "", int(r["count"]),
                                                   _PRIMED_CUT if change == "cut" else None)


def write(path, rows, columns=COLUMNS):
    """Open, append and close on every batch: if someone deletes or replaces the file (git stash,
    checkout, a rebase with autostash…), the next row creates a new one instead of writing to a
    deleted file without anyone noticing."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(columns)
        for row in rows:
            w.writerow(row)


def last_state(path):
    """{address: (state, status, instant)} from each terminal's last row in the CSV."""
    previous = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if not r.get("terminal"):
                    continue
                try:
                    instant = time.mktime(time.strptime(r.get("date") or "", "%Y-%m-%d %H:%M:%S"))
                except (ValueError, OverflowError):
                    instant = None
                previous[r["terminal"]] = (r.get("state") or "", r.get("status") or "", instant)
    except OSError:
        pass
    return previous


# ---- Resume after a restart (OSC 7577) --------------------------------------------------------
# A small version of what claude/statusline.py does for Claude Code: the program running in the
# terminal declares with which argv and in which folder to relaunch it; signed with OSC7577_TOKEN
# (herdr puts it in the terminal's environment; it is never written anywhere).

def osc7577(token, pid, argv, cwd, now=None):
    import base64
    b64 = lambda s: base64.b64encode(s.encode("utf-8")).decode("ascii")
    body = f"pid={pid}:time={int(time.time() if now is None else now)}:argv=" + ",".join(b64(a) for a in argv) + ":cwd=" + b64(cwd)
    mac = hashlib.sha256(f"{body}:{token}".encode("utf-8")).hexdigest()
    return f"\x1b]7577;{body}:mac={mac}\x07"


def declare_resume():
    """Ask herdr to relaunch this terminal with this same Python and script if it loses it."""
    token = os.environ.get("OSC7577_TOKEN")
    if not token:
        return False
    seq = osc7577(token, os.getpid(), [sys.executable or "python3", "-I", os.path.realpath(__file__)], REPO)
    # "w", not "a", on the copy of stdout: Windows' fdopen refuses "a" there (ValueError).
    for opener in (lambda: open("/dev/tty", "a", encoding="utf-8"), lambda: os.fdopen(os.dup(1), "w", encoding="utf-8")):
        try:
            with opener() as t:
                if not t.isatty():
                    continue
                t.write(seq)
                t.flush()
            return True
        except (OSError, ValueError):   # a failed opener never stops the log (native Windows: no /dev/tty)
            continue
    return False


def local_path():
    """Where the live log is written: outside the repo (MY_HERDR_AGENT_LOG_CSV overrides it)."""
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.environ.get("MY_HERDR_AGENT_LOG_CSV") or os.path.join(state, "my-herdr", "agent-log.csv")


def peer_path():
    """The live peer log: always next to the agent log."""
    return os.path.join(os.path.dirname(os.path.abspath(local_path())), "peer-log.csv")


def open_events(cmd=("hc", "events", "--json")):
    """Follow `hc events`. hc writes UTF-8: say so, or native Windows decodes it as cp1252 and the
    log dies at the first byte that has no cp1252 character."""
    return subprocess.Popen(list(cmd), stdout=subprocess.PIPE, text=True, bufsize=1,
                            encoding="utf-8", errors="replace")


def main():
    fb = preferences.here(machine())
    if fb.mode == "off":    # also a choice that cannot be read
        print("agent log: not started: " + (fb.problem or "fric is off on this computer"), file=sys.stderr)
        return 0
    path = local_path()
    write(path, [])
    declare_resume()
    log = AgentLog(local_salt(), is_private())
    # Prime from the synced copy in the repo too: right after the move the local file may be empty.
    previous = last_state(os.path.join(fb.root, machine(), "agent-log.csv"))
    previous.update(last_state(path))
    log.prime(previous)
    ppath = peer_path()
    audit = PeerAudit(log.salt)
    # Also from the copy in the repo (personal only): a lost local file does not record every live link again.
    audit.prime(last_peers(os.path.join(fb.root, machine(), "peer-log.csv"), ppath))
    proc = open_events()
    for line in proc.stdout:
        date = time.strftime("%Y-%m-%d %H:%M:%S")
        rows = log.line(line, time.time(), date)
        if rows:
            write(path, rows)
        try:   # the audit is secondary: a failure (the file locked by another program on Windows) never stops the log
            prows = audit.line(line, date)
            if prows:
                write(ppath, prows, PEER_COLUMNS)
        except (OSError, ValueError) as e:
            print(f"peer-log: {type(e).__name__}: {e}", file=sys.stderr)
    return proc.wait()

if __name__ == "__main__":
    if sys.argv[1:] == ["--src"]:   # fric's note field: one word, never a failure
        try:
            print(src(salt=local_salt()))
        except Exception:
            print("user")
        sys.exit(0)
    sys.exit(main())
