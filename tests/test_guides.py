"""The guides for a stranger: docs/guide/, and the README.md and CLAUDE.md that go out (in the private repo, the ones in place of ours).

- No link and no path of theirs, of an installed text or of a message leads to something that is not there or does not go out.
- Every command in them exists, with its subcommand and flags: ours against the help they print, herdr's against reference/,
  and the ones of other programs against OTHER_PROGRAMS, where a new one is written after looking at its own help.
- The page of each module names what scripts/modules.tsv says it installs, and no command of a module it does not need."""
import json, os, re, shlex, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import ast
import modules
import preferences
from _home import home_env
from _marks import slow
from _platform import SH
try:
    import public_tree
except ImportError:     # the public edition: what is there went out
    public_tree = None

# Links and paths that lead nowhere yet: {path: who writes it}.
LATER = {}
# (file, path): a message that names a document that no longer goes out. Its line leaves with the change that has the file.
TO_CHANGE = {}
# The address of the public repository, written the same everywhere.
ADDRESS = "https://github.com/PabloSanchez87/agents-at-work"
WITH_ADDRESS = {"README.md", "docs/guide/install-linux.md", "docs/guide/install-windows.md", "docs/guide/quick-start.es.md"}


def real(path):
    """Where the text that goes out as path is: ours, or the one in its place."""
    instead = os.path.join(REPO, "publish", "files", *path.split("/"))
    return instead if os.path.isfile(instead) else os.path.join(REPO, *path.split("/"))


def read(path):
    with open(real(path), encoding="utf-8") as f:
        return f.read()


def listed():
    if public_tree is None:
        return None
    with open(os.path.join(REPO, "publish", "allow.txt"), encoding="utf-8") as f:
        return public_tree.read_lines(f.read())


ALLOWED = listed()
ALLOW = public_tree.matcher(ALLOWED) if public_tree else None


def goes_out(path):
    """Whether a file, or a folder with something in it, is there for a stranger."""
    path = path.rstrip("/")
    if os.path.isdir(real(path)):
        return ALLOWED is None or bool(ALLOW.match(path + "/x")) or any(p.startswith(path + "/") for p in ALLOWED)
    return os.path.isfile(real(path)) and (ALLOW is None or bool(ALLOW.match(path)))


def under(folder, end):
    top = os.path.join(REPO, *folder.split("/"))
    return sorted(os.path.relpath(os.path.join(d, n), REPO).replace(os.sep, "/")
                  for d, _, names in os.walk(top) for n in names if n.endswith(end))


GUIDES = [*under("docs/guide", ".md"), "README.md", "CLAUDE.md", *(p for p in ("CONTRIBUTING.md", "SECURITY.md") if os.path.isfile(real(p)))]
INSTALLED = [*under("claude", ".md"), "docs/guard-limits.md"]
PROGRAMS = [p for p in (*under("scripts", ""), *under("claude", ".py"), *under("herdr/mods", ".js")) if goes_out(p) and "__pycache__" not in p]
FENCE = re.compile(r"^([ \t]*)```(\w*)\n(.*?)^\1```[ \t]*$", re.S | re.M)
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
PATH = re.compile(r"(?<![\w./~\\-])(?:\./)?((?:docs|scripts|claude|herdr|tests|reference|publish|LICENSES)/[\w./*<>-]*[\w*>/])")
DOC = re.compile(r"(?<![\w./~\\-])docs/[\w./-]*\w\.md")


def messages(place):
    """What a program may show: its texts, without the comments and docstrings that only who reads the code sees."""
    text = read(place)
    if place.endswith(".py"):
        tree = ast.parse(text)
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr)}
        return "\n".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs)
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("#", "//", "*", "/*")))


def prose(text):
    return FENCE.sub("", text)


def anchors(text):
    """The anchors GitHub gives to the headings."""
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+?)\s*$", prose(text), re.M)}


