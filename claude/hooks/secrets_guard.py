#!/usr/bin/env python3
"""PreToolUse hook (my-herdr): stops an agent from reading, searching, editing or using in the terminal
secret files (.env, keys, ~/.ssh, ~/.aws, .netrc, .git-credentials…) and from pulling credentials out
with `gh auth token` or `git credential`. Complements the `deny` rules of claude/settings.my-herdr.json,
which for Bash only work by prefix (they do not cover less, grep, python…). Answers with
permissionDecision "deny" and the reason, which the agent sees.
Templates such as .env.example / .env.sample / .env.template are allowed.
Windows paths (C:\\proj\\.env) are checked like Linux ones: \\ is treated as /.
A recursive search that would read a secret file without naming it is denied too, and so are credentials asked for
through cmd, PowerShell or WSL (search_reads.py).
It is a seat belt, not a wall: shell tricks (`cat .e?v`) cannot be covered with patterns."""
import os, sys  # noqa: E401

TIMEOUT = 20   # the hook's timeout in claude/settings.my-herdr.json (a test checks it)
if __name__ == "__main__" and len(sys.argv) == 1:   # the analysis runs in a child, under a fail-closed deadline (with arguments it runs directly: see the end)
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out
    import deadline
    deadline.supervise("secrets_guard", TIMEOUT, "secrets guard")

import json, os, re, subprocess, sys

SECRET = re.compile(
    r"""(?ix)
    (?:^|[\s/'"=:(`<>{,|!&@-])(
        \.env(?:\.(?!example\b|sample\b|template\b|dist\b)[\w.*-]+|\*)?   # .env, .env.local, .env* (not .env.example)
      | \.envrc | \.netrc | \.git-credentials | \.npmrc | \.pypirc         # tool credentials
      | \.docker/config\.json | \.kube/config | gh/hosts\.ya?ml           # docker, kubectl, gh
      | [\w.*-]*credentials[\w.*-]*\.json                                 # credentials.json, gcp-credentials-prod.json
      | secrets?[\w.*-]*\.ya?ml                                           # secrets.yml, secrets.prod.yaml
      | [\w.*-]+\.(?:tfvars|tfstate)(?:\.[\w-]+)?                         # terraform.tfvars(.json), *.tfstate(.backup)
      | [\w.*-]+\.env(?:\.[\w.*-]+|\*)?                                 # app.env, prod.env.json, *.env
      | \.secrets?[\w.-]*                                              # .secret, .secrets.toml
      | [\w.*-]+\.(?:pem|key|p12|pfx|kdbx|jks|keystore)               # keys and key stores (also *.pem)
      | id_(?:rsa|ed25519|ecdsa|dsa)(?:\.pub)?                         # SSH keys
      | my-files-drafts | archivos-drafts                               # Files panel drafts (new and old name, both kept)
    )(?=$|[\s/'"),;|&<>`}])
    | (?:^|[\s'"=:(`<>{,@])~?/?(?:[\w.:${}-]+/)*\.(?:ssh|aws|gnupg|kube)(?:/|$|\s|["'])  # ~/.ssh, $HOME/.aws…
    """)

# Commands that print credentials in clear text (at the start of a command, not inside a text).
# Also after `--` (my-env save X -- gh auth token) or after an opening quote (sh -c 'gh auth token').
# Prefixes before the command: assignments (GH_PAGER=cat), wrappers with or without a path (/usr/bin/env,
# timeout 5, stdbuf -o0…). gh auth status -t is the short form of --show-token.
COMMAND = re.compile(r"(?:^|[;&|(`\n'\"]|\$\(|\s--\s)\s*(?:(?:[\w./-]*/)?(?:sudo|env|command|nice|time|nohup|exec|timeout"
                     r"|stdbuf|ionice|chronic|unbuffer)\s+(?:-\S+\s+)*(?:\d[\w.]*\s+)?|[A-Za-z_]\w*=\S*\s+)*"
                     r"(?:/[\w./-]*/)?((?:gh)(?:\.exe)?\s+auth\s+(?:token|status\b[^;&|\n]*(?:--show-token|\s-[a-zA-Z]*t\b))"
                     r"|git(?:\.exe)?\s+(?:-C\s+\S+\s+|-c\s+\S+\s+)*credential\S*"
                     r"|printenv\s+\w*(?:TOKEN|SECRET|PASS|KEY)\w*)", re.I)

# Common false positives in code repos: Node/Vite environment variables…
ENV_VAR = re.compile(r"(?i)^(?:\.\.\.)?(?:process|(?:import\.)?meta)\.env(?:\.[\w*-]+)*$")
# …and the environment attribute of the usual receivers (self.env, this.env, ctx.env): code, not files, unless
# it is a path component (/p/this.env) or ends like a key (self.env.pem). Not cfg.env/config.env/app.env,
# which are common secret file names.
RECEIVER_ENV = re.compile(r"(?i)^(?:self|this|cls|ctx)\.env(?:\.[\w*-]+)*$(?<!\.pem)(?<!\.key)(?<!\.p12)(?<!\.pfx)"
                          r"(?<!\.kdbx)(?<!\.jks)(?<!\.keystore)")
