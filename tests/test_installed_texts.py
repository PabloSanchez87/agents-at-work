"""What gets installed names nothing of a module that is off, and nothing of this repo's private history: the skills, the
global texts, the help of every command and the list of the my-commands picker, for every set-up a person can have.
The names come from scripts/modules.tsv; EXTRA has the few words that are not in it."""
import ast, itertools, json, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import _home
import modules
import preferences
from _marks import slow
from _platform import SH

# Words that give a module away and are no name in the manifest.
EXTRA = {
    "guards": r"(?:publish|remote) gate|secrets.guard|shared.checkout|guard hooks|\bguards\b",
    "feedback": r"\bretros?\b|field.watch",
    "machines": r"(?i:\borchestrator)|\b(?:the other|both|two) (?:linked )?(?:machine|computer)s?\b|both sessions|[Pp]eer.links?|\bPeers\b|⇄",
    "accounts": r"--account\b|[Ss]econd (?:Claude )?(?:profile|account)",
    "codex": r"[Cc]odex",
}
# fric is always there (`fric --mode` turns the notes on), but only the feedback module asks an agent to use it.
FRIC = r"(?<![\w-])fric(?![\w-])"
HISTORY = re.compile(r"(?<![\w&/])#\d{2,}\b|\b20\d\d-\d\d\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d")
DOC = re.compile(r"\bdocs/[\w./-]*\w")
ROWS = modules.load()
ALL_ON = dict.fromkeys(modules.NAMES, True)


def read(*path):
    with open(os.path.join(REPO, *path), encoding="utf-8") as f:
        return f.read()


def is_on(row, on):
    return all(on[m] for m in row.modules)


def called(row):
    """The regex of a row's name in a text, or None: a text piece and the deny rules have no name of their own."""
    if row.kind in ("text", "deny"):
        return None
    name = re.sub(r"\.py$", "", row.name.removeprefix("codex:"))
    return r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"


NAMED = [(row, called(row)) for row in ROWS if called(row)]
SETUPS = []         # every one the preferences accept
for values in itertools.product((True, False), repeat=len(modules.NAMES)):
    setup = dict(zip(modules.NAMES, values))
    prefs = {"module." + m: "on" if on else "off" for m, on in setup.items() if m != "feedback"}
    try:
        SETUPS.append(preferences.modules({**prefs, "feedback.mode": "local" if setup["feedback"] else "off"}, before=False))
    except ValueError:
        pass
DEFAULTS = preferences.modules({}, before=False)


class Foreign:
    """The names in one text, looked up once: foreign(on) gives those of what is not installed in that set-up."""
    def __init__(self, text, fric=True):
        self.rows = {}
        for row, regex in NAMED:
            if re.search(regex, text):
                self.rows.setdefault(regex, []).append(row)
        extra = {**EXTRA, "feedback": EXTRA["feedback"] + "|" + FRIC} if fric else EXTRA
        self.words = {(m, found[0]) for m, regex in extra.items() for found in re.finditer(regex, text)}

    def foreign(self, on):
        gone = {rows[0].name for rows in self.rows.values() if not any(is_on(r, on) for r in rows)}
        return gone | {word for m, word in self.words if not on[m]}


def files(row):
    """The texts of a skill or of a piece of the global text."""
    path = os.path.join(REPO, *row.source.split("/"))
    if os.path.isfile(path):
        return [path]
    return sorted(os.path.join(d, n) for d, _, names in os.walk(path) for n in names if n.endswith(".md"))


def docstring(row):
    return ast.get_docstring(ast.parse(read(row.source)), clean=False)


def history(text):
    """What a text says of how this repo came to be, or a document that a person who installs it does not get."""
    try:
        out = set(read("publish", "allow.txt").splitlines())
    except FileNotFoundError:       # the public edition: what is there went out
        out = None
    docs = [d for d in DOC.findall(text) if not (d in out if out else os.path.exists(os.path.join(REPO, d)))]
    return [m[0] for m in HISTORY.finditer(text)] + docs