class Links(unittest.TestCase):
    maxDiff = None

    def leads(self, place, path, used):
        """What is wrong with a path named in place, or None."""
        fixed = re.split(r"[*<]", path)[0]
        path = path if fixed == path else fixed.rpartition("/")[0]
        if goes_out(path):
            return None
        for known, key in ((LATER, path), (TO_CHANGE, (place, path))):
            if key in known:
                used.add(key)
                return None
        return f"{place}: {path}"

    def test_links_and_paths_lead_somewhere(self):
        used, bad = set(), []
        for place in [*GUIDES, *INSTALLED]:
            text = read(place)
            for target in re.findall(r"\]\(([^)\s]+)\)", INLINE.sub("", prose(text))):
                if re.match(r"https?:", target):
                    continue
                file, _, anchor = target.partition("#")
                path = os.path.normpath(os.path.join(os.path.dirname(place), file)).replace(os.sep, "/") if file else place
                wrong = self.leads(place, path, used)
                if wrong is None and anchor and path not in LATER and anchor not in anchors(read(path)):
                    wrong = f"{place}: no heading for {target}"
                bad.append(wrong)
            bad += [self.leads(place, path, used) for path in PATH.findall(text)]
        for place in PROGRAMS:
            bad += [self.leads(place, path, used) for path in DOC.findall(messages(place))]
        self.assertEqual(sorted({b for b in bad if b}), [])
        self.assertEqual({*LATER, *TO_CHANGE} - used, set(), "it is there now, or nobody names it: take it out of the list")

    def test_the_address_of_the_repository_is_one(self):
        found = {}
        for place in GUIDES:
            for url in re.findall(r"https?://github\.com/[\w.-]+/agents-at-work[\w.-]*", read(place)):
                found.setdefault(url, set()).add(place)
        self.assertEqual(found, {ADDRESS: WITH_ADDRESS})


# What the guides use of the programs that are not ours nor herdr's: subcommands, flags and words. Add one after you look at
# the program's own help.
OTHER_PROGRAMS = {k: set(v.split()) for k, v in {
    "apt": "install -y git python3 gh poppler-utils micro iproute2 lsof libxkbcommon0 openssh-server",
    "cd": "", "echo": "laptop srv", "rm": "-f", "mv": "", "cp": "--remove-destination", "mkdir": "-p -m", "command": "-v fric my-name spawn-child herdr-window", "export": "",
    "claude": "--version", "codex": "login --device-auth", "curl": "-fsSL", "docker": "",
    "gh": "auth status login --hostname --git-protocol https --web token gist repo create delete",
    "git": "clone fetch log --oneline diff --stat HEAD origin pull switch --detach ORIG_HEAD main restore reference push --version describe --tags --abbrev credential",
    "loginctl": "enable-linger --", "lsof": "", "micro": "", "sh": "",
    "ssh": "desktop hc --version srv", "ssh-add": "", "ssh-agent": "-a", "ssh-copy-id": "-i desktop", "ssh-keygen": "-t ed25519 -f",
    "sshd": "-t", "sysctl": "--system", "systemctl": "restart ssh --user daemon-reload enable disable", "service": "ssh start",
    "wsl": "--update",
    # Windows. config is the one of its sudo.
    "config": "--enable normal", "iex": "", "irm": "", "netsh": "interface portproxy add delete v4tov4", "where.exe": "my-name my-unlink spawn-child", "winget": "install",
}.items()}
PREFIX = {"sudo", "nohup", "!"}
# Words with our prefix that are no command, mod or skill.
OUR_WORDS = {"my-herdr", "my-branch", "my-own-watch"}
# A block for a start-up file, not commands to type: only its syntax is looked at here.
START_UP = "binfmt_misc/WSLInterop"
ROWS = modules.load()
COMMANDS = {r.name: r.source for r in ROWS if r.kind == "command"}
REFERENCE = os.path.join(REPO, "reference")


def help_of(source):
    """(help text, the names it calls itself): the docstring of a Python program, the first comment of a sh one."""
    behind = "scripts/" + os.path.basename(source).removesuffix(".sh").replace("-", "_") + ".py"
    if source.endswith(".sh") and behind != source and os.path.exists(real(behind)):
        text, names = help_of(behind)
        return text, names | {os.path.basename(source)} | {n for n, s in COMMANDS.items() if s == source}
    text = read(source)
    if source.endswith(".py"):
        doc = ast.get_docstring(ast.parse(text)) or ""
    else:       # link.ps1 has a BOM where the others have their first line
        doc = "\n".join(re.sub(r"^# ?", "", line) for line in re.match(r"(?:#!.*\n|[^#])((?:#.*\n)*)", text)[1].splitlines())
    return doc, {os.path.basename(source)} | {n for n, s in COMMANDS.items() if s == source}