# …and object paths that end like a secret extension (jq .license.key, console.log(obj.key)).
EXT = r"(?:key|env|pem|p12|pfx|kdbx|jks|keystore)"
JQ_PATH = re.compile(r"(?i)^\.(?!env\b|secret)[a-z_]\w*(?:\.[a-z_]\w*)*\." + EXT + "$")
OBJECT_ACCESS = re.compile(r"(?i)^[a-z_]\w*(?:\.[a-z_]\w*)*\." + EXT + "$")

# fric is free (its notes may NAME a .env without reading it) only when it is a simple command.
FRIC_FREE = re.compile(r"\s*fric(?:\s|$)")
CHAINS = re.compile(r"[;&|`\n<>]|\$\(")

# --- False positives of commands that NAME a secret without reading it -------------------------------------
# Each pattern applies to a whole command chunk (fullmatch): if the chunk does anything else, it stays guarded.
SEGMENTS = re.compile(r"&&|\|\||;|\n")
TOK = r"""(?:"[^"$`\\\n]*"|'[^'\n]*'|[^\s"';&|<>$`()\\]+)"""
# cp of a template (.env.example…) to the real file: it does not read the secret, it creates it. Only two
# arguments and harmless options (no -t, which would swap source and destination).
CP_TEMPLATE = re.compile(rf"\s*cp(?:\s+-[nfivpa]+)*\s+({TOK})\s+{TOK}\s*")
IS_TEMPLATE = re.compile(r"(?i)(?:^|/)[\w.-]*\.env\.(?:example|sample|template|dist)$")
# One-line echo/printf (no $, backquotes or pipes) appended to .gitignore, and grep -q on .gitignore.
GITIGNORE_WRITE = re.compile(r"\s*(?:echo|printf)(?:\s+-[neE]+)?\s+[^;&|<>$`\n]*>>?\s*(?:[\w./~-]*/)?\.gitignore\s*")
GITIGNORE_GREP = re.compile(rf"\s*grep(?:\s+-[qinvEFxwc]+)*\s+{TOK}\s+(?:[\w./~-]*/)?\.gitignore\s*")
GITIGNORE_HEREDOC = re.compile(r"\bcat\s*>>?\s*(?:[\w./~-]*/)?\.gitignore\s*<<-?\s*'(\w+)'\n.*?\n\1[ \t]*(?=\n|$)", re.S)
# ls of the SSH key folder: names only, no content (ls ~/.ssh/id_rsa stays blocked).
LS_SSH = re.compile(r"\s*ls(?:\s+-[a-zA-Z]+)*(?:\s+(?:~|\$HOME|/home/[\w.-]+|/Users/[\w.-]+|/root))?/\.ssh/?\s*")
# git commit: the text of -m / --message is not a file (unless it has $ or backquotes that run something).
COMMIT_START = re.compile(r"(?:^|[;&|\n(])\s*git\s+(?:-C\s+\S+\s+)?commit\b")
COMMIT_TOKEN = re.compile(r"""\s+
    | (?:-[A-Za-z]*m|--message)(?:\s+|=)(?P<msg>"[^"$`\\]*"|'[^']*'|"\$\(cat\s+<<-?\s*'(?P<d>\w+)'\n.*?\n(?P=d)[ \t]*\n?\s*\)")
    | "(?:[^"\\]|\\.)*" | '[^']*' | [^\s;&|"']+""", re.S | re.X)

class Quotes:
    """outside_quotes for growing positions of one text, in one pass over it."""

    def __init__(self, cmd):
        self.cmd, self.at, self.i, self.q = cmd, 0, 0, None

    def outside(self, pos):
        if pos < self.at:   # backwards: from the start again
            self.i, self.q = 0, None
        self.at = pos
        cmd, q, i = self.cmd, self.q, self.i
        while i < pos:
            c = cmd[i]
            if q:
                if c == q:
                    q = None
                elif c == "\\" and q == '"':
                    i += 1
            elif c in "\"'":
                q = c
            elif c == "\\":
                i += 1
            i += 1
        self.i, self.q = i, q
        return q is None


def outside_quotes(cmd, pos):
    """Is position pos of cmd outside quotes (counting like the shell, without $'…')?"""
    return Quotes(cmd).outside(pos)


def strip_commit(cmd):
    """Removes the text of 'git commit -m "…"' messages (up to the first unquoted ; & |)."""
    out, i, quotes = [], 0, Quotes(cmd)
    while True:
        m = COMMIT_START.search(cmd, i)
        if not m:
            break
        if not quotes.outside(m.start()):
            # "…; git commit -m ' " ; cat .env ; …": the git commit is inside a text, it is not a command.
            out.append(cmd[i:m.end()])
            i = m.end()
            continue
        out.append(cmd[i:m.end()])
        j = m.end()
        while (t := COMMIT_TOKEN.match(cmd, j)) and t.end() > j:
            out.append(" -m X" if t.group("msg") is not None else t.group(0))
            j = t.end()
        i = j
    out.append(cmd[i:])
    return "".join(out)

