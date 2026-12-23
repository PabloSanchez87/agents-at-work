"""scripts/installed.py and what claude-settings.py does with it: the record of what is installed, the preview, and putting
everything back when something fails."""
import collections, contextlib, copy, hashlib, json, os, re, shutil, signal, stat, tempfile, unittest
from unittest import mock
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)
import test_guards_off
from _platform import path_in, posix_only, same_path
from test_claude_settings import ALL_ON, REPO, cmd, cs, install, modules
import installed  # noqa: E402  (scripts/ is on sys.path since test_claude_settings)

OTHER = "/other/my-herdr"
GUARDS = modules.hook_names(modules.load(), "guards")
KEY = "sk-made-up-0123456789"       # a key of the person's, in env of settings.json
RULE = "Read(**/.env)"              # one of our deny rules
MINE = {"env": {"MADE_UP_KEY": KEY}, "model": "x", "permissions": {"deny": ["Read(~/mine/**)", RULE], "allow": ["Bash(ls*)"]},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"K={KEY} /usr/bin/mine"}]}]}}
# As an older my-herdr left it: hooks of another checkout, one of them twice, a retired one and a rule we no longer want.
OLD = {**MINE, "permissions": {"deny": [RULE], "ask": ["Bash(gh pr merge*)", "Bash(mine*)"]},
       "statusLine": {"type": "command", "command": f'python3 -I "{OTHER}/claude/statusline.py"'},
       "hooks": {"PreToolUse": [*MINE["hooks"]["PreToolUse"],
                                {"matcher": "Bash", "hooks": [{"type": "command", "command": cmd("python3", OTHER, "remote_gate.py")},
                                                              {"type": "command", "command": cmd("python3", OTHER, "remote_gate.py")}]}],
                 "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": cmd("python3", OTHER, "fric_auto.py")}]}]}}


def flat(settings):
    """Every hook, rule and plain setting, counted."""
    out = collections.Counter()
    for event, groups in settings.get("hooks", {}).items():
        out.update(("hook", event, g.get("matcher"), json.dumps(h, sort_keys=True)) for g in groups for h in g["hooks"])
    for name, rules in settings.get("permissions", {}).items():
        out.update(("rule", name, r) for r in rules)
    out.update(("setting", k, json.dumps(v)) for k, v in settings.items() if k not in ("hooks", "permissions"))
    return out


