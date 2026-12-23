#!/usr/bin/env python3
"""Environment retro: reads the feedback (frictions and agent log) and says what is pending.

  my-retro [report] [--all]      Markdown report (default: what is new since the last retro)
  my-retro mark                  record that a retro was done (date and number of open frictions)
  my-retro notice                one line for the start-up hook if a retro is due; nothing otherwise
  my-retro resolve <id…> <how>  mark frictions as resolved (used by `fric --resolve`)
  my-retro cause <cause> <id…>  assign a cause (a kebab-case slug) to frictions (used by `fric --cause`)

Data (per machine, in feedback/<machine>/):
  frictions.md   `date · [type] · note · (context)`, written by `fric`. Each note's id is the first
                 6 hex digits of the sha1 of its line: stable, without rewriting the file.
  resolved.md    `id · date · how`, written by `fric --resolve`.
  causes.md      `id · cause · YYYY-MM-DD HH:MM:SS`, written by `fric --cause` (the date the cause was assigned; the
                 last line for an id wins). The report groups open notes by cause and watches recent fixes.
  retros.md      `date · open`, one line per retro done (`my-retro mark`).
  agent-log.csv  the agent log (scripts/agent_log.py): duration_s = seconds in the previous state.
                 The live log is a local file outside the repo; the report reads it together with this
                 one (no duplicates) and `mark` syncs its new rows here and commits only this file
                 (personal and server; other machines keep it local).
[[machines]]  peer-log.csv   the peer-link audit (scripts/agent_log.py): live next to the local agent log;
                 `mark` syncs it the same way, on `personal` only.
[[/]]  decision-log.csv  one row `date,terminal,hook,rule,decision` per deny or ask of our hooks (claude/hooks/
                 decision_log.py), no header. Live in the local state folder; `mark` syncs it on `personal` and
                 `server` (never from a private machine or session). The Denials section reads it.
  reports.csv    one row `date,terminal,kind` per real child report (an `hc send` to its parent[[codex]], a Codex REPORT-END[[/]]),
                 beside the local decision log, no header. Never synced: only this machine's children use it.

A retro is due (notice) with 5 or more new frictions since the last one, or if the oldest unreviewed
one is 7 days old or more. No company data: everything it reads is already masked by fric and the log.
"""
import csv, datetime as dt, hashlib, json, os, re, shutil, subprocess, sys
from collections import Counter, defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import preferences  # noqa: E402


def where():
    """Where this computer's notes go (preferences.Feedback). MY_HERDR_FEEDBACK (tests): that folder, with the rules
    of a checkout that tracks its notes."""
    fake = os.environ.get("MY_HERDR_FEEDBACK")
    if fake:
        return preferences.feedback({}, preferences.machine(), REPO, before=True)._replace(root=fake)
    return preferences.here()


WHERE = where()
FEEDBACK = WHERE.root     # "" when the notes are off or the choice is wrong: main() stops there
NOTES = WHERE.repo        # the git repo they are committed in ("" in mode local)
NEW_MIN, MAX_DAYS = 5, 7
WATCH_DAYS, BEFORE_DAYS, QUIET_HOURS = 14, 7, 5   # fixes under watch: resolved in the last 14 days; 7 days before; quiet after 5 h
ID = re.compile(r"[0-9a-f]{6}")
CAUSE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
AGENT_LOG_HOURS = 2   # with live agents and the agent log not running, warn if its last row is older
LINE = re.compile(r"^(\d{4}-\d\d-\d\d(?: \d\d:\d\d)?) · \[(\w+)\] · (.*?)(?: · \((.*)\))?$")
TYPES = ["missing", "annoying", "slow", "unneeded", "note", "good"]
FMT = "%Y-%m-%d %H:%M"


def fid(line):
    return hashlib.sha1(line.strip().encode("utf-8")).hexdigest()[:6]


def machines():
    if not FEEDBACK:
        return []
    try:
        return sorted(d for d in os.listdir(FEEDBACK) if os.path.isdir(os.path.join(FEEDBACK, d)))
    except OSError:
        return []


def read_lines(mach, name):
    try:
        with open(os.path.join(FEEDBACK, mach, name), encoding="utf-8") as f:
            return [l.rstrip("\n") for l in f]
    except OSError:
        return []


def frictions():
    """Every note of every machine: dicts with id, mach, date, type, note, ctx."""
    out = []
    for mach in machines():
        for l in read_lines(mach, "frictions.md"):
            m = LINE.match(l.strip())
            if m:
                out.append({"id": fid(l), "mach": mach, "date": dt.datetime.strptime(m[1], FMT if " " in m[1] else "%Y-%m-%d"),
                            "type": m[2], "note": m[3], "ctx": m[4] or ""})
    return out


def resolved():
    """{id: how} for every machine."""
    return {k: v[1] for k, v in resolutions().items()}


def resolutions():
    """{id: (date or None, how)} for every machine."""
    r = {}
    for mach in machines():
        for l in read_lines(mach, "resolved.md"):
            p = l.split(" · ", 2)
            if len(p) == 3 and ID.fullmatch(p[0]):
                try:
                    d = dt.datetime.strptime(p[1], FMT)
                except ValueError:
                    d = None
                r[p[0]] = (d, p[2])
    return r