# --- Positions that are TEXT, not files: the message of hc send, the grep/rg pattern, the jq filter and what
# echo/printf print. Naming a secret there ("do not read the .env", grep "license.key" src/) does not read it.
# They are removed before checking; redirection targets (echo x > .env) are still checked. Conservative: if a
# chunk has anything that cannot be read safely ($, backquotes, \, parentheses), nothing is removed from it.
PIECE = re.compile(r"""\s*(?:(?P<r>\d?>>?|<)|(?P<t>"(?:[^"$`\\\n]|\\[^"$`\n])*"|'[^'\n]*'|[^\s"'<>|$`()\\;&]+))""")
PREFIX = re.compile(r"^(?:\w+=\S*|sudo|env|command|exec|nohup|time)$")
GREPS = {"grep", "egrep", "fgrep", "rg"}   # not ag or ack: their -A/-B/-C take an optional value
HC_SEND_OPTS = {"--if", "--timeout"}   # hc send options that take a value
# Valueless switches of grep/rg and jq: only after these is the first positional known to be the pattern.
GREP_SWITCHES = re.compile(r"-[rRnilcvwxqsHhEFPoaIUzLS0-9]+|--(?:recursive|line-number|ignore-case|count|invert-match"
                           r"|word-regexp|line-regexp|quiet|silent|with-filename|no-filename|extended-regexp|fixed-strings"
                           r"|perl-regexp|only-matching|text|files-with-matches|files-without-match|smart-case|hidden"
                           r"|no-ignore|follow|no-heading|heading|color|no-messages|null|vimgrep|json|stats)")
# Options that ALWAYS take their value in the next piece, per program: that value is not the pattern (and is
# checked). Only those that always take one: treating a switch (grep --color, grep -T) as "with value" would
# swallow the pattern and the file would become the first positional. The opposite mistake (a value taken for
# a switch) only shifts the count towards the safe side.
_CONTEXT = {"-A", "-B", "-C", "-m", "--max-count", "--context", "--after-context", "--before-context"}
WITH_VALUE = {
    "grep": _CONTEXT, "egrep": _CONTEXT, "fgrep": _CONTEXT,
    "rg": _CONTEXT | {"-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not", "--max-depth", "--color", "--colour"},
    "jq": {"--indent"},
}
# Options with an attached value (--x=y) accepted before the pattern; with any other, nothing is removed.
# The option itself is still checked (an --include= that names a secret is blocked by its value).
WITH_ATTACHED_VALUE = re.compile(r"--(?:include|exclude|exclude-dir|color|colour|max-count|context|after-context"
                                 r"|before-context|type|type-not|glob|iglob|max-depth|max-filesize|encoding|sort|sortr)=\S+")
# Commands that read or run: an hc send whose message starts with one of them is checked whole (if the
# terminal is a shell, it runs it and hc read brings back the output).
READERS = {"cat", "less", "more", "head", "tail", "bat", "grep", "egrep", "fgrep", "rg", "ag", "awk", "sed", "cut",
           "sort", "uniq", "strings", "xxd", "od", "hexdump", "base64", "source", ".", "python", "python3", "node",
           "ruby", "perl", "php", "sh", "bash", "zsh", "dash", "fish", "pwsh", "powershell", "gh", "git", "cp", "mv",
           "scp", "rsync", "tar", "zip", "curl", "wget", "nc", "jq", "yq", "env", "printenv", "xargs", "type",
           "get-content", "gc", "eval", "exec", "sudo", "vim", "vi", "nano", "tee", "diff", "nl", "tac", "dd",
           "paste", "rev", "fold", "fmt", "pr", "column", "nvim", "emacs", "batcat", "ugrep", "ack", "gawk", "bun",
           "deno", "openssl", "ssh", "docker", "ln", "command", "builtin", "nice", "timeout", "watch", "wc",
           "view", "most", "shuf", "pv", "expand", "iconv", "zcat", "gzip", "gunzip", "ed", "ex", "micro", "hx",
           "code", "open", "http", "https", "xh", "xhs", "lua", "sqlite3", "look", "cmp", "comm", "join", "split", "md5sum", "sha256sum", "gpg",
           "mapfile", "readarray", "select-string", "findstr", "notepad", "rm", "busybox", "strace", "unzip", "7z"}
JQ_SWITCHES = re.compile(r"-[rcnsejaSCM]+|--(?:raw-output|compact-output|null-input|slurp|exit-status|join-output"
                         r"|ascii-output|sort-keys|color-output|monochrome-output|tab|raw-input)")

def pieces(part):
    """[(kind, text, start, end)] of a chunk without pipes, or None if it has something that cannot be read safely."""
    out, i = [], 0
    while i < len(part):
        m = PIECE.match(part, i)
        if not m or m.end() == i:
            return None if part[i:].strip() else out
        kind = "r" if m.group("r") else "t"
        # Two words glued without a space (--glob='.x*', a"b") are ONE word for the shell: no safe way to split.
        if kind == "t" and out and out[-1][0] == "t" and out[-1][3] == m.start(kind):
            return None
        out.append((kind, m.group(kind), m.start(kind), m.end(kind)))
        i = m.end()
    return out