def usage(source):
    """(the help, [the words of each usage line])."""
    text, names = help_of(source)
    rx = re.compile(r"^\W*(?:python3 (?:-I )?)?(?:[\w./]*/)?(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")(?![\w-])(.*)", re.M)
    return text, [re.split(r" {2,}|\s#", " " + m.strip())[0].split() for m in rx.findall(text)]


def is_value(word):
    """An argument that nobody can check: a path, a number, an address, a text with spaces or something to fill in."""
    return word == "" or not re.fullmatch(r"-{1,2}[a-zA-Z][\w-]*(=.*)?|[A-Za-z][\w-]*", word, re.S)


def simple_commands(line):
    """The words of each command of a line, without what it reads or writes and the variables before it."""
    line = re.sub(r"<[a-zA-Z][^<>\n]*>", "@FILL@", line)
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.commenters, lex.wordchars = "", lex.wordchars + "@$%:,^!{}[]+\\"
    out, skip = [[]], False
    for word in lex:
        if set(word) <= set("&|;"):
            out.append([])
        elif set(word) <= set("<>&"):
            skip = True
            if out[-1] and out[-1][-1] in ("1", "2"):       # 2>&1
                out[-1].pop()
        elif skip:
            skip = False
        else:
            out[-1].append(word)
    for words in out:
        while words and (words[0] in PREFIX or re.match(r"[A-Z_]+=", words[0])):
            words.pop(0)
    return [w for w in out if w]


def from_windows(line):
    """A line of PowerShell, as it would be on Linux."""
    line = re.sub(r"^powershell -ExecutionPolicy Bypass -File ", "", line.strip().replace("\\", "/"))
    return re.sub(r"(^|\| )py -3(?![\w-])", r"\1python3", line)


def commands_of(text):
    """[(as it is written, its words)] of the blocks and of the inline code that is a command."""
    found = []
    for _, lang, body in FENCE.findall(text):
        if lang in ("sh", "powershell") and START_UP not in body or lang == "":
            for line in body.splitlines():
                if line.strip() and (lang or line.startswith("! ")):
                    found += [(line.strip(), w) for w in simple_commands(from_windows(line) if lang == "powershell" else line)]
    for code in INLINE.findall(prose(text)):
        if re.match(r"(?:py|powershell) -", code):
            code = from_windows(code)
        first = code.removeprefix("! ").split()[0] if code.split() else ""
        ours = re.match(r"(?:\./)?scripts/[\w.-]+$|(?:my|herdr)-[a-z-]+$|hc$|fric$|spawn-child$", first)
        if ours or first in OTHER_PROGRAMS or first in PREFIX or first == "python3":
            found += [(code, w) for w in simple_commands(code)]
    return found


def wrong(words):
    """What does not exist in a command, or None."""
    name, args = words[0], words[1:]
    if name == "python3":
        args = [a for a in args if a != "-I"]
        if args[:1] in ([], ["--version"]):
            return None
        name, args = args[0], args[1:]
    if name in OTHER_PROGRAMS:
        bad = [a for a in args if not is_value(a) and a.split("=")[0] not in OTHER_PROGRAMS[name]]
        return f"{name}: {bad} not in OTHER_PROGRAMS" if bad else None
    if name in ("herdr-app", "herdr-window") and args:
        return window_command(name, args)
    if name == "herdr-app":
        return None
    if name == "hc":
        return core_command(args)
    if name == "@FILL@" or re.fullmatch(r"[A-Z][a-z]+-[A-Z]\w+", name):      # to fill in, or PowerShell's own (Get-Command)
        return None
    source = COMMANDS.get(name) or re.sub(r"^(\./|(~|\$env:USERPROFILE)/\.cache/my-herdr/update/program/)", "", name)     # my-update's copy of itself
    if name in OUR_WORDS or name in {r.name for r in ROWS} and not args:
        return None
    if not source.startswith(("scripts/", "claude/hooks/", "tests/", "herdr/")) or not goes_out(source):
        return f"{name}: no such command"
    return ours(source, args) if args else None