def causes():
    """{id: cause} for every machine; the last line for an id wins."""
    r = {}
    for mach in machines():
        for l in read_lines(mach, "causes.md"):
            p = l.strip().split(" · ")
            if len(p) == 3 and ID.fullmatch(p[0]) and CAUSE.fullmatch(p[1]):
                r[p[0]] = p[1]
    return r


def last_retro():
    dates = []
    for mach in machines():
        for l in read_lines(mach, "retros.md"):
            try:
                dates.append(dt.datetime.strptime(l.split(" · ")[0], FMT))
            except ValueError:
                pass
    return max(dates) if dates else None


def open_frictions(fr=None, res=None):
    fr = frictions() if fr is None else fr
    res = resolved() if res is None else res
    return [f for f in fr if f["type"] != "good" and f["id"] not in res]


def local_log():
    """Path of the live agent log (outside the repo); same rule as scripts/agent_log.py."""
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.environ.get("MY_HERDR_AGENT_LOG_CSV") or os.path.join(state, "my-herdr", "agent-log.csv")


def is_private():
    """The notes do not leave this computer on their own (they stay, or the person is asked): neither do the logs."""
    return where().push != "auto"


PEER_LOG = "peer-log.csv"
DECISION_LOG = "decision-log.csv"   # claude/hooks/decision_log.py: no header line
REPORTS = "reports.csv"             # beside it: children's real reports, never synced
HEADERLESS = {DECISION_LOG: ["date", "terminal", "hook", "rule", "decision"], REPORTS: ["date", "terminal", "kind"]}
REPEAT_S = 120   # the same terminal, hook and rule again within this: an agent rephrasing (a repeat)
QUIET_H = 10     # this many hours of agent work with no decision row and no log file: "is the log written?"
DECISION_FMT = "%Y-%m-%dT%H:%M:%S"
# A decision-log or reports row as decision_log.py writes it: fixed sets and strict patterns only. Anything else (a
# file the override points at by mistake, a broken line) is never counted or synced.
VALID = {
    DECISION_LOG: re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d,(-|t[0-9][0-9a-z]{0,14}),"
                             r"(publish_gate|remote_gate|secrets_guard|shared_checkout|zsh_words|visible_agents|auto-mode|other),"
                             r"[a-z][a-z0-9-]{0,39},(deny|ask)"),
    REPORTS: re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d,t[0-9][0-9a-z]{0,14},(hc-send|report-end)"),
}


def decision_file():
    """Same rule as claude/hooks/decision_log.path()."""
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.environ.get("MY_HERDR_DECISION_LOG_CSV") or os.path.join(state, "my-herdr", DECISION_LOG)


def local_file(name):
    """The live local file of a log: the agent log, the decision log and reports.csv beside it, or another log
    next to the agent log."""
    if name == DECISION_LOG:
        return decision_file()
    if name == REPORTS:
        return os.path.join(os.path.dirname(os.path.abspath(decision_file())), REPORTS)
    return local_log() if name == "agent-log.csv" else os.path.join(os.path.dirname(os.path.abspath(local_log())), name)


def log_rows(mach, name="agent-log.csv"):
    """(header, rows) of a machine's log (agent-log.csv, peer-log.csv, decision-log.csv or reports.csv): the
    tracked file plus, for this machine, the local rows that are not in it yet. The headerless logs
    (decision-log.csv, reports.csv) keep only rows that match VALID with the exact field count, and for them the
    longer of the tracked and the local copy wins (no merge). Local rows of the other linked machine's terminals (an
    address with "/", written by an older version) are left out, and a parent there becomes "remote", as
    scripts/agent_log.py writes them now: they never reach the report or the repo."""
    def read(path):
        try:
            with open(path, encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
        except OSError:
            return [], []
        if name in HEADERLESS:
            rows = [r for r in rows if len(r) == len(HEADERLESS[name]) and VALID[name].fullmatch(",".join(r))]
            return (HEADERLESS[name], rows) if rows else ([], [])
        return (rows[0], rows[1:]) if rows else ([], [])
    header, rows = read(os.path.join(FEEDBACK, mach, name))
    if name in HEADERLESS and mach == local_machine():
        # By position, not by value: two equal decisions in one second are two rows. The local file is the whole
        # history and the tracked one a copy of its start; the longer of the two wins.
        h2, local = read(local_file(name))
        return (header or h2, local if len(local) >= len(rows) else rows)
    if mach == local_machine():
        h2, extra = read(local_file(name))
        have = set(map(tuple, rows))
        header = header or h2
        col = {c: i for i, c in enumerate(header)}
        term, parent = col.get("terminal"), col.get("parent")
        for r in extra:
            if term is not None and term < len(r) and "/" in r[term]:
                continue
            if parent is not None and parent < len(r) and "/" in r[parent]:
                r[parent] = "remote"
            if tuple(r) not in have:
                have.add(tuple(r))
                rows.append(r)
    return header, rows


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)