class Case(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.a, self.b = (os.path.join(self.home, x) for x in (".claude", ".claude-two"))
        self.config = os.path.join(self.home, ".config", "my-herdr")
        self.record = os.path.join(self.config, "installed.json")
        self.prefs = ALL_ON
        # As install() runs it: what cs.ours() gives here has the same Python (the suite sets one on native Windows).
        python = mock.patch.dict(os.environ, {"MY_HERDR_PYTHON": ""})
        python.start()
        self.addCleanup(python.stop)

    def empty(self):
        shutil.rmtree(self.home)
        self.put(os.path.join(self.config, "preferences"), self.prefs)
        os.makedirs(os.path.join(self.home, ".cache", "my-herdr"))     # of the lock: one step less for at_call to count

    def put(self, path, what):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(what if isinstance(what, str) else json.dumps(what))

    def write(self, folder, what):
        self.put(os.path.join(folder, "settings.json"), what)

    def json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def settings(self, folder):
        return self.json(os.path.join(folder, "settings.json"))

    def run_it(self, *folders, repo=REPO, code=0):
        with mock.patch.object(cs, "REPO", repo):
            r = install(self.home, *(folders or (self.a, self.b)), prefs=self.prefs)
        self.assertEqual(r.returncode, code, r.stderr)
        return r

    def tree(self, times=False):
        """{path: what it is}: files with their content and mode, folders and links; not the lock, which is always left, nor
        the dates of a copy in the record, which are others in each run."""
        out = {}
        for top, folders, names in os.walk(self.home):
            if ".cache" in folders:
                folders.remove(".cache")
            for path in (os.path.join(top, n) for n in folders + names):
                s = os.lstat(path)
                if stat.S_ISREG(s.st_mode):
                    with open(path, "rb") as f:
                        what = re.sub(rb',\s*"earlier": \d+', b"", re.sub(rb'"time": \d+', b'"time": 0', f.read()))
                else:
                    what = os.readlink(path) if stat.S_ISLNK(s.st_mode) else None
                out[os.path.relpath(path, self.home)] = (stat.S_IMODE(s.st_mode), what, s.st_mtime_ns if times and what is not None else 0)
        return out

    def units(self, kind=None, folder=None):
        file = os.path.realpath(os.path.join(folder, "settings.json")) if folder else None
        return [u for u in self.json(self.record)["units"] if kind in (None, u["kind"]) and file in (None, u.get("file"))]

    def origins(self, kind, folder=None):
        return {u["origin"] for u in self.units(kind, folder)}

    def rule(self, folder, rule=RULE):
        got = [u for u in self.units("rule", folder) if u["rule"] == rule]
        self.assertEqual(len(got), 1)
        return got[0]

    def with_setting(self):
        """Our settings with a plain one more: today there is none."""
        real = cs.ours
        return mock.patch.object(cs, "ours", lambda: {**real(), "plainSetting": True})

    # What there is before each run that the tests below repeat.
    def new(self):
        self.empty()

    def with_theirs(self):
        self.empty()
        self.write(self.a, MINE)
        os.chmod(os.path.join(self.a, "settings.json"), 0o600)
        self.put(os.path.join(self.a, "settings.json.bak"), "a copy from before")
        self.write(self.b, OLD)

    def again(self):
        """Another checkout's installation, which lost a rule and has a module turned off: things to add, replace and remove."""
        self.prefs = ALL_ON
        self.with_theirs()
        self.run_it(repo=OTHER)
        left = self.settings(self.a)
        left["permissions"]["deny"].remove("Read(**/*.pem)")
        self.write(self.a, left)
        self.prefs = ALL_ON.replace("module.parallel=on", "module.parallel=off")
        self.put(os.path.join(self.config, "preferences"), self.prefs)

    def broken_record(self):
        self.with_theirs()
        self.put(self.record, '{"v": 1, "uni')

    def each(self):
        for start in (self.new, self.with_theirs, self.again, self.broken_record):
            self.prefs = ALL_ON
            with self.subTest(start.__name__):
                start()
                yield start


class Preview(Case):
    def spy(self, seen):
        """installed.run, with the state of the disk before and after each operation in seen."""
        real = installed.run

        def run(ops, check=None):
            for op in ops:
                def do(op=op, do=op.do):
                    before = self.tree()
                    do()
                    seen.append((op, before, self.tree()))
                op.do = do
            return real(ops, check)
        return mock.patch.object(installed, "run", run)

    def test_it_is_what_happens(self):
        for start in self.each():
            before, seen = self.tree(), []
            shown = self.run_it("--dry-run", self.a, self.b).stdout
            self.assertEqual(self.tree(), before)
            with self.spy(seen):
                r = self.run_it()
            self.assertTrue(r.stdout.startswith(shown) and shown, r.stdout)
            for op, was, now in seen:
                changed = self.changed(was, now)
                self.assertEqual(changed, {os.path.normpath(p) for p in op.paths()})
                for p in changed:
                    path_in(self, p, shown)
            self.assertEqual(self.changed(before, self.tree()), {os.path.normpath(p) for op, _, _ in seen for p in op.paths()})
            # Inside each settings file, hook by hook and rule by rule.
            for f in (self.a, self.b):
                name = os.path.relpath(os.path.join(f, "settings.json"), self.home)
                was, now = (flat(json.loads(t[name][1])) if name in t else collections.Counter() for t in (before, self.tree()))
                part = [x for x in re.split(r"\n  (?=\S)", shown) if same_path(x).startswith(same_path(os.path.join(f, "settings.json")))]
                self.assertEqual(len(part), 1)
                self.assert_shown(part[0], was - now, now - was)

    def changed(self, was, now):
        """The files and folders that are not the same in two trees."""
        return {os.path.join(self.home, p) for p in {*was, *now} if was.get(p) != now.get(p)}

    def test_what_is_ours_is_always_in_the_record(self):
        for start in self.each():
            seen = []
            with self.spy(seen):
                self.run_it()
            for op, was, now in seen:
                if os.path.basename(op.path) != "settings.json":
                    continue
                units = json.loads(now[os.path.relpath(self.record, self.home)][1])["units"]
                hooks = {(u["file"], u["event"], u["matcher"], u["command"]) for u in units if u["kind"] == "hook"}
                rules = {(u["file"], u["rule"]) for u in units if u["kind"] == "rule"}
                for tree in (was, now):
                    text = tree.get(os.path.relpath(op.path, self.home), (0, b"{}"))[1]
                    for event, matcher, h in cs.hooks_of(json.loads(text)):
                        if REPO in h["command"]:
                            self.assertIn((op.path, event, matcher, h["command"]), hooks)
                    for r in json.loads(text).get("permissions", {}).get("deny", []):
                        self.assertTrue((op.path, r) in rules or r in MINE["permissions"]["deny"], r)

    def assert_shown(self, text, gone, come):
        count, scripts = collections.Counter(), lambda c: {(i[1], cs.command_script(json.loads(i[3]))) for i in c.elements() if i[0] == "hook"}
        replaced = scripts(gone) & scripts(come)
        for i in come.elements():
            if i[0] == "hook" and (i[1], cs.command_script(json.loads(i[3]))) not in replaced:
                count["hook"] += 1
            if i[0] == "rule":
                count[i[1]] += 1
        for what, word in (("hook", "hook"), ("deny", "deny rule")):
            if count[what]:
                self.assertRegex(text, rf"\b{count[what]} {word}s?\b")
        for event, script in replaced:
            self.assertRegex(text, rf"~ {event} hook {script}")
        for event, script in scripts(gone) - replaced:
            self.assertRegex(text, rf"- {event} hook {script}")
        for i in gone:
            if i[0] == "rule":
                self.assertIn(f"- {i[1]} rule {i[2]}", text)

    def test_a_second_run_says_and_writes_nothing(self):
        for start in self.each():
            self.run_it()
            before = self.tree(times=True)
            for args in ((), ("--dry-run",)):
                self.assertEqual(self.run_it(*args, self.a, self.b).stdout, "")
                self.assertEqual({p: x for p, x in self.tree(times=True).items() if not p.endswith("preferences")},
                                 {p: x for p, x in before.items() if not p.endswith("preferences")})

    def test_the_settings_are_those_of_plan(self):
        for start in self.each():
            rows, states = modules.load(), {m: "on" for m in modules.NAMES}
            if start == self.again:
                states["parallel"] = "off"
            want = []
            for f in (self.a, self.b):
                path = os.path.join(f, "settings.json")
                new = cs.plan(self.json(path) if os.path.exists(path) else {}, cs.ours(), rows, states)[0]
                want.append((json.dumps(new, indent=2, ensure_ascii=False) + "\n").encode())
            self.run_it()
            got = self.tree()
            self.assertEqual([got[os.path.relpath(os.path.join(f, "settings.json"), self.home)][1] for f in (self.a, self.b)], want)

    def test_the_last_line_counts_what_was_added_and_what_was_removed(self):
        def said(what):
            return f"updated: {os.path.join(self.a, 'settings.json')} (my-herdr rules, hooks and settings: {what})"
        source = cs.ours()
        self.empty()
        added = len(cs.hooks_of(source)) + len(source["permissions"]["deny"]) + 1       # the status line
        self.assertIn(said(f"{added} added"), self.run_it(self.a).stdout)
        self.prefs = ALL_ON.replace("module.parallel=on", "module.parallel=off")
        before = cs.hooks_of(self.settings(self.a))
        out = self.run_it(self.a).stdout
        removed = len(before) - len(cs.hooks_of(self.settings(self.a)))
        self.assertGreater(removed, 0)
        self.assertIn(said(f"{removed} removed"), out)
        self.prefs = ALL_ON
        self.empty()
        self.write(self.a, {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": cmd("python3", OTHER, "fric_auto.py")}]}],
                                      "PermissionDenied": [{"hooks": [{"type": "command", "command": cmd("python3", OTHER, "permission_denied.py")}]}]}})
        self.assertIn(said(f"{added - 1} added, 1 replaced, 1 removed"), self.run_it(self.a).stdout)

    def test_an_unknown_option_is_not_a_profile(self):
        self.empty()
        before = self.tree()
        self.assertIn("--dryrun", self.run_it("--dryrun", self.a, code=1).stderr)
        self.assertEqual(self.tree(), before)

    def test_when_it_is_asked(self):
        plain, theirs = installed.Write("/x", None, b""), installed.Write("/x", b"", b"")
        theirs.theirs = True
        for ops, first, terminal, want in (([plain], True, True, True), ([plain], False, True, False), ([theirs], False, True, True),
                                           ([plain, theirs], True, False, False), ([], True, True, False)):
            self.assertIs(installed.asks(ops, first, terminal), want)


