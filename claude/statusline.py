#!/usr/bin/env python3
"""Claude Code status line (my-herdr): a short line for Claude Code and, per herdr terminal, a file
with ONLY numbers for the mods (context, plan limits, cache, model).

Claude Code runs this script after every response (and at start, on compaction, when a limit or the
cache expires…) and passes on stdin a JSON with the session state
(https://code.claude.com/docs/en/statusline.md).

  statusline.py        →  stdout: the line (no cost: it is an estimate at API prices and the user
                           works with a subscription). For example:
                           personal · Opus 5.5 high · ctx 49% (488k) · 5h 67% →23:00 · 7d 72%
                           (the account, by its label, only with a second profile: ~/.config/my-herdr/second-profile)
                           and, while a publish grant is active (my-grant), "· grant →23:11" at the end
                           (read with active_grant() from claude/hooks/publish_gate.py; never written here)
                       →  file: ~/.cache/my-herdr/cc/<HC_TERMINAL_ID>.json (or <session_id>.json
                           outside herdr). Format "v": 4, fields in summary().
                       →  file: ~/.cache/my-herdr/accounts/<account>.json, the same snapshot, only when
                           it has plan limits; kept after the session ends (last known usage).
                       →  file: ~/.cache/my-herdr/account-labels.json, the accounts' labels for the mods, only
                           when they change (scripts/preferences.py has the rule and writes it)
  statusline.py end    →  SessionEnd hook: deletes the file of that terminal or session.

Colours: yellow from 70 % and red from 90 % (honours NO_COLOR). If it does not fit (COLUMNS), pieces
are dropped: cache, model, account, 7d, 5h; the context and the grant are never dropped. 5h and 7d appear only when Claude Code
sends rate_limits (subscription plans, after the session's first API response).
Privacy: the file does NOT store paths, repos, branches, titles or URLs (on the work PC they would be
company data): numbers, booleans, values from closed lists and the session id.
Debugging: with MY_HERDR_SL_RAW=1 it saves the full JSON in ~/.cache/my-herdr/debug/ (outside cc/,
so no mod reads it); without the variable, that dump is deleted.
Reads and writes UTF-8 bytes (on Windows, Python would use cp1252). Never fails outwards: exits 0.
"""
import json, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "hooks"))
try:   # the publish grant (my-grant): the same validity checks as the hook that applies it
    from publish_gate import active_grant
except Exception:
    active_grant = None
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "scripts"))
try:   # the accounts' labels
    import preferences
except Exception:
    preferences = None

CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr")
DIR = os.path.join(CACHE, "cc")
# Latest snapshot with plan limits of each account, <account>.json (outside cc/: never deleted when a session
# ends, so the my-tabs pill keeps each account's last known usage).
ACCOUNTS = os.path.join(CACHE, "accounts")
RAW = os.path.join(CACHE, "debug", "statusline-raw.json")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SESSION_DAYS = 7   # <session_id>.json files (sessions outside herdr) older than this are deleted
TERMINAL_DAYS = 1  # t*.json files (herdr terminals) untouched for longer than this: terminal no longer exists


