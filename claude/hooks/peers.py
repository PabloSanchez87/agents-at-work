"""Peer links: the shared format.

A session keeps one label per peer on its own terminal:
  key   my.peer.<core8>.<t>  or  my.peer.@<host>.<t>   (glossary; <t> follows the last `.`)
  value 1.<d>.<since>.<last>.<n>.<turn>.<cut>
        1 = layout version; d = o (last event was a send) or i (received); since, last, cut = Unix minutes;
        n = count; turn = the target's turn on our last send; "-" = unknown or empty (cut "-" = none).
A reader ignores a key or value it cannot parse. No `/`, `<`, `>` in the value: it goes through sh, Git Bash and
PowerShell. Pure functions only (no hc, no clock): the hooks and scripts/my_name.py pass the data in, and the
mods' peers.js runs the same cases (tests/fixtures/peer-links-cases.json).
"""
import json, os, re

PREFIX = "my.peer."
VERSION = "1"
DEFAULTS = {"active_minutes": 10, "resting_hours": 2, "purge_hours": 24}
ORCHESTRATOR = "my.orchestrator"   # only the user's command writes it; a link with it is kept until the purge
CUT_MARGIN = 2   # minutes: a message counts as after a cut only past this margin (clocks of two machines)
T = re.compile(r"t[0-9][0-9a-z]*\Z")
CORE8 = re.compile(r"[0-9a-f]{8}\Z")
HOST = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?\Z")
INT = re.compile(r"[0-9]{1,12}\Z")


# ---------- keys ----------
def make_key(end, t):
    """end: a core8 or "@<host>"."""
    return f"{PREFIX}{end}.{t}"


def parse_key(k):
    """(end, t) of a my.peer.* key, else None. end is a core8 or "@<host>"."""
    if not isinstance(k, str) or not k.startswith(PREFIX):
        return None
    end, _, t = k[len(PREFIX):].rpartition(".")
    if not T.match(t):
        return None
    if end.startswith("@") and HOST.match(end[1:]) or CORE8.match(end):
        return end, t
    return None


def peer_id(end, t):
    """The id a pair is computed with: "<core8>.<t>" or "@<host>.<t>"."""
    return f"{end}.{t}"


# ---------- values ----------
def _num(x, empty_ok):
    if x == "-" and empty_ok:
        return None
    return int(x) if INT.match(x) else False


def parse_value(v):
    """{"d", "since", "last", "n", "turn", "cut"} (turn and cut may be None), else None."""
    if not isinstance(v, str):
        return None
    f = v.split(".")
    if len(f) != 7 or f[0] != VERSION or f[1] not in ("o", "i"):
        return None
    since, last, n = (_num(x, False) for x in f[2:5])
    turn, cut = _num(f[5], True), _num(f[6], True)
    if False in (since, last, n, turn, cut) or n < 1:
        return None
    return {"d": f[1], "since": since, "last": last, "n": n, "turn": turn, "cut": cut}


def format_value(e):
    dash = lambda x: "-" if x is None else str(int(x))
    return ".".join([VERSION, e["d"], str(int(e["since"])), str(int(e["last"])), str(int(e["n"])),
                     dash(e.get("turn")), dash(e.get("cut"))])


# ---------- thresholds (~/.config/my-herdr/peers.json) ----------
def thresholds_from_text(text):
    """The thresholds from the file's text (None: no file). A missing or bad key or value (not a number above 0)
    uses the default of that key; a file that is not a JSON object (NaN and Infinity are not JSON, as in
    JavaScript's JSON.parse) uses every default. A UTF-8 BOM is fine."""
    out = dict(DEFAULTS)
    try:
        d = json.loads(text.lstrip("\ufeff"), parse_constant=_not_json) if isinstance(text, str) else None
    except ValueError:
        d = None
    if isinstance(d, dict):
        for k in DEFAULTS:
            v = d.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float("inf"):   # 1e999 is inf
                out[k] = v
    return out


def _not_json(name):
    raise ValueError(name)


def thresholds_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "my-herdr", "peers.json")


def load_thresholds(path=None):
    try:
        with open(path or thresholds_path(), encoding="utf-8-sig") as f:
            return thresholds_from_text(f.read())
    except (OSError, ValueError):
        return dict(DEFAULTS)