class PreviewOfTheGuards(test_guards_off.Case):
    """Turning the guards off, only to look: nobody is asked for a code."""
    def test_nothing_is_asked_nor_written(self):
        self.install(prefs=ALL_ON)
        before = self.settings()
        r = self.install("--dry-run", self.a, answer="code")
        self.assertEqual((r.code, r.asked, self.settings()), (0, 0, before), r.err)
        self.assertIn("- PreToolUse hook publish_gate.py", r.out)
        self.assertIn("a code", r.out)
        r = self.install("--dry-run", self.a)
        self.assertEqual((r.code, self.settings()), (0, before))
        self.assertIn("the guards stay", r.out)
        self.assertNotIn("publish_gate.py", r.out)


class Failures(Case):
    CALLS = ((os, "replace"), (os, "makedirs"))

    @contextlib.contextmanager
    def at_call(self, n, after, act):
        """Runs act at the n-th change of the disk, before it or after it. Yields the calls seen."""
        seen = []

        def wrap(real):
            def call(*args, **kwargs):
                seen.append(args)
                if len(seen) == n and not after:
                    act()
                got = real(*args, **kwargs)
                if len(seen) == n and after:
                    act()
                return got
            return call
        with contextlib.ExitStack() as stack:
            for where, name in self.CALLS:
                stack.enter_context(mock.patch.object(where, name, wrap(getattr(where, name))))
            yield seen

    def fail(self, msg=None):
        if msg is not None:
            super().fail(msg)
        raise OSError("made-up failure")

    def points(self):
        """(n, after) of every change of the disk of this run, from a run on a copy of the home."""
        copy_, home = tempfile.mkdtemp(), self.home
        shutil.rmtree(copy_)
        shutil.copytree(home, copy_, symlinks=True)
        try:
            with self.at_call(0, False, None) as seen:
                self.run_it()
        finally:
            shutil.rmtree(home)
            os.replace(copy_, home)
        # The first one is of the helper that writes the preferences.
        return [(n, after) for n in range(2, len(seen) + 1) for after in (False, True)]

    def test_a_failure_at_every_step_puts_everything_back(self):
        for start in self.each():
            points = self.points()
            self.assertGreater(len(points), 8)
            for n, after in points:
                start()
                before = self.tree()
                with self.at_call(n, after, self.fail):
                    r = install(self.home, self.a, self.b, prefs=self.prefs)
                self.assertEqual((n, after, r.returncode), (n, after, 1), r.stdout)
                self.assertIn("nothing was changed", r.stderr)
                self.assertEqual(self.tree(), before, (n, after))

    @posix_only("SIGKILL and fork")
    def test_killed_at_every_step_the_next_run_ends_well(self):
        for start in (self.new, self.with_theirs, self.again):
            with self.subTest(start.__name__):
                start()
                points = self.points()
                start()
                self.run_it()
                want = self.tree()
                for n, after in points:
                    start()
                    pid = os.fork()
                    if not pid:
                        with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                            install(self.home, self.a, self.b, prefs=self.prefs)
                        os._exit(0)
                    self.assertEqual(os.WTERMSIG(os.waitpid(pid, 0)[1]), signal.SIGKILL)
                    self.run_it()
                    self.assertEqual(self.tree(), want, (n, after))

    def test_the_check_once_written_fails(self):
        for start in self.each():
            before = self.tree()
            real, calls = cs.missing_guards, []

            def lost(*args):
                calls.append(args)
                return ["the guard x is missing"] if len(calls) > 2 else real(*args)
            with mock.patch.object(cs, "missing_guards", lost):
                self.assertIn("once written", self.run_it(code=1).stderr)
            self.assertEqual(self.tree(), before)

    def held(self, path, times=10 ** 6):
        """Another program has this file open: os.replace fails that many times."""
        real, tries = os.replace, []

        def replace(src, dst):
            if os.path.normcase(dst) == os.path.normcase(path) and src.endswith(".my-herdr-tmp"):
                tries.append(dst)
                if len(tries) <= times:
                    raise PermissionError("in use")
            real(src, dst)
        return tries, mock.patch.object(os, "replace", replace), mock.patch.object(modules.time, "sleep")

    def test_the_record_cannot_be_written(self):
        for start in self.each():
            before = self.tree()
            _, held, wait = self.held(self.record)
            with held, wait:
                r = self.run_it(code=1)
            self.assertIn("in use", r.stderr)
            self.assertIn("nothing was changed", r.stderr)
            self.assertNotIn("could not restore", r.stderr)
            self.assertEqual(self.tree(), before)

    def test_a_record_that_cannot_be_put_back_is_named(self):
        self.again()
        real, done = os.replace, []

        def replace(src, dst):
            if os.path.basename(dst) == "settings.json" or done.count(self.record):
                raise PermissionError("in use")
            done.append(dst)
            real(src, dst)
        with mock.patch.object(os, "replace", replace), mock.patch.object(modules.time, "sleep"):
            r = self.run_it(code=1)
        path_in(self, self.record + " (in use): run the installer again", r.stderr)
        self.assertNotIn("nothing was changed", r.stderr)

    def test_a_file_held_for_a_moment(self):
        self.with_theirs()
        for path in (self.record, os.path.join(self.a, "settings.json"), os.path.join(self.config, "modules")):
            self.with_theirs()
            tries, held, wait = self.held(path, 2)
            with held, wait:
                self.run_it()
            self.assertGreater(len(tries), 2)

    def test_undoing_leaves_what_another_program_wrote(self):
        theirs = {"model": "written meanwhile"}
        for name in ("settings.json", "installed.json", "modules"):
            with self.subTest(name):
                self.with_theirs()
                had = self.settings(self.a)
                path = os.path.join(self.a if name == "settings.json" else self.config, name)
                real = cs.missing_guards
                calls = []

                def check(*args):       # the third call is the check of what was written
                    calls.append(args)
                    if len(calls) == 3:
                        self.put(path, theirs)
                        return ["made-up failure"]
                    return real(*args)
                with mock.patch.object(cs, "missing_guards", check):
                    r = self.run_it(code=1)
                self.assertEqual(self.json(path), theirs)
                self.assertIn("another program changed it meanwhile", r.stderr)
                self.assertNotIn("as they were", r.stderr)
                self.assertNotIn("nothing was changed", r.stderr)
                if name == "settings.json":
                    self.assertEqual(self.json(path + ".bak"), had)

    def test_one_installer_at_a_time(self):
        """Two of one checkout write the same: undoing one would take out what the other has just put."""
        self.with_theirs()
        before = self.tree()
        with mock.patch.dict(os.environ, _home.home_env(self.home)):
            with installed.lock():
                r = self.run_it(code=1)
                self.assertIn("another my-herdr installer is running", r.stderr)
                self.assertIn("nothing was changed", r.stderr)
                self.run_it(self.a, self.b, "--dry-run")
                self.assertEqual(self.tree(), before)
        self.run_it()

    def test_it_is_held_until_the_undo_ends(self):
        self.with_theirs()
        real, seen = installed.Write.undo, []

        def undo(op):
            with self.assertRaisesRegex(ValueError, "another my-herdr installer"), installed.lock():
                pass
            seen.append(op)
            real(op)
        _, held, wait = self.held(os.path.join(self.b, "settings.json"))
        with mock.patch.object(installed.Write, "undo", undo), held, wait:
            self.run_it(code=1)
        self.assertGreater(len(seen), 1)

    def test_an_edit_made_while_the_copy_is_made_stays(self):
        self.empty()
        self.write(self.a, MINE)
        path, real = os.path.join(self.a, "settings.json"), modules.replace

        def replace(to, *args, **kwargs):
            real(to, *args, **kwargs)
            if to == path + ".bak" and args[0] is not None:
                self.put(path, {"model": "edited"})
        with mock.patch.object(modules, "replace", replace):
            self.assertIn("changed meanwhile", self.run_it(self.a, code=1).stderr)
        self.assertEqual(self.settings(self.a), {"model": "edited"})

    def test_a_record_put_aside_does_not_come_back_over_a_new_one(self):
        self.put(self.record, "{broken")
        op = installed.Aside(self.record)
        op.do()
        self.put(self.record, "{}")
        self.assertRaises(OSError, op.undo)
        self.assertEqual(self.json(self.record), {})

    def test_our_temporary_file_is_never_read_only(self):
        """Windows would not let it be renamed nor deleted."""
        path, real, modes = os.path.join(self.home, "x"), os.replace, []
        self.put(path, "old")
        os.chmod(path, stat.S_IREAD)

        def replace(src, dst):
            modes.append(modules.read_only(src))
            os.chmod(dst, stat.S_IREAD | stat.S_IWRITE)
            real(src, dst)
        with mock.patch.object(os, "replace", replace):
            modules.replace(path, b"new")
        self.assertEqual(modes, [False])

    def test_a_copy_that_cannot_be_made_does_not_blame_the_settings(self):
        self.empty()
        self.write(self.a, MINE)
        path = os.path.join(self.a, "settings.json")
        self.put(path + ".bak", "an older copy")
        before = self.tree()
        _, held, wait = self.held(path + ".bak")
        with held, wait:
            r = self.run_it(self.a, code=1)
        self.assertIn("nothing was changed", r.stderr)
        self.assertNotIn("by hand", r.stderr)
        self.assertEqual(self.tree(), before)

    def test_an_older_copy_that_cannot_be_put_back_is_named_alone(self):
        self.empty()
        self.write(self.a, MINE)
        path = os.path.join(self.a, "settings.json")
        self.put(path + ".bak", "an older copy")
        self.put(os.path.join(self.config, "modules"), "")      # from before the record: that copy may be ours
        real, copied = os.replace, []

        def replace(src, dst):
            if dst == path or dst == path + ".bak" and copied:
                raise PermissionError("in use")
            copied.extend([dst] if dst == path + ".bak" else [])
            real(src, dst)
        with mock.patch.object(os, "replace", replace), mock.patch.object(modules.time, "sleep"):
            r = self.run_it(self.a, code=1)
        self.assertIn("it is as it was; only the older copy", r.stderr)
        self.assertNotIn("by hand", r.stderr)
        self.assertEqual(self.settings(self.a), MINE)

    @posix_only("permission bits")
    def test_the_copy_is_as_private_as_the_settings(self):
        for older in (False, True):
            self.empty()
            self.write(self.a, MINE)
            path = os.path.join(self.a, "settings.json")
            os.chmod(path, 0o600)
            if older:
                self.put(path + ".bak", "an older copy")
                os.chmod(path + ".bak", 0o644)
            self.run_it(self.a)
            self.assertEqual([stat.S_IMODE(os.stat(p).st_mode) for p in (path, path + ".bak")], [0o600, 0o600])

    def test_a_read_only_file_stops_it_and_it_installs_once_writable(self):
        for name in ("settings.json", "installed.json", "modules"):
            with self.subTest(name):
                self.empty()
                self.write(self.a, MINE)
                self.write(self.b, MINE)
                path = os.path.join(self.a if name == "settings.json" else self.config, name)
                if name != "settings.json":
                    self.put(path, "{}")
                os.chmod(path, stat.S_IREAD)
                before = self.tree()
                for option in ((), ("--dry-run",)):
                    r = self.run_it(self.a, self.b, *option, code=1)
                    self.assertIn(os.path.normpath(path), r.stderr)
                    self.assertIn("nothing was changed", r.stderr)
                    self.assertEqual(self.tree(), before)
                os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                self.run_it()

    def test_read_only_leftovers_of_ours_do_not_stop_it(self):
        self.empty()
        self.write(self.a, MINE)
        path = os.path.join(self.a, "settings.json")
        for name in (path + ".bak", path + ".my-herdr-tmp"):
            self.put(name, "old")
            os.chmod(name, stat.S_IREAD)
        self.run_it(self.a)
        self.assertEqual(self.json(path + ".bak"), MINE)
        self.assertFalse(os.path.exists(path + ".my-herdr-tmp"))

    def test_what_the_person_writes_meanwhile_stays(self):
        self.with_theirs()
        real = installed.run

        def late(ops, check=None):
            self.write(self.b, {"model": "chosen meanwhile"})
            real(ops, check)
        with mock.patch.object(installed, "run", late):
            self.assertIn("changed meanwhile", self.run_it(code=1).stderr)
        self.assertEqual(self.settings(self.b), {"model": "chosen meanwhile"})
        self.assertEqual(self.settings(self.a), MINE)