def num(d, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    if isinstance(d, bool) or not isinstance(d, (int, float)) or d != d or abs(d) == float("inf"):
        return None
    return d


def field(d, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def text(v, maxlen=40):
    """Only short printable names, nothing that looks like a path, URL or ARN."""
    ok = isinstance(v, str) and 0 < len(v) <= maxlen and v.isprintable() and not set(v) & set("/\\:@")
    return v if ok else None


def boolean(v):
    return v if isinstance(v, bool) else None


KNOWN_ACCOUNTS = ("main", "second")   # identifiers of the two profile folders (docs/english/glossary.md)
OTHER_ACCOUNT = "other"   # another folder named like a known account, or with a name that is not safe to store


def labels():
    """{identifier: label} of the two accounts, with no process started (this runs on every render). If they cannot be
    read (a wrong value in the preferences file), the identifiers: the line never breaks."""
    try:
        return preferences.accounts(preferences.load(), git=False)
    except Exception:
        return {a: a for a in KNOWN_ACCOUNTS}


def second_profile():
    """The second profile's folder, or None (single account). The same reader as second_profile() in
    scripts/claude_account.py (a test keeps them equal): ~/.config/my-herdr/second-profile, first line,
    ~ expanded, quotes and a BOM tolerated; the default profile itself counts as none."""
    conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
                        "my-herdr", "second-profile")
    try:
        with open(conf, encoding="utf-8-sig") as f:
            line = f.readline().strip().strip('"').strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not line:
        return None
    folder = os.path.expanduser(line)
    if not os.path.isabs(folder):   # relative: each process would resolve it elsewhere
        return None
    work = os.path.join(os.path.expanduser("~"), ".claude")
    return None if os.path.normcase(os.path.realpath(folder)) == os.path.normcase(os.path.realpath(work)) else folder


def account(names):
    """The Claude Code account (profile) of this session, from CLAUDE_CONFIG_DIR: unset or ~/.claude =
    "main", the configured second profile = "second" (compared by realpath); any other folder: its name,
    or OTHER_ACCOUNT if that name is a known account's (identifier or label, in names) or not a safe short name."""
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    if not d:
        return "main"
    real = lambda p: os.path.realpath(os.path.expanduser(p))   # a link to ~/.claude is still main
    d = real(d)
    known = {real("~/.claude"): "main"}
    second = second_profile()
    if second:
        known.setdefault(real(second), "second")
    if d in known:
        return known[d]
    name = text(os.path.basename(d))
    return name if name and name not in (*names, *names.values()) else OTHER_ACCOUNT


def summary(ev):
    effort = field(ev, "effort", "level")
    names = labels()
    who = account(names)
    return {
        "v": 4,
        "t": int(time.time()),
        "terminal": os.environ.get("HC_TERMINAL_ID") or None,
        "account": who,                         # identifier: main, second, or another profile folder's name
        "account_label": names.get(who, who),   # what the person sees
        "session_id": text(ev.get("session_id"), 64),
        "model": text(field(ev, "model", "display_name")),
        "effort": effort if effort in EFFORTS else None,
        "fast": boolean(ev.get("fast_mode")),
        "ctx_pct": num(ev, "context_window", "used_percentage"),        # relative to auto-compaction
        "ctx_tokens": num(ev, "context_window", "total_input_tokens"),
        "ctx_window": num(ev, "context_window", "context_window_size"),
        "lim_5h_pct": num(ev, "rate_limits", "five_hour", "used_percentage"),
        "lim_5h_reset": num(ev, "rate_limits", "five_hour", "resets_at"),
        "lim_7d_pct": num(ev, "rate_limits", "seven_day", "used_percentage"),
        "lim_7d_reset": num(ev, "rate_limits", "seven_day", "resets_at"),
        "cache_warm": boolean(field(ev, "prompt_cache", "warm")),
        "cache_expires": num(ev, "prompt_cache", "expires_at"),
        "cache_reload_tokens": num(ev, "prompt_cache", "recache_tokens_if_cold"),
        "cost_usd": num(ev, "cost", "total_cost_usd"),               # statistics only; never shown
    }


def thousands(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def grant_text(until, now=None):
    """'grant →23:11' (local time), with ' tomorrow' when it ends on another day."""
    now = time.time() if now is None else now
    s = time.strftime("grant →%H:%M", time.localtime(until))
    return s + " tomorrow" if time.localtime(until)[:3] != time.localtime(now)[:3] else s


def line(r, width=None, color=True, show_account=True, grant=None):
    def paint(s, pct, warn=70, alarm=90):
        if not color or pct < warn:
            return s
        return f"\x1b[{31 if pct >= alarm else 33}m{s}\x1b[0m"

    p = []  # (priority, visible text, painted text); priority 0 = the last one dropped
    if r["account"] and show_account:   # only with two accounts (a second profile configured)
        p.append((2.5, r["account_label"], r["account_label"]))
    if r["model"]:
        m = " ".join(x for x in (r["model"], r["effort"], "fast" if r["fast"] else None) if x)
        p.append((3, m, m))
    if r["ctx_pct"] is not None:
        s = f"ctx {r['ctx_pct']:.0f}%"
        if (r["ctx_tokens"] or 0) > 200_000:
            s += f" ({thousands(r['ctx_tokens'])})"
        p.append((0, s, paint(s, r["ctx_pct"])))
    if r["lim_5h_pct"] is not None:
        s = f"5h {r['lim_5h_pct']:.0f}%"
        if r["lim_5h_pct"] >= 50 and r["lim_5h_reset"]:
            s += time.strftime(" →%H:%M", time.localtime(r["lim_5h_reset"]))
        p.append((1, s, paint(s, r["lim_5h_pct"])))
    if r["lim_7d_pct"] is not None:   # always (it used to appear only from 50 %)
        s = f"7d {r['lim_7d_pct']:.0f}%"
        p.append((2, s, paint(s, r["lim_7d_pct"])))
    if r["cache_warm"] is False and (r["cache_reload_tokens"] or 0) >= 50_000:
        s = f"cold cache {thousands(r['cache_reload_tokens'])}"
        p.append((4, s, paint(s, 70)))
    if grant:   # agents merge and push to main without asking: always shown, in the warning colour
        s = grant_text(grant)
        p.append((-1, s, paint(s, 70)))
    while width and len(p) > 1 and len(" · ".join(x[1] for x in p)) > width:
        p.remove(max(p, key=lambda x: x[0]))
    return " · ".join(x[2] for x in p)


def clean():
    """Leftovers of cancelled writes (.tmp older than 1 min), old sessions outside herdr and herdr
    terminals not updated for more than a day (a live terminal's status line rewrites it often)."""
    now = time.time()
    for n in os.listdir(DIR):
        path = os.path.join(DIR, n)
        try:
            age = now - os.path.getmtime(path)
            days = TERMINAL_DAYS if n.startswith("t") else SESSION_DAYS
            if (n.endswith(".tmp") and age > 60) or (n.endswith(".json") and age > days * 86400):
                os.unlink(path)
        except OSError:
            pass


def save(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = os.path.join(os.path.dirname(path), f".{os.path.basename(path)}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, path)   # atomic: the mod never reads a half-written file
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ---- Resume after a restart (OSC 7577, Program Resume Protocol) ------------------------------
# herdr-core relaunches a lost terminal (restart, core crash) with the command its program declared
# (https://www.superlogical.com/rex/docs/build/program-resume). Claude Code does not declare it
# (checked in 2.1.336), so the status line does: `claude --resume <session>` in its folder, with
# `--model <id>` if the model is known (the model is kept; auto mode is not).
# Message signed with OSC7577_TOKEN (set by the terminal; never written anywhere).
RESUME = os.path.join(CACHE, "resume")
SHELLS = {"zsh", "bash", "sh", "dash", "fish"}


def proc(pid):
    """(comm, ppid) of a process, or (None, None)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            s = f.read()
        return s[s.index("(") + 1:s.rindex(")")], int(s[s.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return None, None


def claude_pid():
    """The `claude` process this script hangs from (up to 8 levels up), and whether its parent is a shell."""
    pid = os.getppid()
    for _ in range(8):
        comm, ppid = proc(pid)
        if comm is None:
            return None, False
        if comm == "claude":
            return pid, proc(ppid)[0] in SHELLS
        pid = ppid
    return None, False


def osc7577(token, pid, keys):
    import base64, hashlib
    body = f"pid={pid}:time={int(time.time())}:{keys}"
    mac = hashlib.sha256(f"{body}:{token}".encode("utf-8")).hexdigest()
    return f"\x1b]7577;{body}:mac={mac}\x07"


def model_id(ev):
    """The model id (model.id of the status-line JSON), only if it is safe to pass to --model."""
    m = field(ev, "model", "id")
    if isinstance(m, str) and 0 < len(m) <= 80 and all(c.isascii() and (c.isalnum() or c in "-.[]") for c in m):
        return m
    return None


def resume_argv(session_id, from_shell, model=None):
    prog = os.environ.get("MY_HERDR_RESUME_PROG") or "claude"   # tests replace it with another program
    if from_shell:   # as it was: Claude inside a shell, which comes back when Claude exits
        if model:
            return ["sh", "-c", f'{prog} --resume "$1" --model "$2"; exec "${{SHELL:-sh}}" -l', "sh", session_id, model]
        return ["sh", "-c", f'{prog} --resume "$1"; exec "${{SHELL:-sh}}" -l', "sh", session_id]
    return [prog, "--resume", session_id] + (["--model", model] if model else [])


def to_tty(seq, pid=None):
    """Write to the terminal. Claude Code runs the status line and the hooks without a controlling
    terminal, so /dev/tty may fail: then Claude's output (/proc/<pid>/fd/1), if it is a terminal."""
    paths = [os.environ["MY_HERDR_TTY"]] if os.environ.get("MY_HERDR_TTY") else ["/dev/tty"]
    if pid and not os.environ.get("MY_HERDR_TTY"):
        target = os.path.realpath(f"/proc/{pid}/fd/1")
        if target.startswith(("/dev/pts/", "/dev/tty")):
            paths.append(target)
    for path in paths:
        try:
            with open(path, "a", encoding="utf-8") as t:   # tests use a file
                t.write(seq)
                t.flush()
            return
        except OSError:
            continue
    raise OSError("no terminal")


def declare_resume(ev, r):
    """Declare (only if it changed) how to resume this session. Silent if anything is missing."""
    import base64
    token, terminal, sid = os.environ.get("OSC7577_TOKEN"), r["terminal"], r["session_id"]
    cwd = field(ev, "workspace", "current_dir") or ev.get("cwd")
    if not (token and terminal and sid and isinstance(cwd, str) and cwd.startswith("/")) or key(terminal, None) is None:
        return
    pid, from_shell = claude_pid()
    if not pid:
        return
    model = model_id(ev)
    argv = resume_argv(sid, from_shell, model)
    if any(not a.isprintable() for a in argv + [cwd]):
        return
    fingerprint = f"{pid}|{sid}|{cwd}|{from_shell}|{model or ''}"
    marker = os.path.join(RESUME, terminal)
    try:
        with open(marker, encoding="utf-8") as f:
            if f.read() == fingerprint:
                return
    except OSError:
        pass
    b64 = lambda s: base64.b64encode(s.encode("utf-8")).decode("ascii")
    to_tty(osc7577(token, pid, "argv=" + ",".join(b64(a) for a in argv) + ":cwd=" + b64(cwd)), pid)
    os.makedirs(RESUME, mode=0o700, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write(fingerprint)


def no_resume(terminal):
    """The user closed Claude on purpose: a restart must not bring it back."""
    token = os.environ.get("OSC7577_TOKEN")
    pid, _ = claude_pid()
    if token and pid:
        to_tty(osc7577(token, pid, "clear=1"), pid)
    if terminal and key(terminal, None):
        try:
            os.unlink(os.path.join(RESUME, terminal))
        except OSError:
            pass


def key(terminal, session_id):
    for c in (terminal, session_id):
        if c and all(x.isalnum() or x in "-_" for x in c):
            return c
    return None


def end():
    """SessionEnd hook: the file of that terminal or session no longer describes anything alive."""
    try:
        ev = json.loads(sys.stdin.buffer.read() or b"{}")
    except ValueError:
        ev = {}
    terminal = os.environ.get("HC_TERMINAL_ID")
    # Deliberate exit (/exit, Ctrl+D, logout): do not resume. Other reasons (terminal going away,
    # /clear opening another session) leave resume alone: that is exactly when it is needed.
    if isinstance(ev, dict) and ev.get("reason") in ("prompt_input_exit", "logout"):
        try:
            no_resume(terminal)
        except OSError:
            pass
    k = key(terminal, ev.get("session_id") if isinstance(ev, dict) else None)
    if k:
        try:
            os.unlink(os.path.join(DIR, f"{k}.json"))
        except OSError:
            pass
    return 0


def main():
    if sys.argv[1:2] == ["end"]:
        return end()
    try:
        raw = sys.stdin.buffer.read()   # bytes: UTF-8 on Windows too
        ev = json.loads(raw)
        if not isinstance(ev, dict):
            return 0
        r = summary(ev)
        try:
            if os.environ.get("MY_HERDR_SL_RAW") == "1":
                os.makedirs(os.path.dirname(RAW), mode=0o700, exist_ok=True)
                with open(RAW, "wb") as f:
                    f.write(raw)
            elif os.path.exists(RAW):
                os.unlink(RAW)
            k = key(r["terminal"], r["session_id"])
            if k:
                save(os.path.join(DIR, f"{k}.json"), r)
                clean()
            if key(r["account"], None) and (r["lim_5h_pct"] is not None or r["lim_7d_pct"] is not None):
                save(os.path.join(ACCOUNTS, f"{r['account']}.json"), r)
        except (OSError, ValueError):
            pass
        try:
            preferences.write_labels(preferences.load(), git=False)
        except Exception:
            pass
        try:
            declare_resume(ev, r)
        except (OSError, ValueError):
            pass
        cols = os.environ.get("COLUMNS", "")
        width = int(cols) - 4 if cols.isdigit() else None
        two = second_profile() is not None
        try:
            grant = active_grant() if active_grant else None
        except Exception:
            grant = None
        sys.stdout.buffer.write((line(r, width, "NO_COLOR" not in os.environ, two, grant) + "\n").encode("utf-8"))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