def sync_log(repo=None, name="agent-log.csv"):
    """Append the local rows not yet tracked to feedback/<machine>/<name> and commit only that
    file. Returns (rows added, problem): problem is "" on success or a one-line reason (private
    machine, not on the default branch, git failed); the rows stay local or uncommitted and the
    next call retries. The peer log leaves the machine on `personal` only; the decision log on `personal` and
    `server` (never from a private machine), with no header line, like the local file."""
    mach = local_machine()
    what = {"agent-log.csv": "the agent log", DECISION_LOG: "the decision log"}.get(name, "the peer log")
    if is_private() or (name == PEER_LOG and mach != "personal"):
        return 0, f"private machine: {what} stays local"
    repo = repo or NOTES
    default = default_branch(repo) or "main"
    head = _git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    if head != default:
        return 0, f"not on the default branch ({default}; HEAD is {head or 'detached'}): rows stay local, the next mark retries"
    path = os.path.join(FEEDBACK, mach, name)
    header, rows = log_rows(mach, name)   # tracked rows first, then the local ones not in them
    try:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError:
        text = ""
    tracked = list(csv.reader(text.splitlines()))
    skip = len(tracked) if name in HEADERLESS else max(len(tracked) - 1, 0)
    new = rows[skip:] if header else []
    if new:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="") as f:
            if text and not text.endswith("\n"):
                f.write("\n")
            w = csv.writer(f, lineterminator="\n")
            if not tracked and name not in HEADERLESS:
                w.writerow(header)
            w.writerows(new)
    # Commit whenever the file differs from HEAD (also rows appended by an earlier failed commit).
    if not _git(repo, "status", "--porcelain", "--", path).stdout.strip():
        return len(new), ""
    for cmd in (["add", "--", path], ["commit", "-q", "-m", f"fric({mach}): {what[4:]} sync", "--", path]):
        r = _git(repo, *cmd)
        if r.returncode != 0:
            return len(new), "git " + cmd[0] + " failed: " + " ".join((r.stderr or r.stdout).split())
    return len(new), ""


def agents(since=None):
    """Agent-log summary: per session (machine, terminal, life), lifetime, blocked time and whether it died at
    start-up. A terminal id can be reused: each `finished` row ends a life, and the next row of that id starts a
    new one (counted over the whole log, so the keys are the same with or without `since`)."""
    t = defaultdict(lambda: {"name": "", "parent": "", "app": "", "life": 0, "blocked": 0, "nblocked": 0, "ended": False,
                             "prev": None, "snapshot": False, "t0": None, "span": 0,
                             "blocks": [], "turns": 0, "done": False})
    for mach in machines():
        header, raw = log_rows(mach)
        rows = [dict(zip(header, r)) for r in raw]
        # The snapshots the agent log wrote at start-up (it no longer does): many rows with the same
        # time. A terminal that first shows up in a snapshot was not just born.
        by_date = Counter(r.get("date") for r in rows)
        lives = Counter()   # (machine, terminal): finished rows so far
        for r in rows:
            try:
                date = dt.datetime.strptime(r["date"], "%Y-%m-%d %H:%M:%S")
            except (ValueError, KeyError, TypeError):
                continue
            term = r.get("terminal", "")
            key = (mach, term, lives[(mach, term)])
            if r.get("state") == "finished":
                lives[(mach, term)] += 1
            if since and date < since:
                continue
            new = key not in t
            x = t[key]
            if new and not r.get("duration_s") and by_date[r.get("date")] >= 3:
                x["snapshot"] = True
            x["name"] = r.get("name") or x["name"]; x["parent"] = r.get("parent") or x["parent"]
            x["app"] = r.get("app") or x["app"]
            d = float(r.get("duration_s") or 0)
            x["life"] += d
            if x["prev"] == "blocked":
                x["blocked"] += d
                if x["blocks"] and x["blocks"][-1][1] is None:
                    x["blocks"][-1][1] = d   # duration_s of the row that follows the block
            if r.get("status") == "blocked" and x["prev"] != "blocked":
                x["nblocked"] += 1
                x["blocks"].append([date, None])   # time it got blocked
            # Turns: every time it starts working; reported (approx.): reached "done" at some point
            # (the log does not see messages, only that a turn ended).
            if r.get("status") == "working" and x["prev"] != "working":
                x["turns"] += 1
            if r.get("status") == "done":
                x["done"] = True
            if x["t0"] is None:
                x["t0"] = date
            if r.get("state") == "finished" and not x["ended"]:
                x["ended"] = True
                x["span"] = (date - x["t0"]).total_seconds()   # in case durations are missing (snapshot rows)
            x["prev"] = r.get("status") or x["prev"]
    return t


def last_row(mach):
    """Date of the last agent-log row of a machine, or None."""
    last = None
    for r in log_rows(mach)[1]:
        try:
            d = dt.datetime.strptime(r[0], "%Y-%m-%d %H:%M:%S")
        except (ValueError, IndexError):
            continue
        last = d if last is None or d > last else last
    return last


def live_terminals():
    """Live terminals according to `hc ls --json`, or None if hc does not answer."""
    try:
        r = subprocess.run(["hc", "ls", "--json"], capture_output=True, text=True, timeout=5)
        return [x for x in json.loads(r.stdout or "{}").get("terminals") or [] if x.get("state") == "live"] if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


