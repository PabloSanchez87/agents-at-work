"""Decision log of my-herdr's hooks: one CSV row per `deny` or `ask` of a PreToolUse hook, and per auto mode
denial Claude Code reports (PermissionDenied), so the retro can count denials instead of guessing them from notes.

Columns: date (local, seconds), terminal ($HC_TERMINAL_ID, else "-"), hook, rule (a fixed id chosen in the hook's
code, never built from the command), decision. NEVER the command, a path, a name, a reason text or a host: on the work
machine those would be company data. The terminal's role is not looked up here (no hc call on the hot path):
`my-retro` joins the terminal with the agent log, which has its parent.

The file is LOCAL, outside the repo: $XDG_STATE_HOME/my-herdr/decision-log.csv (~/.local/state/my-herdr/…), beside
the agent log; MY_HERDR_DECISION_LOG_CSV overrides the path and MY_HERDR_NO_DECISION_LOG=1 turns it off. So does the
feedback module being off (the installers write feedback=off in ~/.config/my-herdr/modules): only the retro reads these
files. That never changes a hook's answer, which is out before the file is read; if it cannot be read, the row is written.

record() can only fail silently: one short append (no lock, no retry, never blocking on a FIFO), inside a catch-all.
Hooks run record() in a daemon thread they wait for at most 0.25 s (deadline.log(), the hooks' _log_bounded()), then
exit with os._exit, so a stalled disk never keeps a hook alive longer than that. It is called after the hook's
answer is out and flushed, and only from a hook process (deadline.supervise() for the supervised guards, the
`__main__` block of the others), never from code a test imports and calls.

The file has no header line (two hooks writing their first row at once could both add one): the columns are COLUMNS.

reports.csv, beside it, is the same kind of local log for children's reports: one row `date,terminal,kind`
when a child really reports, `kind` from REPORT_KINDS: `hc-send` (peer_links.py: a child's `hc send` to its parent)
or `report-end` (codex_notice.py: a Codex child's answer between REPORT-BEGIN and REPORT-END). Same off switch;
a private session still writes it, since it is never synced.
"""
import os, re, time

COLUMNS = ("date", "terminal", "hook", "rule", "decision")
HOOKS = {"publish_gate", "remote_gate", "secrets_guard", "shared_checkout", "zsh_words", "visible_agents", "auto-mode"}
_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
_TERMINAL = re.compile(r"t[0-9][0-9a-z]{0,14}")   # a herdr terminal id (scripts/my_name.py), never a name
REPORT_COLUMNS = ("date", "terminal", "kind")
REPORT_KINDS = {"hc-send", "report-end"}


def path(env=None):
    env = os.environ if env is None else env
    state = env.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return env.get("MY_HERDR_DECISION_LOG_CSV") or os.path.join(state, "my-herdr", "decision-log.csv")


def reports_path(env=None):
    """reports.csv, in the decision log's folder (so MY_HERDR_DECISION_LOG_CSV moves both)."""
    return os.path.join(os.path.dirname(os.path.abspath(path(env))), "reports.csv")


def wanted(env):
    """False with the switch set or the feedback module off. Only for these logs, never for a decision."""
    if env.get("MY_HERDR_NO_DECISION_LOG"):
        return False
    config = env.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    try:
        # O_NONBLOCK: a FIFO there must not hold the thread.
        fd = os.open(os.path.join(config, "my-herdr", "modules"), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with open(fd, encoding="utf-8-sig") as f:
            return not re.search(r"^feedback=off\s*$", f.read(65536), re.M)
    except (OSError, ValueError):
        return True


def terminal_field(t):
    return t if isinstance(t, str) and _TERMINAL.fullmatch(t) else "-"


def record_report(kind, terminal, env=None):
    """Appends one child report row (kind from REPORT_KINDS, terminal a herdr id); any failure writes nothing."""
    try:
        env = os.environ if env is None else env
        # No private check, unlike record(): reports.csv is never synced, so it never leaves the machine.
        if kind not in REPORT_KINDS or terminal_field(terminal) == "-" or not wanted(env):
            return
        when = time.strftime("%Y-%m-%dT%H:%M:%S")
        append(reports_path(env), ",".join((when, terminal, kind)) + "\n")
    except BaseException:
        pass


def row(hook, rule, decision, env=None, now=None):
    """The CSV line for one decision, every field from a closed set or a strict pattern."""
    env = os.environ if env is None else env
    hook = hook if hook in HOOKS else "other"
    rule = rule if isinstance(rule, str) and _ID.fullmatch(rule) else "unlabelled"
    t = terminal_field(env.get("HC_TERMINAL_ID", ""))
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    return ",".join((when, t, hook, rule, decision)) + "\n"


def record(hook, rule, decision, env=None):
    """Appends the row of one deny or ask; anything else, or any failure, writes nothing."""
    try:
        env = os.environ if env is None else env
        # A session marked private (MY_HERDR_PRIVATE=1) writes nothing: on a public machine `my-retro mark` from
        # another session would publish its rows.
        if env.get("MY_HERDR_PRIVATE") == "1" or decision not in ("deny", "ask") or not wanted(env):
            return
        append(path(env), row(hook, rule, decision, env))
    except BaseException:
        pass


def append(p, line):
    """One short append of an ASCII line to p (made if missing): no FIFO wait, no symlink, raises on failure."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    flags = (os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(p, flags, 0o600)
    try:
        if os.name == "nt":
            append_locked(fd, line.encode("ascii"))
        else:
            os.write(fd, line.encode("ascii"))   # one O_APPEND write of a short line: atomic on POSIX
    finally:
        os.close(fd)


def append_locked(fd, data):
    """Native Windows: O_APPEND is a seek to the end, then a write, so two hooks could write at the same offset.
    Lock byte 0 (no wait: a few short tries), append, unlock. No lock in time: the row is dropped, never mixed."""
    import msvcrt
    for _ in range(20):
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            time.sleep(0.01)
    else:
        return
    try:
        os.write(fd, data)   # O_APPEND: at the end, whatever the position
    finally:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

