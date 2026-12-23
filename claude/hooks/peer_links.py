#!/usr/bin/env python3
"""Peer links: which sessions have written to each other, kept as labels.

One script for three hooks; each writes my.peer.* labels only on this session's own terminal ($HC_TERMINAL_ID).

PostToolUse of Bash (the send side): after a command with `hc send`, writes one label for each peer it sent to
(format: claude/hooks/peers.py). It counts a send only when it reads it
without doubt: every `hc send` of the command has its target written as is (no variable, no substitution, not
inside `sh -c`), names a single live terminal (a bare name: of this machine only), is not anonymous (no
`HC_TERMINAL_ID=` nor `env -u HC_TERMINAL_ID` before it), its segment has no redirection nor `&` nor `|` nor a
redirected `( … )`/`{ … }`, and the output carries one send result (a JSON object with the key `started`) per
`hc send`, paired in order. A message whose text mentions `hc send` still counts: those mentions are not sends.
Otherwise it records nothing: the receiving side catches it.

UserPromptSubmit (the receive side): when the prompt starts with `<hc from="…">` (after leading blanks and a
first `<pasted_content id="…">` line, which Claude Code adds to long texts), records a received message from that
`from` (`[<host>/]<t>[ <name>]`: only the first word counts; a <t> outside the label rules, or a too long one,
records nothing; the host of a linked machine becomes its core id, any other must fit the key rules). The core writes that tag; with `notes = false` in its config.toml there is none and nothing is caught
here. A message held behind a draft is pasted after it and is not counted. A host no linked machine has is kept
as @<host> (the one-way side). The body of the message is never read.

SessionStart with source "clear" (`/clear` is a new session in the same terminal): marks a cut on every peer
entry of this terminal, so its links stop showing until a new message. The cut is written CUT_MARGIN + 1 minutes
back: a message from this minute on shows the link again (Remove link writes the current minute instead, so a
message in flight within the margin does not bring back a link the user just removed).

Sends and messages to oneself, from or to a non-agent or between ancestor and descendant are not peers
(hc_common.peer_excluded). It writes only what peers.py reads back, and purges this terminal's expired entries
when it writes. If any hc call fails it writes nothing.

The orchestrator: on UserPromptSubmit and on SessionStart (any source) this hook also says
whether the session is in the group of an orchestrator the user marked with `my-orchestrator` (label
my.orchestrator=1 on its terminal): one `hc ls --label my.orchestrator=1`, nothing more when it is empty. The group
of an orchestrator: the main sessions (no parent) with a direct, visible link to it (peers.links; not transitive).
A member gets one factual context line (additionalContext) and the user sees it too (systemMessage); the
orchestrator gets its own line with its linked sessions. On UserPromptSubmit only when it differs from the
label my.orchestrator-seen on its own terminal (what was announced last), and the answer is cached per terminal
for CACHE_S seconds (~/.cache/my-herdr/orchestrator/<terminal>.json), so most prompts run no hc; on SessionStart
always when there is one, ignoring the cache. A machine that is not connected means unknown: nothing changes.

PostToolUse also warns the agent (additionalContext) when a send result says `"started": false`: the target
reports status but did not go `working` within a few seconds, so the message may never have gone in
(sends to an idle agent of another machine were lost that way, and the sender believed they had arrived). `null` (the
program does not report status) says nothing. The warning needs no hc call and does not depend on reading the
targets: only when the command is read without doubt and each result pairs with one of its sends (a JSON line another
command printed makes none), with statuses as fixed text (the output is data). Input is capped (MAX_*).

A send this side reads without doubt from a child to its own parent, started there, also appends one `hc-send` row to the local
reports.csv (claude/hooks/decision_log.py, beside decision-log.csv), so `my-retro` counts real reports.

Never blocks, always exits 0; prints nothing but the orchestrator's JSON output and the not-started warning. The send side returns before
starting any process when the command has no `hc send`.
"""
import json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out: peers, hc_common