def agent_log_notice(live, last, now):
    """Warning if there are live agents, no live "agent-log" terminal and the last row is hours old."""
    if live is None:
        return ""
    live_agents = [x for x in live if x.get("status") and x.get("name") != "agent-log"]
    if not live_agents or any(x.get("name") == "agent-log" for x in live):
        return ""
    if last and (now - last).total_seconds() < AGENT_LOG_HOURS * 3600:
        return ""
    ago = f"its last row is {int((now - last).total_seconds() // 3600)} h old" if last else "it has no rows"
    return (f"⚠ The agent log is not running and there are {len(live_agents)} live agent(s); {ago}. What they do is not "
            "recorded: open a new Claude Code session (the start-up hook starts it) or start it by hand (see scripts/agent_log.py).")


def default_branch(repo=None):
    """The default branch's name, as fric.sh decides it: origin/HEAD's; without it, main or master
    (whichever exists locally); "" if none. fric commits notes there whatever branch is checked out."""
    repo = repo or NOTES
    if not repo:
        return ""
    d = _git(repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").stdout.strip()
    if d:
        return d.split("/", 1)[-1]
    for b in ("main", "master"):
        if _git(repo, "rev-parse", "-q", "--verify", "refs/heads/" + b).returncode == 0:
            return b
    return ""


def unpushed_notes(repo=None):
    """Number of unpushed `fric(` commits on the default branch (<default>@{u}..<default>), or None if
    there is no default or remote branch or git fails."""
    try:
        b = default_branch(repo)
        if not b:
            return None
        r = subprocess.run(["git", "-C", repo or NOTES, "log", "--format=%s", f"{b}@{{u}}..{b}"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return sum(1 for s in r.stdout.splitlines() if s.startswith("fric("))


def last_pull(repo=None):
    """Date of the repo's last fetch/pull (mtime of .git/FETCH_HEAD), or None if unknown."""
    repo = repo or NOTES
    if not repo:
        return None
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--git-path", "FETCH_HEAD"],
                           capture_output=True, text=True, timeout=10)
        path = r.stdout.strip()
        if r.returncode != 0 or not path:
            return None
        if not os.path.isabs(path):
            path = os.path.join(repo, path)
        return dt.datetime.fromtimestamp(os.path.getmtime(path))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def plan(cache=None):
    """Account plan from the newest snapshot in ~/.cache/my-herdr/cc/ (written by statusline.py):
    {"5h": %, "7d": %, "terminals": {terminal: {cost, ctx}}, "t": date} or None. There is only ONE snapshot
    per terminal (no history): the % is the current one, not a split per batch. Reads "v": 3 and 4."""
    cache = cache or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr", "cc")
    try:
        names = [n for n in os.listdir(cache) if n.endswith(".json")]
    except OSError:
        return None
    data = []
    for n in names:
        try:
            with open(os.path.join(cache, n), encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("v") in (3, 4):     # 4: only the account's name changed
                data.append(d)
        except (OSError, ValueError):
            pass
    if not data:
        return None
    last = max(data, key=lambda d: d.get("t") or 0)
    return {"5h": last.get("lim_5h_pct"), "7d": last.get("lim_7d_pct"),
            "t": dt.datetime.fromtimestamp(last["t"]) if last.get("t") else None,
            "terminals": {d.get("terminal") or "?": {"cost": d.get("cost_usd"), "ctx": d.get("ctx_pct")} for d in data}}


def mmss(s):
    s = int(s)
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def report(all_=False):
    fr, res = frictions(), resolved()
    last = last_retro()
    since = None if all_ else last   # --all: the whole history, but the last-retro date is the real one
    op = open_frictions(fr, res)
    new = [f for f in op if not last or f["date"] > last]
    o = [f"# Environment retro · {dt.datetime.now().strftime(FMT)}", ""]
    o.append(f"- Machines: {', '.join(machines()) or 'none'} · last retro: {last.strftime(FMT) if last else 'never'}")
    log_warn = agent_log_notice(live_terminals(), last_row(local_machine()), dt.datetime.now())
    if log_warn:
        o.append(f"- {log_warn}")
    unpushed, pull = unpushed_notes(), last_pull()
    o.append(f"- Unpushed notes: {unpushed if unpushed is not None else '?'} · last pull: "
             f"{pull.strftime(FMT) if pull else 'no data'}")
    o.append(f"- Frictions: {len(fr)} in total · {len(res)} resolved · **{len(op)} open** ({len(new)} new)")
    series = open_series()
    if series:
        o.append("- Open at each retro: " + " → ".join(f"{n} ({d.strftime('%m-%d')})" for d, n in series))
    o += ["", "## Open, by cause", "",
          "Mark the resolved ones with `fric --resolve <id…> \"how\"`; give each one a cause with "
          "`fric --cause <cause> <id…>`. 🆕 = new since the last retro.", ""]
    cs, many = causes(), len(machines()) > 1
    groups = defaultdict(list)
    for f in op:
        groups[cs.get(f["id"], "")].append(f)
    for c in sorted(groups, key=lambda c: (c == "", -len(groups[c]), c)):
        g = sorted(groups[c], key=lambda f: f["date"], reverse=True)
        o.append(f"### {c or 'no cause yet'} ({len(g)})")
        o += [f"- `{f['id']}` {f['date'].strftime(FMT)}{' 🆕' if f in new else ''} · [{f['type']}] {f['note']}"
              + (f" · _{f['mach']}_" if many else "") for f in g]
        o.append("")
    o += watch_section(fr, cs)
    good = [f for f in fr if f["type"] == "good" and (not since or f["date"] > since)]
    if good:
        o += ["## What works (keep it)", ""] + [f"- {f['date'].strftime(FMT)} · {f['note']}" for f in good[-10:]] + [""]
    o += denials_section(since)
    ag = {k: v for k, v in agents(since).items() if v["app"] in APPS}
    o += ["## Agents" + (" (since the last retro)" if since else ""), ""]
    if not ag:
        o += ["- No activity in the agent log.", ""]
    else:
        children = [v for v in ag.values() if v["parent"]]
        blocked = sorted((v for v in ag.values() if v["blocked"] or v["nblocked"]), key=lambda v: -v["blocked"])
        dead = [v for v in children if v["ended"] and max(v["life"], v["span"]) < 60 and not v["snapshot"]
                and not v["name"].startswith(NO_DEAD)]
        per_app = Counter(v["app"] for v in ag.values())
        o.append(f"- {len(ag)} agent sessions (" + ", ".join(f"{a} {per_app[a]}" for a in APPS if per_app[a])
                 + f"), {len(children)} of them children spawned by another one.")
        o.append(f"- Blocks (waiting for the user): {sum(v['nblocked'] for v in ag.values())}, {mmss(sum(v['blocked'] for v in ag.values()))} in total.")
        for v in blocked[:5]:
            name = v["name"] or ("child" if v["parent"] else "main") + " session"
            times = ", ".join(b[0].strftime("%H:%M") + (f" ({mmss(b[1])})" if b[1] is not None else " (ongoing)") for b in v["blocks"][:4])
            o.append(f"  - {name}: {v['nblocked']} block(s), {mmss(v['blocked'])}" + (f" · at {times}" if times else ""))
        if children:
            # Every report row and the child's whole life (not only since the last retro): a child that reported
            # before the retro, or in a turn that spans it, did report. The life window bounds the rows.
            here = local_machine()
            credited = credit(agents() if since else ag, reporters(), here)
            def reported(k, v):   # this machine: a row in reports.csv; the other one: finished some turn (approx.)
                return k in credited if k[0] == here else v["done"]
            kids = [(k, v) for k, v in ag.items() if v["parent"]]
            no_report = [v for k, v in kids if v["ended"] and not reported(k, v)]
            ok = sum(1 for k, v in kids if reported(k, v))
            o.append(f"- Children that reported (an hc send to their parent or a REPORT-END; on the other machine, "
                     f"finished some turn): {ok} of {len(children)}"
                     + (" · ended with no report (approx.: a send counts only when read without doubt): " + ", ".join(v["name"] or "?" for v in no_report) if no_report else "")
                     + f" · turns: {sum(v['turns'] for v in children)} in total, {max(v['turns'] for v in children)} at most.")
        pl = plan()
        if pl:
            spend = ", ".join(f"{k} ${v['cost']:.2f}" for k, v in sorted(pl["terminals"].items()) if isinstance(v["cost"], (int, float)))
            o.append(f"- Plan now: {pl['5h']} % of the 5 h, {pl['7d']} % of the week "
                     f"(snapshot from {pl['t'].strftime(FMT) if pl['t'] else '?'}; no history, so no split per batch). Spend per terminal: {spend}")
        if dead:
            o.append(f"- ⚠ {len(dead)} child(ren) ended in less than 1 min (failed at start-up?): " + ", ".join(v["name"] or "?" for v in dead))
        o.append("")
    o += ["## For the retro", "",
          "1. Give every note in \"no cause yet\" a cause: `fric --cause <cause> <id…>` (an existing slug if it fits).",
          "2. Group the open ones by cause and propose the 3 highest-impact improvements (and their size).",
          "3. The ones already resolved: `fric --resolve <id…> \"commit or how\"`.",
          "4. When done: `my-retro mark`.", ""]
    return "\n".join(o)


APPS = ("claude-code", "codex")
NO_DEAD = ("test-", "probe-")   # test and probe children end fast on purpose: never "died at start-up"


def decision_rows(mach, since=None, until=None):
    """[(date, terminal, hook, rule, decision)] of a machine's decision log since `since`, oldest first."""
    header, raw = log_rows(mach, DECISION_LOG)
    out = []
    for r in raw:
        r = dict(zip(header, r))
        try:
            date = dt.datetime.strptime(r.get("date") or "", DECISION_FMT)
        except ValueError:
            continue
        if (since and date < since) or (until and date > until):
            continue
        out.append((date, r.get("terminal", ""), r.get("hook", ""), r.get("rule", ""), r.get("decision", "")))
    return sorted(out)


def reporters(since=None):
    """{terminal: [report dates]} of this machine's reports.csv since `since`."""
    header, raw = log_rows(local_machine(), REPORTS)
    out = defaultdict(list)
    for r in raw:
        r = dict(zip(header, r))
        try:
            date = dt.datetime.strptime(r.get("date") or "", DECISION_FMT)
        except ValueError:
            continue
        if not since or date >= since:
            out[r.get("terminal", "")].append(date)
    return out


def credit(sessions, sent, mach, slack=60):
    """The keys of the sessions of `mach` that reported: each report row goes to the ONE life of its terminal that
    contains it (a reused id never lends a report to another child); a row just outside every life (within
    `slack` seconds) goes to the nearest one."""
    out = set()
    for term, dates in sent.items():
        lives = []
        for k, v in sessions.items():
            if k[0] == mach and k[1] == term and v["t0"] is not None:
                lives.append((k, v["t0"], v["t0"] + dt.timedelta(seconds=v["span"]) if v["ended"] else None))
        for d in dates:
            def gap(life):
                _, t0, end = life
                return max((t0 - d).total_seconds(), (d - end).total_seconds() if end else 0, 0)
            best = min(lives, key=gap, default=None)
            if best and gap(best) <= slack:
                out.add(best[0])
    return out


def denials_section(since, now=None):
    """Per machine, per hook, rule and decision: count, rate per 100 working hours and repeats."""
    now = now or dt.datetime.now()
    here = local_machine()
    o = ["## Denials" + (" (since the last retro)" if since else ""), "",
         "Deny and ask answers of our hooks and auto mode's denials (decision log). Not available: the settings' deny "
         "rules and the prompts the user declined (Claude Code reports no event for them).", ""]
    any_line = False
    for mach in sorted(set(machines()) | {here}):
        rows = decision_rows(mach, since, now)
        hours = working_hours(since or dt.datetime.min, now, mach)   # the same span as the rows
        tag = f"_{mach}_: " if len(set(machines()) | {here}) > 1 else ""
        if not rows:
            missing = mach == here and not os.path.exists(local_file(DECISION_LOG)) and \
                not os.path.exists(os.path.join(FEEDBACK, mach, DECISION_LOG))
            if missing and hours >= QUIET_H:   # a short span with no deny or ask is normal: the file starts at the first
                o.append(f"- {tag}⚠ agents worked {hours:.1f} h but there are no decision rows: is the log written?")
                any_line = True
            elif mach == here:
                o.append(f"- {tag}none.")
                any_line = True
            continue
        last, groups, repeats = {}, Counter(), Counter()
        for date, term, hook, rule, decision in rows:
            key = (hook, rule, decision)
            groups[key] += 1
            prev = last.get((term, hook, rule))
            if prev is not None and term != "-" and (date - prev).total_seconds() <= REPEAT_S:
                repeats[key] += 1
            last[(term, hook, rule)] = date
        o.append(f"- {tag}{len(rows)} in {hours:.1f} h of agent work"
                 + (f" ({100 * len(rows) / hours:.1f} per 100 h)" if hours >= 0.1 else "") + ":")
        for (hook, rule, decision), n in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0])):
            rate = f", {100 * n / hours:.1f} per 100 h" if hours >= 0.1 else ""
            rep = f", {repeats[(hook, rule, decision)]} repeat(s) within {REPEAT_S} s" if repeats[(hook, rule, decision)] else ""
            o.append(f"  - {hook} · {rule} · {decision}: {n}{rate}{rep}")
        any_line = True
    return o + [""] if any_line else []