# ---------- writing ----------
def expired(e, now, th):
    """Whether the entry is old enough to purge (its last message more than purge_hours ago)."""
    return now - e["last"] >= th["purge_hours"] * 60


def record(e, d, now, th, turn=None):
    """The entry after one message (d "o" sent, "i" received) at minute now. An expired or missing entry starts
    again; within purge_hours it keeps its since and count. turn: the target's turn on a send."""
    if e is None or expired(e, now, th):
        return {"d": d, "since": now, "last": now, "n": 1, "turn": turn if d == "o" else None, "cut": None}
    return {"d": d, "since": min(e["since"], now), "last": max(e["last"], now), "n": e["n"] + 1,
            "turn": turn if d == "o" else None, "cut": e.get("cut")}


def mark_cut(e, now):
    return dict(e, cut=now)


def purge_keys(labels, now, th):
    """The my.peer.* keys of labels whose entries expired (removed when writing)."""
    out = []
    for k, v in (labels or {}).items():
        e = parse_value(v) if parse_key(k) else None
        if e and expired(e, now, th):
            out.append(k)
    return out


# ---------- reading: the state of each pair ----------
def entries(tid, labels, hosts=None):
    """{peer id: entry} of one terminal's labels. hosts: {host: core8}, to read @<host> keys as the core."""
    out = {}
    for k, v in (labels or {}).items():
        kt, e = parse_key(k), parse_value(v)
        if not kt or not e:
            continue
        end, t = kt
        if end.startswith("@") and (hosts or {}).get(end[1:]):
            end = hosts[end[1:]]
        pid = peer_id(end, t)
        if pid != tid and (pid not in out or e["last"] > out[pid]["last"]):
            out[pid] = e
    return out


def core_of(pid):
    end = pid.rsplit(".", 1)[0]
    return None if end.startswith("@") else end


def links(terminals, now, th=None, cores=None, hosts=None):
    """The pairs seen in the terminals' labels: {"<a>|<b>" (sorted): {"state", "since", "last", "n"}}.
    terminals: {"<core8>.<t>": {"labels", "status", "turn"}}, the live terminals seen.
    cores: {core8: True if its machine is connected}; this core and every core whose terminals are listed in
    full go in it. A peer of a connected core missing from terminals has ended; of a core not connected, it is
    offline; of an unknown core or an @<host>, only the clock counts.
    state: active, resting, offline or hidden. Past resting_hours a link is hidden, except an offline
    one (it stays offline) and one with an orchestrator (label my.orchestrator=1 on either end: it stays
    resting); past purge_hours every link is hidden."""
    th, cores = th or DEFAULTS, cores or {}
    sides = {}
    for tid, t in terminals.items():
        for pid, e in entries(tid, (t or {}).get("labels"), hosts).items():
            sides.setdefault(tuple(sorted((tid, pid))), {})[tid] = (pid, e)
    out = {}
    for (a, b), held in sides.items():
        es = [dict(e, since=min(e["since"], now), last=min(e["last"], now),   # a future time counts as now
                   cut=None if e["cut"] is None else min(e["cut"], now), target=pid)
              for pid, e in held.values()]
        last = max(e["last"] for e in es)
        cuts = [e["cut"] for e in es if e["cut"] is not None]
        age = now - last
        ended = any(cores.get(core_of(x)) and x not in terminals for x in (a, b))
        offline = any(core_of(x) in cores and not cores[core_of(x)] for x in (a, b))
        kept = any(((terminals.get(x) or {}).get("labels") or {}).get(ORCHESTRATOR) == "1" for x in (a, b))
        if ended or (cuts and max(cuts) >= last - CUT_MARGIN) or age >= th["purge_hours"] * 60:
            state = "hidden"
        elif offline:
            state = "offline"
        elif age >= th["resting_hours"] * 60 and not kept:
            state = "hidden"
        elif age < th["active_minutes"] or any(busy_on_our_turn(e, terminals.get(e["target"])) for e in es):
            state = "active"
        else:
            state = "resting"
        out[f"{a}|{b}"] = {"state": state, "since": min(e["since"] for e in es), "last": last,
                           "n": max(e["n"] for e in es)}
    return out


def busy_on_our_turn(e, target):
    """Our last event was a send and its target is still working on the turn that send returned."""
    return (e["d"] == "o" and e["turn"] is not None and isinstance(target, dict)
            and target.get("status") == "working" and target.get("turn") == e["turn"])
