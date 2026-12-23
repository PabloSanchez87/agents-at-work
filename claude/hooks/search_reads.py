"""What a recursive search run from Bash would read: a secret file it does not name, for secrets_guard.py.

`grep -rn KEY .` prints the lines of a .env without naming it. For grep -r, rg, git grep --untracked|--no-index and
findstr /s, found() walks the folders of the search looking only at NAMES (no file is opened) and returns the first one
that looks like a secret and that the search would read, or that the walk ran out of budget.
Not read at all: searches that print only names or counts, that read a pipe, or that are limited to code files.

A seat belt, not a wall. Left out on purpose:
find -exec, xargs, cat *, grep without -r, other search programs, folders known only at run time ("$DIR"), searches
inside WSL started from Windows, .git, node_modules and .venv unless they are the folder asked for, and a secret name with
a code extension.
Also here: credentials asked for through cmd, PowerShell or WSL (`cmd //c gh auth token`), or with the program's path."""
import errno, itertools, os, re, stat, subprocess, time

import publish_gate as pg

MAX_ENTRIES = 20000
MAX_SECONDS = 1.0
MAX_CANDIDATES = 200
SKIP = {".git", "node_modules", ".venv"}
SECRET_DIRS = {".ssh", ".aws", ".gnupg", ".kube"}
TEMPLATE = re.compile(r"(?i)\.(?:example|sample|template|dist)$")
# Closed on purpose: no json, yml, yaml, toml, txt nor tf, whose names may be a secret's.
CODE = {"py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "md", "mdx", "rst", "sh", "ps1", "html", "css", "scss", "rs",
        "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cc", "cs", "rb", "php", "lua", "sql", "vue", "svelte"}
TYPES = {"json": ["*.json", "*.sarif"], "yaml": ["*.yaml", "*.yml"], "toml": ["*.toml"], "txt": ["*.txt"], "xml": ["*.xml"]}
CODE_TYPES = {"py", "python", "js", "ts", "typescript", "rust", "go", "java", "md", "markdown", "css", "html", "c", "cpp",
              "kotlin", "swift", "ruby", "php", "lua", "sql", "vue", "svelte", "csharp"}
GREPS = {"grep", "egrep", "fgrep"}
PROGRAMS = GREPS | {"rg", "findstr"}
ELSEWHERE = {"ssh", "docker", "podman", "kubectl"}      # they run the rest of their words on another system
NAMES_THEM = {"find", "which", "where", "whereis", "type", "command", "man", "apt", "apt-get", "brew", "winget", "choco",
              "scoop", "npm", "pip", "cargo"}                # `find . -name rg`, `which rg grep`: not a search
LAUNCHED = PROGRAMS | pg.SHELLS | pg.CONSOLES | {"eval", "hc", "git", "gh"}
WORTH_A_LOOK = re.compile(r"(?i)(?:grep|rg|findstr)\b")       # also glued: `cmd /cgrep …`
CREDENTIALS = re.compile(r"(?i)\bgh(?:\.exe)?\s+auth\s+(?:token\b|status\b[^;&|\n]*(?:--show-token|\s-[a-z]*t\b))"
                         r"|\bgit(?:\.exe)?\s+(?:-C\s+\S+\s+|-c\s+\S+\s+)*credential"
                         r"|\bprintenv\s+\w*(?:TOKEN|SECRET|PASS|KEY)")
TOO_BIG = object()
# Missing, closed, not a folder, or a name this system cannot have: the search reads nothing there either.
NOT_READABLE = {errno.ENOENT, errno.EACCES, errno.EPERM, errno.ENOTDIR, errno.EINVAL, errno.ENAMETOOLONG, errno.ELOOP}


# ---------- the commands of a Bash line ----------