def open_series():
    """[(date, open)] of every retro of every machine, oldest first (from retros.md)."""
    out = []
    for mach in machines():
        for l in read_lines(mach, "retros.md"):
            p = l.split(" · ")
            try:
                out.append((dt.datetime.strptime(p[0], FMT), int(p[1])))
            except (ValueError, IndexError):
                pass
    return sorted(out)


def working_hours(start, end, mach=None):
    """Hours agents spent in `working` between start and end, from a machine's agent log (this one by
    default). As in agents(): duration_s is the time in the previous state, so a row closes the interval
    [date - duration_s, date]; only its part inside [start, end) counts."""
    header, raw = log_rows(mach or local_machine())
    prev, total = {}, 0.0
    for r in raw:
        r = dict(zip(header, r))
        term = r.get("terminal", "")
        try:
            date = dt.datetime.strptime(r["date"], "%Y-%m-%d %H:%M:%S")
            d = float(r.get("duration_s") or 0)
        except (ValueError, KeyError, TypeError):
            continue
        if prev.get(term) == "working" and d > 0:
            lo, hi = max(date - dt.timedelta(seconds=d), start), min(date, end)
            if hi > lo:
                total += (hi - lo).total_seconds()
        prev[term] = r.get("status") or prev.get(term)
    return total / 3600