class Record(Case):
    """What is written down."""
    def test_a_new_computer(self):
        self.empty()
        with self.with_setting():
            self.run_it()
        self.assertEqual({(u["origin"], u["checkout"]) for u in self.units()}, {("ours", REPO)})
        source = cs.ours()
        for f in (self.a, self.b):
            self.assertEqual({(u["event"], u["matcher"], u["script"], u["command"]) for u in self.units("hook", f)},
                             {(e, m, cs.command_script(h), h["command"]) for e, m, h in cs.hooks_of(source)})
            self.assertEqual([u["rule"] for u in self.units("rule", f)], sorted(source["permissions"]["deny"]))
            self.assertEqual({u["key"]: u["value"] for u in self.units("setting", f)},
                             {"statusLine": source["statusLine"], "plainSetting": True})
            self.assertEqual(len(self.units("file", f)), 1)
        record = self.json(self.record)
        self.assertEqual((record["v"], list(record["checkouts"])), (1, [REPO]))
        self.assertRegex(record["checkouts"][REPO], r"^([0-9a-f]{40}|)$")
        self.assertEqual({u["module"] for u in self.units("rule")}, {"guards"})
        with open(os.path.join(self.config, "modules"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "".join(f"{m}={x}\n" for m, x in record["modules"].items()))

    def test_what_the_person_had_is_theirs(self):
        self.empty()
        self.write(self.a, {**MINE, "plainSetting": True})
        self.write(self.b, {"plainSetting": False})
        with self.with_setting():
            for _ in range(2):
                self.run_it()
                self.assertEqual((self.rule(self.a)["origin"], self.rule(self.b)["origin"]), ("there", "ours"))
                self.assertEqual({u["origin"] for u in self.units("rule", self.a) if u["rule"] != RULE}, {"ours"})
                self.assertEqual({u["key"]: u["origin"] for u in self.units("setting", self.a)}, {"statusLine": "ours", "plainSetting": "there"})
                self.assertEqual({u["key"] for u in self.units("setting", self.b)}, {"statusLine"})     # another value: not ours
                self.assertEqual(self.units("file"), [])
                self.assertNotIn("Read(~/mine/**)", [u["rule"] for u in self.units("rule")])
            # They take it out and we put it: now it is ours.
            left = self.settings(self.a)
            left["permissions"]["deny"].remove(RULE)
            self.write(self.a, left)
            self.run_it()
        self.assertEqual(self.rule(self.a)["origin"], "ours")

    def test_a_computer_from_before_only_gets_the_record(self):
        self.with_theirs()
        with self.with_setting():
            self.run_it()
            os.unlink(self.record)
            before = self.tree(times=True)
            r = self.run_it()
        after = self.tree(times=True)
        after.pop(os.path.relpath(self.record, self.home))
        for t in (before, after):
            t.pop(os.path.join(".config", "my-herdr", "preferences"))
        self.assertEqual(after, before)
        path_in(self, self.record, r.stdout)
        self.assertEqual((self.origins("hook"), self.origins("rule"), self.units("file")), ({"ours"}, {"unknown"}, []))
        self.assertEqual({u["key"]: u["origin"] for u in self.units("setting", self.a)}, {"statusLine": "ours", "plainSetting": "unknown"})

    def test_a_hook_from_before_that_is_not_as_we_write_it(self):
        # Of a module nobody chose, so it stays: it points here, and what else it says is not written down.
        self.prefs = ALL_ON.replace("module.machines=on\n", "")
        self.empty()
        old = {"type": "command", "command": f"K={KEY} " + cmd("python3", REPO, "peer_links.py")}
        foreign = {"type": "command", "command": cmd("python3", OTHER, "peer_links.py")}
        self.write(self.a, {"hooks": {"UserPromptSubmit": [{"hooks": [old]}], "SessionStart": [{"hooks": [foreign]}]}})
        with mock.patch.object(modules.preferences, "from_before", return_value=False):
            for _ in range(2):
                self.run_it(self.a)
                got = [u for u in self.units("hook") if u["script"] == "peer_links.py"]
                self.assertEqual([(u["event"], u["origin"], u.get("command")) for u in got], [("UserPromptSubmit", "unknown", None)])
        self.assertNotIn(KEY, json.dumps(self.json(self.record)))

    def test_settings_replaced_by_the_persons_own(self):
        """The record says a rule is ours, but that file is gone: in the new one it may be the person's."""
        self.empty()
        self.run_it(self.a)
        self.write(self.a, MINE)
        self.run_it(self.a)
        got = {u["rule"]: u["origin"] for u in self.json(self.record)["units"] if u["kind"] == "rule"}
        self.assertEqual(got.pop(RULE), "unknown")
        self.assertEqual(set(got.values()), {"ours"})
        # The same if by then the guards are off and nothing of ours is put.
        self.empty()
        self.run_it(self.a)
        rows = modules.load()
        units = cs.units_of(self.json(self.record), os.path.join(self.a, "settings.json"), MINE, MINE, cs.ours(), rows, dict.fromkeys(modules.NAMES, "off"))
        self.assertEqual([(u["rule"], u["origin"]) for u in units if u["kind"] == "rule"], [(RULE, "unknown")])

    def test_the_preview_shows_no_command(self):
        """Of a hook that is replaced, or that points to a missing file, only a plain path is shown."""
        plain = f"{OTHER}/claude/hooks/publish_gate.py"
        for command, shown in ((f'python3 -I "{plain}"', True), (f'sh -c "K={KEY} python3 -I {plain}"', False), (f'sh -c "/usr/bin/env K={KEY} {plain}"', False)):
            self.empty()
            self.write(self.a, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}})
            r = self.run_it(self.a, "--dry-run")
            self.assertIn("~ PreToolUse hook publish_gate.py", r.stdout)
            self.assertEqual(plain in r.stdout, shown)
            self.assertNotIn(KEY, r.stdout + r.stderr)
            self.assertNotIn(KEY, "".join(cs.warnings(self.settings(self.a), cs.ours())))

    def test_a_module_that_is_off(self):
        self.empty()
        self.run_it()
        self.prefs = ALL_ON.replace("module.guards=on", "module.guards=off").replace("module.machines=on", "module.machines=off")
        with mock.patch.object(modules, "confirm_guards_off", return_value=True):
            self.run_it()
        self.assertFalse({u["script"] for u in self.units("hook")} & GUARDS)
        self.assertEqual(self.settings(self.a)["permissions"]["deny"], cs.ours()["permissions"]["deny"])     # as today
        self.assertEqual({(u["origin"], u["checkout"]) for u in self.units("rule")}, {("ours", REPO)})      # they stay, and so does what we know
        self.assertEqual(self.json(self.record)["modules"]["guards"], "off")

    def test_an_edited_hook_that_is_not_put_back_keeps_what_we_wrote(self):
        self.empty()
        self.run_it(self.a)
        edited = self.settings(self.a)
        for g in edited["hooks"]["UserPromptSubmit"]:
            g["hooks"][0]["command"] = f"K={KEY} " + g["hooks"][0]["command"]
        self.write(self.a, edited)
        self.prefs = ALL_ON.replace("module.machines=on\n", "")
        with mock.patch.object(modules.preferences, "from_before", return_value=False):
            self.run_it(self.a)
        unit = [u for u in self.units("hook") if u["event"] == "UserPromptSubmit"][0]
        self.assertEqual((unit["origin"], unit["command"]), ("ours", cmd("python3", REPO, "peer_links.py")))
        self.assertEqual(installed.fate(unit, installed.current(unit, self.settings(self.a)), REPO, cs.ours(), [self.a], confirmed=True), "changed")

    def test_one_that_cannot_be_read_is_put_aside(self):
        unit = {"kind": "rule", "file": "/x", "list": "deny", "rule": "y", "module": "guards", "checkout": REPO, "origin": "ours"}
        whole = {"v": 1, "checkouts": {}, "modules": {}, "units": [unit]}
        bad = ['{"v": 1, "uni', "", "[]", "null", "{}", '"v"', "[" * 100000, {**whole, "v": "2"}, {**whole, "v": True}, {**whole, "v": 0},
               {**whole, "units": {}}, {**whole, "units": ["x"]}, {**whole, "units": [{**unit, "origin": "mine"}]}, {**whole, "checkouts": []},
               {**whole, "units": [{k: v for k, v in unit.items() if k != "rule"}]}, {**whole, "units": [{**unit, "file": 3}]}]
        for text in bad:
            with self.subTest(str(text)[:80]):
                self.with_theirs()
                self.run_it()
                before = self.tree()
                self.put(self.record, text)
                with open(self.record, "rb") as f:
                    there = f.read()
                r = self.run_it()
                self.assertIn("cannot be read", r.stdout)
                after = self.tree()
                self.assertEqual(after.pop(os.path.relpath(self.record, self.home) + ".broken")[1], there)
                self.assertEqual({p for p in before if before[p] != after[p]}, {os.path.relpath(self.record, self.home)})
                self.assertEqual((self.origins("hook"), self.origins("rule")), ({"ours"}, {"unknown"}))
        self.put(self.record, "again")      # the first one is not lost
        self.run_it()
        self.assertTrue(os.path.exists(self.record + ".broken-2"))

    def test_one_that_a_newer_version_wrote(self):
        self.with_theirs()
        self.put(self.record, {"v": 2, "whatever": []})
        before = self.tree()
        for args in ((), ("--dry-run",)):
            r = self.run_it(*args, self.a, self.b, code=1)
            self.assertIn("newer", r.stderr)
            self.assertIn("nothing was changed", r.stderr)
            self.assertEqual(self.tree(), before)

    def test_one_that_cannot_be_opened_stops_it(self):
        # Another program has it for a moment: it is not broken, and putting it aside would lose what it knows.
        self.with_theirs()
        self.run_it()
        before = self.tree()
        real = open

        def held(path, *args, **kwargs):
            if os.path.normpath(path) == self.record:
                raise PermissionError("in use")
            return real(path, *args, **kwargs)
        with mock.patch.object(installed, "open", held, create=True):
            self.run_it(code=1)
        self.assertEqual(self.tree(), before)

    def test_units_of_a_kind_it_does_not_know_stay(self):
        self.empty()
        self.run_it()
        record = self.json(self.record)
        link = {"kind": "of-a-later-version", "path": "/x", "module": "core", "checkout": REPO, "origin": "ours"}
        self.put(self.record, {**record, "units": [link, *record["units"]]})
        self.prefs = ALL_ON.replace("module.parallel=on", "module.parallel=off")
        self.run_it()
        self.assertIn(link, self.units())

    def test_modules_that_does_not_agree_is_written_again(self):
        self.empty()
        self.run_it()
        path = os.path.join(self.config, "modules")
        with open(path, encoding="utf-8") as f:
            want = f.read()
        for spoil in (lambda: self.put(path, "guards=off\n"), lambda: os.unlink(path)):
            spoil()
            before = self.tree()
            path_in(self, path, self.run_it().stdout)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), want)
            self.assertEqual({p for p, x in self.tree().items() if before.get(p) != x}, {os.path.relpath(path, self.home)})

    def test_nothing_of_the_persons_goes_anywhere(self):
        self.with_theirs()
        digests = []
        for f in (self.a, self.b):
            with open(os.path.join(f, "settings.json"), "rb") as g:
                data = g.read()
            digests += [hashlib.new(h, data).hexdigest().encode() for h in ("md5", "sha1", "sha256")]
        out = self.run_it().stdout + self.run_it("--dry-run", self.a, self.b).stdout
        self.assertNotIn(KEY, out)
        for path, (_, what, _) in self.tree().items():
            if what is not None and os.path.basename(path) not in ("settings.json", "settings.json.bak"):
                for secret in (KEY.encode(), b"/usr/bin/mine", b"~/mine", *digests):
                    self.assertNotIn(secret, what, path)

    def test_the_guards_do_not_depend_on_it(self):
        self.with_theirs()
        self.run_it()
        good, want = self.json(self.record), self.settings(self.a)
        off = {**good, "modules": {**good["modules"], "guards": "off"}, "units": [u for u in good["units"] if u.get("script") not in GUARDS]}
        for record in (off, {**good, "units": []}, {**good, "units": [{**u, "origin": "there"} for u in good["units"]]}, "nonsense"):
            left = copy.deepcopy(want)
            left["hooks"]["PreToolUse"] = [g for g in left["hooks"]["PreToolUse"] if not any(s in str(g) for s in GUARDS)]
            self.write(self.a, left)
            self.put(self.record, record)
            self.run_it()
            self.assertEqual(flat(self.settings(self.a)), flat(want))