def text_positions(part, alone=True, echo_free=True, my_env_ok=True):
    """Indexes (into pieces) of the text positions of a simple command. `alone`: the chunk has no pipe;
    `echo_free`: the whole command has nothing that could consume what echo/printf print."""
    ps = pieces(part)
    if not ps:
        return ps, set()
    k = 0
    while k < len(ps) and ps[k][0] == "t" and PREFIX.match(ps[k][1]):
        # An assignment in front (PATH=…, PYTHONPATH=…, LD_PRELOAD=…) may change WHAT runs: no exceptions.
        if "=" in ps[k][1]:
            return ps, set()
        k += 1
    if k >= len(ps) or ps[k][0] != "t":
        return ps, set()
    raw = ps[k][1].strip("\"'").replace("\\", "/")
    # Only the bare name or a system path: a local script called ./echo or bin/grep does not get the same treatment.
    if "/" in raw and not re.match(r"^/(?:usr/(?:local/)?)?bin/[^/]+$", raw):
        return ps, set()
    exact = raw.rsplit("/", 1)[-1]
    cmd = exact.lower()
    def txt(i):   # the text without ITS pair of quotes: '-e' in quotes is still -e; "'-e'" is the text '-e'
        w = ps[i][1]
        return w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "\"'" else w
    # Arguments in order: what follows a redirection is its target (checked, not a positional).
    args, j = [], k + 1
    while j < len(ps):
        if ps[j][0] == "r":
            j += 2
            continue
        args.append(j)
        j += 1
    if cmd in ("echo", "printf"):
        # What they print is text only if nothing consumes it: no pipe, $( ), ( ), { }, loops… anywhere in the
        # command, and no `printf -v` (assigns a variable, does not print).
        if not (alone and echo_free) or (cmd == "printf" and any(txt(i).startswith("-v") for i in args)):
            return ps, set()
        return ps, {i for i in args if not (txt(i).startswith("-") and len(txt(i)) > 1)}
    if cmd == "hc":
        return ps, hc_send_message(ps, args, txt)
    if cmd == "my-env":
        # my-env (scripts/my_env.py) never shows a value and only opens environment files: its arguments are
        # text. What follows `--` in `my-env save` is another command and is still checked. No exception if:
        # - the name is not exactly my-env (MY-ENV on Linux is another file);
        # - the rest of the command may change what my-env is (export PATH, hash, source…; my_env_ok);
        # - an unquoted argument has wildcards or braces: the shell could build the `--` there
        #   ({--,date}, -?) and what follows would no longer be checked.
        if exact != "my-env" or not my_env_ok:
            return ps, set()
        if any(ps[i][1][0] not in "\"'" and re.search(r"[*?\[{~]", ps[i][1]) for i in args):
            return ps, set()
        cut = next((n for n, i in enumerate(args) if txt(i) == "--"), len(args))
        return ps, set(args[:cut])
    if cmd in GREPS or cmd == "jq":
        return ps, pattern_of(cmd, ps, args, txt)
    return ps, set()

def hc_send_message(ps, args, txt):
    """The message of `hc send [options] <terminal> <message…>`, or nothing if it could be a command for a shell."""
    pos = [i for i in args if not txt(i).startswith("-")]
    if not pos or txt(pos[0]) != "send":
        return set()
    values = {i + 1 for i in args if txt(i) in HC_SEND_OPTS}
    rest = [i for i in pos[1:] if i not in values]
    msg = rest[1:]                                       # rest[0] is the terminal
    text = " ".join(txt(i) for i in msg)
    # If the terminal is a shell, `hc send` runs the message: it is checked whole if it has a reading command
    # (in any word, with or without a path or a Windows .exe: curl.exe), substitutions, redirections or an if=file.
    words = [re.sub(r"\.exe$", "", w.strip(";&|()'\"{}").lower()) for w in re.split(r"\s+", text)]
    if re.search(r"\$\(|`|<|\w=[^\s]|\\|''|\"\"", text) or any(w in READERS or w.rsplit("/", 1)[-1] in READERS for w in words if w):
        return set()
    # A text that could become a command or an attachment in the receiver (! or / at the start, a control
    # character that could end a paste and type a command, @<secret>) is checked whole too. No hc call.
    if text.lstrip().startswith(("!", "/")) or CONTROL.search(text) or attaches_secret(text):
        return set()
    # A text that names a secret is left out of the check only if the target is a live agent (a shell
    # would run it). hc is asked only then.
    if msg and secret_in(text) and not live_agent(txt(rest[0])):
        return set()
    return set(msg)

def pattern_of(cmd, ps, args, txt):
    """The grep/rg/ag/ack pattern (or the jq filter) that can be removed, walking the arguments in order like
    the program itself. With any unknown or odd option, nothing (the whole command is checked)."""
    jq = cmd == "jq"
    no_value = JQ_SWITCHES if jq else GREP_SWITCHES
    with_value = WITH_VALUE.get(cmd, set())
    patterns, positional, j = [], [], 0
    while j < len(args):
        i = args[j]
        t = txt(i)
        if t.startswith("-") and len(t) > 1:
            if t == "--":
                positional.extend(args[j + 1:])
                break
            if not jq and t in ("-e", "--regexp"):
                # -e consumes the next piece; if it is not a normal word (another option, nothing), unknown.
                if j + 1 >= len(args) or args[j + 1] != i + 1 or txt(args[j + 1]).startswith("-"):
                    return set()
                patterns.append(args[j + 1])
                j += 2
                continue
            if t in with_value:                          # -A 3, -g '*.md': the value is not the pattern (checked)
                if j + 1 >= len(args) or args[j + 1] != i + 1:
                    return set()
                j += 2
                continue
            if no_value.fullmatch(t) or WITH_ATTACHED_VALUE.fullmatch(t):
                j += 1
                continue
            return set()                                 # -eTOKEN, -ie, -vf, --regexp=, --file…: unknown
        positional.append(i)
        j += 1
    if patterns:
        return set(patterns)
    return {positional[0]} if positional else set()