def watch_rows(fr=None, cs=None, res=None, now=None):
    """Fixes under watch: per cause with a note resolved in the last WATCH_DAYS days, one dict per machine with
    notes of that cause. The fix watched is the latest resolution; it recurred if a note came after it, or if a
    note dated before it is still open (the fix was meant to cover it, or the note came back between the
    fix and the day it was closed). Notes and working hours are each machine's own."""
    fr = frictions() if fr is None else fr
    cs = causes() if cs is None else cs
    res = resolutions() if res is None else res
    now = now or dt.datetime.now()
    rows = []
    for c in sorted(set(cs.values())):
        notes = [f for f in fr if cs.get(f["id"]) == c and f["type"] != "good"]
        fixes = sorted(res[f["id"]] for f in notes if f["id"] in res and res[f["id"]][0])
        if not fixes or (now - fixes[-1][0]).days >= WATCH_DAYS:
            continue
        fixed, how = fixes[-1]
        start = fixed - dt.timedelta(days=BEFORE_DAYS)
        for mach in sorted({f["mach"] for f in notes}):
            mine = [f for f in notes if f["mach"] == mach]
            before = [f for f in mine if start <= f["date"] < fixed]
            after = [f for f in mine if f["date"] > fixed]
            still_open = [f for f in mine if f["date"] <= fixed and f["id"] not in res]
            h_before, h_after = working_hours(start, fixed, mach), working_hours(fixed, now, mach)
            state = "recurred" if after or still_open else "quiet" if h_after >= QUIET_HOURS else "watching"
            rows.append({"cause": c, "mach": mach, "fixed": fixed, "how": how, "fixes": len({" ".join(h.split()) for _, h in fixes}),
                         "before": len(before), "after": len(after), "open": len(still_open), "h_before": h_before, "h_after": h_after, "state": state})
    return rows