def commands(cmd, cwd, depth=0):
    """(words, folder or None if unknown, what feeds it: "pipe", "xargs" or None) of each simple command, also those that a shell, another
    console or a substitution runs. Texts (echo, a commit message, a quoted heredoc) are not commands."""
    for text in pg.readings(pg.without_text_heredocs(cmd)):
        toks = pg.words(text, hide_quoted=True)     # a ")" inside quotes closes nothing
        if toks is None:
            continue
        here = last = cwd
        outer, pushed, seen, piped = [], [], [], None
        for w, sep in split(toks):
            fed = piped
            piped = "pipe" if re.search(r"(?:^|[^|])\|&?\(*$", sep) else fed if not w and set(sep) == {"("} else None
            w = pg.strip_wrappers(w)
            while w and w[0] in pg.KEYWORDS + ("builtin",):
                w = pg.strip_wrappers(w[1:])
            b = pg.base(w[0]) if w else ""
            if b in ("cd", "pushd", "popd"):
                to = [x for x in pg.without_redirections(w)[1:] if x == "-" or not x.startswith("-")]
                if b == "popd":
                    here, last = pushed.pop() if pushed else None, here
                elif to == ["-"] or b == "pushd" and not to:
                    here, last = last, here
                else:
                    if b == "pushd":
                        pushed.append(here)
                    here, last = folder(to[0] if to else "~", here), here
                seen.append(here)
            elif w and b not in ELSEWHERE:
                seen = seen or [cwd]        # a command before any cd
                for i, tail in enumerate([w] if b in NAMES_THEM else pg.command_starts(w, LAUNCHED)):
                    tail = pg.without_redirections(tail)
                    if not tail:        # only redirections: `{ …; } 2>/dev/null`
                        continue
                    yield tail, here, "xargs" if i and b == "xargs" else fed
                    if depth < pg.MAX_DEPTH:
                        yield from inside(tail, here, depth)
                    if pg.base(tail[0]) == "wsl" or on_machine(tail):
                        break       # the rest of the words run on another system
            for c in sep:       # ( ) is a shell of its own: its cd ends with it
                if c == "(":
                    outer.append((here, last, list(pushed)))
                elif c == ")" and outer:
                    here, last, pushed = outer.pop()
        if depth < pg.MAX_DEPTH:
            for code in pg.substitutions(text):     # inside quotes: which cd came before it is not known
                for one in dict.fromkeys(seen or [cwd]):
                    yield from commands(code, one, depth + 1)


def split(toks):
    """(words, signs that follow) of each simple command; a leading sign goes with no words."""
    cur = []
    for t in toks:
        if t and set(t) <= pg.SEPARATORS:
            yield cur, t
            cur = []
        else:
            cur.append(t.translate(pg.SHOWN))
    yield cur, ""


def on_machine(w):
    return pg.base(w[0]) == "hc" and any(x == "--on" or x.startswith("--on=") for x in w)


def inside(w, here, depth):
    """The commands of the line that w gives a shell or another console."""
    b, there = pg.base(w[0]), here
    if b in pg.CONSOLES:
        how, code = pg.console_code(w) or (None, "")
        codes = [code.replace("\\", "/")] if how in ("read", "moved", "words") and b != "wsl" else []
        if how == "moved":
            to = next((w[i + 1] for i, x in enumerate(w[:-1]) if re.fullmatch(r"(?i)(?:--?|//?)(?:wd|wo[a-z]*)", x)), None)
            there = folder(to, here) if to else None
    elif on_machine(w):
        codes = []
    else:
        codes = pg.shell_code(w)
        there = pg.hc_cwd(w, here) if b == "hc" else here
    for code in codes:
        yield from commands(code, there, depth + 1)


def credentials(cmd):
    """The words with which the command, or the line it gives another console, would print credentials, or None."""
    for w, _, _ in commands(cmd, None):
        if pg.base(w[0]) in ("gh", "git"):      # "/c/Program Files/GitHub CLI/gh.exe" auth token
            m = CREDENTIALS.match(" ".join([pg.base(w[0])] + w[1:]))
            if m:
                return m.group(0)
        if pg.base(w[0]) in pg.CONSOLES:
            text = (pg.console_code(w) or (None, ""))[1]
            for view in pg.console_views(text):
                m = CREDENTIALS.search(view)
                if m:
                    return m.group(0)
    return None


# ---------- one search ----------

class Search:
    def __init__(self, tool):
        self.tool, self.roots, self.only, self.code_types = tool, [], [], False
        self.hidden = self.ignored = True       # does it read hidden files, and those git ignores?
        self.no_dirs, self.no_files = [], []    # names it is told to leave out
        self.rules = []                         # grep's --include (True) and --exclude (False), in order
        self.rescues = None                     # rg -g, -t: hidden files are read, hidden folders only if it matches one of these
        self.links = False                      # does it follow the links it finds?
        self.harmless = False                   # prints names or counts
        self.implicit = False                   # no folder given: the current one


