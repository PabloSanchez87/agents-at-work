#!/usr/bin/env python3
"""PreToolUse hook (my-herdr): asks the user before a command moves HEAD of a checkout another live agent of this
machine is using. A seat belt:
aliases, scripts and sh -c get through. Fails open: when hc or git do not answer in time, or anything goes wrong,
it says nothing and the command runs."""
import contextlib, json, os, re, subprocess, sys, time

_T0 = time.monotonic()   # the hook's start, for the decision log's time budget
LOG_TIMEOUT = 10   # this hook's timeout in claude/settings.my-herdr.json

HOOKS = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HOOKS)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HOOKS)), "scripts"))
from publish_gate import (answer, base, git_sub, readings, segments, split_heredocs, strip_wrappers,  # noqa: E402
                          without_redirections)
import hc_common  # noqa: E402

KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{"}   # the command comes after them
MOVING_FLAGS = {"-b", "-B", "--orphan", "--detach", "-t", "--track"}


BUDGET = 7           # seconds for one hook run, every folder and call (the hook's timeout is 10: settings)
STARTUP_BUDGET = 4   # for the start-up line (herdr_context.py does many other things within its own timeout)
_deadline = None     # time.monotonic() at which the current run gives up; None outside a run


@contextlib.contextmanager
def clock(seconds):
    """One hard deadline for everything run inside: each hc and git call gets min(its timeout, the time left)."""
    global _deadline
    _deadline = time.monotonic() + seconds
    try:
        yield
    finally:
        _deadline = None


def _left(own):
    """The timeout for one call: own, cut to the time left in this run (0: the time is up, do not start it)."""
    return own if _deadline is None else max(0.0, min(own, _deadline - time.monotonic()))


def native_path(p, nt=None):
    """Git Bash's /d/x is D:/x for Windows' git and Python (native Windows only; elsewhere p as is)."""
    if nt is None:
        nt = os.name == "nt"
    m = re.match(r"^/([a-zA-Z])(/.*|)$", p or "") if nt else None
    return f"{m.group(1).upper()}:{m.group(2) or '/'}" if m else p


def _git(folder, *args):
    t = _left(5)
    if t <= 0:
        return None
    try:
        r = subprocess.run(["git", "-C", native_path(folder) or ".", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=t, stdin=subprocess.DEVNULL)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _is_commit(folder, x):
    return _git(folder, "rev-parse", "--verify", "-q", x + "^{commit}") is not None


def _exists(folder, x):
    return os.path.exists(os.path.join(native_path(folder) or ".", native_path(x)))


def _current(folder):
    return _git(folder, "rev-parse", "--abbrev-ref", "HEAD")


HEAD_SUBS = {"switch", "checkout", "rebase", "bisect", "stash"}   # git subcommands moves_head judges
BISECT_MOVES = {"start", "reset", "good", "bad", "new", "old", "skip", "run"}
REBASE_VALUE = {"--onto", "-s", "--strategy", "-X", "--strategy-option", "-x", "--exec"}


def moves_head(sub, args, folder, is_commit=_is_commit, exists=_exists, current=_current):
    """Whether `git <sub> <args>` run in folder moves its HEAD to another branch or commit. switch always does;
    checkout does with a branch, commit, tag, `-` or a branch-making flag, not with `--`/paths, `-p`, two or more
    positional arguments, a single one that is an existing path and not a commit, or the branch already checked
    out. Also `rebase <upstream> <branch>` (checks out <branch> first), the bisect steps that check out commits
    and `stash branch`. Commands that discard work without changing branch (reset --hard, restore .) are not."""
    if sub == "switch":
        return True
    if sub == "bisect":
        return bool(args) and args[0] in BISECT_MOVES
    if sub == "stash":
        return bool(args) and args[0] == "branch"
    if sub == "rebase":
        pos, i = [], 0
        while i < len(args):
            if args[i] in REBASE_VALUE:
                i += 2
                continue
            if not args[i].startswith("-"):
                pos.append(args[i])
            i += 1
        return len(pos) >= 2
    if args and args[-1] == "--":   # `git checkout main --`: no paths after it, still a branch switch
        args = args[:-1]
    if sub != "checkout" or "--" in args or "-p" in args or "--patch" in args:
        return False
    if "-" in args or any(a in MOVING_FLAGS or a.startswith(("--orphan=", "--track=")) for a in args):
        return True
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) != 1:
        return False
    x = pos[0]
    if x == current(folder):
        return False
    return not (exists(folder, x) and not is_commit(folder, x))


def _join(folder, x):
    """folder/x with ~ and $VARS of x expanded (from the hook's environment), as a native path; None (unknown) if
    x names a variable the hook does not know, or x is relative to an unknown folder."""
    t = os.path.expandvars(os.path.expanduser(x))
    if "$" in t:
        return None
    t = native_path(t)
    if folder is None and not (os.path.isabs(t) or t.startswith(("/", "\\"))):   # Python 3.13 ntpath: /x is not abs
        return None
    return os.path.join(native_path(folder) or ".", t)


def _cd(folder, w):
    """The folder after `cd [-L|-P|-e|-@] [--] [dir]` (w starts with cd); without dir, home; `cd -` (the previous
    folder) is unknown: None."""
    args = w[1:]
    while args and re.fullmatch(r"-[LPe@]+|--", args[0]):
        if args.pop(0) == "--":
            break
    if args and args[0] == "-":
        return None
    return _join(folder, args[0] if args else "~")


def _words(w):
    """w without leading shell keywords (`if`, `do`, `!`, `{`…) nor redirections (`2>&1`, `> f`, `< f`):
    segments() keeps them as words, and they are not the command nor its arguments."""
    i = 0
    while i < len(w) and w[i] in KEYWORDS:
        i += 1
    w = without_redirections(w[i:])
    out, i = [], 0
    while i < len(w):
        if w[i] in ("<", "<<<"):
            i += 2
            continue
        out.append(w[i])
        i += 1
    return out


def gh_checkout(w):
    """Whether w (starts with gh) is `gh pr checkout` or gh's built-in alias `gh co`, also after -R/--repo."""
    i = 1
    while i < len(w):
        if w[i] in ("-R", "--repo"):
            i += 2
        elif w[i].startswith("--repo="):
            i += 1
        else:
            break
    return w[i:i + 2] == ["pr", "checkout"] or w[i:i + 1] == ["co"]


def head_moves(cmd, cwd):
    """The folders (normalised, sorted) whose HEAD cmd would move, run from cwd; [] if none. Follows `cd` and
    `git -C` (a folder it cannot know, after `cd -` or with an unknown $VAR, is not judged); text that only names
    the command (quotes, heredoc bodies, grep) does not count."""
    out = set()
    for text in readings(cmd):
        if "<<" in text:
            split = split_heredocs(text)
            text = split[0] if split else text
        segs = segments(text)
        if segs is None:
            continue
        folder = native_path(cwd)
        for w in segs:
            w = strip_wrappers(_words(w))
            if not w:
                continue
            b = base(w[0])
            if b == "cd":
                folder = _cd(folder, w)
            elif b == "gh" and gh_checkout(w):
                if folder:
                    out.add(os.path.normpath(folder))
            elif b == "git":
                sub, args, dir_c = git_sub(w)
                d = _join(folder, dir_c) if dir_c else folder
                if d and sub in HEAD_SUBS and moves_head(sub, args, d):
                    out.add(os.path.normpath(d))
    return sorted(out)


def hc_json(*args):   # module attribute: tests patch it
    """hc_common.hc_json within the run's deadline: `hc <args> --json` parsed, or None."""
    t = _left(5)
    if t <= 0:
        return None
    try:
        r = subprocess.run(["hc", *args, "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=t, stdin=subprocess.DEVNULL)   # utf-8: Windows paths
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def checkout_id(folder):
    """The checkout folder is in, as git's absolute git dir (one per worktree) through realpath and normcase, so
    D:/x, D:\\x and /d/x compare equal; None if folder is not in a checkout."""
    g = _git(folder, "rev-parse", "--absolute-git-dir")
    return os.path.normcase(os.path.realpath(native_path(g))) if g else None


def peers(folder, me):
    """Live agents of this machine, other than me, whose current folder is in folder's checkout: a list of
    {"address", "name"}; None when it cannot tell (hc does not answer, or the run's deadline passed finding none).
    Parents and children count; codex children work in their own clone, so they do not match. A terminal with an
    agent status counts whatever its foreground: on native Windows a live agent shows the tab's shell there, and a
    tab whose agent quit keeps its status (reference/herdr-core/skill.md, Status), so that one is asked about too."""
    ls = hc_json("ls")
    terms = ls.get("terminals") if isinstance(ls, dict) else None
    if not isinstance(terms, list):
        return None
    mine = checkout_id(folder)
    if not mine:
        return []
    import my_name
    out, ids = [], {}
    for x in terms:
        a = x.get("address") if isinstance(x, dict) else None
        if not isinstance(a, str) or not a or a == me or "/" in a or x.get("state") != "live":
            continue
        if not (x.get("status") or hc_common.is_agent(x.get("agent"))):
            continue
        if _left(1) <= 0:
            return out or None
        t = hc_json("get", a)
        t = t if isinstance(t, dict) else {}
        fg = t.get("foreground") if isinstance(t.get("foreground"), dict) else {}
        cwd = fg.get("cwd") or t.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            continue
        if cwd not in ids:
            ids[cwd] = checkout_id(cwd)
        if ids[cwd] == mine:
            out.append({"address": a, "name": my_name.resolve(t if t.get("address") else {**t, "address": a})})
    return out


def machine():   # module attribute: tests patch it
    import my_name
    return my_name.own_machine()


def _labels(found):
    """The peers as the user sees them: "<machine> · <name> (<address>)"."""
    import my_name
    m = machine()
    return ", ".join(f"{my_name.visible(m, p['name'])} ({p['address']})" for p in found)


def worktree_hint(folder):
    """The ready `git worktree add` for folder's repo, in herdr's worktrees folder (as scripts/issue.sh's wtdir:
    settings.json → worktrees.directory, else ~/.herdr/worktrees) from origin's default branch."""
    common = _git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        top = os.path.dirname(native_path(common).rstrip("/\\"))
    else:
        top = _git(folder, "rev-parse", "--show-toplevel") or folder
    repo = os.path.basename(top.rstrip("/\\")) or "<repo>"
    ref = _git(folder, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD") or "origin/main"
    app = os.environ.get("HERDR_APP_HOME") or os.path.join(os.path.expanduser("~"), ".config", "herdr-app")
    try:
        with open(os.path.join(app, "settings.json"), encoding="utf-8") as f:
            wt = (json.load(f).get("worktrees") or {}).get("directory")
    except (OSError, ValueError, AttributeError):
        wt = None
    wt = (wt if isinstance(wt, str) and wt.strip() else "~/.herdr/worktrees").strip().replace("\\", "/").rstrip("/")
    return (f"git worktree add --no-track -b <branch> {wt}/{repo}/<branch> {ref}, then work there with "
            "git -C <that path> and absolute paths")


def decide(d):
    """Prints an `ask` (and exits) when the Bash command would move HEAD of a checkout another live agent of this
    machine works in; otherwise prints nothing."""
    ti = d.get("tool_input")
    if d.get("tool_name") != "Bash" or not isinstance(ti, dict):
        return
    cmd = ti.get("command")
    if not isinstance(cmd, str) or not re.search(r"\b(checkout|switch|co|rebase|bisect|stash)\b", cmd):
        return
    # Raw HC_TERMINAL_ID, not hc_common.own_terminal(): this guard protects the OTHER sessions in the checkout,
    # so a nested `claude -p` is judged as the outer session and still asks.
    me = os.environ.get("HC_TERMINAL_ID", "")
    if not me:   # outside herdr: no other sessions to know about
        return
    cwd = d.get("cwd") if isinstance(d.get("cwd"), str) and d.get("cwd") else os.getcwd()
    with clock(BUDGET):
        for folder in head_moves(cmd, cwd):
            found = peers(folder, me)
            if not found:
                continue
            answer("ask", f"Shared checkout: {_labels(found)} also works in {folder}; this command changes what is "
                          f"checked out there under them. Prefer a worktree: {worktree_hint(folder)}. Approve only "
                          "if that session no longer counts.", rule="shared-checkout")


def shared_line(folder, me):
    """The start-up line naming the other live agents in this checkout, or ""."""
    with clock(STARTUP_BUDGET):
        found = peers(folder, me)
    if not found:
        return ""
    return (f"Also working in this checkout: {_labels(found)}. To change branch, use a worktree (the shared-checkout "
            "hook asks the user otherwise).")


def main():
    try:
        d = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return
    if isinstance(d, dict):
        decide(d)


def log_last():
    """The decision log row of this run's answer, if any: after it is printed and flushed, within the
    hook's budget; never failing."""
    try:
        import publish_gate
        if publish_gate.LAST:
            sys.stdout.flush()
            _log_bounded("shared_checkout", publish_gate.LAST[1], publish_gate.LAST[0], LOG_TIMEOUT)
    except BaseException:
        pass


def _log_bounded(hook, rule, decision, timeout):
    """The decision log row, after the answer is flushed: the import and the write run in a daemon thread
    waited for within this hook's budget (decision_log.budget, inlined: no import outside the thread)."""
    try:
        import threading

        def write():
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import decision_log
            decision_log.record(hook, rule, decision)
        left = max(0.0, min(0.25, _T0 + timeout - 3.0 - time.monotonic()))
        if left > 0:
            t = threading.Thread(target=write, daemon=True)
            t.start()
            t.join(left)
    except BaseException:
        pass


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        log_last()
        sys.stdout.flush()
        os._exit(e.code if isinstance(e.code, int) else 0)   # a log write stuck in its thread cannot keep it alive
    except BaseException:
        pass   # fail open: a seat belt, not a gate