def cause_states(rows):
    """{cause: state}: recurred on any machine wins; quiet only when quiet on every machine."""
    out = {}
    for r in rows:
        s = out.get(r["cause"])
        out[r["cause"]] = ("recurred" if "recurred" in (s, r["state"]) else
                           "watching" if "watching" in (s, r["state"]) else "quiet")
    return out


def watch_section(fr=None, cs=None):
    rows = watch_rows(fr, cs)
    if not rows:
        return []
    def rate(n, h):
        return f"{n} ({n / h:.2f}/h of {h:.1f} h)" if h else f"{n} (0.0 h)"
    o = ["## Fixes under watch", "",
         f"Causes with a note resolved in the last {WATCH_DAYS} days, one row per machine with notes of that cause, watching "
         f"its latest fix. Notes in the {BEFORE_DAYS} days before it and since it, per hour of "
         f"agent work on that machine (`working` in its agent log; a private machine's log stays on it, so elsewhere it shows "
         f"0 h). **recurred**: a note after the fix, or one from before it still open; **quiet**: none in {QUIET_HOURS}+ working hours; **watching**: fewer hours.", "",
         "| Cause | Machine | Latest fix | Fixes | Before | Since | State |", "|---|---|---|---|---|---|---|"]
    order = ["recurred", "watching", "quiet"]
    for r in sorted(rows, key=lambda r: (order.index(r["state"]), r["cause"], r["mach"])):
        how = r["how"] if len(r["how"]) <= 50 else r["how"][:49] + "…"
        o.append(f"| {r['cause']} | {r['mach']} | {r['fixed'].strftime(FMT)} · {how.replace('|', '/')} | {r['fixes']} | "
                 f"{rate(r['before'], r['h_before'])} | {rate(r['after'], r['h_after'])}"
                 + (f" + {r['open']} still open from before" if r["open"] else "") + f" | **{r['state']}** |")
    n = Counter(cause_states(rows).values())
    o += ["", f"Fixes checked: {n['quiet']} quiet, {n['recurred']} recurred, {n['watching']} watching.", ""]
    return o


def notice():
    op = open_frictions()
    if not op:
        return ""
    last = last_retro()
    new = [f for f in op if not last or f["date"] > last]
    if not new:
        return ""
    days = (dt.datetime.now() - min(f["date"] for f in new)).days
    if len(new) >= NEW_MIN or days >= MAX_DAYS:
        # A fact, not an order: the start-up hook gives it only to the
        # main session and at most once a day.
        return (f"Feedback: {len(new)} new unreviewed frictions ({len(op)} open in total; "
                f"last retro: {last.strftime('%Y-%m-%d') if last else 'never'}). To review them: `my-retro` "
                f"or the `retro` skill.")
    return ""