class TwoCheckouts(Case):
    def test_in_both_orders(self):
        for one, two in ((REPO, OTHER), (OTHER, REPO)):
            with self.subTest(first=one):
                self.empty()
                self.write(self.a, MINE)
                self.run_it(self.a, repo=one)
                self.run_it(self.a, repo=two)
                self.assertEqual({u["checkout"] for u in self.units()}, {two})
                self.assertEqual(list(self.json(self.record)["checkouts"]), [two])
                self.assertEqual(self.rule(self.a)["origin"], "there")      # what was there before both
                self.assertEqual({u["origin"] for u in self.units("rule", self.a) if u["rule"] != RULE}, {"ours"})
                now = self.settings(self.a)
                fate = {c: {installed.fate(u, installed.current(u, now), c, cs.ours(), [self.a]) for u in self.units()} for c in (one, two)}
                self.assertEqual(fate[one], {"keep"})
                self.assertIn("remove", fate[two])

    def test_what_only_the_first_one_put_stays_its_own(self):
        self.empty()
        real = cs.ours

        def more():
            got = real()
            got["permissions"]["deny"].append("Read(~/only-the-first/**)")
            return got
        with mock.patch.object(cs, "ours", more):
            self.run_it(self.a, repo=OTHER)
        self.run_it(self.a)
        self.assertEqual(self.rule(self.a, "Read(~/only-the-first/**)")["checkout"], OTHER)
        self.assertEqual(set(self.json(self.record)["checkouts"]), {REPO, OTHER})

    def test_another_checkout_from_before_the_record(self):
        self.empty()
        self.run_it(self.a, repo=OTHER)
        os.unlink(self.record)
        self.run_it(self.a)
        self.assertEqual({(u["kind"], u["origin"]) for u in self.units()}, {("hook", "ours"), ("setting", "ours"), ("rule", "unknown"), ("copy", "ours")})
        self.assertEqual({u["checkout"] for u in self.units()}, {REPO})

    def test_two_profiles_with_one_settings_file(self):
        self.empty()
        self.write(self.a, MINE)
        os.makedirs(self.b)
        try:
            os.symlink(os.path.join(self.a, "settings.json"), os.path.join(self.b, "settings.json"))
        except OSError:
            self.skipTest("this Windows user cannot make symbolic links")
        self.run_it()
        self.assertEqual({u["file"] for u in self.units()}, {os.path.join(self.a, n) for n in ("settings.json", "settings.json.bak")})
        self.assertEqual(len(self.units("hook")), len(cs.hooks_of(cs.ours())))
        before = self.tree(times=True)
        for folders in ((self.b,), (self.b, self.a)):       # by either name, the same units
            self.assertEqual(self.run_it(*folders).stdout, "")
            self.assertEqual(self.tree(times=True)[os.path.relpath(self.record, self.home)], before[os.path.relpath(self.record, self.home)])

    def test_a_profile_that_is_not_in_this_run_keeps_its_units(self):
        self.empty()
        self.run_it(self.a)
        before = self.units(folder=self.a)
        self.run_it(self.b)
        self.assertEqual(self.units(folder=self.a), before)
        self.assertTrue(self.units(folder=self.b))