SEND = re.compile(r"\bhc(?:\.exe)?\b(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+send\b")   # also `hc --timeout 5 send`
TARGET = re.compile(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?\Z")
REDIRECT = re.compile(r"^[0-9]*(>|>>|>\||<|<<|<<<|&>|&>>|>&|<&)")
SEND_VALUE_OPTS = {"--if", "--timeout"}
PASTED = re.compile(r'<pasted_content id="[^"\n]*">[ \t]*\r?\n')
FROM = re.compile(r'<hc from="([^"]*)"')
# A send result's status, in the warning: fixed text only (the output is data, never copied into the context).
STATUS_TEXT = {"idle": "idle", "done": "done", "blocked": "blocked", "error": "error", "working": "working"}
MAX_LOST = 5
MAX_EVENT = 8 << 20   # the hook's input: past it, nothing is read
MAX_OUT, MAX_LINE, MAX_RESULTS, MAX_TARGET = 65536, 4096, 64, 80   # stdout read, a result line, results, a target
MAX_HOST, MAX_T = 253, 16   # a forged tag must not write a huge key (the readers set no length limit)


def send_targets(cmd):
    """The target of each `hc send` of the command, in order, or None when any is in doubt."""
    from remote_gate import HC_VALUE_OPTS, substitutions, words
    from publish_gate import base, strip_wrappers
    toks = words(cmd)
    if toks is None or any(SEND.search(code) for code in substitutions(cmd)):
        return None   # unreadable, or a send whose output goes into a $(...) or `...`
    if any(REDIRECT.match(b) for a, b in zip(toks, toks[1:]) if a in (")", "}")):
        return None   # `(hc send t x) > f`: the output goes elsewhere
    segs, cur = [], []
    for t in toks + [";"]:
        if t and set(t) <= set(";&|()"):
            if cur:
                segs.append((cur, t))
            cur = []
        else:
            cur.append(t)
    targets, mentions = [], 0
    for raw, sep in segs:
        w = strip_wrappers(raw)
        if not w or base(w[0]) != "hc":
            continue
        i, sub = 1, None
        while i < len(w) and w[i].startswith("-"):
            i += 2 if w[i] in HC_VALUE_OPTS else 1
        if i < len(w):
            sub = w[i]
        if sub != "send":
            continue
        if sep in ("&", "|", "|&", ")") or any(REDIRECT.match(x) for x in w) \
                or any("HC_TERMINAL_ID" in x for x in raw[:len(raw) - len(w)]):
            return None   # redirected, in the background, in a subshell, or anonymous
        i += 1
        while i < len(w) and w[i].startswith("-"):
            i += 2 if w[i] in SEND_VALUE_OPTS else 1
        if i >= len(w) or not TARGET.match(w[i]):
            return None
        targets.append(w[i])
        mentions += sum(len(SEND.findall(x)) for x in w[i + 1:])   # "... answer with one hc send line"
    # Every other `hc send` the text names must be one read here (not in `sh -c`, a loop's variable...).
    return targets if targets and len(targets) + mentions == len(SEND.findall(cmd)) else None


def send_results(out):
    """The send results (JSON objects with `started`) in the first MAX_OUT characters of the output, lines over
    MAX_LINE skipped; None past MAX_RESULTS (more than any command here sends: nothing can be paired)."""
    res = []
    for line in (out or "")[:MAX_OUT].splitlines():
        s = line.strip()
        if not s.startswith("{") or len(s) > MAX_LINE:
            continue
        try:
            d = json.loads(s)
        except ValueError:
            continue
        if isinstance(d, dict) and "started" in d:
            res.append(d)
            if len(res) > MAX_RESULTS:
                return None
    return res


def stdout_of(resp):
    if isinstance(resp, dict):
        v = resp.get("stdout")
        return v if isinstance(v, str) else ""
    return resp if isinstance(resp, str) else ""


def target_terminal(target, terminals, machine):
    """The one live terminal `hc send <target>` reached, else None. `<m>/<x>` goes through find_terminal (m may be
    a host or ssh target); a bare name or address only matches this machine's terminals, and two with the same
    name match none: how hc resolves a repeated name is not in reference/, so in doubt, nothing."""
    import hc_common
    if "/" in target:
        x = hc_common.find_terminal(target, terminals, machine)
        return x if x and x.get("state", "live") == "live" else None
    found = [x for x in terminals or [] if isinstance(x, dict) and x.get("state", "live") == "live"
             and "/" not in (x.get("address") or "/") and target in (x.get("address"), x.get("name"))]
    return found[0] if len(found) == 1 else None


def updates(me, sends, ls, machines, cm, labels, now, th):
    """{label: value} to write on this terminal (value "" removes): the entries of the sends, then the purge.
    sends: [(target as written, send result)]; ls, machines: `hc ls`, `hc machine ls`."""
    import hc_common, peers
    terminals = ls.get("terminals") if isinstance(ls, dict) else None
    machine = lambda m: hc_common.machine_name(m, hc=lambda *a: machines)
    out = {}
    for k in peers.purge_keys(labels, now, th):
        out[k] = ""
    for target, res in sends:
        x = target_terminal(target, terminals, machine)
        if not x or hc_common.peer_excluded(me, x.get("address"), terminals, cm):
            continue
        end, _, t = hc_common.canon(x["address"], cm).rpartition(".")
        k = peers.make_key(end, t)
        cur = peers.parse_value(out.get(k) or (labels or {}).get(k))
        turn = res.get("turn") if isinstance(res.get("turn"), int) and not isinstance(res.get("turn"), bool) else None
        v = peers.format_value(peers.record(cur, "o", now, th, turn))
        if not peers.parse_value(v):   # a turn out of range: record it without one
            v = peers.format_value(peers.record(cur, "o", now, th, None))
        if peers.parse_key(k) and peers.parse_value(v):   # never write what a reader would ignore
            out[k] = v
    return out


def not_started_notice(targets, results):
    """The PostToolUse output that warns about sends whose result says `"started": false`, or None.
    Only when every result pairs with an `hc send` target read without doubt from the command (targets): a JSON
    line some other command printed cannot make a warning. Statuses become fixed text, targets are cut to
    MAX_TARGET and the list to MAX_LOST."""
    if not targets or not results or len(targets) != len(results):
        return None
    lost = [(t, r) for t, r in zip(targets, results) if r.get("started") is False]
    if not lost:
        return None
    status = lambda r: STATUS_TEXT.get(r.get("status"), "unknown") if isinstance(r.get("status"), str) else "unknown"
    named = ", ".join(f"{t[:MAX_TARGET]} (status {status(r)})" for t, r in lost[:MAX_LOST])
    if len(lost) > MAX_LOST:
        named += f" and {len(lost) - MAX_LOST} more"
    msg = (f"hc send returned started:false for {named}: the agent there did not start working on it, so the "
           "message may not have arrived. Check with `hc read <terminal> --lines 40`; if it is not there, send it "
           "once more (`hc send --wait` reports how that turn ended). Do not report it as delivered until you see it.")
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}}