def options(args, short_values, long_values):
    """(option, value or None) and (None, word) of each argument, getopt style: -rnA3, -e x, --include=x, --."""
    i = 0
    while i < len(args):
        x = args[i]
        i += 1
        if x == "--":
            for y in args[i:]:
                yield None, y
            return
        if x.startswith("--"):
            name, eq, value = x.partition("=")
            if not eq and name in long_values and i < len(args):
                value = args[i]
                i += 1
            yield name, value
        elif x.startswith("-") and len(x) > 1:
            j = 1
            while j < len(x):
                c = x[j]
                j += 1
                if c in short_values:
                    value = x[j:]
                    if not value and i < len(args):
                        value = args[i]
                        i += 1
                    yield "-" + c, value
                    break
                yield "-" + c, None
        else:
            yield None, x


NAMES_ONLY = {"-l", "-c", "-q", "--files-with-matches", "--files-without-match", "--count", "--count-matches", "--quiet",
              "--silent", "--name-only", "--files", "--type-list", "--help", "--version", "-V"}
GREP_LONG = {"--include", "--exclude", "--exclude-dir", "--exclude-from", "--regexp", "--file", "--max-count", "--context",
             "--after-context", "--before-context", "--label", "--binary-files", "--directories", "--devices"}
RG_LONG = {"--glob", "--iglob", "--type", "--type-not", "--regexp", "--file", "--max-count", "--context", "--after-context",
           "--before-context", "--max-depth", "--replace", "--encoding", "--sort", "--sortr", "--threads", "--max-columns",
           "--max-filesize", "--ignore-file", "--pre", "--pre-glob", "--path-separator", "--color", "--colors", "--engine",
           "--type-add", "--type-clear", "--context-separator", "--field-context-separator", "--field-match-separator",
           "--hostname-bin", "--hyperlink-format", "--dfa-size-limit", "--regex-size-limit", "--generate"}


def parse(w, fed):
    """The Search that the command w makes, or None: not one of ours, or one that prints no lines of files we can tell."""
    b, s = pg.base(w[0]), None
    while any(x in ("<", "<<", "<<<") for x in w):
        i = next(i for i, x in enumerate(w) if x in ("<", "<<", "<<<"))
        if w[i + 1:i + 2] != ["/dev/null"]:     # rg reads its input then
            fed = fed or "pipe"
        w = w[:i] + w[i + 2:]
    if b in GREPS:
        s = parse_grep(w[1:])
    elif b == "rg":
        s = parse_rg(w[1:])
    elif b == "findstr":
        s = parse_findstr(w[1:])
    elif b == "git":
        sub, args, _ = pg.git_sub(w)
        s = parse_grep(args, git=True) if sub == "grep" else None
    # grep -r and git grep read the folder even when a pipe feeds them; rg reads the pipe. xargs gives the files.
    if s is None or s.harmless or s.implicit and (fed == "xargs" or fed == "pipe" and b == "rg"):
        return None
    return s


def roots_of(s, words, pattern):
    s.roots = words if pattern else words[1:]
    s.implicit = not s.roots
    s.harmless = s.harmless or not pattern and not words        # no pattern: an error
    s.roots = s.roots or ["."]


def parse_grep(args, git=False):
    s, words, pattern = Search("git" if git else "grep"), [], False
    recursive = untracked = rules_off = False
    for o, v in options(args, "efABCmdD", GREP_LONG):
        if o is None:
            words.append(v)
        elif o in NAMES_ONLY or o == "-L":
            s.harmless = True
        elif o in ("-e", "-f", "--regexp", "--file"):
            pattern = True
        elif o == "--include":
            s.only.append(v)
            s.rules.append((True, v))
        elif o == "--exclude":
            s.rules += [(False, x) for x in alternatives(v)]      # Bash opens the braces of --exclude={a,b}
        elif o == "--exclude-dir":
            s.no_dirs += [x.rstrip("/") for x in alternatives(v)]
        elif o in ("-r", "--recursive") or o in ("-d", "--directories") and v == "recurse":
            recursive = True
        elif o in ("-R", "--dereference-recursive"):
            recursive = s.links = True
        elif o == "--untracked":
            untracked = True
        elif o == "--no-index":
            untracked = rules_off = True
        elif o == "--no-exclude-standard":
            rules_off = True
    if git:
        s.links, s.ignored = True, rules_off
    roots_of(s, words, pattern)
    if s.rules and not s.rules[0][0]:
        s.only = []         # an --exclude comes first: what matches no rule is read
    if git:     # `:!*.min.js` takes files away from the rest, or from the whole folder; `:/`, `:(glob)…`: the folder
        s.roots = [re.sub(r"^:\((?:glob|icase|literal|,)+\)", "", r) for r in s.roots]
        s.roots = list(dict.fromkeys("." if r.startswith(":") else r for r in s.roots if not re.match(r":[!^]|:\([^)]*exclude", r))) or ["."]
    return s if (untracked if git else recursive) else None