def shown(on):
    return "off: " + (", ".join(m for m in modules.NAMES if not on[m]) or "nothing")


class Case(unittest.TestCase):
    maxDiff = None

    def check(self, texts, setups=SETUPS):
        """texts: [(name, row, text or {set-up shown: text}, fric counts)]. Each finding with the first set-up that has it."""
        found = {}
        for name, row, text, fric in texts:
            seen = Foreign(text, fric)
            for on in setups:
                for word in seen.foreign(on) if is_on(row, on) else ():
                    found.setdefault((name, word), shown(on))
            for word in history(text):
                found.setdefault((name, word), "private history")
        self.assertEqual(found, {})


class Texts(Case):
    def test_the_set_ups(self):
        self.assertIn(ALL_ON, SETUPS)
        self.assertIn(DEFAULTS, SETUPS)
        for m in modules.NAMES:     # each one off by itself (the machines module needs the guards)
            if m != "core":
                off = {**ALL_ON, m: False, **({"machines": False} if m == "guards" else {})}
                self.assertIn(off, SETUPS, m)

    def test_skills_and_global_texts(self):
        self.check([(os.path.relpath(p, REPO), row, read(p), True) for row in ROWS if row.kind in ("skill", "text") for p in files(row)])

    def test_the_list_of_commands(self):
        owner = {r.name: r for r in ROWS if r.kind == "command"}
        entries = json.loads(read("herdr", "mods", "my-commands", "commands.json"))["commands"]
        self.check([("commands.json: " + c["name"], owner[c["name"]],
                     "\n".join([c["about"], *(x for f in c["forms"] for x in (f["cmd"], f["about"]))]), c["name"] != "fric") for c in entries])

    def test_help_of_the_python_commands(self):
        # Read from the source: two of them only a person may run.
        for row in ROWS:
            if row.kind == "command" and row.source.endswith(".py"):
                doc = docstring(row)
                self.assertRegex(read(row.source), r"print\((?:modules\.help_text\()?__doc__", row.name)
                if "[[" in doc:
                    self.assertNotRegex(read(row.source), r"print\(__doc__", row.name + ": printed with its marks")
                for on in SETUPS:
                    text = modules.help_text(doc, on)
                    self.assertNotIn("[[", text, row.name)
                    self.check([(row.name, row, text, False)], [on])

    def test_the_check_sees_what_it_looks_for(self):
        off = {**ALL_ON, "parallel": False, "feedback": False, "accounts": False, "machines": False, "codex": False}
        text = "use `spawn-child` --account=x, note it with fric, load herdr-codex; the peer_links hook; my-name"
        self.assertEqual(Foreign(text).foreign(off), {"spawn-child", "--account", "fric", "herdr-codex", "codex", "peer_links.py", "peer_links"})
        self.assertEqual(Foreign(text).foreign(ALL_ON), set())
        self.assertEqual(Foreign("a my-tests skill, unspawn-child-like, frictions").foreign({**ALL_ON, "parallel": False}), set())
        self.assertEqual(history("(#123, on 2026-12-03, Dec 3; docs/decisiones.md) owner/repo#123 https://x/issues/123"),
                         ["#123", "2026-12", "Dec 3", "docs/decisiones.md"])


class HelpText(unittest.TestCase):
    TEXT = "a\n[[codex]]b\nc\n[[/]]d[[machines]] e[[/]]\n"

    def test_parts(self):
        self.assertEqual(modules.help_text(self.TEXT, ALL_ON), "a\nb\nc\nd e\n")
        self.assertEqual(modules.help_text(self.TEXT, {**ALL_ON, "codex": False}), "a\nd e\n")
        self.assertEqual(modules.help_text(self.TEXT, dict.fromkeys(modules.NAMES, False)), "a\nd\n")