def split_pipes(seg):
    """The parts of a pipeline, splitting only on | OUTSIDE quotes; None if there are unclosed quotes or a ||."""
    out, cur, q, i = [], [], None, 0
    while i < len(seg):
        c = seg[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"' and i + 1 < len(seg):
                cur.append(c); i += 1; c = seg[i]
        elif c in "\"'":
            q = c
        elif c == "\\" and i + 1 < len(seg):
            cur.append(c); i += 1; c = seg[i]
        elif c == "|":
            if seg.startswith("||", i):
                return None
            out.append("".join(cur)); cur = []; i += 1
            continue
        cur.append(c)
        i += 1
    if q:
        return None
    out.append("".join(cur))
    return out

def remove_texts(seg, echo_free=True, my_env_ok=True):
    """The chunk with its text positions replaced by X (each part of a pipeline separately)."""
    parts = split_pipes(seg)
    if parts is None:
        return seg                         # unclosed quotes or || inside: checked whole
    out = []
    for part in parts:
        ps, remove = text_positions(part, alone=len(parts) == 1, echo_free=echo_free, my_env_ok=my_env_ok)
        # An unquoted glob or braces are several words for the shell (grep -v ~/.ssh/* reads the rest).
        remove = {i for i in remove if ps[i][1][0] in "\"'" or not re.search(r"[*?\[{]", ps[i][1])}
        if not ps or not remove:
            out.append(part)
            continue
        chunks, pos = [], 0
        for i in sorted(remove):
            _, _, a, b = ps[i]
            chunks.append(part[pos:a] + "X")
            pos = b
        out.append("".join(chunks) + part[pos:])
    return "|".join(out)

def is_free(seg):
    m = CP_TEMPLATE.fullmatch(seg)
    if m:
        source = m.group(1).strip("\"'")
        return IS_TEMPLATE.search(source) is not None and secret_in(source) is None
    return any(p.fullmatch(seg) for p in (GITIGNORE_WRITE, GITIGNORE_GREP, LS_SSH))

def chunks(cmd):
    """The command split on ; && || and newlines OUTSIDE quotes (a quoted "a; b" is text).
    With unclosed quotes, what is left goes into a single chunk, which is checked whole."""
    out, cur, q, i = [], [], None, 0
    while i < len(cmd):
        c = cmd[i]
        if q:
            cur.append(c)
            if c == q:
                q = None
            elif c == "\\" and q == '"' and i + 1 < len(cmd):
                cur.append(cmd[i + 1]); i += 1
        elif c in "\"'":
            q = c; cur.append(c)
        elif c == "\\" and i + 1 < len(cmd):
            cur.append(c); cur.append(cmd[i + 1]); i += 1
        elif c in ";\n" or cmd.startswith("&&", i) or cmd.startswith("||", i):
            out.append("".join(cur)); cur = []
            i += 2 if c in "&|" else 1
            continue
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return out

# Quoted heredocs (<<'EOF': the shell expands nothing in the body). Only two consumers are recognised, with the
# marker as the last thing on its line and outside quotes (counted over the whole command, not per line):
# - `cat > file <<'EOF'` as the WHOLE command: the body is data written to a file (like the Write tool, whose
#   content is not checked either); nothing else in the command can read or run that file. Not when the file is
#   one the shell or git runs on its own (shell rc files, .git/hooks/, ~/.local/bin/, scripts/).
# - `python3 - <<'EOF'` / `node - <<'EOF'` (switches that do not take code, plain arguments): the body is code
#   for that interpreter. Its identifiers (self.env, {...process.env}) are not paths: only its string literals are
#   checked for secret paths, and the whole body for commands that print credentials (subprocess(['gh', …])).
#   If the literals cannot be read safely (a line with an odd number of quotes, a JS regex with a quote, a quote
#   left over), the whole body is checked as before.
# Any other heredoc keeps the old rule: the whole command is checked as is.
HEREDOC_MARK = re.compile(r"<<(-?)\s*(['\"])(\w+)\2\s*$")
HEREDOC_DATA = re.compile(rf"\s*cat\s*>>?\s*({TOK})\s*<<-?\s*(['\"])\w+\2\s*")
RUNS_ON_ITS_OWN = re.compile(r"(?:^|/)(?:\.(?:bash|zsh)rc|\.(?:bash_)?profile|\.bash_login|\.bash_logout|\.bash_aliases"
                             r"|\.z(?:profile|shenv|login|logout)|\.inputrc|\.gitconfig|\.git/config|\.config/fish/.*)$"
                             r"|(?:^|/)\.git/hooks/|(?:^|/)\.config/git/|(?:^|/)\.local/bin/|(?:^|/)scripts/", re.I)   # NTFS ignores case
HEREDOC_CODE = re.compile(r"\s*(?:python3?|node)(?:\s+-(?![A-Za-z]*[cemp])[A-Za-z]+)*\s+-(?:\s+[\w./=-]+)*"
                          r"\s*<<-?\s*(['\"])\w+\1\s*")
LITERAL = re.compile(r"""'''[\s\S]*?'''|\"\"\"[\s\S]*?\"\"\"|'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`""")
# A JS regex literal (/.env/.source) is a string the literals do not see; comments can be read back with toString.
JS_REGEX = re.compile(r"""(?:^|[=(,:;!&|?{}\[+\-*%<>~^]|\breturn|\btypeof)\s*/(?![/*])(?:[^/\n\\]|\\.)+/""", re.M)

def literals_of(body):
    """The string literals of a python/node body, or None if they cannot be read safely."""
    if JS_REGEX.search(body) or "'''" in body or '"""' in body:
        return None
    for line in body.split("\n"):
        unescaped = re.sub(r"\\.", "", line)
        if (unescaped.count("'") + unescaped.count('"')) % 2:
            return None
    found = list(LITERAL.finditer(body))
    rest = LITERAL.sub(" ", body)
    if re.search(r"['\"`]", rest) or "/*" in rest or "//" in rest or JS_REGEX.search(rest):
        return None
    for x in found:
        s = x.group(0)
        if s[0] == "`" and "${" in s:
            return None                       # template with an expression: may hold another template
        if "{" in s and re.match(r"[^\s),\]}:;]", body[x.end():x.end() + 1]):
            return None                       # f"{".env"}": a nested literal glued to the one before
    return [x.group(0)[1:-1] for x in found]

def heredoc_texts(cmd):
    """None if the command has no recognised quoted heredoc; otherwise the texts to check instead of the
    command: the command without the heredoc bodies, plus, for each code body, its string literals (or the
    whole body if they cannot be read) and that body flattened for COMMAND."""
    cmd = cmd.rstrip("\n")
    if "<<" not in cmd:
        return None
    lines = cmd.split("\n")
    rest, texts, i, data, pos, docs = [], [], 0, False, 0, False
    starts = []
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    while i < len(lines):
        line = lines[i]
        rest.append(line)
        i += 1
        m = HEREDOC_MARK.search(line)
        if line.count("<<") != 1 or not m or not outside_quotes(cmd, starts[i - 1] + m.start()):
            if "<<" in line:
                return None
            continue
        if i != 1 or docs:
            return None      # one heredoc, on the first line: nothing before it can consume its output
        docs = True
        code = HEREDOC_CODE.fullmatch(line)
        dm = None if code else HEREDOC_DATA.fullmatch(line)
        if not code and not dm:
            return None
        if dm and RUNS_ON_ITS_OWN.search(os.path.normpath(dm.group(1).strip("\"'")).replace("\\", "/")):   # Windows: \
            return None
        data = data or not code
        body = []
        while i < len(lines) and (lines[i].lstrip("\t") if m.group(1) else lines[i]) != m.group(3):
            body.append(lines[i])
            i += 1
        if i >= len(lines):
            return None
        i += 1
        if code:
            body = "\n".join(body)
            lits = literals_of(body)
            texts += [body] if lits is None else lits
            # calls and lists start a command, quotes and commas are spaces: ['gh', 'auth', 'status', '--show-token']
            flat = re.sub(r"[,'\"`]", " ", re.sub(r"[\[\](){}]", "\n", body))
            if COMMAND.search(flat):
                texts.append(flat)
    rest = "\n".join(rest)
    if data and (len(texts) or "\n" in rest):
        return None          # data heredoc: only as the whole command
    return [rest] + texts

def bash_texts(cmd):
    """Chunks of a Bash command that must be checked: what only names a secret without reading it is dropped."""
    cmd = GITIGNORE_HEREDOC.sub("", strip_commit(cmd))
    texts = heredoc_texts(cmd)
    if texts is not None:
        return texts
    # Where bash counts quotes differently ($'…', $( ), backquotes, comments or multi-line heredocs), splitting
    # into chunks could be fooled: the whole command is checked, nothing removed.
    # Same inside ${…}, an a=( ) list, or when a function is defined (a redefined grep is no longer grep).
    if re.search(r"\$['({]|`|=\(|\(\s*\)|\bfunction\b", cmd) or ("\n" in cmd and re.search(r"#|<<", cmd)):
        return [cmd]
    # echo/printf only print text if nothing in the command can consume it (not even through an intermediate
    # file: echo .env > l; xargs cat < l).
    echo_free = not re.search(r"[|$`({]|\b(?:do|then)\b", cmd)
    segs = chunks(cmd)
    if len(segs) > 1 and ">" in cmd:
        echo_free = False
    # The my-env exception only if the other chunks are harmless (cd to a folder) and nothing in the command
    # can redefine what my-env is (export PATH; hash my-env=/bin/cat; . f.sh with a function…).
    my_env_ok = all(re.fullmatch(r"\s*(?:my-env(?:\s.*)?|cd(?:\s+[\w./~-]+)?)\s*", t, re.S) for t in segs) \
        and not re.search(r"\b(?:export|hash|source|alias|eval|typeset|declare|rehash|unhash|enable|PATH)\b|(?:^|[;&|\s])\.\s", cmd)
    return [remove_texts(s, echo_free, my_env_ok) for s in segs if not is_free(s)]

def paths(tool, ti):
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        return [ti.get("file_path") or ti.get("notebook_path") or ""]
    if tool in ("Grep", "Glob"):
        return [ti.get("path") or "", ti.get("glob") or "", ti.get("pattern") if tool == "Glob" else ""]
    if tool == "Bash":
        cmd = ti.get("command") or ""
        if FRIC_FREE.match(cmd) and not CHAINS.search(cmd):
            return []
        return bash_texts(cmd)
    return []

def false_positive(name, before):
    if ENV_VAR.match(name) or JQ_PATH.match(name):
        return True
    if before != "/" and RECEIVER_ENV.match(name):
        return True
    return before == "(" and OBJECT_ACCESS.match(name) is not None

def secret_in(text):
    """Returns what looks like a secret in the text, or None."""
    text = " " + (text or "").replace("\\", "/")   # Windows paths: C:\proj\.env → C:/proj/.env
    m = COMMAND.search(text)
    if m:
        return m.group(1)
    for m in SECRET.finditer(text):
        if m.group(1) is None:
            return m.group(0).strip()
        if not false_positive(m.group(1), text[m.start(1) - 1]):
            return m.group(1)
    return None

# --- A report to a live agent: `hc send <agent> '<text>'` may NAME secret files --------------------------
# Only when the analysis above would deny (lazy: hc is asked only then), the WHOLE command is one hc send with ONE
# quoted literal (nothing for the sender's shell to run), the text cannot become a command or an attachment in the
# receiver's prompt (! or / at the start, @<secret>), and every terminal hc lists under that name is a live agent
# (a shell would run the text). Double quotes also exclude ! (bash history expansion); the caller must be known
# (HC_TERMINAL_ID) and every matching row needs an address of the usual shape. Anything else, or hc failing, slow
# or odd: no exemption, deny as before.
HC_REPORT = re.compile(
    r"""[ \t]*hc[ \t]+send(?:[ \t]+(?:--if[ \t]+(?:idle|working)|--wait|--json|--timeout[ \t]+\d+(?:\.\d+)?))*"""
    r"""[ \t]+([A-Za-z0-9][\w.-]*(?:/[A-Za-z0-9][\w.-]*)?)"""
    r"""[ \t]+(?:'([^'\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]*)'|"([^"$!`\\\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]*)")[ \t]*""", re.ASCII)
ADDRESS = re.compile(r"[A-Za-z0-9][\w.-]*(?:/[A-Za-z0-9][\w.-]*)?", re.ASCII)   # a terminal's address in hc ls
HC_TIMEOUT = 4          # seconds for `hc ls --json` (0.65-1.5 s on native Windows); inside the 7 s deadline
HC_REPORT_MAX = 256 * 1024

def hc_terminals():
    """The terminals of `hc ls --json`, or None (no hc, no server, slow, odd output). Tests patch this attribute."""
    try:
        r = subprocess.run(["hc", "ls", "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=HC_TIMEOUT, stdin=subprocess.DEVNULL)
        d = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    t = d.get("terminals") if isinstance(d, dict) else None
    return t if isinstance(t, list) else None

CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]")
_TERMINALS = []   # memo of one hook run: [result of hc_terminals()] once asked

def terminals():
    """hc_terminals(), asked at most once per hook run (the old hc send path and the exemption for reports share it)."""
    if not _TERMINALS:
        _TERMINALS.append(hc_terminals())
    return _TERMINALS[0]

def attaches_secret(text):
    """Does an @<word> in the text name a secret (@.env attaches the file in the receiver's prompt)?"""
    return any(secret_in(" " + w) for w in re.findall(r"@(\S+)", text))

def live_agent(target):
    """Is target, per hc ls, only live agents other than the caller? hc failing: False."""
    if not ADDRESS.fullmatch(target or ""):
        return False
    own = os.environ.get("HC_TERMINAL_ID")
    if not own:   # the caller cannot be ruled out
        return False
    terms = terminals()
    if not terms:
        return False
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out
    from hc_common import live_agent as live
    found = [x for x in terms if isinstance(x, dict) and target in (x.get("address"), x.get("name"))]
    return bool(found) and all(isinstance(x.get("address"), str) and ADDRESS.fullmatch(x["address"])
                               and x["address"] != own and live(x)
                               for x in found)

def report_to_agent(cmd):
    """Is the Bash command `hc send [opts] <live agent> '<literal>'`, as described above?"""
    m = HC_REPORT.fullmatch(cmd) if isinstance(cmd, str) and len(cmd) <= HC_REPORT_MAX else None
    if not m:
        return False
    target, text = m.group(1), m.group(2) if m.group(2) is not None else m.group(3)
    if text.lstrip().startswith(("!", "/")):   # shell mode or a slash command in the receiver's prompt
        return False
    if attaches_secret(text):   # @.env attaches the file for the receiver
        return False
    return live_agent(target)

def case_from_line(line):
    """Line of a cases file → (tool, tool_input). 'Read /path', 'Grep /path', 'Glob pattern',
    'Bash command' or, with no tool, the Bash command as is."""
    tool, _, rest = line.partition(" ")
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        return tool, {"file_path": rest}
    if tool == "Grep":
        return tool, {"pattern": "x", "path": rest}
    if tool == "Glob":
        return tool, {"pattern": rest}
    return "Bash", {"command": rest if tool == "Bash" else line}

def run_cases(path):
    """Test mode: --test cases.txt, one case per line (# comments); prints allowed or blocked.
    It exists because testing the guard with Bash commands clashes with the guard itself: the cases are
    written to the file with the edit tool. Each case is a single line (no newlines)."""
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            tool, ti = case_from_line(line)
            hit = next((c for c in map(secret_in, paths(tool, ti)) if c), None)
            print(f"blocked ({hit}): {line}" if hit else f"allowed: {line}")
    return 0

def deny_reason(hit, tool):
    """What hit and the way out, for the agent. The excerpt is bounded; if writing it fails, a fixed text."""
    try:
        hit = str(hit) if len(str(hit)) <= 80 else str(hit)[:77] + "..."
    except Exception:
        hit = "a secret-like name"
    out = (f"my-herdr: '{hit}' looks like a secret (a credentials file or a command that prints them). Agents do not "
           "read, search, edit or print secrets (.env, keys, ~/.ssh, gh auth token…). If a value is needed, ask the "
           "user or use a template (.env.example).")
    if tool == "Bash":
        out += (" If it is only text (a script that edits docs or tests, a report, a note): write it with the Write "
                "tool and run or pass that file (python3 f.py, gh … --body-file f, git commit -F f; for hc send, send "
                "the file's path). Test decoys with secret-like names: create them from inside the test program, not "
                "by hand in Bash.")
    return out


def beyond_names(cmd, cwd):
    """(reason, rule) when the command reads a secret it does not name, or asks another console for credentials."""
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import search_reads   # only when no name was found; a failure here is the caller's "ask"
    if re.search(r"(?i)auth|credential|printenv", re.sub(r"[\^`'\"\\]", "", cmd)):
        hit = search_reads.credentials(cmd)
        if hit:
            return deny_reason(hit, "Bash"), "secret"
    hit = search_reads.found(cmd, cwd, secret_in)
    if hit is search_reads.TOO_BIG:
        return ("my-herdr: the folder of this search is too big to check for secret files. Limit it to code "
                "(grep -rn --include='*.py' PATTERN FOLDER, rg -g '*.py' PATTERN FOLDER) or search a smaller folder.",
                "search-too-big")
    if hit:
        return (f"my-herdr: this search would print lines of '{os.path.basename(hit)[:80]}', which looks like a secret. Use "
                "git grep -n PATTERN -- FOLDER (only files added to git), or limit it: grep -rn --include='*.py' PATTERN "
                "FOLDER, rg -g '*.py' PATTERN FOLDER.", "search-reads-secret")
    return None


def emit(decision, reason, rule):
    """Prints one decision; under deadline.supervise() with its fixed rule id for the decision log."""
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                  "permissionDecisionReason": reason}}
    if getattr(sys, "my_herdr_supervised", False) is True:
        out["myRule"] = rule
    print(json.dumps(out))