def parse_rg(args):
    s, words, pattern, u = Search("rg"), [], False, 0
    s.hidden = s.ignored = False
    types, globs = [], []
    for o, v in options(args, "ABCefgjmMtTdEr", RG_LONG):
        if o is None:
            words.append(v)
        elif o in NAMES_ONLY:
            s.harmless = True
        elif o in ("-e", "-f", "--regexp", "--file"):
            pattern = True
        elif o in ("-g", "--glob", "--iglob"):
            if not v.startswith("!"):
                globs.append(v)
                s.no_dirs, s.no_files = [], []      # the last glob that matches wins
            else:
                name = re.sub(r"^\*\*/|/(?:\*\*)?$", "", v[1:])
                if o != "--iglob" and not re.search(r"[/{\\]", name):
                    s.no_dirs.append(name)
                    if not v.endswith(("/", "/**")):
                        s.no_files.append(name)
        elif o in ("-t", "--type"):
            types.append(v)
        elif o in ("--hidden", "-."):
            s.hidden = True
        elif o in ("-u", "--unrestricted"):
            u += 1
        elif o.startswith("--no-ignore") and o != "--no-ignore-messages":
            s.ignored = True
        elif o in ("-L", "--follow"):
            s.links = True
    roots_of(s, words, pattern)
    s.ignored, s.hidden = s.ignored or u > 0, s.hidden or u > 1
    s.only = globs
    if types and all(t in CODE_TYPES for t in types) and not globs:
        s.code_types = True
    elif types:         # a file of the type is read though it is hidden
        s.rescues = []
        if not globs and all(t in CODE_TYPES or t in TYPES for t in types):
            s.only = [g for t in types for g in TYPES.get(t, [])]
    if globs:       # a glob that asks for a file wins over hidden and ignored, not for the folders above it
        s.rescues = globs
        if any(g in ("*", "**", "**/*") for g in globs):
            s.hidden = s.ignored = True
    return s


def parse_findstr(args):
    s, words, pattern, deep = Search("findstr"), [], False, False
    s.links = True
    for x in args:
        m = re.fullmatch(r"(?s)(?://?|-)([A-Za-z]+)(:.*)?", x)
        if not m:
            words.append(x)
        elif m.group(2):
            pattern = pattern or m.group(1).lower() in ("c", "g")
        else:
            flags = m.group(1).lower()
            deep = deep or "s" in flags
            s.harmless = s.harmless or "m" in flags
    s.roots = words if pattern else words[1:]
    return s if deep and s.roots else None      # with no file it reads its input


def alternatives(p):
    """*.{ts,tsx} as *.ts and *.tsx; every pair of braces, up to 200 results (braces left in a result: not opened)."""
    out = [p]
    while len(out) < 200:
        i = next((i for i, x in enumerate(out) if re.search(r"\{[^{}]*\}", x)), None)
        if i is None:
            break
        a, b, c = re.fullmatch(r"(?s)(.*?)\{([^{}]*)\}(.*)", out[i]).groups()
        out[i:i + 1] = [a + x + c for x in b.split(",")]
    return out


def is_code(p):
    """Can the pattern only match files with a code extension?"""
    return all("." in x and x.rsplit(".", 1)[1].lower() in CODE for x in alternatives(p))


def by_rules(name, rules):
    """grep's --include and --exclude: the last one that matches wins; with none, what the first one is not."""
    for include, p in reversed(rules):
        if matches(name, [p]) if include else pg.shell_match(name, p, sure=True):
            return include
    return not rules or not rules[0][0]


def without_stars(p):
    """p, and p with each /**/ as / (it stands for no folder too)."""
    first, *rest = p.split("/**/")
    out = [first]
    for part in rest[:6]:
        out = [a + sign + part for a in out for sign in ("/**/", "/")]
    return out


def named(name, patterns):
    return any(pg.shell_match(name, p, sure=True) for p in patterns)