@slow
class RealHelp(Case):
    """The help the commands print, by running them."""
    A_PERSONS = {"my-grant", "my-orchestrator"}            # only a person runs them, and no test does

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.modules = os.path.join(self.home, ".config", "my-herdr", "modules")
        os.makedirs(os.path.dirname(self.modules))

    def run_help(self, row, on, ask="--help"):
        """What it prints, once it is a help: it ends well, on standard output, and touches nothing. on: a set-up; bytes: what the
        file has; None: no file."""
        if on is None:
            if os.path.exists(self.modules):
                os.remove(self.modules)
        else:
            text = on if isinstance(on, bytes) else modules.installed_text({m: "on" if x else "off" for m, x in on.items()}).encode()
            with open(self.modules, "wb") as f:
                f.write(text)
        script = os.path.join(REPO, *row.source.split("/")).replace(os.sep, "/")
        launcher = [sys.executable, "-I"] if script.endswith(".py") else SH
        env = _home.home_env(self.home)
        env["MY_HERDR_PYTHON"] = sys.executable.replace(os.sep, "/")
        r = subprocess.run([*launcher, script, ask], env=env, cwd=self.home, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        text = r.stdout.decode("utf-8").replace("\r\n", "\n")
        self.assertEqual((r.returncode, r.stderr.decode("utf-8", "replace")), (0, ""), row.name)
        self.assertRegex(text, called(row), row.name)
        self.assertEqual([os.path.join(d, n) for d, _, names in os.walk(self.home) for n in names if os.path.join(d, n) != self.modules], [], row.name)
        self.assertNotIn("[[", text, row.name)
        return text

    def test_each_command_by_the_name_that_is_typed(self):
        """Not by the one of its file, which is not in the PATH."""
        for row in ROWS:
            if row.kind == "command" and row.name not in self.A_PERSONS:
                with self.subTest(row.name):
                    text, file = self.run_help(row, ALL_ON), os.path.basename(row.source)
                    self.assertEqual(self.run_help(row, ALL_ON, "-h"), text)
                    if file != row.name:
                        self.assertNotRegex(text, r"(?m)^\W*(?:usage: )?(?:scripts/)?" + re.escape(file) + r"(?: |$)")

    def test_sh_commands(self):
        for row in ROWS:
            source = read(row.source) if row.kind == "command" else ""
            if not source.startswith("#!/bin/sh") or "exec \"$PY\"" in source:
                continue
            with self.subTest(row.name):
                whole = self.run_help(row, ALL_ON)
                self.check([(row.name, row, whole, False)], [ALL_ON])
                behind = "scripts/" + row.name.replace("-", "_") + ".py"      # what a launcher runs
                if os.path.exists(os.path.join(REPO, behind)):
                    source += read(behind)
                marked = [m for m in modules.NAMES if f"[[{m}]]" in source]
                setups = [{**ALL_ON, m: False} for m in marked if m not in row.modules] + [DEFAULTS]
                for on in setups:
                    if is_on(row, on):
                        self.check([(row.name, row, self.run_help(row, on) if marked else whole, False)], [on])
                for m in set(modules.NAMES) - {"core", *marked, *row.modules}:      # no part of theirs: the same help
                    self.check([(row.name, row, whole, False)], [{**ALL_ON, m: False}])

    def test_what_cannot_be_read_is_shown(self):
        row = next(r for r in ROWS if r.name == "fric")
        whole = self.run_help(row, ALL_ON)
        self.assertIn("my-retro", whole)
        for broken in (None, b"", b"feedback=off\n", b"\xff\xfe"):      # no file, empty, not every module, not UTF-8
            self.assertEqual(self.run_help(row, broken), whole, broken)
        self.assertNotIn("my-retro", self.run_help(row, DEFAULTS))

    def test_a_python_command(self):
        row = next(r for r in ROWS if r.name == "my-name")
        self.assertIn("orchestrator", self.run_help(row, ALL_ON))
        self.assertNotIn("orchestrator", self.run_help(row, {**ALL_ON, "machines": False}))


if __name__ == "__main__":
    unittest.main()