class Fate(unittest.TestCase):
    """What uninstalling does with each unit."""
    FILE = os.path.join(os.path.realpath(tempfile.gettempdir()), "x", "settings.json")
    ROOTS = [os.path.dirname(FILE)]
    SOURCE = {"permissions": {"deny": ["Bash(x*)"]}, "remove": {"ask": ["Bash(x*)"]}, "plainSetting": True, "statusLine": {}, "hooks": {}, "_comment": ""}
    COMMAND = cmd("python3", REPO, "publish_gate.py")
    LINE = {"type": "command", "command": f'python3 -I "{REPO}/claude/statusline.py"'}

    def unit(self, kind, origin="ours", checkout=REPO, **what):
        return {"kind": kind, "file": self.FILE, "module": "core", "checkout": checkout, "origin": origin, **what}

    def hook(self, **how):
        return self.unit("hook", event="PreToolUse", matcher="Bash", script="publish_gate.py", command=self.COMMAND, **how)

    def setting(self, key="plainSetting", value=True, **how):
        return self.unit("setting", key=key, value=value, **how)

    def rule(self, name="ask", **how):
        return self.unit("rule", list=name, rule="Bash(x*)", **how)

    def check(self, *rows):
        for unit, now, want in rows:
            self.assertEqual(installed.fate(unit, now, REPO, self.SOURCE, self.ROOTS, confirmed=True), want, (unit, now))

    def test_ours(self):
        self.check((self.hook(), self.COMMAND, "remove"), (self.hook(), self.COMMAND + " --mine", "changed"), (self.hook(), None, "gone"),
                   (self.rule(), "Bash(x*)", "remove"), (self.rule(), None, "gone"),
                   (self.setting(), True, "remove"), (self.setting(), False, "changed"), (self.setting(), None, "gone"),
                   (self.setting(value=1), True, "changed"),
                   (self.setting("statusLine", self.LINE), self.LINE, "remove"),
                   (self.setting("statusLine", self.LINE), {**self.LINE, "padding": 1}, "changed"),
                   (self.unit("file"), {}, "remove"), (self.unit("file"), {"model": "x"}, "keep"), (self.unit("file"), None, "gone"))

    def test_there(self):
        for now in (True, None):
            self.check((self.rule(origin="there"), now and "Bash(x*)", "keep"), (self.setting(origin="there"), now, "keep"),
                       (self.hook(origin="there"), now and self.COMMAND, "keep"))

    def test_unknown_goes_only_if_it_points_here(self):
        foreign = cmd("python3", OTHER, "publish_gate.py")
        self.check((self.hook(origin="unknown"), self.COMMAND, "remove"), (self.hook(origin="unknown"), foreign, "keep"),
                   (self.hook(origin="unknown"), cmd("python3", REPO + "-two", "publish_gate.py"), "keep"),
                   (self.setting("statusLine", self.LINE, origin="unknown"), self.LINE, "remove"),
                   (self.rule(origin="unknown"), "Bash(x*)", "keep"), (self.setting(origin="unknown"), True, "keep"),
                   (self.hook(origin="unknown"), None, "gone"))

    def test_another_checkout(self):
        self.check((self.hook(checkout=OTHER), self.COMMAND, "keep"), (self.rule(checkout=OTHER), "Bash(x*)", "keep"))

    def test_a_tampered_record_does_not_take_what_is_not_ours(self):
        mine = "/usr/bin/mine"
        self.check(({**self.hook(), "command": mine}, mine, "keep"),
                   (self.setting("statusLine", {"command": mine}), {"command": mine}, "keep"),
                   ({**self.hook(), "command": "K=v" + self.COMMAND.replace('"', "")}, "K=v" + self.COMMAND.replace('"', ""), "remove"),
                   (self.unit("something"), True, "keep"),
                   ({**self.rule(), "file": "/elsewhere/settings.json"}, "Bash(x*)", "keep"),
                   ({**self.rule(), "file": os.path.join(self.ROOTS[0], "..", "settings.json")}, "Bash(x*)", "keep"),
                   ({**self.rule(), "rule": "Bash(mine*)"}, "Bash(mine*)", "keep"), (self.rule("allow"), "Bash(x*)", "keep"),
                   *((self.setting(k, {"a": 1}), {"a": 1}, "keep") for k in ("permissions", "hooks", "env", "_comment", "remove")))
        self.assertFalse(installed.points("/x" + REPO + "/claude/hooks/publish_gate.py", REPO))     # another folder that ends the same

    def test_a_guard_goes_only_if_the_person_confirmed_it(self):
        other = {**self.hook(), "script": "herdr_context.py", "command": cmd("python3", REPO, "herdr_context.py")}
        for origin in ("ours", "unknown"):
            for unit, confirmed, want in ((self.hook(), False, "keep"), (self.hook(), True, "remove"), (other, False, "remove")):
                unit = {**unit, "origin": origin}
                self.assertEqual(installed.fate(unit, unit["command"], REPO, self.SOURCE, self.ROOTS, confirmed=confirmed), want, (unit, confirmed))

    def test_a_deny_rule_goes_only_if_it_is_ours_and_the_person_confirmed_it(self):
        for origin, confirmed, want in (("ours", True, "remove"), ("ours", False, "keep"), ("there", True, "keep"), ("there", False, "keep"),
                                        ("unknown", True, "keep"), ("unknown", False, "keep")):
            self.assertEqual(installed.fate(self.rule("deny", origin=origin), "Bash(x*)", REPO, self.SOURCE, self.ROOTS, confirmed=confirmed), want, (origin, confirmed))
        self.assertEqual(installed.fate(self.rule("deny"), "Bash(x*)", REPO, self.SOURCE, self.ROOTS), "keep")     # a caller that says nothing has no confirmation
        self.assertEqual(installed.fate(self.rule("deny"), None, REPO, self.SOURCE, self.ROOTS, confirmed=True), "gone")
        self.assertEqual(installed.fate(self.rule("deny", checkout=OTHER), "Bash(x*)", REPO, self.SOURCE, self.ROOTS, confirmed=True), "keep")

    def test_what_there_is_now(self):
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": self.COMMAND + " x"},
                                                                          {"type": "command", "command": self.COMMAND}]}],
                              "Stop": [{"hooks": [{"type": "command", "command": self.COMMAND + " x"}]}]},
                    "permissions": {"ask": ["Bash(x*)"]}, "plainSetting": False}
        for unit, want in ((self.hook(), self.COMMAND), ({**self.hook(), "event": "Stop", "matcher": None}, self.COMMAND + " x"),
                           ({**self.hook(), "matcher": None}, None), (self.rule(), "Bash(x*)"), (self.rule("deny"), None),
                           (self.setting(), False), (self.setting("other"), None), (self.unit("file"), settings)):
            self.assertEqual(installed.current(unit, settings), want, unit)
            self.assertIsNone(installed.current(unit, None))

    def test_a_caller_that_does_not_say_where_we_install_takes_nothing_out(self):
        for unit in (self.hook(), self.rule(), self.setting(), self.unit("file")):
            self.assertEqual(installed.fate(unit, installed.current(unit, {}) or {}, REPO, self.SOURCE, confirmed=True), "keep")


if __name__ == "__main__":
    unittest.main()