def matches(path, patterns):
    """Does the file (its path from the root, with /) match one of them? None or empty: there is no filter."""
    if not patterns:
        return True
    name = path.rsplit("/", 1)[-1]
    for p in (x for one in patterns for x in alternatives(one)):
        if p in ("*.*", "*") or "{" in p or pg.shell_match(name, p.rsplit("/", 1)[-1]) and (
                "/" not in p or any(pg.shell_match(path, "*" + x.lstrip("/*")) for x in without_stars(p))):
            return True
    return False


# ---------- the folders ----------

def folder(x, cwd):
    """The path x means for a command run in cwd, or None if only the shell knows it."""
    if cwd:
        x = re.sub(r"^\$(?:PWD\b|\{PWD\})", lambda m: cwd, x)
    x = re.sub(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)", lambda m: os.path.expanduser("~"), x)
    if "$" in x or "`" in x or x.startswith("~"):
        return None
    if os.name == "nt":
        m = re.match(r"/([A-Za-z])(/.*)?$", x)
        x = f"{m.group(1)}:{m.group(2) or '/'}" if m else x
    if os.path.isabs(x) or re.match(r"[A-Za-z]:", x):
        return os.path.normpath(x)
    return os.path.normpath(os.path.join(cwd, x)) if cwd else None


