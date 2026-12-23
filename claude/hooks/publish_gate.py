#!/usr/bin/env python3
"""Publish gate (PreToolUse: Bash, Write, Edit, MultiEdit, NotebookEdit).

PR merges and pushes to main/master: ASKS the user, unless the user granted permission with
`my-grant <duration>` (typed by the user at the prompt: `! my-grant 2h`); then it ALLOWS without asking
until the grant expires. Force push, deleting main/master or `--mirror`: ALWAYS asks (the grant does not cover it).
Replaces the `ask` rules of settings: an `ask` rule applies whatever a hook says, so with it there was no way
to grant permission for a large batch.

An agent cannot grant itself permission: running the command under any of its names is denied (`my-grant` and,
from before the English migration, `mi-permiso`), as is making a copy under another name (`cp`, `ln`, `git mv`
to another target, redirections, pipes, also out of a subshell `( … )`) and touching its state file (`publish-grant`/`permiso-publicar`).
Allowed: `status` (and the old `estado`; also, as the whole command, `my-grant status` piped into
head/tail/grep/wc/cat: `status_pipeline`), reads (grep, cat, git log…, also as `for f in …; do wc -l "$f"; done`),
`git add/rm/commit` and a single `git mv`
(from `mi_permiso.py` to the name `my_grant.py`, which is also denied to run).
It is a **textual gate, by name**: it only sees commands that spell one of the names (with quotes already
resolved and wildcards in our folders expanded). Write/Edit are only checked by the state file's name, not by
their content. If the hook fails on unexpected input, it asks (it does not allow).
The same belt guards the orchestrator:
running `my-orchestrator` (or `my_orchestrator.py`), copying it under another name or writing the label key
`my.orchestrator` (`hc label … my.orchestrator=1`, also `my.orchestrator-seen`) is denied; `my-orchestrator --show`,
reads (grep, cat, `hc ls`, `hc get`…) and texts that quote it in git, gh and fric pass. Only the user's `!` sets it.
Accepted risk (a seat belt, not a wall: with the same user there is no infallible signal that tells the user's
`!` from an agent's command; the agent controls the environment): an agent that rewrites this hook, builds the
name from variable pieces or writes from scratch a program that creates the state file. The second layer is
the auto mode classifier (it blocks "Undermining Oversight").
Rule P: in a command that names a guarded name, only a plain `|` between readers and >/dev/null, 2>&1, 1>&2
pass, and only in a flat command (no subshell, group, loop or function; no input redirection nor {fd}); the
guarded command itself takes no pipe or redirection in its statement outside the status grammar. A # is a comment only at a word start. Deny reasons name the rule and the
canonical guarded name only, never other words of the command.
A Bash command over MAX_COMMAND characters (256 KB) is denied before any parsing: lexing it would take seconds,
near the hook's timeout, after which Claude Code would let it run unchecked. The way out is a file.
The analysis runs in a child process under deadline.py: past TIMEOUT - MARGIN (5 s) the answer is ask, which the grant
does not lift.
"""
import os, sys  # noqa: E401

TIMEOUT = 20   # the hook's timeout in claude/settings.my-herdr.json (a test checks it)
if __name__ == "__main__":   # the analysis runs in a child, under a fail-closed deadline
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out
    import deadline
    deadline.supervise("publish_gate", TIMEOUT, "publish gate")

import collections, functools, itertools, json, os, re, shlex, subprocess, sys, time, warnings

MAX_S = 12 * 3600
MAX_COMMAND = 256 * 1024   # characters of a Bash command; above it, deny without parsing (fail closed)
CLASSIFY_BUDGET = 10000   # readings and command tails per command; past it, ask
BRANCHES = {"main", "master"}
STATE_FILE_NAME = "publish-grant.json"
# Not less: -o/--log-file (also through $LESS) write what it shows to a file.
READS = {"grep", "rg", "ugrep", "cat", "head", "tail", "wc", "ls", "diff", "bat"}
GIT_READS = {"log", "diff", "show", "grep", "status", "blame"}
WRAPPERS = {"sudo", "command", "env", "time", "nohup", "exec", "nice", "timeout", "stdbuf"}
# Their options that take the next word as value (`env -u HC_TERMINAL_ID hc send ...`: the value is not the command).
WRAPPER_VALUE_OPTS = {"env": {"-u", "--unset", "-C", "--chdir"},
                      "sudo": {"-u", "--user", "-g", "--group", "-C", "--close-from", "-D", "--chdir", "-h", "--host",
                               "-p", "--prompt", "-U", "--other-user"},
                      "nice": {"-n", "--adjustment"}, "timeout": {"-s", "--signal", "-k", "--kill-after"},
                      "stdbuf": {"-i", "--input", "-o", "--output", "-e", "--error"}}
INTERPRETERS = {"python", "python3", "bash", "sh", "zsh", "dash"}


def grant_file():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "my-herdr", STATE_FILE_NAME)


USES_FILE_NAME = "grant-uses.log"


def uses_file():
    """Log of what the grant let through (one line per use: epoch, kind, folder, command)."""
    return os.path.join(os.path.dirname(grant_file()), USES_FILE_NAME)


def record_use(cat, cmd, cwd):
    """Appends a use of the grant; never fails (the log is a notice, not a lock)."""
    try:
        first = " ".join(cmd.strip().splitlines()[0].split())[:160] if cmd.strip() else ""
        # The folder may come from the command's text (`cd`, `git -C`): a tab or newline in it would shift the
        # log's columns, so it is flattened and capped like the command.
        folder = " ".join(str(cwd).split())[:160] if cwd else ""
        os.makedirs(os.path.dirname(uses_file()), mode=0o700, exist_ok=True)
        # Not through a link and not into a FIFO (it would hang the hook): only a regular file.
        fd = os.open(uses_file(), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0), 0o600)   # Windows has neither
        import stat
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(f"{int(time.time())}\t{cat}\t{folder or '?'}\t{first}\n")
    except Exception:
        pass