def mark():
    mach = local_machine()
    p = os.path.join(FEEDBACK, mach, "retros.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    new = not os.path.exists(p)
    with open(p, "a", encoding="utf-8") as f:
        if new:
            f.write("# Retros done\n\nFormat: `date · open`. Written by `my-retro mark`.\n\n")
        f.write(f"{dt.datetime.now().strftime(FMT)} · {len(open_frictions())}\n")
    return p


def notes_of(ids):
    """The frictions with these ids, in order; exits with a message (writing nothing) if one is not valid."""
    by_id = {f["id"]: f for f in frictions()}
    out = []
    for id_ in ids:
        if not ID.fullmatch(id_ or ""):
            raise SystemExit(f"retro: invalid id: {id_!r} (6 hex characters, the ones in my-retro)")
        if id_ not in by_id:
            raise SystemExit(f"retro: there is no friction with id {id_}")
        if by_id[id_] not in out:
            out.append(by_id[id_])
    if not out:
        raise SystemExit("retro: no id given")
    return out


def append(notes, name, header, line):
    """Appends line(f) to each note's machine file `name` (creating it with header): all or nothing. If a
    write fails, every file goes back to what it was and it exits with the reason. Prints and returns the paths."""
    rows = defaultdict(list)
    for f in notes:
        rows[os.path.join(FEEDBACK, f["mach"], name)].append(line(f))
    saved = {}
    try:
        for p, lines in rows.items():
            try:
                with open(p, "rb") as fh:
                    saved[p] = fh.read()
            except FileNotFoundError:
                saved[p] = None
            with open(p, "a", encoding="utf-8") as fh:
                if saved[p] is None:
                    fh.write(header)
                fh.write("".join(l + "\n" for l in lines))
    except OSError as e:
        for p, old in saved.items():
            try:
                if old is None:
                    os.remove(p)
                else:
                    with open(p, "wb") as fh:
                        fh.write(old)
            except OSError:
                pass
        raise SystemExit(f"retro: could not write {p}: {e.strerror or e}; nothing was recorded")
    for p in rows:
        print(p)
    return list(rows)


def resolve(ids, how):
    """Marks every id as resolved (all or nothing); returns the files written (one per machine)."""
    ids = [ids] if isinstance(ids, str) else list(ids)
    notes, res = notes_of(ids), resolved()
    done = [f["id"] for f in notes if f["id"] in res]
    if done:
        raise SystemExit(f"retro: already resolved: {' '.join(done)}")
    now, how = dt.datetime.now().strftime(FMT), " ".join(how.split())
    if not how:
        raise SystemExit("retro: say how it was resolved")
    paths = append(notes, "resolved.md", "# Resolved frictions\n\nFormat: `id · date · how`. Written by `fric --resolve`.\n\n",
                   lambda f: f"{f['id']} · {now} · {how}")
    return paths[0] if len(paths) == 1 else paths


def cause(slug, ids):
    """Assigns the cause slug to every id (the last line for an id wins); returns the files written. The date
    carries the time to the second, so a cause given back to a note (a, then b, then a) never repeats an
    earlier line: fric and git drop a line identical to one already there."""
    if not CAUSE.fullmatch(slug or "") or len(slug) > 40:
        raise SystemExit(f"retro: invalid cause: {slug!r} (a short kebab-case slug, e.g. node-path-wsl)")
    notes, when = notes_of(ids), dt.datetime.now().replace(microsecond=0)
    have = set()
    for mach in {f["mach"] for f in notes}:
        have.update(l.strip() for l in read_lines(mach, "causes.md") + committed_lines(mach, "causes.md"))
    while any(f"{f['id']} · {slug} · {when:%Y-%m-%d %H:%M:%S}" in have for f in notes):
        when += dt.timedelta(seconds=1)   # the same cause given back within the same second
    now = when.strftime("%Y-%m-%d %H:%M:%S")
    return append(notes, "causes.md",
                  "# Causes of frictions\n\nFormat: `id · cause · date`. Written by `fric --cause`; the last line for an id wins.\n\n",
                  lambda f: f"{f['id']} · {slug} · {now}")


def committed_lines(mach, name):
    """Lines of feedback/<mach>/<name> on the default branch and its upstream: from a feature branch, fric
    commits there and puts this branch's file back, so the work tree does not show them. [] without git."""
    b, rel = default_branch(), f"feedback/{mach}/{name}"
    out = []
    for ref in ([b, b + "@{u}"] if b else []):
        try:
            r = subprocess.run(["git", "-C", NOTES, "show", f"{ref}:{rel}"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0:
            out += [l.strip() for l in r.stdout.splitlines()]
    return out


def split_ids(args):
    """resolve's arguments: every one but the last is an id (checked by notes_of), the last is "how"."""
    return args[:-1], args[-1] if args else ""


def local_machine():
    p = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "my-herdr", "machine")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().strip() or "unnamed"
    except OSError:
        return "unnamed"   # same default as agent_log.py (glossary §9)


def shown(path):
    """A path as the messages give it: relative to the repo of the notes, or whole outside it."""
    if NOTES and os.path.normcase(path).startswith(os.path.normcase(os.path.join(NOTES, ""))):
        return os.path.relpath(path, NOTES).replace(os.sep, "/")
    return path


def main(a):
    cmd = a[0] if a else "report"
    if cmd in ("-h", "--help"):     # also with the notes off
        import modules
        print(modules.help_text(__doc__).strip())
        return 0
    if WHERE.problem or not FEEDBACK:
        if cmd != "notice":
            print("retro: " + (WHERE.problem or "fric is off on this computer: there are no notes (fric --mode)"), file=sys.stderr)
        return 1 if WHERE.problem or cmd != "notice" else 0
    if cmd in ("report", "--all"):
        print(report(all_="--all" in a))
    elif cmd == "notice":
        s = notice()
        if s:
            print(s)
    elif cmd == "mark" and shutil.which("fric"):
        # fric records it (record-mark below) and commits retros.md like a note, on every machine.
        return subprocess.call([shutil.which("fric"), "--mark-retro"])
    elif cmd in ("mark", "record-mark"):
        print("Retro recorded in " + shown(mark()))
        for name, what in (("agent-log.csv", "Agent log"), (PEER_LOG, "Peer log"), (DECISION_LOG, "Decision log")):
            n, problem = sync_log(name=name)
            if problem and (name == "agent-log.csv" or not problem.startswith("private")):
                print(f"{what}: not synced: {problem}", file=sys.stderr)
            if n and not problem:
                print(f"{what}: {n} new row(s) synced to feedback/{local_machine()}/{name} (committed)")
    elif cmd == "resolve" and len(a) >= 3:
        resolve(*split_ids(a[1:]))
    elif cmd == "cause" and len(a) >= 3:
        cause(a[1], a[2:])
    else:
        import modules
        print(modules.help_text(__doc__), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":   # native Windows: UTF-8 and \n to pipes, as on Linux ("·", "‹masked›", read in sh)
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(sys.argv[1:]))