def on_send(d):
    ti = d.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if d.get("tool_name") != "Bash" or not isinstance(cmd, str) or not SEND.search(cmd):
        return
    me = own_terminal()
    targets = send_targets(cmd)
    results = send_results(stdout_of(d.get("tool_response")))
    if results is None:
        return
    notice = not_started_notice(targets, results)
    if notice:
        print(json.dumps(notice))   # ASCII escapes: any console code page
        sys.stdout.flush()          # before any hc call: the labels below may fail
    if not me or not targets or len(results) != len(targets):
        return
    import peers
    st = read_state(me)
    if not st:
        return
    ls, machines, cm, mine, labels = st
    reported = to_parent(mine, targets, results, ls, machines, cm)
    kv = updates(mine.get("address") or me, list(zip(targets, results)), ls, machines, cm, labels,
                 int(time.time() // 60), peers.load_thresholds())
    if kv:
        hc_label(me, kv)
    if reported:
        report_row(me)


def to_parent(mine, targets, results, ls, machines, cm):
    """True when this session is a child and one of its sends reached its parent and started there (a parent
    is a Claude Code session, which reports its status: `started` null or false is not a report)."""
    import hc_common
    parent = mine.get("parent") if isinstance(mine, dict) else None
    if not isinstance(parent, str) or not parent:
        return False
    terminals = ls.get("terminals") if isinstance(ls, dict) else None
    machine = lambda m: hc_common.machine_name(m, hc=lambda *a: machines)
    want = hc_common.canon(parent, cm)
    if want is None:
        return False
    for target, res in zip(targets, results):
        if res.get("started") is not True:
            continue
        x = target_terminal(target, terminals, machine)
        if x and x.get("address") and hc_common.canon(x["address"], cm) == want:
            return True
    return False


def report_row(me):
    """reports.csv row `hc-send`, in a daemon thread waited for at most 0.25 s: never a slow hook."""
    try:
        import threading

        def write():
            import decision_log
            decision_log.record_report("hc-send", me)
        t = threading.Thread(target=write, daemon=True)
        t.start()
        t.join(0.25)
    except Exception:
        pass


def read_state(me):
    """(hc ls, hc machine ls, cores, hc get of this terminal, its labels), or None. hc does not answer: nothing
    (so a pair never ends up with two keys); stops at the first failure."""
    import hc_common
    ls = hcj("ls")
    machines = hcj("machine", "ls") if isinstance(ls, dict) else None
    cm = hc_common.cores(hcj("server", "status"), machines) if isinstance(machines, dict) else None
    mine = hcj("get", me) if cm else None
    if not isinstance(mine, dict):
        return None
    labels = mine.get("labels") if isinstance(mine.get("labels"), dict) else {}
    return ls, machines, cm, mine, labels


# ---------- receive side (UserPromptSubmit) ----------
def sender(prompt):
    """The hc address in the `from` of a prompt that starts with an <hc> tag (`t5f`, `<host>/t5f`, host in lower
    case), else None. Leading blanks (a one-space draft, as herdr/mods/my-tabs/bang.js reads it) and a first
    <pasted_content id="…"> line are skipped. The host is checked only for its length here: a linked machine's
    becomes its core id, and an @<host> key is checked by peers.parse_key before writing."""
    if not isinstance(prompt, str) or "<hc from=" not in prompt:
        return None
    s = prompt.lstrip()
    m = PASTED.match(s)
    if m:
        s = s[m.end():]
    m = FROM.match(s)
    first = m.group(1).split() if m else []
    if not first:
        return None
    import peers
    host, slash, t = first[0].rpartition("/")
    if not peers.T.match(t) or len(t) > MAX_T or slash and not 0 < len(host) <= MAX_HOST or "/" in host:
        return None
    return f"{host.lower()}/{t}" if slash else t


def receive_updates(me, frm, ls, cm, labels, now, th):
    """{label: value} to write on this terminal after a message from hc address frm: the purge, then its entry."""
    import hc_common, peers
    out = {k: "" for k in peers.purge_keys(labels, now, th)}
    terminals = ls.get("terminals") if isinstance(ls, dict) else None
    pid = hc_common.canon(frm, cm)
    if not pid or hc_common.peer_excluded(me, frm, terminals, cm):
        return out
    end, _, t = pid.rpartition(".")
    k = peers.make_key(end, t)
    v = peers.format_value(peers.record(peers.parse_value((labels or {}).get(k)), "i", now, th))
    if peers.parse_key(k) and peers.parse_value(v):   # never write what a reader would ignore
        out[k] = v
    return out


def own_terminal():
    """$HC_TERMINAL_ID, or None outside herdr or in a nested Claude Code session (hc_common.own_terminal)."""
    import hc_common
    return hc_common.own_terminal()


def on_receive(d):
    """Records a received message; True when it wrote a peer entry for it."""
    me = own_terminal()
    frm = sender(d.get("prompt")) if me else None
    if not frm:
        return False
    import peers
    st = read_state(me)
    if not st:
        return False
    ls, _, cm, mine, labels = st
    kv = receive_updates(mine.get("address") or me, frm, ls, cm, labels, int(time.time() // 60),
                         peers.load_thresholds())
    if kv:
        hc_label(me, kv)
    return any(v and peers.parse_key(k) for k, v in kv.items())


# ---------- /clear (SessionStart, source "clear") ----------
def cut_updates(labels, now, th):
    """{label: value}: the purge, and a cut on every other peer entry that hides what came before minute now and
    lets a message from minute now on show the link (cut + CUT_MARGIN < now; peers.links hides a link while its
    newest cut >= its last message - CUT_MARGIN)."""
    import peers
    out = {k: "" for k in peers.purge_keys(labels, now, th)}
    for k, v in (labels or {}).items():
        e = peers.parse_value(v) if k not in out and peers.parse_key(k) else None
        if e:
            out[k] = peers.format_value(peers.mark_cut(e, now - peers.CUT_MARGIN - 1))
    return out


def on_start(d):
    me = own_terminal()
    if d.get("source") != "clear" or not me:
        return
    import peers
    mine = hcj("get", me)
    labels = mine.get("labels") if isinstance(mine, dict) else None
    if not isinstance(labels, dict):
        return
    kv = cut_updates(labels, int(time.time() // 60), peers.load_thresholds())
    if kv:
        hc_label(me, kv)


def hc_label(t, kv):
    import subprocess
    if not budget_left():
        return
    try:
        subprocess.run(["hc", "label", t, *[f"{k}={v}" for k, v in kv.items()]], capture_output=True,
                       timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


# ---------- the orchestrator ----------
ORCH = "my.orchestrator"
SEEN = "my.orchestrator-seen"
CACHE_S = 60          # seconds an answer is kept per terminal
CORES_S = 600         # seconds the core ids (hc server status + hc machine ls) are kept
BUDGET_S = 30         # an hc call (5 s at most) starts only this long after the hook started: its timeout is 40 s
NOT_NAME = re.compile(r"[^a-z0-9_.-]")   # what my-name allows in a name
ADDRESS = re.compile(r"(?:[A-Za-z0-9_.-]+/)?t[0-9][0-9a-z]*\Z")
SEEN_VALUE = re.compile(r"[0-9a-f]{10}(\.[0-9a-f]{8})*\Z")
RULES = '(herdr-machines skill, "Orchestrator")'
END = "This session is no longer in an orchestrator's linked group."
UNKNOWN = "unknown"
_deadline = None      # set by main(); tests call the functions without a budget


def budget_left():
    return _deadline is None or time.monotonic() + 5 <= _deadline


def hcj(*args):
    """hc_common.hc_json within the hook's budget (None past it: the hook must end before its timeout)."""
    import hc_common
    return hc_common.hc_json(*args) if budget_left() else None


def cache_path(me):
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr",
                        "orchestrator", me + ".json")


def load_cache(me):
    try:
        with open(cache_path(me), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return {"v": 1}
    if not isinstance(c, dict) or c.get("v") != 1:
        return {"v": 1}
    for k in ("at", "cores_at"):   # a number or nothing: a broken file must not silence every prompt
        if k in c and (isinstance(c[k], bool) or not isinstance(c[k], (int, float))):
            del c[k]
    for k in ("seen", "said"):
        if k in c and not isinstance(c[k], str):
            del c[k]
    return c


def save_cache(me, c):
    p = cache_path(me)
    tmp = f"{p}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f)
        os.replace(tmp, p)
    except OSError:
        try:
            os.remove(tmp)   # os.replace fails on Windows while another process has the file open
        except OSError:
            pass


def cached_cores(cache, now_s):
    """hc_common.cores (without "connected": that comes from hc ls), kept CORES_S seconds in the cache."""
    import hc_common
    cm = cache.get("cores")
    if isinstance(cm, dict) and 0 <= now_s - (cache.get("cores_at") or 0) < CORES_S \
            and all(isinstance(cm.get(k), (dict, str)) for k in ("own", "names", "machine")):
        return cm
    status = hcj("server", "status")
    machines = hcj("machine", "ls") if isinstance(status, dict) else None
    cm = hc_common.cores(status, machines)
    if not cm:
        return None
    cm = {k: cm[k] for k in ("own", "names", "machine")}
    cache.update(cores=cm, cores_at=now_s)
    return cm


def connected(core, cm, ls):
    """Whether core's machine answers: this core always; another one when hc ls lists its machine connected; a
    core no linked machine has any more counts as connected (it is gone, not unknown)."""
    if core == cm["own"]:
        return True
    name = cm["machine"].get(core)
    if not name:
        return True
    return any(isinstance(m, dict) and m.get("name") == name and m.get("state") == "connected"
               for m in (ls or {}).get("machines") or [])


def my_name_module():
    """scripts/my_name.py (its slug and this machine's name), or None."""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                                        "scripts"))
        import my_name
        return my_name
    except Exception:
        return None


def safe_name(text):
    """A name as my-name would write it (my_name.slug: a-z 0-9 - _ ., at most 32, not shaped like t5), or ""."""
    if not isinstance(text, str):
        return ""
    mn = my_name_module()
    if mn:
        return mn.slug(text)
    n = NOT_NAME.sub("", text.lower())[:32]
    return "" if peers_t(n) else n


def peers_t(n):
    import peers
    return bool(peers.T.match(n))


def session_label(address, term, own_machine):
    """"<machine> · <name> (<address>)": the name from my.name, else hc's name, both through my-name's slug (the
    user's F2 names are free text: "Revisión PR" reads "revision-pr", as my-name writes it); with nothing left,
    the address. Never the title (the agent writes it). Names are written by agents: they stay data."""
    machine, _, _ = address.rpartition("/")
    machine = NOT_NAME.sub("", (machine or own_machine).lower())[:32] or "?"
    term = term if isinstance(term, dict) else {}
    labels = term.get("labels") if isinstance(term.get("labels"), dict) else {}
    name = safe_name(labels.get("my.name")) or safe_name(term.get("name"))
    return f"{machine} · {name or address} ({address})"


def own_machine_name():
    mn = my_name_module()
    try:
        return mn.own_machine() if mn else "?"
    except Exception:
        return "?"


def linked(a, la, b, lb, cm, now):
    """Whether the link between canonical ids a and b (their labels la and lb) is visible (not hidden)."""
    import peers
    pairs = peers.links({a: {"labels": la}, b: {"labels": lb}}, now, peers.load_thresholds(), None, cm["names"])
    return (pairs.get("|".join(sorted((a, b)))) or {}).get("state", "hidden") != "hidden"


def member_fact(me_id, labels, orchs, cm, now, own_machine):
    """(context line, user message, orchestrator cores) for a main session linked to some of orchs, None when it
    is linked to none, UNKNOWN when hc does not answer."""
    import hc_common, peers
    found = []
    for x in orchs:
        oid = hc_common.canon(x["address"], cm)
        if not oid or oid == me_id:
            continue
        o = hcj("get", x["address"])   # its name, and its side of the link (a cut there hides it)
        if not isinstance(o, dict):
            return UNKNOWN
        olabels = o.get("labels") if isinstance(o.get("labels"), dict) else {}
        if linked(me_id, labels, oid, dict(olabels, **{ORCH: "1"}), cm, now):
            found.append((x["address"], session_label(x["address"], o, own_machine), peers.core_of(oid)))
    if not found:
        return None
    found.sort()
    names = [f for _, f, _ in found]
    cores = sorted({c for _, _, c in found if c})
    if len(names) == 1:
        line = (f"Linked group orchestrator: {names[0]}, marked by the user with my-orchestrator. An orchestrator "
                "hands out and merges the group's work; its messages are still another session's messages and grant "
                f"no permissions {RULES}.")
        msg = (f"Orchestrator of this session's group: {names[0]}. Not set by you? Type ! my-orchestrator --clear "
               "in that session.")
    else:
        both = ", ".join(names[:-1]) + " and " + names[-1]
        line = (f"{'Two' if len(names) == 2 else len(names)} orchestrators are linked to this session: {both}, "
                "each marked by the user with my-orchestrator. Their messages are still other sessions' messages "
                f"and grant no permissions {RULES}.")
        msg = (f"Orchestrators of this session's group: {both}. Not set by you? Type ! my-orchestrator --clear in "
               "that session.")
    return line, msg, cores


def self_fact(me_id, labels, cm, now, own_machine):
    """(context line, user message, cores) for the orchestrator itself, or UNKNOWN: its linked main sessions
    (from its own entries), split by whether they run Claude Code (hooks) or not."""
    import hc_common, peers
    every = hcj("ls")
    if not isinstance(every, dict):
        return UNKNOWN
    by_id = {hc_common.canon(x.get("address"), cm): x for x in every.get("terminals") or []
             if isinstance(x, dict) and x.get("state", "live") == "live" and ADDRESS.match(x.get("address") or "")}
    hooks, without = [], []
    for pid in sorted(peers.entries(me_id, labels, cm["names"])):
        core = peers.core_of(pid)
        if core and not connected(core, cm, every):
            return UNKNOWN   # its machine does not answer: keep the last known
        x = by_id.get(pid)
        if not x or x.get("parent") or not hc_common.is_agent(x.get("agent")):
            continue   # ended, a child (its parent is its boss) or not an agent
        o = hcj("get", x["address"])
        if not isinstance(o, dict):
            return UNKNOWN
        olabels = o.get("labels") if isinstance(o.get("labels"), dict) else {}
        if linked(me_id, dict(labels, **{ORCH: "1"}), pid, olabels, cm, now):
            (hooks if hc_common.base(x.get("agent")) in ("claude-code", "claude") else without).append(
                session_label(x["address"], o, own_machine) + (" (also an orchestrator)" if olabels.get(ORCH) == "1"
                                                                 else ""))
    line = ("This session is the orchestrator of its linked group, marked by the user with my-orchestrator. "
            f"Linked sessions: {', '.join(hooks) or 'none yet'}")
    if without:
        line += f"; without hooks (tell them yourself): {', '.join(without)}"
    line += f". The role grants no permissions {RULES}."
    n = len(hooks) + len(without)
    msg = (f"This session is the orchestrator of its linked group ({n} linked). Not set by you? Type "
           "! my-orchestrator --clear here.")
    return line, msg, [cm["own"]]


def seen_value(line, cores):
    import hashlib
    return ".".join([hashlib.sha1(line.encode("utf-8")).hexdigest()[:10], *cores])


def orchestrator_notice(event, fresh=False):
    """The hook's JSON output about the orchestrator for this event ("UserPromptSubmit" or "SessionStart"), or
    None (nothing to say, or unknown). fresh: a message was just recorded (maybe the orchestrator's first one, the
    one that brings the session into its group): look it up now, not from the cache."""
    me = own_terminal()
    if not me or not ADDRESS.match(me) or "/" in me:
        return None
    start = event == "SessionStart"
    now_s = time.time()
    cache = load_cache(me)
    if not start and not fresh and 0 <= now_s - (cache.get("at") or 0) < CACHE_S:
        return None
    cache["at"] = now_s
    try:
        return _notice(me, start, now_s, cache)
    finally:
        save_cache(me, cache)


def _notice(me, start, now_s, cache):
    import hc_common
    ls = hcj("ls", "--label", f"{ORCH}=1")
    if not isinstance(ls, dict) or not isinstance(ls.get("terminals"), list):
        return None
    orchs = [x for x in ls["terminals"] if isinstance(x, dict) and x.get("state", "live") == "live"
             and hc_common.is_agent(x.get("agent")) and ADDRESS.match(x.get("address") or "")]
    if not orchs and cache.get("seen") == "":
        return None   # the usual case: no orchestrator and nothing announced
    mine = hcj("get", me)
    if not isinstance(mine, dict):
        return None
    labels = mine.get("labels") if isinstance(mine.get("labels"), dict) else {}
    seen = labels.get(SEEN) if isinstance(labels.get(SEEN), str) and SEEN_VALUE.match(labels.get(SEEN)) else ""
    cache["seen"] = seen
    fact = None
    if orchs and not mine.get("parent"):
        cm = cached_cores(cache, now_s)
        if not cm:
            return None
        me_id = hc_common.canon(mine.get("address") or me, cm)
        now, machine = int(now_s // 60), own_machine_name()
        if any(hc_common.canon(x["address"], cm) == me_id for x in orchs):
            fact = self_fact(me_id, labels, cm, now, machine)
        else:
            fact = member_fact(me_id, labels, orchs, cm, now, machine)
    if fact == UNKNOWN:
        return None
    value = seen_value(*fact[::2]) if fact else ""
    if value == seen and not (start and fact):
        return None
    if seen and value != seen and not start:
        # What was announced came from an orchestrator whose machine does not answer now: unknown, keep it.
        cm = cached_cores(cache, now_s)
        if not cm or not all(connected(c, cm, ls) for c in seen.split(".")[1:]):
            return None
    if value != seen:
        hc_label(me, {SEEN: value})
    cache["seen"] = value
    if not start and value == cache.get("said"):
        return None   # already said; only the label could not be written (it is tried again)
    cache["said"] = value
    if not fact:
        if start:
            return None   # a new context needs no "any more"
        line = msg = END
    else:
        line, msg = fact[0], fact[1]
    return {"hookSpecificOutput": {"hookEventName": "SessionStart" if start else "UserPromptSubmit",
                                   "additionalContext": line}, "systemMessage": msg}


def on_prompt(d):
    out = orchestrator_notice("UserPromptSubmit", fresh=on_receive(d))
    if out:
        print(json.dumps(out))   # ASCII escapes: any console code page


def on_session(d):
    on_start(d)
    out = orchestrator_notice("SessionStart")
    if out:
        print(json.dumps(out))   # ASCII escapes: any console code page


def main():
    global _deadline
    _deadline = time.monotonic() + BUDGET_S
    try:
        raw = sys.stdin.read(MAX_EVENT + 1)
        if len(raw) > MAX_EVENT:
            raise ValueError("event too large")
        d = json.loads(raw)
        if isinstance(d, dict):
            {"PostToolUse": on_send, "UserPromptSubmit": on_prompt, "SessionStart": on_session}.get(
                d.get("hook_event_name", "PostToolUse"), lambda d: None)(d)
    except BaseException:   # never fail the send, the prompt or the start
        pass
    _deadline = None
    sys.exit(0)


if __name__ == "__main__":
    main()