def active_grant(now=None):
    """Seconds of 'until' if there is a valid grant; None otherwise. Distrusts links and other users' files."""
    p = grant_file()
    now = time.time() if now is None else now
    try:
        if os.path.islink(p):
            return None
        st = os.stat(p)
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            return None
        d = json.load(open(p, encoding="utf-8"))
        start, until = float(d["from"]), float(d["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if start <= now < until and until - start <= MAX_S:
        return until
    return None


# ---------------------------------------------------------------- command analysis

CONTINUATION = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
def escape_inner_hashes(s):
    """s with each unquoted # that is not at a word start escaped (shlex would start a comment there; the shell does
    not), read as the shell reads it: a word starts after an unescaped blank (space, tab, newline; not CR nor NBSP)
    or sign, a backslash escapes the next character outside single quotes (`a\\;#b`, `\\\\#`), and a # inside
    quotes is left as it is (the value does not change). A comment is copied to the end of its line. Linear."""
    out, i, n, q, start = [], 0, len(s), "", True
    while i < n:
        c = s[i]
        if q == "'":
            q = "" if c == "'" else q
        elif c == "\\" and i + 1 < n:
            out.append(s[i:i + 2])
            i, start = i + 2, False
            continue
        elif q:
            q = "" if c == q else q
        elif c in "'\"":
            q = c
        elif c == "#":
            if start:   # a comment: as is, to the end of its line (its quotes are text)
                j = s.find("\n", i)
                j = n if j < 0 else j
                out.append(s[i:j])
                i = j
                continue
            c = "\\#"
        out.append(c)
        start = not q and c in " \t\n;&|()<>"
        i += 1
    return "".join(out)


def readings(cmd):
    """The command as the shell may read it. A line with a # that ends in a backslash is read twice: joined
    to the next line (the # is inside a word or quotes) and ended there (the # starts a comment, and a comment
    does not continue on the next line)."""
    lines = cmd.split("\n")   # one pass per line, no regex backtracking over a long line of #
    last = len(lines) - 1
    apart = "\n".join(x[:-1] if i < last and "#" in x and (len(x) - len(x.rstrip("\\"))) % 2 else x
                      for i, x in enumerate(lines))
    return [cmd] if apart == cmd else [cmd, apart]


ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'")


def _ansi_c(m):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            s = m.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
        except ValueError:
            s = m.group(1)
    return "'" + s.replace("'", "'\\''") + "'"


def plain_quotes(cmd):
    """`$'…'` and `$"…"` as the plain strings they are to the shell (`git push origin $'main'`)."""
    if isinstance(cmd, Decoded):
        return cmd
    return re.sub(r'\$(?=")', "", ANSI_C.sub(_ansi_c, cmd))


class Decoded(str):
    """A command whose $'…' are decoded already (plain_quotes leaves it as it is)."""


QUOTE_AT = re.compile(r"""'[^']*'|\$'((?:[^'\\]|\\.)*)'|"(?:[^"\\]|\\.)*"|\\.|\$(?=")""", re.S)


def decoded(cmd):
    """cmd with each $'…' decoded only where the shell does it: not inside other quotes, where `'a$'"'"'b'` holds one
    for the shell that reads that text later."""
    return Decoded(QUOTE_AT.sub(lambda m: _ansi_c(m) if m.group(1) is not None else "" if m.group() == "$" else m.group(), cmd))


def lexer_text(cmd):
    """What shlex gets: continuations joined, a # inside a word escaped (shlex would start a comment there;
    the shell does not), and each newline kept (a comment ends there) before its separator."""
    return escape_inner_hashes(one_line(plain_quotes(cmd))).replace("\n", "\n ; ")


def one_line(cmd):
    """The command with its backslash-newline continuations joined (`git push origin \\⏎main` is one command):
    read as `\\` then a separator, the rest of the command would look like another command."""
    return CONTINUATION.sub(r"\1", cmd)


def bare(cmd):
    """The text without quotes or backslashes (`g''it` is git), for commands that cannot be parsed."""
    return re.sub(r"['\"\\]", "", one_line(cmd))


def cd_into(folder, w):
    """The folder after `cd [-L|-P|-e|-@] [--] [dir]` (w starts with cd): options are not the folder, and
    without a folder cd goes home. `cd -` (the previous folder, unknown here) stays an unknown folder."""
    args = w[1:]
    while args and re.fullmatch(r"-[LPe@]+|--", args[0]):
        if args.pop(0) == "--":
            break
    return os.path.join(folder or ".", os.path.expanduser(args[0] if args else "~"))


def segments(cmd):
    """List of word lists, splitting on ; && || | & and newlines, honouring quotes.
    None if it cannot be parsed (unclosed quotes…)."""
    try:
        lx = shlex.shlex(lexer_text(cmd), posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return None
    segs, cur = [], []
    for t in toks:
        if t and set(t) <= set(";&|()"):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


class Sign(str):
    """A redirection sign the shell reads as one; the same text inside quotes is a plain str, a word."""


class Descriptor(str):
    """The number, or the {name}, stuck to a redirection sign (`2>f`; in `2 >f` the 2 is a word)."""


DESCRIPTOR_MARK = "\ue011"
DESCRIPTOR = re.compile(r"(?<![^\s;&|()<>])(\d+|\{\w+(?:\[[^\]\s]*\])?\})(?=[<>](?!\())")   # 2>f, {fd}>f, {a[0]}>f


class Apart(list):
    """The words of a command inside a process substitution: its `cd` stays there."""


def command_words(cmd):
    """The words of cmd for the publish classifier, or None if it cannot be parsed: each redirection sign is a Sign,
    what is stuck in front of it a Descriptor, a run of signs is split as the shell does (`)>` is `)`, `>`), and the
    signs inside quotes are still hidden (SHOWN)."""
    text = re.sub(r"(?<!<)<<-[ \t]*", "<<", hide_quoted_signs(lexer_text(cmd)))   # `<<- EOF`: the - is of the sign
    text = DESCRIPTOR.sub(DESCRIPTOR_MARK + r"\1", text)
    lx = shlex.shlex(text, posix=True, punctuation_chars=True)
    lx.whitespace_split = True
    try:
        return [Sign(t) if t in REDIRECTIONS | {"<", "<<", "<<<", "<&"} else Descriptor(t[1:]) if t.startswith(DESCRIPTOR_MARK) else t
                for t in operators(lx)]
    except ValueError:
        return None


def command_segments(cmd):
    """segments(), knowing the redirections: the words are command_words(), and an unquoted process substitution
    (`> >(tee log)`) is a command Apart: the words after it go on with the command it is in."""
    toks = command_words(cmd)
    if toks is None:
        return None
    segs, cur, opened, inside = [], [], [], 0
    for i, t in enumerate(toks):   # sign by sign: in `))` or `);` the second one ends the command that goes on
        shown = t.translate(SHOWN)
        if t == "(" and i and toks[i - 1] in ("<", ">"):
            cur[-1] += "()"   # `>()`: a word, not a Sign
            opened.append(cur)
            cur, inside = [], inside + 1
        elif shown and set(shown) <= SEPARATORS:   # a quoted one too, as segments() does
            if cur:
                segs.append(Apart(cur) if inside else cur)
            cur = []
            if t == "(":
                opened.append(None)
            elif t == ")" and opened:
                cur = opened.pop()
                inside -= cur is not None
                cur = cur or []
        else:
            cur.append(t if isinstance(t, (Sign, Descriptor)) else shown)
    return segs + [w for w in [cur, *opened] if w]


def command_parts(cmd):
    """The commands of cmd (word lists) in the order they run, with what is between them: "(", ")", "&&", "||", "|", "|&",
    "&" and ";" (any other separator). None if it cannot be parsed. The words are command_words(), and an unquoted substitution (`$(x)`,
    `> >(tee log)`) is a command apart: the words after it go on with the command it is in."""
    toks = command_words(cmd)
    if toks is None:
        return None
    parts, cur, opened = [], [], []

    def close():
        nonlocal cur
        if cur:
            parts.append(cur)
        cur = []
    for i, t in enumerate(toks):
        shown = t.translate(SHOWN)
        if t == "(":
            if cur and cur[-1].endswith("$") or i and toks[i - 1] in ("<", ">"):
                cur[-1] = cur[-1] + "()"   # a plain word again, not a Sign: `$()`, `>()`
                opened.append(cur)
                cur = []
            else:
                close()
                opened.append(None)
            parts.append("(")
        elif t == ")":
            close()
            parts.append(")")
            cur = opened.pop() or [] if opened else []
        elif shown and set(shown) <= SEPARATORS:   # a quoted one too, as segments() does
            close()
            parts.append(t if t in ("&&", "||", "|", "|&", "&") else ";")
        else:
            cur.append(t if isinstance(t, (Sign, Descriptor)) else shown)
    close()
    return parts + [w for w in opened if w]


def drop_redirections(w):
    """(the words of a command without its redirections, how many of them come before the last one). A redirection
    is the sign, the word after it and the descriptor before it."""
    out, i, last = [], 0, 0
    while i < len(w):
        if isinstance(w[i], Sign):
            if out and isinstance(out[-1], Descriptor):
                out.pop()
            last = len(out)
            i += 2
        else:
            out.append(w[i])
            i += 1
    return out, last


def behind_keyword(w):
    """The command behind the keyword that w starts with (`then git push`, `function g { git push`). In zsh a function
    may have no name, or several."""
    return strip_wrappers(w[1 if w[0] != "function" else w.index("{") if "{" in w else 2:])


def strip_wrappers(w):
    """Removes leading VAR=x assignments and wrappers (sudo, env, timeout 5…)."""
    return w[wrappers_end(w):]


def wrappers_end(w, i=0):
    """The index of the first word from i on that is not a VAR=x assignment nor a wrapper (no copy of w)."""
    while i < len(w):
        x = w[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", x):
            i += 1
        elif os.path.basename(x) in WRAPPERS:
            takes_value = WRAPPER_VALUE_OPTS.get(os.path.basename(x), ())
            i += 1
            while i < len(w) and (w[i].startswith("-") or re.match(r"^\d+[smhd]?$", w[i])):
                i += 2 if w[i] in takes_value else 1
        else:
            break
    return i


def base(x):
    b = os.path.basename(x.replace("\\", "/")).lower()
    return b[:-4] if b.endswith(".exe") else b   # not removesuffix: Python 3.8 has none


def git_sub(w):
    """(subcommand, args, -C dir) of a git command."""
    i, dir_c = 1, None
    while i < len(w):
        x = w[i]
        if x in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"):
            if x == "-C" and i + 1 < len(w):
                dir_c = w[i + 1]
            i += 2
        elif x.startswith("-"):
            i += 1
        else:
            return x, w[i + 1:], dir_c
    return None, [], dir_c


def git_folder(w, cwd):
    """The folder a git command works in: each -C goes on from the one before, and another repository is not known."""
    sub, args, _ = git_sub(w)
    opts = w[1:len(w) - len(args) - bool(sub)]
    if any(x.startswith(("--git-dir", "--work-tree")) for x in opts):
        return UNKNOWN_DIR
    for name, value in zip(opts, opts[1:]):
        cwd = os.path.join(cwd or ".", os.path.expanduser(value)) if name == "-C" else cwd
    return cwd


# The folder of a command that runs somewhere this gate cannot follow (`git --git-dir=x`, `GIT_DIR=x git`,
# `env -C x git`): its branch is unknown, so a push without an explicit branch asks.
UNKNOWN_DIR = "<unknown folder>"


def current_branch(cwd):
    if cwd and cwd.startswith(UNKNOWN_DIR):
        return None
    key = folder_key(cwd)   # one git call per folder and command (classify_where empties it)
    if key not in _branches:
        _branches[key] = _git_branch(cwd)
    return _branches[key]


_branches = {}
NT = os.name == "nt"   # a module attribute: tests patch it


def folder_key(p):
    """A key equal for two spellings of a folder only when git reads them as the same folder. Native Windows git
    resolves .. lexically (`missing/..` is the folder itself): the normalised, case-folded path. POSIX git follows a
    link before .. and fails on a missing folder: the path as written. The unknown-folder mark is kept as it is."""
    if not p or p.startswith(UNKNOWN_DIR) or not NT:
        return p
    import ntpath
    return ntpath.normcase(ntpath.normpath(p))


def _git_branch(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd or ".", "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        return one_head(r.stdout.strip()) if r.returncode == 0 else None   # heads/x when a tag is called x too
    except (OSError, subprocess.SubprocessError):
        return None


def target(ref):
    ref = ref.lstrip("+")
    dst = ref.split(":", 1)[1] if ":" in ref else ref
    for p in ("refs/heads/", "heads/"):   # git resolves `heads/main` to refs/heads/main
        dst = dst[len(p):] if dst.startswith(p) else dst
    return dst


# --force-with-lease passes only in this exact shape (anything else asks): options from LEASE_OPTS, an explicit
# remote and explicit src:dst refspecs whose destination is a literal branch that is not main/master. With an
# explicit destination, the current branch, push.default, remote.<n>.push, -c or --git-dir cannot redirect it.
# A bare branch refspec passes only through bare_lease_push, which reads the whole command.
DANGEROUS = ("--force", "--force-with-lease", "--force-if-includes", "--mirror", "--delete", "--prune", "--all",
             "--branches")
LEASE_OPTS = {"--force-with-lease", "--force-if-includes", "-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose",
              "--porcelain", "--dry-run", "-n"}
LEASE_VALUE = re.compile(r"--force-with-lease=[A-Za-z0-9._/-]+(?::[0-9a-fA-F]*)?\Z")
REMOTE_NAME = re.compile(r"[A-Za-z0-9._-]+\Z")
LEASE_REFSPEC = re.compile(r"(?:[A-Za-z0-9._/-]+|HEAD):([A-Za-z0-9._/-]+)\Z")


def lease_ok(args):
    """Only a --force-with-lease push in the exact safe shape (see LEASE_OPTS)."""
    pos = []
    for x in args:
        if x.startswith("-"):
            if x not in LEASE_OPTS and not LEASE_VALUE.match(x):
                return False
        else:
            pos.append(x)
    if len(pos) < 2 or not REMOTE_NAME.match(pos[0]):
        return False
    for r in pos[1:]:
        m = LEASE_REFSPEC.match(r)
        if not m:
            return False
        dst = m.group(1)
        for p in ("refs/heads/", "heads/"):
            dst = dst[len(p):] if dst.startswith(p) else dst
        if not dst or dst in BRANCHES or dst in ("HEAD", "@") or dst.startswith(("refs/", "/")) or ".." in dst:
            return False
    return True


# `git push [opts] --force-with-lease=<branch>[:<sha>] <remote> <branch>` as the WHOLE command (no shell syntax
# at all, so nothing runs around it) passes when the one lease names the one bare branch pushed and git's config
# cannot send that branch elsewhere: no remote.<r>.push (a mapping, even a forced +one), no remote.<r>.mirror, and
# push.default upstream/tracking only with branch.<b>.merge absent or the same branch. Anything else asks.
BARE_LEASE_TEXT = re.compile(r"[ \t]*git[ \t]+push(?:[ \t]+[A-Za-z0-9._/:=-]+)+[ \t]*\Z")
BARE_LEASE_VALUE = re.compile(r"--force-with-lease=([A-Za-z0-9._/-]+)(?::[0-9a-fA-F]+)?\Z")


def one_head(ref):
    """The branch a ref names: at most one refs/heads/ or heads/ prefix off (refs/heads/heads/x is heads/x)."""
    for p in ("refs/heads/", "heads/"):
        if ref.startswith(p):
            return ref[len(p):]
    return ref


def plain_branch(b):
    """A branch name git accepts (check-ref-format --branch, within [A-Za-z0-9._/-]) that cannot read as another
    ref: not main/master, HEAD or @, no refs/ or heads/ left, no .., //, leading -, ., /, trailing /, ., .lock."""
    return bool(b) and b not in BRANCHES | {"HEAD", "@"} and not b.startswith(("refs/", "heads/", "-")) \
        and ".." not in b and not b.endswith((".", "/")) \
        and all(c and not c.startswith(".") and not c.endswith(".lock") for c in b.split("/"))


def bare_lease_push(cmd, cwd):
    if not cwd or cwd.startswith(UNKNOWN_DIR) or not BARE_LEASE_TEXT.match(cmd):
        return False
    pos, leases = [], []
    for x in cmd.split()[2:]:
        m = BARE_LEASE_VALUE.match(x)
        if m:
            leases.append(m.group(1))
        elif x.startswith("-"):
            if x == "--force-with-lease" or x not in LEASE_OPTS:
                return False
        else:
            pos.append(x)
    if len(leases) != 1 or len(pos) != 2 or not REMOTE_NAME.match(pos[0]) or ":" in pos[1]:
        return False
    remote, branch = pos[0], one_head(pos[1])
    if not plain_branch(branch) or one_head(leases[0]) != branch:
        return False
    conf = push_config(cwd)
    if conf is None or f"remote.{remote}.push" in conf or is_mirror(conf, remote):
        return False
    if any(v.lower() in ("upstream", "tracking") for v in conf.get("push.default", [])):
        return all(v == "refs/heads/" + branch for v in conf.get(f"branch.{branch}.merge", []))
    return True


# ---------------------------------------------------------------- the branch a push reaches
# The shell, git's configuration or an earlier part of the same command may choose it. What cannot be told asks.

PROTECTED_REFS = [p + b for b in sorted(BRANCHES) for p in ("", "heads/", "refs/heads/")]
# The two ways to write the current branch that are read; each becomes CURRENT (a character no branch has).
CURRENT = "\ue010"
CURRENT_SUBSTITUTION = re.compile(r"\$\(\s*git\s+(?:branch\s+--show-current|rev-parse\s+--abbrev-ref\s+HEAD)\s*\)"
                                  r"|`\s*git\s+(?:branch\s+--show-current|rev-parse\s+--abbrev-ref\s+HEAD)\s*`")
EXPANSION = re.compile(r"\$\([^()]*\)|\$\{[^{}]*\}|`[^`]*`")
BUILT = re.compile("[$`%s]" % CURRENT)


def protected(branches):
    """Whether any of the branches is main/master or cannot be told (None)."""
    return any(b is None or b in BRANCHES for b in branches)


BRACES = re.compile(r"\{[^{}]*,[^{}]*\}")   # {a,b}: more than one word


def collapsed(ref):
    """A refspec with each expansion as a lone `$` (a `:` inside `$(cut -d: x)` is not the refspec's)."""
    before = None
    while before != ref:
        before, ref = ref, EXPANSION.sub("$", ref)
    if "$(" in ref:   # not read whole: any text
        return "$"
    return ref


def may_be_protected(dst):
    """Whether a destination with an expansion could be main/master: what is written before it starts one of their names."""
    before = BUILT.split(dst, maxsplit=1)[0]
    return any(n.startswith(before) for n in PROTECTED_REFS)


def push_config(cwd):
    """The settings that choose what a push without a written destination sends: {key: [values]}, or None if git
    does not say. One process per folder and command."""
    key = folder_key(cwd)
    if key not in _configs:
        _configs[key] = _push_config(cwd)
    return _configs[key]


_configs = {}


def _push_config(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd or ".", "config", "-z", "--get-regexp",
                            r"^(push\.default|remote\.pushdefault|remote\..*\.(push|mirror)|branch\..*\.(merge|remote|pushremote))$"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode not in (0, 1):
        return None
    conf = {}
    for x in filter(None, r.stdout.split("\0")):
        key, _, value = x.partition("\n")
        conf.setdefault(key, []).append(value.strip())   # a bare key (no value) is a boolean true
    return conf


def is_mirror(conf, remote):
    return any(v.lower() not in ("false", "no", "off", "0") for v in conf.get(f"remote.{remote}.mirror", []))


def config_reaches_main(conf, remote, branch, bare):
    """Whether git's configuration may send branch (None: not known) to main/master, in `git push [remote]` (bare) or
    `git push remote branch`."""
    last = lambda key: (conf.get(key) or [None])[-1]
    remote = remote or last(f"branch.{branch}.pushremote") or last("remote.pushdefault") or last(f"branch.{branch}.remote") or "origin"
    if is_mirror(conf, remote):
        return True
    for spec in conf.get(f"remote.{remote}.push", []):
        src, _, dst = spec.lstrip("+").partition(":")
        if spec.startswith("^") or not bare and branch and "*" not in src and one_head(src) != branch:
            continue
        to = target(dst if ":" in spec else src)
        if not to or to in BRANCHES or "*" in to:
            return True
    default = (last("push.default") or "").lower()
    if default == "matching":
        return bare
    return default in ("upstream", "tracking") and (
        branch is None or any(one_head(m) in BRANCHES for m in conf.get(f"branch.{branch}.merge", [])))


class Heads:
    """The branches each checkout may be on while the command runs. Before a change, the one git says. After it, the
    one it names, as long as what follows is joined to it with `&&`; past any other separator the change may have
    failed, so all the branches there were count, and after a `||` it may not even run. A change stays on the disk:
    also one made in a subshell."""

    def __init__(self, now=None, elsewhere=frozenset(), config=0, again=False):
        self.now = dict(now or {})     # {checkout: (branches, all that may be, branches before the last change)}
        self.elsewhere = elsewhere     # named by a change in a folder that is not known: it may be any
        self.config = config           # what the command did to git's configuration: 0, NEW_BRANCH or ANY_CONFIG
        self.again = again             # what is read may run after any of the changes (runs_again)
        self.skipped = False           # whether a `||` or a `|` before, in the same list, leaves what comes in doubt

    def copy(self):
        return Heads(self.now, self.elsewhere, self.config, self.again)

    def key(self):
        return frozenset(self.now.items()), self.elsewhere, self.config, self.again

    @staticmethod
    def checkout(folder):
        return not unknown_folder(folder) and git_root(folder) or folder_key(folder)

    def not_known(self):
        """Another repository or another configuration may be in use from here on."""
        self.config, self.elsewhere = ANY_CONFIG, self.elsewhere | {None}

    def at(self, folder):
        got = self.now.get(self.checkout(folder)) if self.now else None
        return (got[0] if got else frozenset([current_branch(folder)])) | self.elsewhere

    def change(self, folder, w, doubt=False):
        """Follows w (a git or gh command, without redirections) if it changes the branch of folder, or git's
        configuration (of any folder). doubt: it may not run here (`ssh vm git switch x`)."""
        self.config = max(self.config, config_after(w))
        if not changes_branch(w):
            return
        at, before = self.checkout(folder), self.at(folder)
        _, seen, previous = self.now.get(at, (None, before, frozenset([None])))
        to = branches_after(w, folder, before, previous)
        if to is not None:
            doubt = doubt or self.skipped or self.again
            # what `-` is after it: a rename is no step, and `git switch x` on x neither
            step = not doubt and not to & before and git_sub(w)[0] in ("switch", "checkout", "stash")
            self.now[at] = (to | before if doubt else to, seen | to, before if step else frozenset([None]))
            if unknown_folder(folder) or not git_root(folder):
                self.elsewhere |= to

    def inside(self, codes):
        """Follows the codes that run inside a command: which branch they leave is not read."""
        for moved, config in map(hides, codes):
            self.elsewhere |= {None} if moved else set()
            self.config = max(self.config, config)

    def may_have_failed(self):
        self.now = {k: (seen, seen, frozenset([None])) for k, (_, seen, _) in self.now.items()}


def unknown_folder(folder):
    return bool(folder) and (folder.startswith(UNKNOWN_DIR) or bool(BUILT.search(folder)))


# The first word of a loop, a function or a trap: what they have inside may run after what comes later.
RUN_AGAIN = {"for", "foreach", "while", "until", "select", "repeat", "do", "function", "trap"}


def runs_again(parts):
    for i, w in enumerate(parts):
        if parts[i:i + 2] == ["(", ")"]:   # f() { …
            return True
        w = strip_wrappers(w) if isinstance(w, list) else []
        while w and w[0] not in RUN_AGAIN and w[0] in KEYWORDS + ("builtin",):
            w = strip_wrappers(w[1:])
        if w and w[0] in RUN_AGAIN:
            return True
    return False


# git's configuration changed by the command itself, before a push. NEW_BRANCH: a branch made or renamed, which may take
# its destination from another one (it matters with push.default=upstream). ANY_CONFIG: only a push with both sides
# written can be told.
NEW_BRANCH, ANY_CONFIG = 1, 2
CONFIG_KEY = re.compile(r"(?i)(remote|push|branch|include(if)?)\.|.*[$`%s]" % CURRENT)
CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "--list", "-l"}


def config_after(w):
    """What w (a command) does to the configuration that chooses where a push goes."""
    if base(w[0]) != "git":
        return 0
    sub, args, _ = git_sub(w)
    flags, pos = [x for x in args if x.startswith("-")], [x for x in args if not x.startswith("-")]
    letters = "".join(x[1:] for x in flags if not x.startswith("--"))
    if sub == "config":
        if pos[:1] in (["get"], ["list"]) or CONFIG_READS & {x.split("=")[0] for x in flags}:
            return 0
        if pos[:1] == ["edit"] or "e" in letters or "--edit" in flags:
            return ANY_CONFIG
        writes = len(pos) > 1 or any(x.startswith(("--unset", "--re")) for x in flags)
        return ANY_CONFIG if writes and any(CONFIG_KEY.match(x) for x in pos) else 0
    if sub == "remote":   # `add` and `set-url` alone choose no branch
        return ANY_CONFIG if pos[:1] in (["rename"], ["remove"], ["rm"]) or pos[:1] == ["add"] and any(x.startswith("--m") for x in flags) else 0
    if sub == "branch":
        if "u" in letters or any(x.startswith(("--set-u", "--uns")) for x in flags):
            return ANY_CONFIG
        return NEW_BRANCH if set(letters) & set("mMcCt") or any(x.startswith(("--tr", "--mo", "--cop")) for x in flags) or len(pos) > 1 else 0
    if sub in ("switch", "checkout"):
        return NEW_BRANCH if set(letters) & set("cCbBt") or any(x.startswith(("--tr", "--cr", "--force-c")) for x in flags) else 0
    return 0


CHANGES = {"switch", "checkout", "rebase", "bisect", "stash", "branch", "symbolic-ref"}
BISECT_MOVES = {"start", "reset", "good", "bad", "new", "old", "skip", "run"}
# The options of rebase, switch and checkout: the ones that take the next word, and the others. With one that is not
# here (or cut short) the branch is not known.
VALUE_LETTERS = {"rebase": "sXxC", "symbolic-ref": "m", "switch": "U", "checkout": "U"}
VALUE_OPTIONS = {"--" + x for x in ("onto", "strategy", "strategy-option", "exec", "empty", "whitespace", "trailer", "conflict", "pathspec-from-file",
                                    "unified", "inter-hunk-context")}
OTHER_OPTIONS = {"--" + x for x in (
    "detach", "guess", "force", "discard-changes", "merge", "quiet", "progress", "track", "ignore-other-worktrees", "recurse-submodules",
    "overwrite-ignore", "ours", "theirs", "overlay", "patch", "ignore-skip-worktree-bits", "pathspec-file-nul", "continue", "skip", "abort",
    "quit", "edit-todo", "show-current-patch", "root", "keep-base", "interactive", "rebase-merges", "verbose", "stat", "force-rebase", "ff",
    "fork-point", "ignore-whitespace", "committer-date-is-author-date", "reset-author-date", "ignore-date", "signoff", "autosquash",
    "autostash", "reschedule-failed-exec", "update-refs", "apply", "verify", "rerere-autoupdate", "allow-empty-message", "keep-empty",
    "reapply-cherry-picks", "gpg-sign")}


def changes_branch(w):
    """Whether w is of a kind that may change the current branch, or its name."""
    return git_sub(w)[0] in CHANGES if base(w[0]) == "git" else base(w[0]) == "gh" and (gh_pr(w, "checkout") or w[1:2] == ["co"])


def branches_after(w, folder, now, previous):
    """The branches folder may be on after w (now: before it; previous: before the last change); None: no change."""
    if base(w[0]) == "gh":
        return frozenset([None])
    sub, args, _ = git_sub(w)

    def named(x):
        if x in ("-", "@{-1}"):
            return previous
        return frozenset([None if re.search(r"[*?\[{]", x) or BUILT.search(x) else one_head(x)])
    if sub == "bisect":
        return frozenset([None]) if args[:1] and args[0] in BISECT_MOVES else None
    if sub == "stash":
        return named(args[1]) if args[:1] == ["branch"] and len(args) > 1 else None
    new, pos, flags, paths = None, [], set(), False
    makes = {"switch": "cC", "checkout": "bB"}.get(sub, "")
    i = 0
    while i < len(args):
        x = args[i]
        i += 1
        if x == "--":
            paths = i < len(args)
            pos += args[i:]
            break
        if x.startswith("--"):
            name, eq, value = x.partition("=")
            if makes and name in ("--orphan", "--create", "--force-create"):
                new = value if eq else (args[i:i + 1] or ["$"])[0]
                i += not eq
            elif name in VALUE_OPTIONS:
                i += not eq
            elif (makes or sub == "rebase") and name.replace("--no-", "--") not in OTHER_OPTIONS:
                return frozenset([None])
            flags.add(name)
        elif x.startswith("-") and len(x) > 1:
            at = next((j for j, c in enumerate(x) if j and c in makes + VALUE_LETTERS.get(sub, "")), 0)
            if at:   # -b new, -bnew, -qb new
                if x[at] in makes:
                    new = x[at + 1:] or (args[i:i + 1] or ["$"])[0]
                i += not x[at + 1:]
            flags.update(x[1:at or None])
        else:
            pos.append(x)
    if sub == "symbolic-ref":
        return named(pos[1]) if len(pos) > 1 and pos[0] == "HEAD" else None
    if sub == "rebase":
        if flags & {"--continue", "--skip", "--abort"}:
            return rebased(folder)
        pos = ["root"] * ("--root" in flags) + pos   # with --root there is no upstream before the branch
        return named(pos[1]) if len(pos) > 1 else None
    if sub == "branch":
        if not flags & {"m", "M", "--move"} or not pos:
            return None
        old, to = (pos[0] if len(pos) > 1 else None), named(pos[-1])
        if old and old not in now and None not in now and not BUILT.search(old):
            return None   # another branch
        return to if not old or now == {old} else now | to
    if new is not None:
        return named(new)
    if sub == "switch":
        pos = pos[:1] or ["$"]   # `xargs git switch`
    elif paths or flags & {"p", "--patch", "--pathspec-from-file"}:
        return None
    if len(pos) != 1 or pos[0] in ("HEAD", "@"):
        return None
    x = pos[0]
    if flags & {"t", "--track"}:   # origin/x makes x
        return named(re.sub(r"^(refs/)?remotes/", "", x).split("/", 1)[-1])
    if sub == "checkout" and re.search(r"[*?\[]", x):   # files
        return None
    to = named(x)
    # `git checkout x` may restore the file x, and change nothing
    return to if sub == "switch" or protected(to) or x == "-" or has_branch(folder, one_head(x)) else to | now


def rebased(folder):
    """The branch a stopped rebase of folder goes back to (HEAD is detached meanwhile); None: no rebase is stopped."""
    out = None if unknown_folder(folder) else git_lines(folder, "rev-parse", "--git-path", "rebase-merge/head-name", "--git-path", "rebase-apply/head-name")
    if not out:
        return frozenset([None])
    for x in out:
        try:
            with open(os.path.join(folder or ".", x), encoding="utf-8", errors="replace") as f:
                return frozenset([one_head(f.read().strip())])
        except OSError:
            pass
    return None


@functools.lru_cache(maxsize=None)
def git_lines(folder, *args):
    """What git says in folder, by lines; None if it fails. Once per command (classify_where empties it)."""
    try:
        r = subprocess.run(["git", "-C", folder or ".", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=4, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.splitlines() if r.returncode == 0 else None


def has_branch(folder, name):
    """Whether there is a branch name in the repository of folder, or in one of its remotes."""
    refs = [] if unknown_folder(folder) else git_lines(folder, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes") or []
    return any(x.split("/", 2 if x.startswith("refs/heads/") else 3)[-1] == name for x in refs)


def moves(w):
    """Whether w (a git or gh command) changes some branch."""
    return base(w[0]) in ("git", "gh") and changes_branch(w) and branches_after(w, UNKNOWN_DIR, frozenset(), frozenset([None])) is not None


MAY_CHANGE = re.compile(r"switch|checkout|co\b|rebase|bisect|stash|branch|symbolic-ref|config|remote")


def hides(code, depth=0):
    """(whether some branch is changed, the most of config_after()) by a code that runs inside a command (`sh -c`,
    `eval`, a substitution)."""
    moved, config = False, 0
    if depth > MAX_DEPTH or not MAY_CHANGE.search(bare(code)):
        return moved, config
    code = without_text_heredocs(code)
    inside = substitutions(code)
    for w in command_parts(code) or []:
        w = strip_wrappers(drop_redirections(w)[0]) if isinstance(w, list) else []
        while w and w[0] in KEYWORDS + ("function",):
            w = behind_keyword(w)
        if w:
            moved, config = moved or moves(w), max(config, config_after(w))
            inside += launched_code(w)
    for m, c in [hides(x, depth + 1) for x in inside]:
        moved, config = moved or m, max(config, c)
    return moved, config


def launched_code(w):
    """The code that w runs if it is a shell, eval, hc, trap or another console."""
    if base(w[0]) in CONSOLES:
        return [(console_code(w) or ("", ""))[1]]
    return shell_code(w) if base(w[0]) in SHELLS or base(w[0]) in ("eval", "hc", "trap") else []


def push_as_before(refs, cwd):
    """classify_push without what the command itself changes, nor git's configuration."""
    for r in refs or ["HEAD"]:
        d = target(r)
        if d in BRANCHES or not d or re.search(r"[*?\[{]", d):   # a pattern or a brace list: cannot tell
            return "main"
        if (d in ("HEAD", "@") or "$" in d or "`" in d) and protected([current_branch(cwd)]):   # `"$(git branch --show-current)"`
            return "main"
    return None


def classify_push(args, cwd, redirected=False, heads=None, shell=None):
    """'forced', 'main' or None for the arguments of `git push`, without its redirections (redirected: it had some).
    heads: the branches of each folder by then (None: the reading of before); shell: the folder of the shell, which
    resolves the substitutions (`git -C cwd push`).
    --force-with-lease (alone or with --force-if-includes) to a branch that is not main/master passes: it only
    overwrites what the pusher last saw (an issue branch rebased on main). Any other force, or a lease that
    reaches main/master (or a ref it cannot tell), is 'forced'."""
    pos, i, remote = [], 0, None
    with_value = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
    forced = every = lease = False
    raw = list(args)
    while i < len(args):
        x = args[i]
        if x in with_value:
            remote = args[i + 1] if x == "--repo" and i + 1 < len(args) else remote
            i += 2
            continue
        if x.startswith("--"):
            n = x.split("=")[0]
            if n in ("--force-with-lease", "--force-if-includes"):
                lease = True
            elif n in ("--all", "--branches"):
                every = True
            elif len(n) > 2 and any(d.startswith(n) for d in DANGEROUS):
                forced = True   # git takes any unique prefix: --mir is --mirror, --forc is --force
            elif x.startswith("--repo="):
                remote = x[7:]
        elif x.startswith("-") and len(x) > 1:
            if "f" in x[1:] or "d" in x[1:]:
                forced = True
        else:
            pos.append(x)
        i += 1
    refs = pos[1:]
    if any(r.startswith("+") for r in refs) or any(r.startswith(":") for r in refs):
        forced = True
    if forced:
        return "forced"
    if lease:
        return None if lease_ok(raw) and not redirected else "forced"   # only as the exact shape was written
    if every:
        return "main"
    if heads is None:
        return push_as_before(refs, cwd)
    if pos and (not refs and BUILT.search(pos[0]) or BRACES.search(collapsed(pos[0]))):   # `git push $args`, `git push {origin,main}`: the branch may come in it
        return "main"
    here = heads.at(cwd) if not refs or any(target(r) in ("HEAD", "@") for r in refs) else ()   # git is only asked when it matters
    loose = [] if refs else list(here)   # the branches whose destination git's configuration may choose
    if protected(here):
        return "main"
    for r in refs:
        d, whole = target(r), collapsed(r)
        dst = whole.lstrip("+").split(":", 1)[-1]
        if d in BRANCHES or target(dst) in BRANCHES or not d or re.search(r"[*?\[{]", d) or BRACES.search(whole):   # a pattern or a list: cannot tell
            return "main"
        if target(dst) == CURRENT:
            now = heads.at(shell)
            if protected(now):
                return "main"
            loose += now if ":" not in r else []
        elif BUILT.search(dst):
            if may_be_protected(dst):
                return "main"
            loose += [None] if ":" not in r else []
        elif ":" not in r and d not in ("HEAD", "@"):
            loose.append(d)
    if not loose:
        return None
    if heads.config == ANY_CONFIG:
        return "main"
    conf = push_config(cwd)
    if conf is None:
        # a folder that is not known, or not there yet, has no configuration to read: a written branch is enough
        return None if unknown_folder(cwd) or not os.path.isdir(cwd or ".") else "main"
    if heads.config == NEW_BRANCH and conf.get("push.default", [""])[-1].lower() in ("upstream", "tracking"):
        return "main"
    return "main" if any(config_reaches_main(conf, pos[0] if pos else remote, b, not refs) for b in loose) else None


HEREDOC_START = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)(\w+)\2")


def split_heredocs(cmd):
    """(the command without its heredoc bodies and markers, [body lines]); None if a heredoc is not closed."""
    out, bodies, pending = [], [], []
    for line in cmd.split("\n"):
        if pending:
            dash, mark = pending[0]
            if (line.lstrip("\t") if dash else line) == mark:
                pending.pop(0)
            else:
                bodies.append(line)
            continue
        pending.extend((m.group(1) == "-", m.group(3)) for m in HEREDOC_START.finditer(line))
        out.append(HEREDOC_START.sub("", line))
    return None if pending else ("\n".join(out), bodies)


# ---------------------------------------------------------------- commands inside commands
# Shared with remote_gate.py, so both gates see the same simple commands.

# Shells whose -c code is a command line of its own (`sh -c 'git push origin main'`).
SHELLS = {"sh", "bash", "zsh", "dash"}
# Commands whose words are text, not a command to run (`echo git push origin main`, `gh pr create --body …`): a
# program named among their words is not read.
TEXT_ONLY = {"echo", "printf", "git", "gh", "fric", "grep", "rg", "ugrep", "cat"}
# Words that open or close a compound command: what follows them is a command of its own (`then cd x`).
KEYWORDS = ("!", "{", "}", "do", "done", "then", "else", "elif", "fi", "if", "while", "until")
MAX_DEPTH = 3   # code inside code (sh -c, eval, hc exec|run, substitutions) is read this deep
# hc options that take a value (the value is not the subcommand nor the terminal).
HC_VALUE_OPTS = {"--on", "--cwd", "--env", "--timeout", "--name", "--label", "--parent", "--if", "--history",
                 "--old", "--new", "--version", "--from", "--via"}


def command_starts(w, commands):
    """The commands a segment's words may run: the segment itself and, unless its first word only handles text,
    each tail that starts at one of `commands`, the command behind a keyword, a grouping or a launcher
    (`do git push`, `{ git push`, `! git push`, `xargs git push`, `find -exec git push`, `then ssh m`)."""
    yield w   # lazily: a caller may stop (its budget) before copying every tail of a long segment
    if base(w[0]) not in TEXT_ONLY:
        for j in range(1, len(w)):
            if base(w[j]) in commands:
                yield w[j:]


# The consoles that run a command line of their own from Bash; SHELLS are read by shell_code.
CONSOLES = {"cmd", "powershell", "pwsh", "wsl"}
CONSOLE_NAME = re.compile(r"(?i)\b(?:cmd|powershell|pwsh)\b")
CMD_RUN = re.compile(r"(?is)(?://?[a-z](?::\w+)?)*?//?[ckr](.*)")      # /c, //C, /d/s/c, /c"git push"
PS_OPTION = re.compile(r"(?:--?|//?)([A-Za-z]+)(?::.*)?")
PS_VALUES = ("executionpolicy", "ep", "version", "windowstyle", "outputformat", "inputformat", "psconsolefile",
             "configurationname", "configurationfile", "workingdirectory", "wd", "settingsfile", "custompipename",
             "encodedarguments")
WSL_VALUES = {"-d", "--distribution", "--distribution-id", "-u", "--user", "--cd", "--shell-type"}
PLAIN_LINE = re.compile(r"[\w\s./:=-]*")       # what the Bash reader and the other console read alike


def console_code(w):
    """What cmd, PowerShell or WSL runs (w[0] is the program): (how, text) or None. how: "read" (the Bash reader can
    read text), "moved" (the same, in a folder that is not known), "words" (it cannot: judge text by its words) or
    "encoded". None: it runs a file, reads its input or does something else."""
    b, w = base(w[0]), without_redirections(w)
    if b == "wsl":
        i, moved = 1, False
        while i < len(w) and (w[i][:1] == "-" or w[i] == "~"):
            if w[i] in ("--", "-e", "--exec"):
                i += 1
                break
            if w[i] in WSL_VALUES:
                moved = moved or w[i] == "--cd"
                i += 2
            elif w[i] in ("~", "--system") or w[i].startswith("--cd="):
                moved = moved or w[i] != "--system"
                i += 1
            else:
                return None     # wsl --list, --shutdown…
        rest = w[i:]
        return ("moved" if moved else "read", rest[0] if len(rest) == 1 else shlex.join(rest)) if rest else None
    if b == "cmd":
        for i, x in enumerate(w[1:], 1):
            m = CMD_RUN.fullmatch(x)
            if m:
                return line_code(([m.group(1)] if m.group(1) else []) + w[i + 1:])
            if not x.startswith("/"):
                break
        return None
    i, moved = 1, False
    while i < len(w):
        m = PS_OPTION.fullmatch(w[i])
        if not m:
            return line_code(w[i:]) if b == "powershell" and w[i] != "-" else None     # pwsh: a file
        name = m.group(1).lower()
        if "command".startswith(name) or name in ("cwa", "commandwithargs"):
            code = line_code(w[i + 1:]) if w[i + 1:] != ["-"] else None
            return ("moved", code[1]) if moved and code and code[0] == "read" else code
        if "encodedcommand".startswith(name) or name == "ec":
            return "encoded", ""
        if "file".startswith(name):
            return None
        moved = moved or name == "wd" or len(name) > 1 and "workingdirectory".startswith(name)
        i += 2 if name != "i" and any(v.startswith(name) for v in PS_VALUES) else 1      # -i is -Interactive
    return None


def line_code(rest):
    text = " ".join(rest)
    return ("read" if PLAIN_LINE.fullmatch(text) else "words", text) if text.strip() else None


def console_views(text):
    """The text of another console as its words may be looked for: as it is, and without its quotes and escapes."""
    return text, re.sub(r"[\^`'\"\\]", "", text)


QUOTED = r"""'[^']*'|"(?:\\.|[^"\\])*"|\\."""
PIECES = re.compile(QUOTED + r"""|[\s;&|()<>/]+|[^\s;&|()<>/'"\\]+|.""", re.S)
IN_BRACKET = re.compile(r"[\]\[!^:.=\\-]")


def quoted_brackets(cmd, depth=0):
    """cmd with each wildcard bracket that has a quoted sign inside (["!"a-z], [a\\]b]) as a ?, or as a * to the end of
    its word or folder if where it ends is not certain; or cmd itself. A quoted sign is a letter for the shell, and
    the words lose their quotes. In quoted code too."""
    if "[" not in cmd or depth > 4 or not re.search(r"['\"\\]", cmd):
        return cmd
    out, word = [], []      # the word: its characters, and its quoted pieces whole
    for x in PIECES.findall(cmd) + [" "]:
        if x[0] in ";&|()<>/" or x[0].isspace():
            out += plain_brackets(word) + [x]
            word = []
        elif len(x) > 1 and x[0] == "\\":
            word.append(x)
        elif len(x) > 1 and x[0] in "'\"":
            word.append(x[0] + quoted_brackets(x[1:-1], depth + 1) + x[0])
        else:
            word += x
    return "".join(out)[:-1]


def plain_brackets(word):
    """quoted_brackets() of one word."""
    odd = [len(x) > 1 and bool(IN_BRACKET.search(x[1:] if x[0] == "\\" else x[1:-1])) for x in word]
    if "[" not in word or True not in odd:
        return word
    out, i, n = [], 0, len(word)
    while i < n:
        if word[i] != "[":
            out.append(word[i])
            i += 1
            continue
        first = j = i + 1 + (word[i + 1:i + 2] in (["!"], ["^"]))
        while j < n and (word[j] != "]" or j == first):
            j += 1
        if j >= n:      # it never closes, and so no later one does
            break
        if any("[" in x for x in word[i + 1:j]):        # maybe a class: its ] is not the end
            return out + ["*"] if True in odd[i:] else out + word[i:]
        out += ["?"] if True in odd[i:j] else word[i:j + 1]
        i = j + 1
    return out + word[i:]


def all_readings(cmd):
    """readings(), those with a quoted sign inside a bracket, and those with $'…' read by its place: they can only add
    a hit."""
    found = list(dict.fromkeys(readings(cmd) + readings(quoted_brackets(cmd))))
    return found + [decoded(x) for x in found if "$'" in x]


def without_carets(cmd):
    """cmd.exe drops ^ (`cmd /c m^y-grant 2h`): the command without them if it names a console, else None."""
    return cmd.replace("^", "") if "^" in cmd and CONSOLE_NAME.search(cmd) else None


def shell_code(w):
    """The code a shell, `eval` or `hc exec|run` runs (w[0] is the program): `eval words`, `sh -c code $0 $1...`
    (`-lc`, `-cx`, `-c --` too) with the code's $N read in place, and what `hc exec|run` starts (one word is a
    shell line: `hc run "cd x && git push"`)."""
    b = base(w[0])
    if b == "eval":
        return [" ".join(w[1:])]
    if b == "trap":   # trap -- 'code' EXIT
        code = w[1 + (w[1:2] == ["--"]):][:1]
        return [x for x in code if not x.startswith("-")]
    if b == "hc":
        argv = hc_argv(w)
        return [argv[0] if len(argv) == 1 else shlex.join(argv)] if argv else []
    out = []
    if b in SHELLS:
        for j in range(1, len(w) - 1):
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", w[j]):
                k = j + 2 if w[j + 1] == "--" and j + 2 < len(w) else j + 1
                out.append(shell_args(w[k], w[k + 1:]))
    return out


def hc_argv(w):
    """The program and arguments an `hc exec|run` command starts (its own options left out), else None."""
    i, sub = 1, None
    while i < len(w):
        x = w[i]
        if x in HC_VALUE_OPTS:
            i += 2
            continue
        if x == "--" and sub:
            return w[i + 1:]
        if not x.startswith("-"):
            if sub:
                return w[i:]
            if x not in ("exec", "run"):
                return None
            sub = x
        i += 1
    return None


def shell_args(code, args):
    """code of `sh -c code $0 $1...` with its $0..$9, ${N}, $@ and $* replaced by args (`sh -c 'hc send "$1"
    "$2"' sh t63 '!x'`)."""
    if not args:
        return code
    rest = " ".join(shlex.quote(a) for a in args[1:])
    code = re.sub(r'"\$(\{@\}|@)"', lambda m: rest, code)   # "$@": one word per argument

    def one(m):
        k = m.group(1) or m.group(2)
        if k in "@*":
            return " ".join(args[1:])
        return args[int(k)] if int(k) < len(args) else ""
    return re.sub(r"\$(?:\{([0-9@*])\}|([0-9@*]))", one, code)


def substitutions(text):
    """The code of each `...` and $(...) the shell runs: outside single quotes (inside double quotes they run
    too). Inside single quotes they are text (`gh issue create --body '... <backtick>hc send m/t<backtick> ...'`)."""
    out, i, n, single, double = [], 0, len(text), False, False
    while i < n:
        c = text[i]
        if single:
            single = c != "'"
        elif c == "\\":
            i += 1
        elif c == "'" and not double:
            single = True
        elif c == '"':
            double = not double
        elif c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                break
            out.append(text[i + 1:j])
            i = j
        elif text.startswith("$(", i) or (not double and text.startswith(("<(", ">("), i)):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            out.append(text[i + 2:j - 1] if not depth else text[i + 2:])
            i = j - 1
        i += 1
    return out


def without_text_heredocs(cmd):
    """cmd without the bodies of the quoted heredocs that feed a text-only command (`cat <<'EOF'` in a commit
    message or a brief): their lines are text, not commands. A body fed to anything else (`bash <<'EOF'`) is kept."""
    out, pending = [], []
    for line in cmd.split("\n"):
        if pending:
            dash, mark, text = pending[0]
            if (line.lstrip("\t") if dash else line) == mark:
                pending.pop(0)
                out.append(line)   # the closing marker stays: the result is still a whole heredoc
            elif not text:
                out.append(line)
            continue
        heads = list(HEREDOC_START.finditer(line))
        if heads:
            seg = strip_wrappers((segments(line[:heads[0].start()]) or [[""]])[-1]) or [""]
            # `cat <<'EOF' | bash`: the text goes on to another command, so it is read
            text = base(seg[0]) in TEXT_ONLY | {"tee"} and "|" not in line[heads[-1].end():]
            # an unquoted marker keeps its body: the shell runs the $(...) inside it
            pending.extend((m.group(1) == "-", m.group(3), text and bool(m.group(2))) for m in heads)
        out.append(line)
    return cmd if pending else "\n".join(out)   # a heredoc left open: nothing is dropped


# The kinds of an answer, the most serious first: the ones the user's grant never lifts, then the ones it lifts. The
# order is only here. None (nothing to ask) goes last, and a kind that is not here goes first: it asks.
NEVER_LIFTED = ("unread", "forced", "wrapped")   # unread: over CLASSIFY_BUDGET
LIFTED = ("main", "merge")
RANK = {None: 0, **{k: i for i, k in enumerate(reversed(NEVER_LIFTED + LIFTED), 1)}}


class InOrder:
    """`a.*b` within one line, without re's backtracking (quadratic on a line of many a and no b): the first
    a of each line, then b after it. Same answer as the regex for words that hold no newline."""

    def __init__(self, *alternatives):
        self.alternatives = [[re.compile(p) for p in seq] for seq in alternatives]

    def search(self, text):
        for line in text.split("\n"):
            for seq in self.alternatives:
                pos = 0
                for p in seq:
                    m = p.search(line, pos)
                    if not m:
                        break
                    pos = m.end()
                else:
                    return True
        return False


FALLBACK = InOrder((r"\bgh\b", r"\bmerge\b"), (r"\bgit\b", r"\bpush\b"))   # was \bgh\b.*\bmerge\b|\bgit\b.*\bpush\b


GH_API_WRITE = (re.compile(r"\bgh\b"), re.compile(r"\bapi\b"), re.compile(r"git/refs|/merges?\b"),
                re.compile(r"\s(?:-x|--method|-f|--field|--raw-field|--input)"))


def names_publish(text):
    """Do the words of a text for another console name a push, a merge or a write of a branch through the API?"""
    views = [v.lower() for v in console_views(text)]
    return any(FALLBACK.search(v) or all(p.search(v) for p in GH_API_WRITE) for v in views)


def classify(cmd, cwd):
    """'forced', 'wrapped' (for another console, and not readable), 'main', 'merge' or None. The most serious of all segments."""
    return classify_where(cmd, cwd)[0]


def worst_of(found, cwd):
    return max(found, key=lambda c: RANK.get(c[0], len(RANK)), default=(None, cwd))


_run = {}   # memo and count of one classify_where call from outside


def classify_where(cmd, cwd):
    """classify's kind and the folder. The command is read in two ways, and the strictest answer counts: as this gate did
    before it followed what a command changes (heads None: read_segments, push_as_before), whole and with its own rules,
    and following it (Heads: read_parts). So no answer is easier than it was."""
    _branches.clear()   # the branch may have changed since the last command
    _configs.clear()
    git_lines.cache_clear()
    git_root.cache_clear()
    found = []
    try:
        for heads in (None, Heads()):
            _run.update(memo={}, calls=0)
            found.append(read_code(cmd, cwd, 0, heads))
            if found[0][0] == "unread":   # nothing is stricter
                break
    finally:
        _run.clear()
    found = worst_of(found, cwd)
    return (None, cwd) if found[0] == "forced" and bare_lease_push(cmd, cwd) else found


def charge():
    """Counts one unit of work of this classify_where run; True once past CLASSIFY_BUDGET (then the answer is ask)."""
    if not _run:
        return False   # a helper called on its own (tests)
    _run["calls"] += 1
    return _run["calls"] > CLASSIFY_BUDGET


def read_code(cmd, cwd, depth, heads):
    """(kind, folder) of a code, in one of the two ways of classify_where."""
    # Memoised: `eval eval … git push` reads each tail again at each depth, and a substitution is read in each folder.
    key = (cmd, cwd, depth, heads and heads.key())
    if key not in _run["memo"]:
        _run["memo"][key] = ("unread", cwd) if charge() else \
            worst_of([classify_one(c, cwd, depth, heads and heads.copy()) for c in readings(without_text_heredocs(cmd))], cwd)
    return _run["memo"][key]


def read_segments(segs, cwd, depth):
    """([(kind, folder) of each command of segs], [the folders they run in])."""
    found, folders = [], [cwd]
    for w in segs:
        apart = isinstance(w, Apart)
        whole, redirections = drop_redirections(w)   # once per command: it may have thousands of tails
        size, w = len(whole), strip_wrappers(whole)
        while w and w[0] in KEYWORDS + ("builtin",):   # `then cd x`, `{ git push`, `builtin cd x`
            whole, w = w, strip_wrappers(w[1:])
        if not w:
            continue
        if base(w[0]) in ("cd", "pushd"):
            folders.append(cd_into(cwd, w))
            cwd = cwd if apart else folders[-1]
            continue
        # GIT_DIR=x git push, env -C x git push: the folder is not known
        prefix = whole[:len(whole) - len(w)]
        here = UNKNOWN_DIR if any(re.match(r"(GIT_DIR|GIT_WORK_TREE)=|-C|--chdir", x) for x in prefix) else cwd
        for i, tail in enumerate(command_starts(w, LAUNCHED)):
            if i and charge():   # a tail after the segment itself: a copy of the rest of the segment
                found.append(("unread", cwd))
                break
            found.append(classify_command(tail, here, depth, redirections > size - len(tail)))
            if base(tail[0]) == "hc":   # `hc exec --cwd x git push`: the git tail runs in x too
                here = hc_cwd(tail, here)
    return found, folders


# A variable of git in front of a command, or exported: another repository or configuration, unless it is one of these.
GIT_VARIABLE = re.compile(r"(?i)GIT_(?!(TERMINAL_PROMPT|TRACE\w*|SSH(_COMMAND)?|ASKPASS|PAGER|(SEQUENCE_)?EDITOR|(AUTHOR|COMMITTER)_\w+|MERGE_AUTOEDIT"
                          r"|OPTIONAL_LOCKS|LFS_SKIP_PUSH|SSL_NO_VERIFY|CURL_VERBOSE|PROGRESS_DELAY|FLUSH)(=|$))")


def read_parts(parts, cwd, depth, heads):
    """read_segments() for command_parts(), following in heads the changes of branch and of configuration. A change of
    folder that may not have run (after && or ||, in a pipe, inside an if or a loop) leaves the one before in
    `others`: what comes past a separator is read there too."""
    found, folders = [], [cwd]
    subshells, pushed, joined = [], [], False
    others, before, doubtful, depends, inner = set(), set(), set(), False, 0   # before: the folders left in this list
    closed = False   # the last command had a } in it: in zsh `{ cd x }` is a whole block
    for w in parts:
        if not isinstance(w, list):
            if w == "(":
                subshells.append((cwd, heads.skipped, set(others)))
            elif w == ")":   # a change of folder ends with its subshell
                if subshells:
                    cwd, heads.skipped, others = subshells.pop()
            elif w == "&&":
                joined = depends = True
                others = others | doubtful if closed else others
            elif w == "||" or not joined:   # a line break after && or || is not a separator
                heads.may_have_failed()
                others = others | (before if w in ("|", "|&", "&") else doubtful)
                before, doubtful, joined = set(), set(), w == "||"
                depends = w in ("||", "|", "|&")   # what comes may not run, or runs at the same time
                heads.skipped = depends or any(skipped for _, skipped, _ in subshells)
            continue
        joined = False
        whole, redirections = drop_redirections(w)   # once per command: it may have thousands of tails
        size, w, closed = len(whole), strip_wrappers(whole), "}" in whole
        while w and w[0] in KEYWORDS + ("builtin", "function"):   # `then cd x`, `{ git push`, `builtin cd x`
            inner += (w[0] in ("if", "while", "until", "{")) - (w[0] in ("fi", "done", "}"))
            whole, w = w, behind_keyword(w)
        if not w:
            continue
        inner += (w[0] in ("for", "select", "case")) - (w[0] == "esac")
        if base(w[0]) == "popd" and pushed:
            others = others | {cwd, *pushed}   # the pushd or the popd may be in a body that does not run
            cwd = pushed.pop()
            continue
        if base(w[0]) in ("cd", "pushd"):
            if base(w[0]) == "pushd":
                pushed.append(cwd)
            to = cd_into(cwd, w)
            before |= {cwd}
            if depends or inner > 0:
                doubtful |= {cwd} | others
            others = {cd_into(f, w) for f in others} - {to} | ({cwd} if heads.skipped else set())
            cwd = to
            folders.append(cwd)
            continue
        if base(w[0]) in ("export", "declare", "typeset") and any(GIT_VARIABLE.match(x) for x in w[1:]):
            heads.not_known()
        # GIT_DIR=x git push, env -C x git push: the folder is not known
        prefix = whole[:len(whole) - len(w)]
        here, by_then = cwd, heads
        if any(re.match(r"-C|--chdir", x) for x in prefix):
            here = UNKNOWN_DIR
        if any(GIT_VARIABLE.match(x) and "=" in x for x in prefix):
            by_then = heads.copy()
            by_then.not_known()
        followed = False
        for i, tail in enumerate(command_starts(w, LAUNCHED)):
            if i and charge():   # a tail after the segment itself: a copy of the rest of the segment
                found.append(("unread", cwd))
                break
            for folder, shell in [(here, cwd)] + [(f, f) for f in others]:
                found.append(classify_command(tail, folder, depth, redirections > size - len(tail), by_then, shell))
            if not followed and base(tail[0]) in ("git", "gh"):   # the first one: a tail of it is not a command more
                followed = True
                heads.change(git_folder(tail, here) if base(tail[0]) == "git" else here, tail, doubt=i > 0)
            if base(tail[0]) == "hc":   # `hc exec --cwd x git push`: the git tail runs in x too
                here = hc_cwd(tail, here)
        heads.inside(launched_code(w))
        if "!" in whole[:size - len(w)]:   # what follows runs if it failed
            heads.may_have_failed()
    return found, folders


def classify_one(cmd, cwd, depth, heads):
    """(classify's kind, the folder where that segment runs: the session's one after any `cd` and `git -C`), so the
    log of the grant's uses shows the repo that was pushed or merged, not the one the session started in."""
    parts = segments(cmd) if heads is None else command_parts(CURRENT_SUBSTITUTION.sub(CURRENT, cmd))
    if parts is None:
        # A heredoc body with a lone quote (a commit message "Don't…") makes the whole command unreadable: the
        # command without the bodies and each body line are classified apart (a body may be a script that pushes).
        split = split_heredocs(cmd) if "<<" in cmd else None
        if split and split[1]:
            found = [read_code(split[0], cwd, depth, heads)] + [read_code(line, cwd, depth, heads) for line in split[1]]
            # A quote opened on one body line and closed on another can hide a push on the line between, which
            # read alone is one quoted word: a body line with a quote or a backslash that names a push asks.
            if any(re.search(r"['\"`\\]", line) and FALLBACK.search(line) for line in split[1]):
                return "forced", cwd
            return worst_of(found, cwd)
        if FALLBACK.search(cmd) or FALLBACK.search(bare(cmd)):
            return "forced", cwd
        return None, cwd
    codes = substitutions(cmd)
    if heads is None:
        found, folders = read_segments(parts, cwd, depth)
        if "<" in cmd or ">" in cmd:   # also knowing the redirections, not taking their signs and files for words
            more, others = read_segments(command_segments(cmd) or [], cwd, depth)
            found, folders = found + more, folders + others
    else:
        start = heads.key()
        heads.inside(codes)
        found, folders = read_parts(parts, cwd, depth, heads)
        if heads.key() != start:   # what runs again, and a substitution, may run with any of the branches there were
            heads.may_have_failed()
            heads.again = True
            if runs_again(parts):
                more, others = read_parts(parts, cwd, depth, heads)
                found, folders = found + more, folders + others
    if depth < MAX_DEPTH:
        # `echo "$(git push)"`: a substitution's code runs, even inside double quotes; in which of the command's
        # folders is not known here, so it is read in each.
        folders = list({folder_key(f): f for f in reversed(folders)}.values()) if codes else []   # each folder once
        for code in codes:
            for f in folders:
                found.append(read_code(code, f, depth + 1, heads))
                if found[-1][0] == "unread":   # out of budget: stop reading and storing
                    return worst_of(found, cwd)
    elif any(FALLBACK.search(bare(code)) for code in codes):
        found.append(("forced", cwd))   # too deep to read
    return worst_of(found, cwd)


# Programs whose command is read wherever they appear in a segment (`do git push`, `xargs sh -c …`).
LAUNCHED = SHELLS | CONSOLES | {"eval", "hc", "git", "gh"}


def gh_pr(w, name):
    """`gh pr <name>`, also with options of `pr` in between (`gh pr -R o/r merge 3`)."""
    for i, x in enumerate(w):
        if x == "pr":
            j = i + 1
            while j < len(w) and w[j].startswith("-"):
                j += 2 if w[j] in ("-R", "--repo") else 1
            if j < len(w) and w[j] == name:
                return True
    return False


def hc_cwd(w, cwd):
    """The folder an `hc exec|run --cwd <dir>` command runs in (w[0] is hc)."""
    for i, x in enumerate(w):
        if x == "--cwd" and i + 1 < len(w) or x.startswith("--cwd="):
            dir_c = x.split("=", 1)[1] if "=" in x else w[i + 1]
            cwd = os.path.join(cwd or ".", os.path.expanduser(dir_c))
    return cwd


def classify_command(w, cwd, depth, redirected=False, heads=None, shell=None):
    """(classify's kind, folder) of one command (w[0] is its program), without its redirections (redirected, heads
    and shell: see classify_push)."""
    b, cat, d = base(w[0]), None, cwd
    if b in SHELLS or b in ("eval", "hc") or b == "trap" and heads:
        if depth >= MAX_DEPTH:   # too deep to read: a text that names a push asks
            return ("forced" if FALLBACK.search(bare(" ".join(w))) else None), cwd
        if b == "hc":
            cwd = hc_cwd(w, cwd)
        return worst_of([read_code(code, cwd, depth + 1, heads) for code in shell_code(w)], cwd)
    if b in CONSOLES:
        how, text = console_code(w) or (None, "")
        if how in ("read", "moved") and depth < MAX_DEPTH:
            return read_code(text, UNKNOWN_DIR if how == "moved" else cwd, depth + 1, heads)
        return ("wrapped" if how == "encoded" or how and names_publish(text) else None), cwd
    if b == "gh":
        if gh_pr(w, "merge"):
            cat = "merge"
        elif "api" in w and any("/merge" in x or "git/refs" in x for x in w):
            method = None
            for i, x in enumerate(w):   # -X PUT, -XPUT, --method PUT, --method=PUT
                if x in ("-X", "--method") and i + 1 < len(w):
                    method = w[i + 1]
                elif x.startswith("--method=") or (x.startswith("-X") and len(x) > 2):
                    method = x.split("=", 1)[1] if x.startswith("--") else x[2:]
            body = any(x in ("--field", "--raw-field", "--input") or x.startswith(("-f", "-F", "--field=", "--raw-field=", "--input="))
                       for x in w)
            if (method or "GET").upper() != "GET" or body:
                # deleting or force-moving a branch through the API is a force push: the grant does not cover it
                forced = (method or "").upper() == "DELETE" or any(re.match(r"(-[fF]|--(raw-)?field=)?force=", x) for x in w)
                cat = "forced" if forced and any("git/refs" in x for x in w) else "merge"
    elif b == "git":
        sub, args, dir_c = git_sub(w)
        opts = w[1:len(w) - len(args) - (1 if sub else 0)]
        if any(GIT_PUBLISH_CONFIG.match(v) for k, v in zip(opts, opts[1:] + [""]) if k in ("-c", "--config-env")) \
                or any(GIT_PUBLISH_CONFIG.match(x.split("=", 1)[1]) for x in opts if x.startswith("--config-env=")):
            return "forced", cwd   # git -c alias.x=push, remote.origin.push=…, push.default=…: may push anywhere
        if sub == "push":
            d = cwd if not dir_c else os.path.join(cwd or ".", os.path.expanduser(dir_c))
            if any(x.startswith(("--git-dir", "--work-tree")) for x in opts):
                d = UNKNOWN_DIR   # another repo: its branch is unknown
            d = git_folder(w, cwd) if heads else d
            cat = classify_push(args, d, redirected, heads, shell)
    return cat, (os.path.normpath(d) if d else d)


# git -c keys that can turn a command into a push or redirect one (`git -c alias.x=push x`).
GIT_PUBLISH_CONFIG = re.compile(r"(?i)(alias|remote|push|branch|url|include(if)?)\.")


# The grant command under its current name and its pre-migration one (mi-permiso / mi_permiso.py), and their
# state files: the gate protects both for as long as both repos coexist.
COMMAND_NAMES = re.compile(r"(?i)mi[-_]permiso|my[-_]grant")
COMMANDS = {"mi-permiso", "mi_permiso.py", "my-grant", "my_grant.py"}
STATES = ("permiso-publicar", "publish-grant")
NAMES_WITH_FILE = sorted(COMMANDS) + [e + ".json" for e in STATES] + ["my-orchestrator", "my_orchestrator.py"]
# Commands that only read or show text: with the name as an argument they neither run nor copy it.
READERS = READS | {"echo", "printf", "sort", "uniq", "stat", "file", "which", "type", "nl", "cut"}
# gh that only publishes text (titles, bodies, comments): quoting the name there does not run it.
GH_TEXT = {"pr", "issue"}
# Commands that store a text quoting the name (a note, a message): they do not run it either.
MESSAGES = {"fric"}
# git that only reads or records the file (leaves no runnable copy under another name).
GIT_MANAGEMENT = GIT_READS | {"add", "rm", "commit", "restore", "checkout", "switch"}
# The only rename allowed (paths inside the repo): to the name this gate already denies running.
MV_ALLOWED = ("scripts/mi_permiso.py", "scripts/my_grant.py")
# Read-only subcommands of the grant command (the old `estado` is kept for the old command).
STATUS_ARGS = ([], ["status"], ["estado"])
# What one guard protects: the command's names (regex and exact words), the texts of its state (a file name, or
# a label key), the arguments that only read, and the one rename allowed (or None).
Guard = collections.namedtuple("Guard", "names commands states status_args mv label")
GRANT = Guard(COMMAND_NAMES, COMMANDS, STATES, STATUS_ARGS, MV_ALLOWED, "my-grant")
# The orchestrator: its command, and its label key (my.orchestrator=1; my.orchestrator-seen contains it).
ORCHESTRATOR = Guard(re.compile(r"(?i)my[-_]orchestrator"), {"my-orchestrator", "my_orchestrator.py"},
                     ("my.orchestrator",), (["--show"], ["-h"], ["--help"]), None, "my-orchestrator")
# Wildcards in our folders resolve to a guarded name, the checking guard's own first (a wildcard that matches
# both commands must not become the other one's harmless status read).
ALL_COMMANDS = sorted(COMMANDS | ORCHESTRATOR.commands)


def mine_first(names, g):
    """names with the guard g's own (its commands and state files) first."""
    return sorted(names, key=lambda n: (not (n in g.commands or any(n.startswith(e) for e in g.states)), n))
REDIRECTIONS = {">", ">>", ">|", "&>", "&>>", ">&", "<>"}   # <> opens for writing too
SEPARATORS = set(";&|()")


def words(cmd, hide_quoted=False):
    """Words and signs of the command, with quotes resolved (`my_gr''ant` → `my_grant`); None if it cannot be
    parsed (unclosed quotes). hide_quoted: signs inside quotes stay text (hide_quoted_signs)."""
    try:
        text = lexer_text(cmd)
        lx = shlex.shlex(hide_quoted_signs(text) if hide_quoted else text, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        return list(lx)
    except ValueError:
        return None


def our_folder(folder, cwd):
    """Can the grant command or its state file be in this folder? (the repo's scripts/, ~/.local/bin or the
    state folder). Wildcards are only resolved there."""
    c = os.path.normpath(os.path.join(cwd or ".", os.path.expanduser(folder)))      # also without a folder: `cd .`
    c = c.replace("\\", "/")
    return os.path.basename(c) in ("scripts", "bin") or "/.local/state" in c or c.endswith("/state")


# those of POSIX: [:word:] is only of bash, so it is not certain
CLASSES = {"alpha": str.isalpha, "digit": str.isdigit, "alnum": str.isalnum, "upper": str.isupper, "lower": str.islower,
           "space": str.isspace, "blank": lambda c: c in " \t", "xdigit": lambda c: c in "0123456789abcdefABCDEF",
           "punct": lambda c: c.isprintable() and not c.isalnum() and not c.isspace(),
           "cntrl": lambda c: not c.isprintable(), "graph": lambda c: c.isprintable() and not c.isspace(),
           "print": str.isprintable}


def bracket(p, i):
    """The bracket that opens at p[i] as the shell reads it: (its test of a character, where it ends). The test takes the
    character and whether the other case counts; it is None if the locale decides (a range such as a-Z), or with a ^:
    a negation for bash and zsh, a letter for dash 0.5.12. (None, i): it never closes, so [ is a letter. (None, None): what it holds, and so where it ends, is not certain."""
    j, n = i + 1, len(p)
    negated = p[j:j + 1] in ("!", "^")
    first = j = j + negated
    tests, certain = [], p[i + 1:i + 2] != "^"
    if not certain and p[j:j + 1] == "]":       # nor do they agree on its end
        return None, None
    while j < n and (p[j] != "]" or j == first):
        c = p[j]
        if c == "[" and p[j + 1:j + 2] in (":", ".", "="):
            m = re.compile(r"\[:(\w+):\]").match(p, j)
            if not m or m.group(1) not in CLASSES:
                return None, None
            tests.append(CLASSES[m.group(1)])
            j = m.end()
        elif c == "\\" and p[j + 1:j + 2] not in ("", "]", "[", "-"):     # an escape or a letter: it ends at the same place
            tests.append(lambda x: x == "\\")
            j += 1
        elif c == "\\":
            return None, None
        elif p[j + 1:j + 2] == "-" and p[j + 2:j + 3] not in ("", "]"):
            end = p[j + 2]
            if end in "[\\":
                return None, None
            if c == "]":
                certain = False         # zsh sees no range there
            elif c <= end:
                certain = certain and not (negated and c.isalpha() and end.isalpha() and c.islower() != end.islower())
                tests.append(lambda x, a=c, b=end: a <= x <= b)
            elif c.isalpha() and end.isalpha():
                certain = False
            j += 3      # any other range the wrong way round holds nothing
        else:
            tests.append(lambda x, a=c: x == a)
            j += 1
    if j >= n:      # [!] is any character for zsh
        return (None, first + 1) if negated and p[first:first + 1] == "]" else (None, i)
    if not certain:
        return None, j + 1
    if negated:         # the other case would be in nearly every one
        return lambda x, fold: not any(t(x) for t in tests), j + 1
    return lambda x, fold: any(t(y) for y in cases(x, fold) for t in tests), j + 1


def cases(x, fold):
    return (x, x.lower(), x.upper()) if fold else (x,)


@functools.lru_cache(maxsize=1024)
def wildcard_steps(pattern):
    """(the steps of a wildcard, is all of it certain?). A step is None for any text, else the test of one character."""
    steps, i, certain, closes = [], 0, True, True
    while i < len(pattern):
        c, i = pattern[i], i + 1
        if c == "*":
            steps.append(None)
            continue
        if c == "?":
            steps.append(lambda x, fold: True)
            continue
        if c == "[" and (closes or pattern[i:i + 1] in (":", ".", "=")):    # after one that never closes, only [:alpha:]
            test, end = bracket(pattern, i - 1)
            if end is None:
                return steps + [None], False
            if end >= i:
                steps.append(test or (lambda x, fold: True))
                i, certain = end, certain and test is not None
                continue
            closes = False
        elif c == "\\" and i < len(pattern):
            c, i = pattern[i], i + 1
        steps.append(lambda x, fold, a=c: a in cases(x, fold))
    return steps, certain


def shell_match(name, pattern, sure=False, fold=True):
    """Does the shell's wildcard match the name? Not fnmatch: it reads brackets in another way, and Python 3.9 fails on
    some. fold: the other case of a letter counts too. What is not certain counts as a match. sure (for what a search
    leaves out): the exact case, and what is not certain is no match. It never raises."""
    steps, certain = wildcard_steps(pattern)
    if sure and not certain:
        return False
    fold = fold and not sure
    at, k, star, back = 0, 0, None, 0       # on a miss, only the last * takes one character more
    while at < len(name):
        if k < len(steps) and steps[k] is None:
            star, back, k = k, at, k + 1
        elif k < len(steps) and steps[k](name[at], fold):
            at, k = at + 1, k + 1
        elif star is not None:
            back += 1
            at, k = back, star + 1
        else:
            return False
    return all(s is None for s in steps[k:])


def resolve_wildcard(t, cwd, g=None):
    """If the word is a wildcard in our folder that matches one of our names, that name. When the folder itself
    has a wildcard (scrip*/my_gr*.py, ~/.local/b?n/my-gr*nt), it counts as ours if its last part could be
    scripts/bin/state, or if the file part is specific (3+ letters besides the extension) and matches a command.
    Case is ignored (Windows file systems ignore it); g: the guard whose names come first."""
    b, folder = os.path.basename(t), os.path.dirname(t)
    g = g or GRANT
    match = shell_match
    if not any(c in b for c in "*?["):
        return t
    if any(c in folder for c in "*?["):
        last = os.path.basename(folder.rstrip("/"))
        ours = any(match(n, last) for n in ("scripts", "bin", "state")) and last != "*"
        specific = len(re.sub(r"[*?\[\]]|\.\w+$", "", b)) >= 3
        hits = [n for n in ALL_COMMANDS if match(n, b)]
        if ours or specific:
            hits = mine_first(hits + [n for n in NAMES_WITH_FILE if ours and match(n, b)], g)
            return os.path.join(folder, hits[0]) if hits else t
        return t
    if not our_folder(folder, cwd):
        return t
    hits = mine_first([n for n in NAMES_WITH_FILE if match(n, b)], g)
    return os.path.join(folder, hits[0]) if hits else t


class NamesIt(str):
    """A word that names a guarded command in the code it holds. The word itself stays as it is: what its program is,
    and whether it only reads, is decided on the words of the command."""


def spelled(text, g):
    """Does the text spell one of the guard's names or state files?"""
    return isinstance(text, NamesIt) or bool(g.names.search(text)) or any(e in text.lower() for e in g.states)


MAX_FOLDER = 1024


def near_cd(folder, w):
    """cd_into for the search of guarded names, where the end of the folder decides: many cd do not make it grow."""
    folder = cd_into(folder, w)
    if len(folder) < MAX_FOLDER:
        return folder
    folder = os.path.normpath(folder).replace("\\", "/")
    return folder if len(folder) < MAX_FOLDER else ("/.local/state/" if "/.local/state" in folder else "") + folder[-MAX_FOLDER:]


MAX_QUOTED = 12   # quotes inside quotes: each level at least doubles the escapes, so no real command gets there


def joined_words(t, folder, g, wild, depth=0):
    """The words of a token that is code for another shell, with their pieces joined as that shell joins them
    (`bash -c 'a""b'` runs ab), if one of them then spells a guarded name; else None. In code inside it too. wild: also
    one that a wildcard may give, in the folder of the code's own cd."""
    plain = bare(t)
    if not (spelled(plain, g) or "$'" in t or wild and any(c in plain for c in "*?[")):
        return None
    inner = words(decoded(t)) if depth <= MAX_QUOTED else None
    if inner is None:       # too deep, or a quote that does not close: the lines before it run
        return plain if spelled(plain, g) and (depth > MAX_QUOTED or "\n" in t) else None
    out = []
    for w, _ in segments_with_separator(inner):
        for x in w:
            one = resolve_wildcard(x, folder, g) if wild else x
            out.append(one if spelled(one, g) or x == t else joined_words(x, folder, g, wild, depth + 1) or one)
        i = wrappers_end(w)
        while i < len(w) and w[i] in KEYWORDS + ("builtin",):
            i = wrappers_end(w, i + 1)
        if wild and i < len(w) and base(w[i]) == "cd":
            folder = near_cd(folder, w[i:])
    text = " ".join(out)
    return text if spelled(text, g) else None


MAX_READ = 8 * 256 * 1024   # characters of quoted code read again for one command; past it, it counts as a hit
_quoted = {}                # what was read of the command at hand


def quoted_code(t, folder, g, loose=False, depth=0):
    """The token, marked, if it is code for another shell that names a guarded command, else None. A name cut by
    quotes counts as one written whole. A wildcard gets the answer that the same command has outside the
    quotes (`cd scripts && ls *.py` only reads), unless its output goes to something that may run it (loose)."""
    if not re.search(r"[\s'\"\\]", t):
        return None
    # a name cut by quotes was looked for at every level from the first one
    found = joined_words(t, folder, g, loose or depth > MAX_QUOTED) if loose or depth in (0, MAX_QUOTED + 1) else None
    if not found and depth <= MAX_QUOTED and any(c in t for c in "*?["):
        key = (t, folder, g.label, depth)
        if key not in _quoted:
            _quoted[key] = False
            _quoted["read"] = _quoted.get("read", 0) + len(t)
            # only the exact reading of $'…': the rough one of plain_quotes too would double the work at each level
            texts = dict.fromkeys(decoded(x) for r in readings(t) for x in (r, quoted_brackets(r)))
            _quoted[key] = _quoted["read"] > MAX_READ or any(tries_one(c, folder, g, depth + 1) for c in texts)
        found = _quoted[key]
    return NamesIt(t) if found else None


def may_run_output(cmd, toks):
    """For each segment, may something run what it writes? (a pipe to what is not a reader, a file, a substitution)
    In a command with a group, a loop or an exec, what one part does counts for all."""
    segs = [(strip_wrappers(w), sep) for w, sep in segments_with_separator(toks)]
    if re.search(r"`|\$\(|[<>]\(", one_line(cmd)) \
            or any(is_sign(t) and ">" in t and t not in REDIRECTIONS for t in toks):    # `(a)>x`, `>>|`: signs together
        return [True] * len(segs)
    out, start = [], 0
    for i, (w, sep) in enumerate(segs):
        if "|" not in sep.replace("||", "") or i == len(segs) - 1:      # the pipeline ends here
            for k in range(start, i + 1):
                out.append(dangerous_redirection(segs[k][0]))
            run = False
            for k in range(i, start - 1, -1):
                out[k] = out[k] or run
                run = run or out[k] or not is_reader(segs[k][0])
            start = i + 1
    grouped = any(t and set(t) <= SEPARATORS and set(t) & set("()") for t in toks) \
        or any(w and (w[0] in KEYWORDS + ("for", "case", "select", "function", "coproc")) for w, _ in segs) \
        or "exec" in toks
    if grouped and (any(out) or any("|" in t.replace("||", "") for t in toks if t and set(t) <= SEPARATORS)):
        return [any(out) or not all(is_reader(w) for w, _ in segs if w)] * len(segs)
    return out


def resolve_words(t, folder, g=None, loose=False, depth=0):
    """resolve_wildcard on each word inside the token too: a code string (`bash -c 'python3 scripts/my_g*.py 2h'`)
    is one token whose words the inner shell expands."""
    whole = resolve_wildcard(t, folder, g)
    if whole != t:
        return whole
    split = split_words(t, folder, g)
    return split if spelled(split, g or GRANT) else quoted_code(t, folder, g or GRANT, loose, depth) or split


def split_words(t, folder, g):
    if not re.search(r"[\s'\"`;&|()<>=]", t):
        return t
    return "".join(resolve_wildcard(x, folder, g) if x else x for x in re.split(r"([\s'\"`;&|()<>=]+)", t))


def segments_with_separator(toks):
    """[(words, separator that follows)]."""
    segs, cur = [], []
    for t in toks:
        if t and set(t) <= SEPARATORS:
            segs.append((cur, t))
            cur = []
        else:
            cur.append(t)
    segs.append((cur, ""))
    return [(w, s) for w, s in segs if w]


def dangerous_redirection(w):
    """An output redirection to something other than /dev/null or another descriptor (`2>&1`)."""
    for i, t in enumerate(w):
        if t in REDIRECTIONS:
            dest = w[i + 1] if i + 1 < len(w) else ""
            if dest == "/dev/null" or (t == ">&" and dest in ("1", "2")):
                continue
            return True
    return False



# The operators the shell reads in a run of signs: shlex joins `)>` or `;)|` into ONE token.
OPERATOR = re.compile(r";;&|&>>|<<<|;;|;&|&&|\|\||\|&|&>|>>|>\||>&|<<|<>|<&|[;&|()<>]")
# Signs inside quotes or after a backslash are text: for the subshell check they become private-use characters.
HIDDEN = str.maketrans(";&|()<>", "".join(map(chr, range(0xE000, 0xE007))))
SHOWN = {v: k for k, v in HIDDEN.items()}


def hide_quoted_signs(text):
    """text with each sign that is inside quotes or escaped replaced (HIDDEN), read as shlex reads it: a backslash
    escapes the next character outside single quotes, and an unquoted # starts a comment to the end of the line.
    Linear."""
    out, i, n, q = [], 0, len(text), ""
    while i < n:
        c = text[i]
        if c == "\\" and q != "'" and i + 1 < n:
            out.append(c + text[i + 1].translate(HIDDEN))
            i += 2
            continue
        if q:
            q = "" if c == q else q
            out.append(c if not q else c.translate(HIDDEN))
        elif c == "#":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(text[i:j])
            i = j
            continue
        else:
            q = c if c in "'\"" else ""
            out.append(c)
        i += 1
    return "".join(out)


def operators(toks):
    """toks with each run of signs split into the shell's operators (`)>` → `)`, `>`)."""
    return [x for t in toks for x in (OPERATOR.findall(t) if t and set(t) <= set(";&|()<>") else [t])]


def in_folders(toks, cwd, g, loose=False, depth=0):
    """toks with the wildcards of each word resolved in the folder its segment runs in (it follows `cd`)."""
    out, cur, folder = [], [], cwd
    for t in toks + [";"]:
        if t and set(t) <= SEPARATORS:
            w = strip_wrappers(cur)
            if w and base(w[0]) == "cd":
                folder = cd_into(folder, w)
                out += cur
            else:
                out += [resolve_words(x, folder, g, loose, depth) for x in cur]
            out.append(t)
            cur = []
        else:
            cur.append(t)
    return out[:-1]


def subshell_outputs(toks):
    """(start, end, stop) of each subshell whose output goes to a file or a pipe: toks[start] is its `(`,
    toks[end] its `)`, toks[end + 1:stop] the words after it (toks split by operators()). Linear in time and
    memory: no copy of a body, and the words after each `)` end at the next sign, so they never overlap."""
    opened = []
    for i, t in enumerate(toks):
        if t == "(":
            opened.append(i)
        elif t == ")" and opened:
            start, j = opened.pop(), i + 1
            while j < len(toks) and not (toks[j] and set(toks[j]) <= SEPARATORS):
                j += 1
            if dangerous_redirection(toks[i + 1:j]) or (j < len(toks) and toks[j] in ("|", "|&")):
                yield start, i, j


# Words that open or close a compound command or a function body at the start of a command: the closing
# word owns the redirection or pipe after it (`{ …; } > x`, `case … esac | sh`, `done > x`).
GROUP_WORDS = {"{", "}", "case", "esac", "if", "then", "elif", "else", "fi", "for", "select", "while", "until", "do",
               "done", "function"}


def is_sign(t):
    return bool(t) and set(t) <= set(";&|()<>")


def loose_output(hidden, runs):
    """Rule P, for a command that names a guarded name: why its pipes or redirections deny, else None.
    hidden: its words with quoted signs as text (words(…, hide_quoted=True)); runs: the guarded command itself runs.
    Every sign token holding `>` or `|` (shlex joins a run of signs: `|&`, `>>|`, `)|`) must be a plain `|`,
    `>` or `>&` in a flat command (no subshell, group or function), with a number or nothing as its descriptor (not
    {fd}); where they go is checked later (readers only, /dev/null, 1 or 2). No input redirection (`<`) passes. When
    the guarded command itself runs in a statement with a pipe or a redirection, it denies."""
    signs = [t for t in hidden if is_sign(t) and set(t) & set("|<>") and t not in ("||", "<<")]   # heredocs: their own rule
    if not signs:
        return None
    if runs:
        return "it runs with a pipe or a redirection"
    if any("<" in t for t in signs):   # a heredoc that names one was denied before; any other input redirection
        return "an input redirection (<, <&, <<<, <>)"
    if any(re.fullmatch(r"\{\w*\}", x) for x, t in zip(hidden, hidden[1:]) if t in signs):
        return "a redirection with a {fd} descriptor"
    starts = []
    for w, _ in segments_with_separator(hidden):
        i = wrappers_end(w)
        while i < len(w) and w[i] == "!":   # by index: copying the rest on each ! was quadratic
            i = wrappers_end(w, i + 1)
        starts.append(w[i] if i < len(w) else "")
    if any(s in GROUP_WORDS for s in starts) or any(is_sign(t) and set(t) & set("()") for t in hidden):
        return "a pipe or a redirection in a command with a subshell, a group or a function"
    if any(t not in ("|", ">", ">&") for t in signs):
        return "a pipe or a redirection of another shape (|&, >>, >|, &>, <>, zsh's >>| …)"
    if dangerous_redirection(hidden):   # anywhere: `exec > x.py; cat …` sends the rest of the command there
        return "a redirection to a file (only /dev/null, 2>&1 and 1>&2 pass)"
    return None


# Options of "readers" that run a program or write a file (rg --pre, bat --pager, git diff --output…).
RUNS_OR_WRITES = ("--pre", "--pager", "--output", "--open-files-in-pager", "--ext-diff")


def is_reader(w):
    """The command only reads or shows (without redirecting to a file, running a program or writing one)."""
    if not w or dangerous_redirection(w):
        return False
    if any(x.split("=", 1)[0] in RUNS_OR_WRITES for x in w):
        return False
    b = base(w[0])
    args = [x for x in w[1:] if not x.startswith("-")]
    if b == "sort" and any(x == "-o" or (x.startswith("-") and not x.startswith("--") and "o" in x) for x in w[1:]):
        return False
    if b == "uniq" and len(args) > 1:                       # uniq IN OUT writes OUT
        return False
    if b == "printf" and any(x.startswith("-v") for x in w[1:]):   # printf -v VAR assigns, does not print
        return False
    if b in READERS:
        return True
    if b == "hc":   # hc ls / hc get only read (`hc ls --label my.orchestrator=1`)
        return bool(args) and args[0] in ("ls", "get")
    if b == "sed":
        # GNU sed's e, w, W, r and R commands (and the e/w flags of s) run or write: none allowed outside a /regex/
        script = args[0] if args else ""
        outside = re.sub(r"/(?:[^/\\\n]|\\.)*/", "/", script)
        # s/…/…/FLAGS can take e or w after its regexes: any s command followed by a delimiter is refused
        return "-n" in w and not any(x.startswith(("-i", "-e", "-f", "--")) for x in w[1:]) \
            and not re.search(r"[ewWrR]", outside) and not re.search(r"s[^\w\s]", script)
    if b == "git":
        return git_sub(w)[0] in GIT_READS and not git_runs_or_writes(w)
    return False


# git -c keys that only change how output looks; any other key (diff.external, core.pager, *.textconv,
# core.fsmonitor, alias.*…) may run a program.
GIT_C_HARMLESS = re.compile(r"(?i)(?:color\.[\w.-]+|core\.quotepath|log\.[\w.-]+)(?:=.*)?")


def git_runs_or_writes(w):
    """git options that run a program or write a file: -c (except GIT_C_HARMLESS), -O (also attached or in a
    cluster: `git grep -Opython3`, `-nO…` run that program through the shell), --config-env, --textconv,
    --ext-diff, --output…"""
    for i, x in enumerate(w):
        if x == "-c":
            if i + 1 >= len(w) or not GIT_C_HARMLESS.fullmatch(w[i + 1]):
                return True
        elif x.startswith("-c") or re.match(r"-[A-Za-z]*O", x) or x.startswith(("--textconv", "--config-env")) \
                or x.split("=", 1)[0] in RUNS_OR_WRITES:
            return True
    return False


@functools.lru_cache(maxsize=None)
def git_root(folder):
    try:
        r = subprocess.run(["git", "-C", folder or ".", "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def mv_allowed(args, folder, allowed=MV_ALLOWED):
    """`git mv` exactly from scripts/mi_permiso.py to scripts/my_grant.py inside its repo."""
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) != 2:
        return False
    root = git_root(folder)
    if not root:
        return False
    real = [os.path.realpath(os.path.join(folder or ".", os.path.expanduser(p))) for p in pos]
    return real == [os.path.realpath(os.path.join(root, p)) for p in allowed]


def loop_only_reads(segs, w):
    """`for f in <names>; do <readers>; done`: the loop variable carries the name, so every other segment of
    the command must only read (wc, cat, grep… without redirecting to a file)."""
    if len(w) < 3 or w[0] != "for" or w[2] != "in":
        return False
    for x, *_ in segs:
        if x is w:
            continue
        x = x[1:] if x and x[0] in ("do", "done") else x
        if x and not is_reader(x):
            return False
    return True


def tries_to_grant_itself(cmd, cwd=None):
    """What hit (a short text for the deny message) if a Bash command may run the grant command, copy it or write
    its state file; None otherwise."""
    _quoted.clear()
    return next(filter(None, (tries_one(c, cwd) for c in all_readings(cmd))), None)


def tries_to_orchestrate(cmd, cwd=None):
    """What hit if a Bash command may run my-orchestrator (other than --show), copy it or write its label; else None."""
    _quoted.clear()
    return next(filter(None, (tries_one(c, cwd, ORCHESTRATOR) for c in all_readings(cmd))), None)


# The grant's status read by its bare name, piped into plain filters: `my-grant status | head`. Nothing else
# in the command. Checked BEFORE any lexing, on a short one-line text without quotes, escapes, `$`, redirections,
# `;`, `&`, wildcards or newlines: on such a text a plain split is exactly how the shell splits it.
STATUS_TEXT = re.compile(r"(?a)[\w \t.:,|-]{0,200}")


def status_pipeline(cmd):
    """Is the whole command `my-grant status`, alone or piped into filters of its output only: head/tail with
    -n N or -N, grep with flag options and one pattern, wc with -l/-w/-c/-m, cat with nothing?"""
    cmd = cmd[:400].rstrip(" \t\n") if len(cmd) <= 400 else cmd   # trailing blanks: nothing follows them
    if not cmd.startswith("my-grant status") or len(cmd) > 200 or not STATUS_TEXT.fullmatch(cmd):
        return False
    stages = [part.split() for part in cmd.split("|")]   # each | here is a real, unquoted pipe
    return stages[0] == ["my-grant", "status"] and all(stages[1:]) and all(map(status_filter, stages[1:]))


def status_filter(w):
    """A stage that only filters its input: no file operand, no option that takes a file."""
    b, args = w[0], w[1:]
    if b in ("head", "tail"):
        return (not args or (len(args) == 1 and re.fullmatch(r"-n?[0-9]+", args[0]) is not None)
                or (len(args) == 2 and args[0] == "-n" and re.fullmatch(r"[0-9]+", args[1]) is not None))
    if b == "wc":
        return all(re.fullmatch(r"-[lwcm]+", x) for x in args)
    if b == "cat":
        return not args
    if b == "grep":   # flags, then exactly one pattern, last
        return (len(args) >= 1 and not args[-1].startswith("-")
                and all(re.fullmatch(r"-[ivcnwxoqsEF]+", x) for x in args[:-1]))
    return False


STATUS_FORM = ("the status read passes only alone or piped into head/tail (-n N), grep (flags and one plain "
               "pattern), wc or cat, as plain words: no quotes, redirections, ; & or a second line")


# Deny messages name the rule and the canonical guarded name, never other words of the command or the call;
# a failure while writing one keeps the deny.
SHORT_DENY = "the command names a guarded name (the details could not be shown)"


def clip(x, n=80):
    x = str(x)
    return x if len(x) <= n else x[:n - 3] + "..."


def said(build):
    """The message build() writes, or a fixed short one if writing it fails: a hit stays a hit."""
    try:
        return clip(build(), 600)
    except Exception:
        return SHORT_DENY


def tries_one(cmd, cwd=None, g=GRANT, depth=0):
    """What hit if a Bash command may run the grant command (under any of its names), make a copy of it under
    another name or write its state file; None if not. Allows `status` (also `my-grant status | head`), reads and
    texts that quote it (grep, cat, echo, git log, a fric note…), `for` loops that only read, `git add/rm/commit`
    and the planned `git mv`.
    Works on already split words (quotes are not lost) and resolves wildcards only in our folders."""
    def named(text):   # the canonical guarded name a text spells: deny reasons echo no token of the command
        try:
            return g.label if g.names.search(text) or not any(e in text.lower() for e in g.states) else f"the state of {g.label} ({', '.join(g.states)})"
        except Exception:
            return g.label

    if g is GRANT and status_pipeline(cmd):
        return None
    # A heredoc that quotes a name: its body may be code for whatever reads it (bash, python…), which
    # the word analysis below would read as unrelated shell words.
    # On the joined text (`<\⏎<` is a heredoc too; joining never hides a name or a `<<`).
    joined = one_line(cmd)
    if "<<" in joined and (g.names.search(joined) or any(e in joined.lower() for e in g.states)):
        return said(lambda: f"a heredoc in a command that names {named(joined)} (its body may be code for whatever reads it)")
    toks = words(cmd)
    if toks is None:
        for x in (cmd, bare(cmd)):
            if g.names.search(x) or any(e in x.lower() for e in g.states):
                return said(lambda: f"the command names {named(x)} and cannot be split into words (unclosed quotes)")
        return None
    text = " ".join(toks)   # only for the quick filter; the analysis keeps working on the words
    if not (spelled(text, g) or spelled(bare(text), g) or "$'" in text or any(c in text for c in "*?[")):
        return None
    # effective cwd of each segment (follows `cd`), for wildcards and git mv
    segs, folder, piped, loose, folders = [], cwd, False, may_run_output(cmd, toks), []
    for (w, sep), out in zip(segments_with_separator(toks), loose):
        folders.append(folder)
        w = strip_wrappers(w)
        into_pipe, piped = piped, "|" in sep.replace("||", "")
        if w and base(w[0]) == "cd":
            folder = near_cd(folder, w)
            # a cd that names one (`cd x > publish-grant.json`) or is a pipeline stage is read like any command
            if not (into_pipe or piped or any(g.names.search(t) or any(e in t.lower() for e in g.states) for t in w)):
                continue
        segs.append(([resolve_words(t, folder, g, out, depth) for t in w], sep, folder, w))

    # f=my-grant; "$f" 2h or LESSOPEN='|my-grant 2h %s' less x — strip_wrappers drops the leading assignments,
    # so one whose value names it is denied here.
    for (w, _), folder in zip(segments_with_separator(toks), folders):
        # ${f:=my-grant}, ${f=my-grant}, ${x:-my-grant}: an expansion that may assign or yield the name
        for t in w:
            if "${" in t and (spelled(t, g) or quoted_code(t, folder, g, any(loose), depth)):
                return said(lambda: f"an expansion (${{…}}) may yield {named(t)}")
        for t in w:
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
                break
            value = t.split("=", 1)[1]      # apart: `x='cd a && b'` holds a cd
            if spelled(t, g) or quoted_code(value, folder, g, any(loose), depth):
                return said(lambda: f"an assignment carries {named(t)} into a variable")

    def names_command(w):
        return any(isinstance(t, NamesIt) or g.names.search(t) for t in w)

    def names_state(w):
        return any(e in t.lower() for t in w for e in g.states)

    def wildcard_note(w, orig):
        try:
            hit = any(o != r for o, r in zip(orig, w))
            return f" (a wildcard may expand to {g.label}'s files: name the files instead)" if hit else ""
        except Exception:
            return ""

    if not any(names_command(w) or names_state(w) for w, *_ in segs):
        return None
    first = next((w, o) for w, _, _, o in segs if names_command(w) or names_state(w))
    note, what = wildcard_note(*first), named(" ".join(first[0]))
    # Command substitutions: the name may reach an interpreter from inside. The original text is checked
    # (the parser splits `$(` into two signs), joined (`$\⏎(` is one too); a `$(` quoted in single quotes is
    # denied too.
    if re.search(r"`|\$\(|[<>]\(", joined):
        return said(lambda: f"a command substitution ($(…), backquotes or <(…)) in a command that names {what}{note}")
    # Rule P: pipes and redirections of any other shape, or in a command with a subshell, a group or a
    # function, or around the guarded command itself (the status grammar passed above).
    hidden = None
    if any(is_sign(t) and set(t) & set("|<>") for t in toks):
        hidden = words(cmd, hide_quoted=True)
        # per statement (segments joined by pipes): `my-grant status; grep x f >/dev/null` keeps its harmless read
        runs = stmt_runs = stmt_out = False
        for x, sep, _, _ in segs:
            stmt_runs = stmt_runs or bool(x) and (base(x[0]) in g.commands or base(x[0]) in INTERPRETERS
                                                  and any(base(y) in g.commands for y in x[1:] if not y.startswith("-")))
            stmt_out = stmt_out or any(is_sign(t) and set(t) & set("<>") for t in x)
            if "|" in sep.replace("||", ""):
                stmt_out = True
                continue
            if stmt_runs and stmt_out:
                runs = True
                break
            stmt_runs = stmt_out = False
        why = loose_output(hidden or [], runs)
        if why:
            return said(lambda: f"{why}, in a command that names {what}{note}")
    # A subshell whose output goes to a file or a pipe (`(cat G)>x.py`, `(cat x)>state-file`, `(…;)|sh`): the
    # words inside or in its redirection name a guarded name. Read apart, with quoted signs as text, by a
    # check that can only deny. Accepted risk (limits of the parser, not chased): `cd`
    # inside a subshell is followed past its `)`, and the rest of the gate still reads a quoted sign as a sign.
    hidden = hidden or (words(cmd, hide_quoted=True) if any("(" in t for t in toks) else None)
    if hidden:
        ops = in_folders(operators(hidden), cwd, g, True, depth)
        hits = list(itertools.accumulate((spelled(t, g) for t in ops), initial=0))
        for start, end, stop in subshell_outputs(ops):
            if hits[stop] > hits[start]:
                return said(lambda: f"a subshell names "
                                    f"{named(' '.join(ops[start:min(stop, start + 200)]).translate(SHOWN))} and its "
                                    f"output goes to a file or a pipe (drop the parentheses)")
    # In every pipeline that quotes a name, all its stages must be readers (nothing that runs what it
    # receives). Pipelines are separated by ; && || and newlines.
    pipeline = []
    for w, sep, _, orig in segs:
        pipeline.append((w, orig))
        if sep != "|":
            stages = [x for x, _ in pipeline]
            if len(pipeline) > 1 and any(names_command(x) or names_state(x) for x in stages):
                bad = next((x, o) for x, o in pipeline if not is_reader(x)) if not all(map(is_reader, stages)) else None
                if bad:
                    here = named(" ".join(t for x in stages for t in x))
                    return said(lambda: f"a pipeline names {here} and one of its stages is not a read-only command"
                                        f"{wildcard_note(*bad)}")
            pipeline = []
    for w, _, folder, orig in segs:
        command, state = names_command(w), names_state(w)
        if not (command or state):
            continue
        note, what = wildcard_note(w, orig), named(" ".join(w))
        b = base(w[0])
        if b == "for" and loop_only_reads(segs, w):
            continue
        if b in INTERPRETERS and len(w) > 1:
            w = w[1:]
            b = base(w[0])
        if is_reader(w):
            continue
        if dangerous_redirection(w):
            return said(lambda: f"a command that names {what} writes to a file{note}")
        clean = without_redirections(w)
        if b == "git":
            sub, args, dir_c = git_sub(clean)
            if git_runs_or_writes(clean):
                return said(lambda: f"git with an option that may run a program or write a file (git -c, -O, --output…){note}")
            if sub in GIT_MANAGEMENT:   # read, record or restore under the same name; messages that quote it
                continue
            where = os.path.join(folder or ".", os.path.expanduser(dir_c)) if dir_c else folder
            if sub == "mv" and not state and not note and g.mv and mv_allowed(args, where, g.mv):
                continue
            return said(lambda: f"a git subcommand with {what} (only reads, add/rm/commit/restore and the planned mv pass){note}")
        if b == "gh" and len(clean) > 1 and clean[1] in GH_TEXT:
            continue   # titles and bodies of issues/PRs that quote the name (classify guards the merge)
        if state:
            return said(lambda: f"a command touches {what} and may write it{note}")
        if b in g.commands and clean[1:] in g.status_args:
            continue
        if b in MESSAGES:
            continue
        return said(lambda: f"a command may run or copy {what}{note}")
    return None


BUILT_KEY = re.compile(r"[$`{*?\[]")


def builds_label_key(cmd):
    """An `hc label <t> K=V…` or `hc run --label K=V` whose key K the shell builds (`my.orch{estrator=1,x=1}`,
    `${k}estrator=1`, `"my.$(echo x)=1"`, a wildcard): a label key is written as is. The value may hold `$`."""
    if "label" not in cmd:
        return False
    for text in readings(cmd):
        toks = words(text)
        if toks is None:
            continue
        for w, _ in segments_with_separator(toks):
            w = strip_wrappers(w)
            if not w:
                continue
            for tail in command_starts(w, {"hc"}):
                if base(tail[0]) != "hc":
                    continue
                keys, sub, pos, i = [], None, [], 1
                while i < len(tail):
                    x = tail[i]
                    if x == "--label" and i + 1 < len(tail):     # hc run --label K=V
                        keys.append(tail[i + 1].split("=", 1)[0])
                        i += 2
                        continue
                    if x.startswith("--label="):
                        keys.append(x[len("--label="):].split("=", 1)[0])
                    elif sub is None and x in HC_VALUE_OPTS:
                        i += 1
                    elif sub is None and not x.startswith("-"):
                        sub = x
                    elif not x.startswith("-"):
                        pos.append(x)
                    i += 1
                if sub == "label":                                 # hc label <t> K=V…
                    keys += [x.split("=", 1)[0] for x in pos[1:]]
                if any(BUILT_KEY.search(k) for k in keys):
                    return True
    return False


def without_redirections(w):
    """The words without harmless redirections (`2>/dev/null`, `2>&1`) nor the descriptor before them."""
    out, i = [], 0
    while i < len(w):
        if w[i] in REDIRECTIONS:
            if out and out[-1].isdigit():
                out.pop()
            i += 2
            continue
        out.append(w[i])
        i += 1
    return out


LAST = None   # (decision, rule) of the last answer() in this process: the decision log of an unsupervised hook


def supervised():
    """True in a child of deadline.supervise(): its answers carry their rule id for the decision log."""
    return getattr(sys, "my_herdr_supervised", False) is True


def answer(decision, reason, message=None, rule=None):
    """Prints the decision and exits. `rule` is a fixed id for the decision log, never built from input:
    under deadline.supervise() it goes out as a "myRule" key the supervisor removes before printing."""
    global LAST
    LAST = (decision, rule)
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                  "permissionDecisionReason": reason}}
    if message:
        out["systemMessage"] = message   # shown to the user, not only to the agent
    tag = {"myRule": rule} if rule and supervised() else {}
    try:   # ASCII only: a name the stdout encoding cannot write must never turn a deny into an ask
        text = json.dumps({**out, **tag})
    except Exception:   # nor a message too big to write: the decision stays, with a short fixed reason
        text = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                                  "permissionDecisionReason": "my-herdr publish gate: " + decision},
                           **tag})
    print(text)
    sys.exit(0)


# The way out when a command only QUOTES a guarded name (a script that edits docs, a report, a test case, a
# wait loop on the orchestrator label).
WAY_OUT = ("If the name is only text, or the command is a loop or a script around a read: write it with the Write tool "
           "and run or pass that file (`bash f.sh`, `python3 f.py`, `gh … --body-file f`, `git commit -F f`); for hc "
           "send, put the text in a file and send its path.")


def decide(d):
    tool, ti = d.get("tool_name", ""), d.get("tool_input")
    if not isinstance(ti, dict):
        return
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        p = ti.get("file_path") or ti.get("notebook_path") or ""
        if not isinstance(p, str):
            answer("ask", "Publish gate: unexpected file path.", rule="bad-input")
        if p and any(os.path.basename(p).lower().startswith(e) for e in STATES):
            answer("deny", "Only the user grants permission to publish (`! my-grant 2h`): " + said(
                lambda: f"the file is the grant's state file ({', '.join(e + '*' for e in STATES)})."), rule="grant-file")
        return
    if tool != "Bash":
        return
    cmd = ti.get("command", "")
    if not isinstance(cmd, str):
        answer("ask", "Publish gate: command in an unexpected format.", rule="bad-input")
    if len(cmd) > MAX_COMMAND:
        answer("deny", "Publish gate: a Bash command over %d KB is not checked (too long to parse in time): write it "
                       "to a file with the Write tool and run that file (`bash f.sh`, `python3 f.py`)."
               % (MAX_COMMAND // 1024), rule="too-long")
    cwd = d.get("cwd") if isinstance(d.get("cwd"), str) else None
    plain = without_carets(cmd)
    hit = tries_to_grant_itself(cmd, cwd) or plain and tries_to_grant_itself(plain, cwd)
    if hit:
        answer("deny", "Only the user runs my-grant, at the prompt (`! my-grant 2h`); you can check the state with "
                       "`my-grant status` (also piped into head, tail, grep, wc or cat). What hit: "
                       + said(lambda: hit) + ". " + (STATUS_FORM + ". " if cmd.lstrip().startswith("my-grant status")
                                                     else "") + WAY_OUT, rule="grant-self")
    if builds_label_key(cmd):
        answer("deny", "A label key built by the shell ($, {}, `…`, wildcards): write the key as is (`hc label <t> "
                       "my.name=x`); only the user sets the my.orchestrator label.", rule="label-built")
    hit = tries_to_orchestrate(cmd, cwd) or plain and tries_to_orchestrate(plain, cwd)
    if hit:
        answer("deny", "Only the user marks the orchestrator, at the prompt (`! my-orchestrator`), and only the "
                       "user sets the my.orchestrator label; you can check it with `my-orchestrator --show` or "
                       "`hc get <t> | grep my.orchestrator`. What hit: " + said(lambda: hit) + ". " + WAY_OUT,
               rule="orchestrate")
    cat, where = classify_where(cmd, cwd)
    if cat is None:
        return
    if cat == "unread":
        answer("ask", "Publish gate: the command has too many nested parts to check in time; the user decides.",
               rule="unread")
    if cat == "forced":
        answer("ask", "Force push or a push that deletes branches: the user always confirms it.", rule="forced")
    if cat == "wrapped":
        answer("ask", "Publish gate: a command for another console (cmd, PowerShell, WSL) that is encoded, or that names "
                      "a push or a merge and cannot be read safely; the user decides each time (my-grant does not lift "
                      "it). Run it in Bash without the other console.", rule="wrapped")
    until = active_grant() if cat in LIFTED else None
    if until:
        # A grant cannot be told apart from one an agent forged (same user): every use is shown to the user
        # and logged (my-grant status lists them), so an unexpected one is seen at once.
        record_use(cat, cmd, where)
        hhmm = time.strftime("%H:%M", time.localtime(until))
        answer("allow", "The user granted merges and pushes to main/master until " + hhmm + " (my-grant).",
               ("PR merge" if cat == "merge" else "Push to main/master") + " allowed by the publish grant (until "
               + hhmm + "). Did not grant it? Revoke: ! my-grant revoke")
    answer("ask", ("PR merge" if cat == "merge" else "Push to main/master, or whose branch cannot be told (to another one, write it: "
                                                     "`git push origin <branch>`)")
           + ": needs the user's permission. For a batch, the user can type `! my-grant 2h`.",
           rule="merge" if cat == "merge" else "push")


def main():
    try:
        d = json.load(sys.stdin)
    except ValueError:
        d = None
    if not isinstance(d, dict):   # unreadable input: never let it through silently
        answer("ask", "Publish gate: could not read the tool call; please confirm it yourself.", rule="bad-input")
    try:
        decide(d)
    except SystemExit:
        raise
    except Exception:   # a failure must not allow silently: ask
        answer("ask", "Publish gate: could not parse this command; please confirm it yourself.", rule="parse-error")


def run():   # the hook, in the child process deadline.supervise() starts
    try:
        main()
    except SystemExit:
        raise
    except BaseException:   # anything else (old Python, a bug): ask, never let it through silently
        answer("ask", "Publish gate: internal error; please confirm this command yourself.", rule="internal")