def ours(source, args):
    text, lines = usage(source)
    for a in (a.split("=")[0] for a in args if a.startswith("--") and a != "--"):
        if not re.search(r"(?<![\w-])" + re.escape(a) + r"(?![\w-])", text):
            return f"{source}: no flag {a}"
    first = next((a for a in args if not a.startswith("-")), None)
    if first is None or is_value(first) or args[0].startswith("-"):
        return None
    starts = {w for line in lines for w in re.split(r"[\[\]|]", next((x for x in line if not x.startswith(("-", "[-"))), ""))}
    if first in starts or any(s.startswith("<") for s in starts):
        return None
    return f"{source}: no {first} (it has {sorted(starts - {''})})"


def core_command(args):
    """hc, against its own help (reference/herdr-core/help)."""
    if not args or args == ["--version"]:
        return None
    path = os.path.join(REFERENCE, "herdr-core", "help", args[0] + ".txt")
    if not os.path.isfile(path):
        return f"hc: no {args[0]}"
    with open(path, encoding="utf-8") as f:
        text = f.read()
    args = args[1:args.index("--")] if "--" in args else args[1:]
    subs = re.findall(r"^  ([a-z]+) ", text.partition("Commands:\n")[2].partition("\n\n")[0], re.M)
    if subs and args and args[0] not in subs:
        return f"hc: no {args[0]} (it has {subs})"
    bad = [a for a in args if a.startswith("-") and not re.search(r"(?<![\w-])" + re.escape(a.split("=")[0]) + r"(?![\w-])", text)]
    # What a subcommand of a subcommand takes is not in reference/: written here after looking at its --help.
    bad = [a for a in bad if (args[0], a) not in {("restart", "--fresh")}]
    return f"hc: {bad} not in its help" if bad else None


def window_command(name, args):
    """herdr-app and herdr-window, against the list of commands of the window (reference/herdr-app)."""
    with open(os.path.join(REFERENCE, "herdr-app", "skill.md"), encoding="utf-8") as f:
        known = set(re.findall(r"herdr-app (--?[\w-]+|[a-z]+)", f.read())) | {"--version"}
    if name == "herdr-window":
        known |= {"which"}
    if args[0] not in known:
        return f"{name}: no {args[0]}"
    if args[0] != "do" or is_value(args[1]) and "@FILL@" in args[1]:
        return None
    with open(os.path.join(REFERENCE, "herdr-app", "commands.txt"), encoding="utf-8") as f:
        text = f.read()
    app = {c["name"]: {"--" + a["name"] for a in c["args"]} for c in json.loads(text[text.index("["):text.rindex("]") + 1])}
    if args[1] not in app:
        return f"{name}: no command {args[1]}"
    bad = [a for a in args[2:] if a.startswith("--") and a not in app[args[1]]]
    return f"{name} do {args[1]}: no {bad}" if bad else None