def is_link(e):
    try:
        st = e.stat(follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == 0xA0000003      # a junction


class Walk:
    def __init__(self, looks_secret):
        self.looks_secret, self.entries, self.start = looks_secret, 0, time.monotonic()
        self.git_seconds = 3.0          # for every question to git together

    def spent(self):
        return self.entries > MAX_ENTRIES or time.monotonic() - self.start > MAX_SECONDS

    def list(self, path):
        """The entries of a folder. One that is missing or closed to us is so for the search too; any other failure is
        raised (the guard asks)."""
        if self.spent():
            return
        try:
            with os.scandir(path) as it:
                for e in it:
                    self.entries += 1
                    if self.spent():
                        return
                    yield e
        except OSError as e:
            if e.errno not in NOT_READABLE:
                raise

    def secret_file(self, path):
        """Is the file, or the one it links to, a secret by its name?"""
        real = os.path.realpath(path)
        return any(self.secret(os.path.dirname(p), os.path.basename(p)) for p in {path, real})

    def secret(self, parent, name):
        return not TEMPLATE.search(name) and self.looks_secret(os.path.basename(parent) + "/" + name)

    def expand(self, path):
        """The paths a wildcard stands for, as the shell gives them: hidden names only if asked for."""
        head, tail = re.match(r"([^*?\[{]*[/\\])?(.*)", path, re.S).groups()
        parts, found = re.split(r"[/\\]+", tail), [head or "."]
        for p in filter(None, parts):
            found = [os.path.join(d, e.name) for d in found for e in self.list(d)
                     if (not e.name.startswith(".") or p.startswith(".")) and
                     any(pg.shell_match(e.name, x, fold=os.name == "nt") for x in alternatives(p))]
        return found

    def under(self, root, s, only):
        """The secret names the search s reads under root, as paths from root with /."""
        todo, seen = [(root, "", os.path.basename(root) in SECRET_DIRS)], {os.path.realpath(root)}
        while todo and not self.spent():
            path, rel, private = todo.pop()
            for e in self.list(path):
                hidden = not s.hidden and e.name.startswith(".")
                if hidden and s.rescues is None:
                    continue
                link = is_link(e)
                if link and not s.links:
                    continue
                try:
                    is_dir = e.is_dir()
                except OSError:
                    continue
                if is_dir:
                    if hidden and not (s.rescues and matches(rel + e.name, s.rescues)):
                        continue
                    if e.name in SKIP or named(e.name, s.no_dirs):
                        continue
                    if s.links:
                        real = os.path.realpath(e.path)
                        if real in seen:
                            continue
                        seen.add(real)
                    todo.append((e.path, rel + e.name + "/", private or e.name in SECRET_DIRS))
                elif (private or (self.secret_file(e.path) if link else self.secret(path, e.name))) and matches(rel + e.name, only) \
                        and not named(e.name, s.no_files) and by_rules(e.name, s.rules):
                    yield rel + e.name


def ignores(root, names, walk):
    """Those of names (under root) that git ignores there; none when root itself is ignored or git cannot tell: a
    folder asked for by name is searched whatever git says of it."""
    def ask(where, paths):
        start = time.monotonic()
        if walk.git_seconds <= 0:
            return None
        try:
            r = subprocess.run(["git", "-C", where, "check-ignore", "-z", "--stdin"], input=b"\0".join(map(os.fsencode, paths)),
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=walk.git_seconds)
        except (OSError, subprocess.SubprocessError):
            return None
        finally:
            walk.git_seconds -= time.monotonic() - start
            walk.start += time.monotonic() - start      # not time of the walk
        return {os.fsdecode(x) for x in r.stdout.split(b"\0") if x} if r.returncode == 0 else set()     # or no repository
    found = ask(root, names)
    above = ask(os.path.dirname(root), [os.path.basename(root)]) if found else None
    return found if above == set() else set()       # None: git gave no answer, so the names count


def reads(s, cwd, walk):
    """The first secret the search reads, TOO_BIG or None."""
    code = s.code_types or s.only and all(map(is_code, s.only))
    if code and not (s.tool == "rg" and any(re.search(r"[*?\[{]", r) for r in s.roots)):
        return None
    for root in s.roots:
        only, roots = s.only, []
        if s.tool == "findstr" or s.tool == "git" and re.search(r"[*?\[]", root):      # a mask, not a folder
            head, mask = os.path.split(root.replace("\\", "/"))
            if is_code(mask):
                continue
            if s.tool == "git" and re.search(r"[*?\[]", head):
                head = re.split(r"[^/]*[*?\[]", head)[0]
            only, root = [mask], head or "."
        path = folder(root, cwd)
        if path is None:
            continue
        if re.search(r"[*?\[{]", root):
            roots = walk.expand(path)
            for p in roots:
                # asked for by its name: hidden and ignored do not matter, nor do rg's filters
                if os.path.isfile(p) and walk.secret_file(p) and (s.tool == "rg" or matches(os.path.basename(p), only)):
                    return os.path.basename(p)
        else:
            roots = [path]
        for r in () if code else roots:
            if not os.path.isdir(r):
                if os.path.islink(r) and walk.secret_file(r):
                    return os.path.basename(r)
                continue
            names = []
            for n in walk.under(r, s, only):
                if s.ignored:
                    return n
                names.append(n)
                if len(names) >= MAX_CANDIDATES:
                    break
            if names:
                if s.rescues:       # the file is asked for: only an ignored folder above it keeps rg away
                    above = {n: os.path.dirname(n) for n in names}
                    asked = [d for d in dict.fromkeys(above.values()) if d]
                    out = ignores(r, asked, walk) if asked else set()
                    left = {n for n, d in above.items() if d not in out or matches(d, s.rescues)}
                else:
                    left = set(names) - ignores(r, names, walk)
                if left:
                    return min(left)
                if len(names) >= MAX_CANDIDATES:
                    return TOO_BIG      # the rest were not looked at
        if walk.spent():
            return TOO_BIG
    return None


def found(cmd, cwd, looks_secret):
    """What the searches of the Bash command would read: a secret's name, TOO_BIG or None. looks_secret: the guard's own
    rule for a path."""
    if not WORTH_A_LOOK.search(cmd):
        return None
    walk, big = Walk(looks_secret), None
    # quoted, the braces of --exclude-dir='{a,b}' are not opened: they leave nothing out
    cmd = re.sub(r"--exclude(?:-dir)?(?:=|\s+)(['\"])[^'\"]*\1|(['\"])--exclude(?:-dir)?=[^'\"]*\2", lambda m: m.group(0).replace("{", "\x01"), cmd)
    odd, looked = pg.quoted_brackets(cmd), set()
    first = ((True, *x) for x in commands(cmd, cwd))        # one by one: a hit ends it
    second = ((False, *x) for x in commands(odd, cwd)) if odd != cmd else ()
    for new, w, here, fed in itertools.chain(first, second):
        s = parse(w, fed)
        if s is None or here is None and not any(os.path.isabs(r) or r[:1] in "~$" for r in s.roots):
            continue
        if pg.base(w[0]) == "git":
            dir_c = pg.git_sub(w)[2]
            here = folder(dir_c, here) if dir_c else here
        search = here, repr(vars(s))
        if not new and search in looked:
            continue
        looked.add(search)
        hit = reads(s, here, walk)
        if hit is TOO_BIG:
            big = hit
        elif hit:
            return hit
    return big