def main():
    if len(sys.argv) > 1:
        if sys.argv[1] == "--test" and len(sys.argv) == 3:
            return run_cases(sys.argv[2])
        print("usage: secrets_guard.py [--test cases.txt]  (no arguments: PreToolUse hook on stdin)", file=sys.stderr)
        return 2
    try:
        ev = json.load(sys.stdin)
        if not isinstance(ev, dict):
            raise ValueError("not a JSON object")
    except ValueError:   # unreadable input: never let it through silently
        emit("ask", "my-herdr secrets guard: could not read the tool call; please confirm this yourself.", "bad-input")
        return 0
    tool, ti = ev.get("tool_name") or "", ev.get("tool_input") or {}
    _TERMINALS.clear()
    try:
        hits = [h for h in map(secret_in, paths(tool, ti)) if h]
    except Exception:   # a failure must not let it through (exit 1 is a non-blocking error): ask
        emit("ask", "my-herdr secrets guard: internal error; please confirm this yourself.", "internal")
        return 0
    if hits and tool == "Bash":
        try:
            if report_to_agent(ti.get("command")):
                return 0
        except Exception:   # the exemption failing is no exemption: deny as before
            pass
    for hit in hits[:1]:
        if hit:
            emit("deny", deny_reason(hit, tool), "secret")
            return 0
    if tool == "Bash" and isinstance(ti.get("command"), str):
        try:
            hit = beyond_names(ti["command"], ev.get("cwd") if isinstance(ev.get("cwd"), str) else None)
        except Exception:
            emit("ask", "my-herdr secrets guard: internal error; please confirm this yourself.", "internal")
            return 0
        if hit:
            emit("deny", *hit)
    return 0

def run():   # the hook, in the child process deadline.supervise() starts (or directly, with arguments)
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:   # any failure (odd input, old Python, a bug): ask, never let it through silently
        emit("ask", "my-herdr secrets guard: internal error; please confirm this yourself.", "internal")
        sys.exit(0)


if __name__ == "__main__":   # with arguments (--test cases.txt)
    run()