class Commands(unittest.TestCase):
    maxDiff = None

    def test_every_command_exists(self):
        bad = {}
        for place in GUIDES:
            for shown, words in commands_of(read(place)):
                problem = wrong(words)
                if problem:
                    bad[f"{place}: {shown}"] = problem
        self.assertEqual(bad, {})

    def test_the_check_sees_what_it_looks_for(self):
        for line in ("my-nothing", "my-web stop 5173", "my-unlink --all", "spawn-child a . --text x --colour=red", "./scripts/none.sh",
                     "python3 scripts/preferences.py put module.codex on", "hc machine invite desk", "hc sing", "hc exec --in desk whoami",
                     from_windows("powershell -ExecutionPolicy Bypass -File scripts\\link.ps1 --all"), from_windows("py -3 -I scripts\\none.py"),
                     "herdr-app dance", "herdr-app do layout.none", "herdr-app do layout.clone --name a --to b", "git clone x --deep", "echo a && my-name --all"):
            with self.subTest(line):
                self.assertTrue([w for w in simple_commands(line) if wrong(w)])
        for line in ("! my-grant 2h", "my-web share 5173 2h", "my-name api", "hc send desktop/<terminal> \"a; b\"", "A=1 sudo sshd -t",
                     "my-env save API_TOKEN -- <command>", "herdr-app do tab.new --mod hello", "nohup herdr-app > ~/x.log 2>&1 &"):
            with self.subTest(line):
                self.assertEqual([wrong(w) for w in simple_commands(line) if wrong(w)], [])
        self.assertEqual([w for _, w in commands_of("```sh\nmy-name a\n```\nand `my-web status`, not `Go on?`\n")],
                         [["my-name", "a"], ["my-web", "status"]])

    def test_the_blocks_are_good_shell(self):
        bodies = [re.sub(r"<[a-zA-Z][^<>\n]*>", "FILL", body) for place in GUIDES
                  for _, lang, body in FENCE.findall(read(place)) if lang == "sh"]
        r = subprocess.run([*SH, "-n"], input="\n".join(bodies).encode(), capture_output=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, b""))

    def test_every_block_says_what_it_is(self):
        found = {(place, lang) for place in GUIDES for _, lang, body in FENCE.findall(read(place))
                 if lang not in ("sh", "powershell", "json", "js", "ini", "text", "") or lang == "" and not re.match(r"! |Always reply", body)}
        self.assertEqual(found, set())

    def test_every_shortcut_exists(self):
        keys = json.loads(read("herdr/config/keys.json"))
        known = {k for section in keys.values() for k in section}
        named = {k for place in GUIDES for k in re.findall(r"`((?:(?:Ctrl|Shift|Alt)\+)+[^`\s]+|F\d+)`", read(place))}
        self.assertTrue(named)
        self.assertEqual({k for k in named if k.lower().replace("+", "-") not in known | {"ctrl-s"}}, set())     # ctrl-s: the Files panel's

    def test_module_choices(self):
        names = {m for place in GUIDES for m in re.findall(r"module\.(\w+)", read(place))}
        self.assertEqual(names - set(preferences.MODULES), set())


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "the guide of native Windows, with its PowerShell")
@slow
class WindowsGuide(unittest.TestCase):
    """Every block of docs/guide/install-windows.md, in its order, as a new person in a home of their own types it."""
    PLACE = "docs/guide/install-windows.md"
    # Not here: what installs or asks other programs, and what needs the network, the window or a person.
    LEFT = ("winget ", "irm ", "git clone ", "cd ", "claude ", "gh ", "herdr-app ", "hc ", "sudo ", "git switch --detach <")
    ASKS = ("my-update", "my-update --back")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="guide O'Brien ñ-")
        self.addCleanup(subprocess.run, ["cmd.exe", "/d", "/c", "rmdir", "/s", "/q", self.tmp], capture_output=True, timeout=120)    # not into its links
        self.home = os.path.join(self.tmp, "home")
        self.repo = os.path.join(self.home, "agents-at-work")
        self.env = home_env(self.home)
        keep = ("LOCALAPPDATA", "PATHEXT", "PROGRAMFILES", "PSMODULEPATH", "SYSTEMROOT", "TEMP", "TMP")
        self.env.update({k: os.environ[k] for k in keep if k in os.environ}, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.env["PATH"] = os.pathsep.join([os.path.join(self.home, ".local", "bin"), os.path.dirname(sys.executable), os.environ["PATH"]])
        for k in ("MY_HERDR_PYTHON", "HERDR_APP_HOME", "CLAUDE_CONFIG_DIR", "HC_TERMINAL_ID"):
            self.env.pop(k, None)
        # What a stranger clones, without the notes: those say that it is a computer from before.
        origin = os.path.join(self.tmp, "origin")
        for path in self.git(REPO, "ls-files", "-z").split("\0"):
            if path and path.split("/")[0] != "feedback" and os.path.isfile(os.path.join(REPO, path)):
                os.makedirs(os.path.dirname(os.path.join(origin, path)), exist_ok=True)
                shutil.copyfile(os.path.join(REPO, path), os.path.join(origin, path))
        self.git(origin, "init", "-q", "-b", "main")
        self.commit(origin)
        self.git(self.tmp, "clone", "-q", origin, self.repo)
        self.origin = origin

    def git(self, folder, *args):
        return subprocess.run(["git", "-C", folder, *args], env=self.env, check=True, capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=120).stdout.decode("utf-8")

    def commit(self, folder):
        self.git(folder, "add", "-A")
        self.git(folder, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "a change of ours")

    def run_block(self, body):
        script = os.path.join(self.tmp, "block.ps1")
        with open(script, "w", encoding="utf-8-sig", newline="\r\n") as f:
            # The usual console. One with UTF-8 puts a mark before what it sends to a program, and the guide says what happens then.
            f.write("[Console]::InputEncoding = [Text.Encoding]::ASCII\n[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + body + "exit $LASTEXITCODE\n")
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script], cwd=self.repo, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def test_every_block(self):
        said = {}
        for part in re.split(r"^## ", read(self.PLACE), flags=re.M)[1:]:
            title = part.partition("\n")[0]
            if title == "Update":
                with open(os.path.join(self.origin, "NEW.md"), "w") as f:
                    f.write("new\n")
                self.commit(self.origin)
            for _, lang, body in FENCE.findall(part):
                self.assertEqual(lang, "powershell")
                lines = [line for line in body.splitlines() if not line.startswith(self.LEFT) and line not in self.ASKS]
                if not lines or title == "Uninstall" and "--dry-run" not in body:       # a person types its code
                    continue
                code, out = self.run_block("\n".join(lines) + "\n")
                with self.subTest(title, lines=lines):
                    self.assertEqual(code, 0, out)
                said[title] = said.get(title, "") + out
        settings = os.path.join(self.home, ".claude", "settings.json")
        with self.subTest("what they say"):
            self.assertIn("my-herdr changes:", said["4. See what it will change"])
            self.assertRegex(said["4. See what it will change"], r"tests on\s+machines off")
            self.assertIn("Undo with my-unlink", said["5. Install it"])
            self.assertRegex(said["7. Check that it works"], r"(?m)^0\r?$")
            self.assertIn('"permissionDecision": "deny"', said["7. Check that it works"])
            self.assertIn("NEW.md", said["Update"])
            self.assertIn("origin has no version yet", said["Update"])
            self.assertRegex(said["Uninstall"], r"  - .*\\skills\\herdr \(a link to ")
            self.assertTrue(os.path.isfile(settings), "only a preview")


class ModulePages(unittest.TestCase):
    maxDiff = None
    # Besides those a line of the manifest puts together (accounts+parallel): preferences.py asks for them.
    NEEDS = {"machines": {"guards"}}

    def test_each_module_has_its_page_and_its_line(self):
        self.assertEqual(under("docs/guide/modules", ".md"), sorted(f"docs/guide/modules/{m}.md" for m in modules.NAMES))
        lines = re.findall(r"^\| \[`(\w+)`\]\((.+?)\) \| (\w+)", read("docs/guide/index.md"), re.M)
        self.assertEqual([(m, link) for m, link, _ in lines], [(m, f"modules/{m}.md") for m in modules.NAMES])
        states = {m: state for m, _, state in lines}
        self.assertEqual(states, {m: "on" if preferences.MODULES.get(m) else "off" for m in modules.NAMES})

    def test_what_it_installs(self):
        for m in modules.NAMES:
            with self.subTest(m):
                part = read(f"docs/guide/modules/{m}.md").partition("\n## What it installs\n")[2].partition("\n## ")[0]
                self.assertTrue(part)
                for kind, label in (("command", "Command"), ("skill", "Skill")):
                    line = " ".join(re.findall(rf"^- {label}s?(?: for Codex)?: (.*?)(?:\. |\.$|, if |, with |, which )", part + "\n", re.M))
                    self.assertEqual(set(INLINE.findall(line)),
                                     {r.name.removeprefix("codex:") for r in ROWS if r.kind == kind and r.modules[0] == m}, label)

    def test_it_names_no_command_of_another_module(self):
        for m in modules.NAMES:
            near = {"core", m, *self.NEEDS.get(m, ())} | {x for r in ROWS if m in r.modules for x in r.modules}
            theirs = {r.name for r in ROWS if r.kind in ("command", "skill") and not near & set(r.modules)}
            with self.subTest(m):
                text = read(f"docs/guide/modules/{m}.md")
                self.assertEqual({n for n in theirs if re.search(r"(?<![\w/.-])" + re.escape(n) + r"(?![\w-])", text)}, set())


if __name__ == "__main__":
    unittest.main()
