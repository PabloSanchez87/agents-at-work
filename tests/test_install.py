"""scripts/install.py, the whole list of scripts/link.sh and my-unlink, in a home of its own: put, put again, taken out, a failure
or a cut at every step. Each kind of thing one by
one: test_installed_units.py. The two scripts around it: test_scripts_a3.py and test_accounts_optional.py."""
import contextlib, io, json, os, re, shlex, shutil, signal, stat, subprocess, sys, tempfile, types, unittest
from unittest import mock
import _checkout
import _home
from _marks import slow
from _platform import posix_only, rmtree

ALL_ON = "".join(f"module.{m}=on\n" for m in ("guards", "parallel", "tests", "machines", "accounts", "codex", "versions"))
KEY = "sk-made-up-0123456789"       # a key of the person's, in env of settings.json
RULE = "Read(**/.env)"              # one of our deny rules
BEGIN = "<!-- my-herdr:start"


@posix_only("links and modes as Linux has them; native Windows has test_install_windows.py")
class Case(unittest.TestCase):
    case = ""       # which home it is about, for the message of a failure

    @classmethod
    def setUpClass(cls):
        cls.top = os.path.realpath(tempfile.mkdtemp())
        cls.addClassCleanup(rmtree, cls.top)
        cls.home = os.path.join(cls.top, "home")
        cls.env = _home.home_env(cls.home, {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "MY_HERDR_PYTHON": "",
                                            "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        cls.one, cls.two = (cls.checkout(name) for name in ("one", "two"))

    @classmethod
    def checkout(cls, name):
        path = os.path.join(cls.top, name)
        _checkout.make(path)
        _checkout.write(os.path.join(path, "herdr", "config", "settings.json"), '{"zoom": 1}\n')
        _checkout.write(os.path.join(path, "herdr", "themes", "a-theme.json"), "{}\n")
        cls.git(path, "init", "-q")
        return types.SimpleNamespace(path=path, program=_checkout.load(path, cls.env))

    @classmethod
    def git(cls, path, *args):
        return subprocess.run(["git", "-C", path, *args], env=cls.env, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL).stdout

    def setUp(self):
        self.start()

    def start(self, prefs=ALL_ON):
        """An empty home; prefs: what the person chose, "" for nothing."""
        rmtree(self.home)
        os.makedirs(self.home)
        for c in (self.one, self.two):
            for key in ("pull.rebase", "rebase.autoStash"):
                self.git(c.path, "config", "--local", "--unset", key)
        if prefs:
            self.put(".config/my-herdr/preferences", prefs)

    def at(self, name):
        return os.path.join(self.home, *name.split("/"))

    def put(self, name, what, mode=None):
        _checkout.write(self.at(name), what if isinstance(what, str) else json.dumps(what, indent=2) + "\n")
        if mode:
            os.chmod(self.at(name), mode)

    def link(self, name, target):
        os.makedirs(os.path.dirname(self.at(name)), exist_ok=True)
        os.symlink(target, self.at(name))

    def text(self, name):
        with open(self.at(name), encoding="utf-8", newline="") as f:
            return f.read()

    def json(self, name):
        return json.loads(self.text(name))

    def units(self):
        return self.json(".config/my-herdr/installed.json")["units"]

    def second(self, share=False):
        os.makedirs(self.at(".claude-two"))
        self.put(".config/my-herdr/second-profile", "~/.claude-two\n")
        if share:
            self.put(".config/my-herdr/share-memory", "")

    def memories(self, checkout=None):
        """The folders of the memory of this project in both profiles."""
        key = re.sub(r"[^A-Za-z0-9]", "-", (checkout or self.one).path)
        return [f"{profile}/projects/{key}/memory" for profile in (".claude", ".claude-two")]

    def tree(self):
        """{path: (mode, content, or target of a link)} of the home, and the git values of the checkouts. Not ~/.cache, which
        is not of the installer; the dates in the record, which are others in each run, as 0."""
        out = {}
        for top, folders, names in os.walk(self.home):
            if top == self.home and ".cache" in folders:
                folders.remove(".cache")
            for path in (os.path.join(top, n) for n in folders + names):
                mode = os.lstat(path).st_mode
                if stat.S_ISREG(mode):
                    with open(path, "rb") as f:
                        what = re.sub(rb',\s*"earlier": \d+', b"", re.sub(rb'"time": \d+', b'"time": 0', f.read()))
                else:
                    what = os.readlink(path) if stat.S_ISLNK(mode) else None
                out[os.path.relpath(path, self.home)] = stat.S_IMODE(mode), what
        for c in (self.one, self.two):
            out[c.path] = sorted(self.git(c.path, "config", "--local", "--list").splitlines())
        return out

    def run_it(self, *args, checkout=None, code=0, terminal=False, answer="y", confirmed=None, **env):
        """The program, in this process. terminal: a person is there, who answers; confirmed: the code of the guards."""
        program = (checkout or self.one).program
        program.claude_account._labels.clear()
        out, err, asked = io.StringIO(), io.StringIO(), []

        def reply(question):
            asked.append(question)
            return answer
        with mock.patch.dict(os.environ, {**self.env, **env}, clear=True), mock.patch.object(program.settings, "run_guards", lambda c: []), \
                mock.patch.object(program.modules, "at_terminal", lambda: terminal), mock.patch("builtins.input", reply), \
                mock.patch.object(program.modules, "confirm_guards_off", lambda lost: asked.append(lost) or confirmed), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = program.main(list(args))
        if code is not None:
            self.assertEqual(got, code, out.getvalue() + err.getvalue())
        return types.SimpleNamespace(code=got, out=out.getvalue(), err=err.getvalue(), asked=asked)

    def install(self, *args, **how):
        return self.run_it(*args, **how)

    def uninstall(self, *args, confirmed=True, **how):
        return self.run_it("--unlink", "--force", *args, confirmed=confirmed, **how)

    def a_second_profile_that_is_none_is_said(self):
        file = self.at(".config/my-herdr/second-profile")
        for text, why in ((b"\xff\xfe~\x00/\x00", "is not UTF-8"), (b"claude-two\n", "'claude-two' is not a full path"),
                          (b'"~/.claude"\r\n', "the second profile is the default one"), (b"", None), (b"\n~/.claude-two\n", None),
                          (b"\xef\xbb\xbf~/.claude-two\n", None)):
            self.start()
            os.makedirs(self.at(".claude-two"))
            with open(file, "wb") as f:
                f.write(text)
            err = self.install().err
            if why:
                self.assertRegex(err, f"WARNING: {re.escape(file)}.* {why}")
            else:
                self.assertNotIn(file, err)

    # The same on every platform: test_install_windows.py runs these too.

    def a_link_to_nothing_stops_them(self, names, link=None):
        """The installer and my-unlink. As a disk that is not mounted: what is there would come back with nobody knowing that it is ours.
        link: how it is made."""
        for name in names:
            for before in (True, False):
                with self.subTest(name, linked_before=before):
                    self.two_profiles()
                    for file, what in self.WRITTEN.items():
                        self.put(file, what)
                    if name not in self.WRITTEN:
                        os.makedirs(self.at(name), exist_ok=True)
                    if before:
                        self.move_away(name, link)
                    self.install()
                    if not before:
                        self.move_away(name, link)
                    os.rename(self.at("disk"), self.at("not mounted"))
                    was = self.tree()
                    for args in ((), ("--dry-run",), ("--unlink",), ("--unlink", "--force"), ("--unlink", "--force", "--dry-run")):
                        r = self.run_it(*args, confirmed=True, code=1)
                        self.assertIn(f"{self.one.program.installed.shown(self.at(name))} leads to nothing", r.err)
                        for said in ("Then run my-unlink again", "nothing was removed") if args[:1] == ("--unlink",) else ("Then run the installer again", "nothing was changed"):
                            self.assertIn(said, r.err)
                    self.same(self.tree(), was)
                    os.rename(self.at("not mounted"), self.at("disk"))
                    self.assertNotIn("deny rules", self.uninstall().out)
                    self.only_theirs()

    def move_away(self, name, link=None):
        os.makedirs(self.at("disk"))
        os.rename(self.at(name), self.at("disk/it"))
        (link or self.link)(name, self.at("disk/it"))

    def what_is_gone_with_no_link_does_not_stop_them(self, name):
        """Neither the file or the folder by itself, nor once the person takes the link away, as the message says."""
        for linked, again in ((linked, again) for linked in ("before", "after", "never") for again in (False, True)):
            with self.subTest(name, linked=linked, installed_again=again):
                self.two_profiles()
                self.put(".claude/settings.json", {})
                if linked == "before":
                    self.move_away(name)
                self.install()
                if linked == "after":
                    self.move_away(name)
                gone = self.at(name if linked == "never" else "disk")
                (rmtree if os.path.isdir(gone) else os.remove)(gone)
                if linked != "never":
                    self.uninstall(code=1)
                    self.one.program.claude_memory.remove_link(self.at(name))
                if again:
                    self.install()
                    self.assertNotIn("my-herdr changes:", self.install().out)
                    self.assertEqual(self.guards(), 4)
                self.uninstall()
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def herdr_had_its_settings(self):
        name = ".config/herdr-app/settings.json"
        self.everything_on()
        self.assertNotIn("stays: ", self.install().out)
        self.everything_on()
        self.put(name, '{"zoom": 3}')
        for args, said in ((("--dry-run",), 1), ((), 1), ((), 0)):       # only the first installation says it
            lines = [x for x in self.install(*args).out.splitlines() if x.startswith("stays: ")]
            self.assertEqual(len(lines), said, lines)
            for line in lines:
                self.assertTrue(line.startswith(f"stays: {self.at(name)}: herdr's configuration, as you have it"), line)
                self.assertIn("telemetry", line)
        self.assertEqual(self.text(name), '{"zoom": 3}')

    def a_new_computer_is_told_that_it_has_no_guards(self):
        broken = BEGIN + " (managed by my-herdr/scripts/link.sh) -->\nno end\n"
        self.two_profiles()
        self.put(".claude-two/CLAUDE.md", broken)
        err = self.install(code=1).err
        self.assertRegex(err, r"no guards yet in \S+[\\/]\.claude, \S+[\\/]\.claude-two\b")
        self.assertIn("nothing was changed", err)
        self.put(".claude-two/CLAUDE.md", "mine\n")
        self.install()
        self.put(".claude-two/CLAUDE.md", broken)
        self.assertNotIn("no guards yet", self.install(code=1).err)     # the ones of before are there
        self.start(ALL_ON.replace("module.guards=on", "module.guards=off"))
        self.put(".claude/CLAUDE.md", broken)
        self.assertNotIn("no guards yet", self.install(code=1).err)     # the person's choice
        for content in ("{broken", "[]"):       # Claude Code reads no hook in it either; the other profile is still counted
            for name in (".claude", ".claude-two"):
                with self.subTest(content, profile=name):
                    self.two_profiles()
                    self.put(name + "/settings.json", content)
                    self.assertRegex(self.install(code=1).err, r"no guards yet in \S+[\\/]\.claude, \S+[\\/]\.claude-two:")
        self.two_profiles()
        self.install()
        self.put(".claude-two/settings.json", "{broken")
        self.assertRegex(self.install(code=1).err, r"no guards yet in \S+[\\/]\.claude-two:")
        with mock.patch.object(self.one.program.modules, "read_settings", side_effect=PermissionError(13, "Permission denied")):
            self.assertNotIn("no guards yet", self.install(code=1).err)     # nobody knows

    def the_order_that_the_error_of_utf_16_gives(self):
        """A quote in the path does not end the one around it, in PowerShell or in sh."""
        self.start()
        program, path = self.one.program, self.at("O'Brien.md")
        with open(path, "wb") as f:
            f.write(b"\xff\xfe" + "mine\n".encode("utf-16-le"))
        for windows, quoted in ((True, "'" + path.replace("'", "''") + "'"), (False, shlex.quote(path))):
            with self.subTest(windows=windows), mock.patch.object(program, "WINDOWS", windows), self.assertRaises(ValueError) as e:
                program.Todo({}, False).block(path, "ours")
            self.assertIn(quoted, str(e.exception))

    def a_file_in_utf_16_stops_it(self):
        """What > writes in PowerShell 5.1. Our block is UTF-8: one file cannot be both."""
        for name in (".claude/CLAUDE.md", ".codex/AGENTS.md"):
            for mark, codec in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
                with self.subTest(name, codec=codec):
                    self.two_profiles()
                    with open(self.at(name), "wb") as f:
                        f.write(mark + "mine\r\n".encode(codec))
                    before, codex = self.tree(), name.startswith(".codex")
                    err = self.install(code=0 if codex else 1).err      # Codex is apart: that file stays, and the rest is installed
                    self.assertRegex(err, re.escape(name).replace("/", r"[\\/]") + " is saved as UTF-16.* Save it as UTF-8 .*and run the installer again")
                    after = self.tree()
                    self.same({name: after[name]} if codex else after, {name: before[name]} if codex else before)

    def what_a_checkout_that_is_gone_left(self):
        mods, installer = ".config/herdr-app/mods/", "link.ps1" if os.name == "nt" else "link.sh"
        self.everything_on()
        third = self.checkout("moved")
        os.makedirs(os.path.join(third.path, "herdr", "mods", "gone"))
        self.install(checkout=third)
        self.link(mods + "gone", os.path.join(third.path, "herdr", "mods", "gone"))

        def with_it(units):
            like = next(u for u in units if u["kind"] == "link" and u["path"] == self.at(mods + "my-files"))
            units.append({**like, "path": self.at(mods + "gone"), "target": like["target"].replace("my-files", "gone")})
        self.record(with_it)
        rmtree(third.path)
        self.assertIn(f"scripts/{installer} of a checkout that is, and then its my-unlink, take it out", self.run_it("--unlink").out)
        self.install()      # the same one in another folder, without that mod
        out = self.uninstall().out
        self.assertIn(f"is no longer on disk, and this checkout does not have what it put: take it out by hand: {self.at(mods + 'gone')}", out)
        self.assertNotIn("take it out\n", out)

    # ---------- What there is in the home before ----------

    def everything_on(self):
        self.start()

    def nothing_chosen(self):
        self.start("")

    def two_profiles(self):
        self.start()
        os.makedirs(self.at(".claude"))
        os.makedirs(self.at(".codex"))
        self.second()

    def shared_memory(self):
        self.two_profiles()
        self.put(".config/my-herdr/share-memory", "")

    def full(self):
        """A person who has things of their own in every place we write in."""
        self.two_profiles()
        ours = self.one.program.settings.ours()
        self.put(".claude/settings.json", {
            "env": {"MADE_UP_KEY": KEY}, "statusLine": {"type": "command", "command": "/usr/bin/mine"},
            "permissions": {"deny": ["Read(~/mine/**)", RULE], "ask": ["Bash(mine*)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"K={KEY} /usr/bin/mine"}]}]}}, 0o600)
        self.put(".claude-two/settings.json", {"permissions": {"deny": ours["permissions"]["deny"]}})
        for name in (".claude/settings.json.bak", ".claude/CLAUDE.md.bak", ".claude-two/CLAUDE.md.bak", ".codex/AGENTS.md.bak"):
            self.put(name, "a copy of theirs")
        self.put(".claude/CLAUDE.md", "mine\n\nwithout a last line break")
        self.put("dotfiles/claude.md", "in my dotfiles\n")
        self.link(".claude-two/CLAUDE.md", "../dotfiles/claude.md")
        self.put(".codex/AGENTS.md", "mine too\n")
        self.put(".claude/skills/mine/SKILL.md", "mine")
        self.put(".claude/skills/herdr/SKILL.md", "a skill of theirs with one of our names")
        self.put("tools/fric", "#!/bin/sh\n")
        self.link(".local/bin/fric", "../../tools/fric")
        self.put(".local/bin/my-env", "#!/bin/sh\necho mine\n", 0o755)
        self.put(".config/herdr-app/programs.json", {"programs": {"lazygit": {"name": "Git"}}, "shells": ["xonsh"]})
        self.put(".config/herdr-app/settings.json", '{"zoom": 1.5}\n')
        self.link(".config/herdr-app/themes/a-theme.json", "/nowhere/their-theme.json")

    WRITTEN = {".claude/settings.json": {"model": "mine", "permissions": {"deny": [RULE]}}, ".claude/CLAUDE.md": "mine\n", ".codex/AGENTS.md": "mine too\n",
               ".config/herdr-app/programs.json": {"programs": {"lazygit": {"name": "Git"}}}}

    def renamed(self, how, linked, theirs=True):
        """An installation, and then what the person does with each file we write in: moves it, with a link to it in its place, or makes a
        file again of what was a link (linked: it was one). theirs: it had something of theirs before us."""
        self.two_profiles()
        for n, (name, what) in enumerate(self.WRITTEN.items()):
            what = what if theirs else "" if name.endswith(".md") else {}
            if linked:
                self.put(f"dotfiles/{n}", what)
                self.link(name, self.at(f"dotfiles/{n}"))
            elif theirs:
                self.put(name, what)
        self.install()
        for n, name in enumerate(self.WRITTEN):
            here, there = self.at(name), self.at(f"dotfiles/{n}-now")
            os.makedirs(os.path.dirname(there), exist_ok=True)
            os.replace(os.path.realpath(here), there)
            if how == "moved":
                with contextlib.suppress(FileNotFoundError):
                    os.remove(here)
                os.symlink(there, here)
            else:
                os.replace(there, here)

    def only_theirs(self, theirs=True):
        """That nothing of ours is left in those files, nor beside them."""
        for name, what in self.WRITTEN.items():
            if os.path.exists(self.at(name)):
                got = self.json(name) if name.endswith(".json") else self.text(name)
                self.assertEqual(got, what if theirs else {} if name.endswith(".json") else "", name)
            else:
                self.assertFalse(theirs or os.path.islink(self.at(name)), name)
        self.assertEqual([p for p in self.tree() if p.endswith((".bak", "installed.json", ".before-my-herdr"))], [])

    STARTS = ("everything_on", "nothing_chosen", "two_profiles", "shared_memory", "full")

    def each(self, *names):
        for self.case in names or self.STARTS:
            getattr(self, self.case)()
            yield self.case

    def same(self, got, want, msg=None):
        """Two trees. Not assertEqual: the text it makes of two that are this big takes minutes."""
        other = [f"{p}: {str(got.get(p))[:200]}, and not {str(want.get(p))[:200]}" for p in sorted({*got, *want}) if got.get(p) != want.get(p)]
        self.assertFalse(other, msg)

    def _formatMessage(self, msg, standard):
        return f"[{self.case}] {super()._formatMessage(msg, standard)}"

    def theirs(self, tree):
        """The tree to compare with the one before us: a JSON comes back with the same content, not with its line breaks."""
        return {p: (x[0], json.loads(x[1])) if p.endswith("settings.json") and isinstance(x, tuple) and x[1] and x[1][:1] == b"{" else x
                for p, x in tree.items()}

    def guards(self, name=".claude/settings.json"):
        """How many of the guards a settings file has."""
        text = self.text(name) if os.path.isfile(self.at(name)) else ""
        return sum(guard in text for guard in self.one.program.modules.hook_names(self.one.program.modules.load(), "guards"))

    def record(self, change):
        """Somebody edits the record by hand."""
        record = self.json(".config/my-herdr/installed.json")
        change(record["units"])
        self.put(".config/my-herdr/installed.json", record)


class Cycle(Case):
    def test_out_it_is_as_it_was(self):
        for name in self.each():
            before = self.tree()
            for terminal in (False, True):      # at a terminal, what is theirs is replaced too: they say yes
                self.install(terminal=terminal)
                self.assertGreater(len(self.tree()), len(before) + 30)
                if name == "full":
                    self.assertEqual(os.readlink(self.at(".local/bin/fric")) == "../../tools/fric", not terminal)
                r = self.uninstall()
                after = self.theirs(self.tree())
                if name == "shared_memory":     # each profile keeps its folder of the memory, empty here
                    for path in (p for m in self.memories() for p in (m, os.path.dirname(m), os.path.dirname(os.path.dirname(m)))):
                        self.assertEqual(os.listdir(self.at(path)), [] if path.endswith("memory") else mock.ANY)
                        after.pop(path)
                    before = {p: x for p, x in before.items() if "/projects" not in p}
                self.same(after, self.theirs(before), r.out)

    def test_the_second_time_nothing_changes_and_nothing_is_said(self):
        for _ in self.each():
            self.install()
            before = self.tree()
            for args in ((), ("--dry-run",)):
                self.assertNotIn("my-herdr changes", self.install(*args).out)
                self.same(self.tree(), before)

    def test_the_preview_is_what_happens(self):
        for _ in self.each():
            for run, args in ((self.install, ()), (self.uninstall, ())):
                before = self.tree()
                shown = run("--dry-run", *args).out
                self.same(self.tree(), before)
                self.assertIn("\nThis was --dry-run: nothing was ", shown)
                shown = re.split("\nstays:|\nThis was --dry-run", shown[shown.index("my-herdr changes"):])[0].strip()
                r = run(*args)
                self.assertIn(shown, r.out)
                after = self.tree()
                for path in {p for p in {*before, *after} if before.get(p) != after.get(p)}:
                    path = {"dotfiles/claude.md": ".claude-two/CLAUDE.md"}.get(path, path)      # as the person knows it
                    folder, name = os.path.split(os.path.join(self.home, path))
                    self.assertTrue(os.path.join(folder, name) in shown or re.search(rf"{re.escape(folder)}: \d+ new links?: .*\b{re.escape(name)}\b", shown), path)

    def test_the_dry_run_does_not_even_take_the_lock(self):
        self.start("")
        self.install("--dry-run")
        self.assertEqual(os.listdir(self.home), [])

    def test_it_says_when_there_is_nothing_to_change(self):
        said = "Nothing to change: all of it was already installed."
        self.start("")
        self.assertNotIn(said, self.install().out)
        for args in ((), ("--dry-run",)):
            self.assertIn(said, self.install(*args).out)
        self.assertNotIn("Installed for every", self.install().out)

    def test_it_says_how_it_ended(self):
        self.start("")
        self.assertIn("This was --dry-run: nothing was written.", self.install("--dry-run").out)
        with mock.patch("shutil.which", lambda name, *_, **__: None if name in ("claude", "hc") else name):
            self.assertIn("not found on the PATH of this terminal: claude (Claude Code) and hc (herdr)", self.install().err)
        self.assertIn("This was --dry-run: nothing was removed.", self.uninstall("--dry-run").out)
        self.assertIn("Uninstalled. Start again", self.uninstall().out)
        self.assertNotIn("Uninstalled.", self.uninstall().out)

    def test_a_computer_from_before_the_record(self):
        for name in self.each():
            self.install()
            os.remove(self.at(".config/my-herdr/installed.json"))
            before = self.tree()
            r = self.install(terminal=name != "full")       # there it asks about what is theirs
            after = self.tree()
            self.assertEqual({p for p in {*before, *after} if before.get(p) != after.get(p)}, {".config/my-herdr/installed.json"})
            self.assertEqual(r.asked, [])
            origins = {u["kind"]: u["origin"] for u in self.units() if u["kind"] in ("rule", "link", "block", "hook")}
            self.assertEqual(origins, {"rule": "unknown", "link": "ours", "block": "ours", "hook": "ours"})

    def test_a_key_of_the_persons_goes_nowhere(self):
        self.full()
        out = self.install().out + self.uninstall("--dry-run").out
        self.assertNotIn(KEY, out)
        with_it = {p for p, x in self.tree().items() if isinstance(x, tuple) and isinstance(x[1], bytes) and KEY.encode() in x[1]}
        self.assertEqual(with_it, {".claude/settings.json", ".claude/settings.json.bak"})

    def test_one_skills_folder_for_two_profiles_and_codex(self):
        """Reached by three names through links, it is one."""
        herdr, off = self.at(".claude/skills/herdr"), ALL_ON.replace("module.tests=on", "module.tests=off")
        for codex in (False, True):
            with self.subTest(codex=codex):
                self.two_profiles()
                os.makedirs(self.at(".claude/skills"))
                self.link(".claude-two/skills", "../.claude/skills")
                if codex:
                    self.link(".codex/skills", "../.claude/skills")
                before = self.tree()
                r = self.install()
                self.assertNotRegex(r.err, "WARNING(?!: not found on the PATH of this terminal)")      # claude and hc may not be here
                self.assertRegex(r.out, re.escape(self.at(".claude/skills")) + ": 8 new links: ")
                self.assertNotIn("my-herdr changes", self.install().out)
                os.remove(herdr)        # one that is missing
                self.install()
                self.assertTrue(os.path.islink(herdr))
                self.put(".config/my-herdr/preferences", off)       # one that goes
                self.install()
                self.assertFalse(os.path.lexists(self.at(".claude/skills/my-tests")))
                self.put(".config/my-herdr/preferences", ALL_ON)
                self.install()
                self.uninstall("--dry-run")
                self.uninstall()
                self.same(self.tree(), before)

    def test_the_skills_folder_of_the_second_profile_became_a_link_to_the_first(self):
        self.two_profiles()
        self.install()
        rmtree(self.at(".claude-two/skills"))
        self.link(".claude-two/skills", "../.claude/skills")
        for spoil in (lambda: None, lambda: os.remove(self.at(".config/my-herdr/installed.json"))):
            self.install()
            spoil()
            self.uninstall()
            self.assertEqual([p for p in self.tree() if "/skills/" in p], [])

    def test_a_skills_folder_in_the_dotfiles(self):
        self.two_profiles()
        os.makedirs(self.at("dotfiles/skills"))
        self.link(".claude/skills", "../dotfiles/skills")
        before = self.tree()
        self.install()
        self.assertTrue(os.path.islink(self.at("dotfiles/skills/herdr")))
        self.uninstall()
        self.same(self.tree(), before)

    def test_a_rule_we_no_longer_want_that_the_person_already_had(self):
        rules = ["Bash(git push --force*)", "Bash(mine*)"]
        self.everything_on()
        self.put(".claude/settings.json", {"permissions": {"ask": rules}})
        before = self.tree()
        for _ in range(2):      # the later runs leave it too
            self.install()
            self.assertEqual(self.json(".claude/settings.json")["permissions"]["ask"], rules)
        self.assertEqual({u["origin"] for u in self.units() if u.get("rule") == rules[0]}, {"there"})
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))
        self.install()          # on a computer from before the record it is one of ours of then
        settings = self.json(".claude/settings.json")
        os.remove(self.at(".config/my-herdr/installed.json"))
        self.install()
        self.assertEqual(self.json(".claude/settings.json")["permissions"]["ask"], rules[1:])
        self.assertIn(rules[0], settings["permissions"]["ask"])

    def test_two_checkouts(self):
        for name in self.each("everything_on", "two_profiles", "full"):
            before = self.tree()
            for first, last in ((self.one, self.two), (self.two, self.one)):
                self.install(checkout=first)
                self.install(checkout=last)
                now = self.tree()
                r = self.uninstall(checkout=first)      # what is there is the other's now
                self.assertIn("another checkout of my-herdr is installed", r.out)
                after = self.tree()
                self.assertEqual({p for p in {*now, *after} if now.get(p) != after.get(p)}, {".config/my-herdr/installed.json", first.path})
                self.assertEqual({u["checkout"] for u in self.units()}, {last.path})
                self.uninstall(checkout=last)
                self.same(self.theirs(self.tree()), self.theirs(before))

    def test_two_profiles_with_one_claude_md(self):
        self.two_profiles()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.link(".claude-two/CLAUDE.md", "../.claude/CLAUDE.md")
        before = self.tree()
        self.install()
        self.assertEqual(self.text(".claude/CLAUDE.md").count(BEGIN), 1)
        self.uninstall()
        self.same(self.tree(), before)

    def test_which_modules_are_installed_is_still_the_others_to_say(self):
        self.everything_on()
        self.install(checkout=self.one)
        self.install(checkout=self.two)
        os.remove(self.at(".local/bin/fric"))
        self.link(".local/bin/fric", os.path.join(self.one.path, "scripts", "fric.sh"))
        os.remove(self.at(".claude/settings.json"))
        self.uninstall(checkout=self.one)
        self.assertFalse(os.path.lexists(self.at(".local/bin/fric")))
        self.assertTrue(os.path.exists(self.at(".config/my-herdr/modules")))

    def test_no_note_of_a_shared_memory_is_lost(self):
        self.shared_memory()
        main, second = self.memories()
        self.put(main + "/a.md", "from the first")
        self.put(second + "/b.md", "from the second")
        self.install()
        self.put(second + "/c.md", "written from the second")
        self.put(main + "/d.md", "written from the first")
        r = self.uninstall()
        self.assertFalse(os.path.islink(self.at(second)))
        for folder in (main, second):
            self.assertEqual(sorted(os.listdir(self.at(folder))), ["a.md", "b.md", "c.md", "d.md"])
        # The copies made when both were merged stay too, and it says where.
        copies = [os.path.join(self.at(f), n) for f in (os.path.dirname(main), os.path.dirname(second))
                  for n in os.listdir(self.at(f)) if n.startswith("memory.bak-")]
        self.assertEqual(len(copies), 2)
        for path in copies:
            self.assertIn(f"stays: {path} (a copy of a Claude memory", r.out)
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))


class SecondProfile(Case):
    @slow
    def test_one_that_is_none_is_said(self):
        self.a_second_profile_that_is_none_is_said()


class Questions(Case):
    def test_go_on(self):
        self.nothing_chosen()
        before = self.tree()
        r = self.install(terminal=True, answer="", code=1)
        self.assertEqual(len(r.asked), 1)
        self.same(self.tree(), before)
        self.assertIn("nothing was changed", r.err)
        self.assertEqual(self.install("--dry-run", terminal=True).asked, [])
        self.assertEqual(len(self.install(terminal=True).asked), 1)
        # Not the first time any more: only for something of the person's.
        self.put(".config/my-herdr/preferences", "module.machines=on\n")
        self.assertEqual(self.install(terminal=True).asked, [])
        os.remove(self.at(".local/bin/fric"))
        self.link(".local/bin/fric", "/theirs/fric")
        self.assertEqual(len(self.install(terminal=True, answer="no", code=1).asked), 1)
        self.assertEqual(os.readlink(self.at(".local/bin/fric")), "/theirs/fric")

    def test_herdr_had_its_settings(self):
        self.herdr_had_its_settings()

    def test_a_new_computer_is_told_that_it_has_no_guards(self):
        self.a_new_computer_is_told_that_it_has_no_guards()

    def test_a_file_in_utf_16_stops_it(self):
        self.a_file_in_utf_16_stops_it()

    def test_the_order_that_the_error_of_utf_16_gives(self):
        self.the_order_that_the_error_of_utf_16_gives()

    def test_a_second_profile_that_cannot_be_read_is_said_and_the_rest_goes_on(self):
        if not os.geteuid():
            self.skipTest("root reads every file")
        self.everything_on()
        self.put(".config/my-herdr/second-profile", "~/.claude-two\n")
        os.chmod(self.at(".config/my-herdr/second-profile"), 0)
        self.assertRegex(self.install().err, "WARNING: .*second-profile cannot be read .*: no second profile")
        self.assertTrue(self.guards())

    def test_what_was_written_before_the_list_is_said(self):
        """The second profile found once, on a computer from before it could be configured."""
        for spoil, how in ((lambda: self.put(".claude/settings.json", "{broken"), {}), (lambda: None, {"terminal": True, "answer": "n"})):
            self.everything_on()
            self.install()
            shutil.copytree(self.at(".claude"), self.at(".claude-personal"), symlinks=True)
            os.remove(self.at(".config/my-herdr/installed.json"))
            os.remove(self.at(".config/my-herdr/modules"))
            spoil()
            r = self.install(code=1, **how)
            self.assertTrue(os.path.exists(self.at(".config/my-herdr/second-profile")))
            self.assertNotIn("nothing was changed", r.err)
            self.assertIn(f"nothing else was changed (it had written {self.at('.config/my-herdr/second-profile')})", r.err)

    def test_what_is_of_the_persons_in_one_of_our_places_is_named_and_left_alone(self):
        self.full()
        r = self.install()
        for name, why in ((".local/bin/my-env", "exists and is not a link"), (".claude/skills/herdr", "exists and is not a link"),
                          (".local/bin/fric", "links somewhere else"), (".config/herdr-app/themes/a-theme.json", "links somewhere else")):
            self.assertIn(f"WARNING: {self.at(name)} {why}; leaving it alone", r.err)
        self.assertEqual(self.text(".local/bin/my-env"), "#!/bin/sh\necho mine\n")
        self.assertEqual(os.readlink(self.at(".local/bin/fric")), "../../tools/fric")
        self.assertFalse({u["path"] for u in self.units() if u["kind"] == "link"} & {self.at(".local/bin/my-env"), self.at(".local/bin/fric")})

    def test_on_native_windows_what_stays_is_named_too(self):
        """Its layouts and keys.json are hard links, which Linux can make too."""
        self.everything_on()
        program, app = self.one.program, self.at(".config/herdr-app")

        def put(had, kind, name, source, listed=()):
            todo = program.Todo(had, False, listed)
            with mock.patch.object(program, "WINDOWS", True), contextlib.redirect_stderr(io.StringIO()) as err:
                program.put(todo, kind, os.path.join(app, *name.split("/")), source)
            program.installed.run(todo.ops)
            return todo, err.getvalue()
        layout, keys = ("layout", "layouts/my.json", "herdr/layouts/my.json"), ("config", "keys.json", "herdr/config/keys.json")
        for path in ("layouts/my.json", "keys.json"):
            self.put(".config/herdr-app/" + path, '{"mine": 1}')
        todo, err = put({}, *layout)
        self.assertEqual((todo.units, todo.ops, todo.places), ([], [], []))
        self.assertIn(f"WARNING: {app}/layouts/my.json is not as my-herdr has it; leaving it alone", err)
        todo, err = put({}, *keys)
        self.assertEqual((err, self.text(".config/herdr-app/keys.json.before-my-herdr")), ("", '{"mine": 1}'))
        todo, err = put({}, *layout, listed=program.installed.listed_before(app) | {os.path.join(app, "layouts", "my.json")})
        self.assertEqual((err, len(todo.ops)), ("", 2))         # an older link.ps1 had written it down as its own
        had = {program.installed.identity(u): u for u in todo.units}
        self.assertEqual(put(had, *layout)[1], "")
        os.remove(os.path.join(app, "layouts", "my.json"))      # an edit in the app's folder that makes another file
        self.put(".config/herdr-app/layouts/my.json", '{"edited": 1}')
        todo, err = put(had, *layout)
        self.assertIn("layouts/my.json is not as my-herdr has it", err)
        self.assertEqual((todo.ops, self.text(".config/herdr-app/layouts/my.json")), ([], '{"edited": 1}'))

    def test_on_native_windows_the_hard_links_go(self):
        self.everything_on()
        before, program, names = self.tree(), self.one.program, ("layouts/my.json", "keys.json")
        self.install()
        for name in names:
            path = self.at(".config/herdr-app/" + name)
            os.replace(shutil.copy(path, path + ".new"), path)

        def change(units):
            for u in units:
                if u.get("path") in [self.at(".config/herdr-app/" + name) for name in names]:
                    u.update(kind="hardlink", digest=program.installed.digest(b"{}"))
        self.record(change)
        with mock.patch.object(program, "WINDOWS", True):
            links = program.hard_links(self.at(".config/herdr-app"))
        with mock.patch.object(program, "hard_links", return_value=links):      # the rest as Linux has it
            self.uninstall()
        self.same(self.tree(), before)

    def test_the_files_that_go_whole_are_a_closed_list(self):
        """On native Windows, also the launchers, the copied themes and the lists of an older link.ps1, by their names."""
        program = self.one.program
        self.assertEqual(program.whole_files("/app", "bin"), ["/app/settings.json"])
        self.assertEqual(program.whole_files("/app"), ["/app/settings.json", "/app/themes/a-theme.json"])      # Windows' one, from WSL
        with mock.patch.object(program, "WINDOWS", True):
            files = set(program.whole_files("/app", "bin"))
        self.assertLessEqual({"/app/settings.json", "/app/themes/a-theme.json", "/app/layouts/.my-herdr-links", "/app/layouts/.mi-herdr-links",
                              "bin/fric", "bin/fric.cmd", "bin/my-version", "bin/my-version.cmd", "bin/my-unlink", "bin/my-unlink.cmd"}, files)
        self.assertFalse(files & {"bin/my-try", "/app/keys.json", "/app/layouts/my.json"})     # not there, or hard links
        self.assertEqual(len(files), 4 + 2 * sum(r.kind == "command" and r.platform != "posix" for r in program.modules.load()))
        self.assertEqual(program.hard_links("/app"), [])
        with mock.patch.object(program, "WINDOWS", True):
            self.assertEqual(set(program.hard_links("/app")), {"/app/layouts/my.json", "/app/keys.json"})

    def test_a_link_in_codex_that_is_theirs_stays_also_at_a_terminal(self):
        self.two_profiles()
        self.link(".codex/skills/my-tests", "/theirs/my-tests")
        self.assertIn("links somewhere else", self.install(terminal=True).err)
        self.assertEqual(os.readlink(self.at(".codex/skills/my-tests")), "/theirs/my-tests")

    def test_the_guards_need_the_code(self):
        self.everything_on()
        self.install()
        before = self.tree()
        r = self.run_it("--unlink", code=1)
        self.assertIn("would have no publish gate and no remote gate and no secrets guard and no shared checkout", r.err)
        for confirmed in (None, False):
            r = self.uninstall(confirmed=confirmed, code=1)
            self.assertIn("needs a person", r.err)
            self.assertEqual(len(r.asked), 1)
        self.same(self.tree(), before)
        r = self.uninstall("--dry-run", confirmed=None)
        self.assertEqual(r.asked, [])
        self.same(self.tree(), before)
        self.assertIn("asks for a code first", r.out)

    def test_our_deny_rules_go_only_with_the_code(self):
        self.everything_on()
        self.install()
        settings = self.json(".claude/settings.json")
        guards = self.one.program.modules.hook_names(self.one.program.modules.load(), "guards")
        for name in guards:     # another checkout's guards are there: nothing is lost
            self.put(f"old/claude/hooks/{name}", "")
            settings["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": f'python3 "{self.at("old")}/claude/hooks/{name}"'}]})
        self.put(".claude/settings.json", settings)
        deny = settings["permissions"]["deny"]
        for args, confirmed in (((), None), (("--force",), None)):
            r = self.run_it("--unlink", *args, confirmed=confirmed)
            self.assertEqual(self.json(".claude/settings.json")["permissions"]["deny"], deny)
            self.assertIn(f"stays: {len(deny)} deny rules in {self.at('.claude/settings.json')}: my-unlink --force", r.out)
            self.assertEqual({u["kind"] for u in self.units()} - {"folder"}, {"rule"})      # it still knows they are ours
        self.assertEqual(len(self.uninstall().asked), 1)
        self.assertNotIn("permissions", self.json(".claude/settings.json"))
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))


class Uninstall(Case):
    def test_without_a_record_the_rule_of_always(self):
        for state, spoil in (("missing", os.remove), ("broken", lambda p: self.put(".config/my-herdr/installed.json", '{"v": 1, "uni')),
                             ("newer", lambda p: self.put(".config/my-herdr/installed.json", '{"v": 99}'))):
            with self.subTest(state):
                self.two_profiles()
                self.put(".claude/CLAUDE.md", "mine\n")
                self.install()
                deny = self.json(".claude/settings.json")["permissions"]["deny"]
                spoil(self.at(".config/my-herdr/installed.json"))
                r = self.uninstall()
                self.assertEqual([p for p, x in self.tree().items() if isinstance(x, tuple) and isinstance(x[1], str)], [])     # no link
                self.assertEqual(self.json(".claude/settings.json"), {"permissions": {"deny": deny}})      # they may be the person's
                self.assertEqual(self.text(".claude/CLAUDE.md"), "mine\n")
                self.assertFalse(os.path.exists(self.at(".codex/AGENTS.md")))
                self.assertEqual("that file stays" in r.err, state != "missing")
                self.assertEqual(os.path.exists(self.at(".config/my-herdr/installed.json")), state != "missing")
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/modules")))

    def test_what_the_person_changed_stays_and_it_is_said(self):
        self.two_profiles()
        self.install()
        settings = self.json(".claude/settings.json")
        hook = next(h for g in settings["hooks"]["PreToolUse"] for h in g["hooks"] if "zsh_words" in h["command"])
        hook["command"] += " --mine"
        self.put(".claude/settings.json", settings)
        self.put(".config/herdr-app/settings.json", '{"zoom": 2}\n')
        os.remove(self.at(".local/bin/fric"))
        self.link(".local/bin/fric", "/theirs/fric")
        r = self.uninstall()
        self.assertEqual(self.json(".claude/settings.json"), {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}})
        self.assertEqual(self.json(".config/herdr-app/settings.json"), {"zoom": 2})
        self.assertEqual(os.readlink(self.at(".local/bin/fric")), "/theirs/fric")
        for line in (f"the PreToolUse hook zsh_words.py in {self.at('.claude/settings.json')}: it is not as my-herdr left it",
                     f"{self.at('.local/bin/fric')}: it is not as my-herdr left it",
                     f"{self.at('.config/herdr-app/settings.json')}: it is herdr's configuration", f"{self.at('.config/my-herdr')} (your choices)"):
            self.assertIn("stays: " + line, r.out)

    def test_a_read_only_file_stops_it_whole_and_says_which(self):
        for name in self.each("full"):
            self.install()
            for file in (".claude/CLAUDE.md", "dotfiles/claude.md", ".codex/AGENTS.md", ".claude-two/settings.json", ".config/herdr-app/programs.json"):
                mode = stat.S_IMODE(os.stat(self.at(file)).st_mode)
                os.chmod(self.at(file), 0o400)
                before = self.tree()
                r = self.uninstall(code=1)
                self.assertIn(os.path.basename(file), r.err)
                self.assertIn("nothing was removed", r.err)
                self.same(self.tree(), before)
                os.chmod(self.at(file), mode)
            self.uninstall()

    def test_an_empty_folder_that_cannot_be_removed_stays_and_it_is_said(self):
        self.everything_on()
        self.install()
        real, busy = os.rmdir, self.at(".config/herdr-app/mods")

        def rmdir(path, **how):
            if path == busy:
                raise PermissionError(13, "in use")
            real(path, **how)
        with mock.patch.object(os, "rmdir", rmdir), mock.patch.object(self.one.program.installed.time, "sleep"):
            r = self.uninstall()
        self.assertIn(f"stays: {busy}: it is empty, but it could not be removed", r.out)
        self.assertIn(f"stays: {self.at('.config/herdr-app')}: it only has what could not be removed", r.out)
        self.assertFalse(os.path.exists(self.at(".local")))

    def test_a_file_we_write_in_became_a_link_or_a_file_again(self):
        """One file has one name in the record, the one of now: a second installation has nothing to do, and my-unlink leaves what is theirs."""
        for linked, how in ((False, "moved"), (True, "moved"), (True, "a file again")):
            for theirs in (True, False):
                for times in (0, 2):
                    with self.subTest(how, linked=linked, theirs=theirs, installed_again=times):
                        self.renamed(how, linked, theirs)
                        for again in range(times):
                            out = self.install().out
                        if times:
                            self.assertNotIn("my-herdr changes:", out)
                            files = [u["file"] for u in self.units() if u["kind"] in ("hook", "rule", "setting", "entry", "block")]
                            self.assertEqual([f for f in files if f != os.path.realpath(f) or not os.path.isfile(f)], [])
                            self.assertEqual({u["origin"] for u in self.units() if u.get("rule") == RULE and "two" not in u["file"]}, {"there" if theirs else "ours"})
                        out = self.uninstall().out
                        self.assertNotIn("deny rules", out)
                        self.only_theirs(theirs)

    def test_a_link_that_leads_to_another_file_of_theirs(self):
        """What the record says of the one of before is not said of this one: a rule there that is as one of ours is theirs."""
        name, other = ".claude/settings.json", {"model": "mine", "permissions": {"deny": [RULE]}}
        for linked in (False, True):
            for times in (0, 2):
                with self.subTest(linked=linked, installed_again=times):
                    self.everything_on()
                    if linked:
                        self.put("dotfiles/0", {})
                        self.link(name, self.at("dotfiles/0"))
                    self.install()
                    self.put("dotfiles/other", other)
                    os.remove(self.at(name))
                    self.link(name, self.at("dotfiles/other"))
                    for again in range(times):
                        out = self.install().out
                    self.assertFalse(times and "my-herdr changes:" in out)
                    out = self.uninstall().out
                    self.assertEqual(self.json("dotfiles/other"), other)
                    self.assertEqual(linked, f"what this checkout put in {self.at('dotfiles')}, where this run does not look" in out)    # ours is still in that one

    def test_a_link_that_became_a_copy_of_the_file(self):
        """As a program that writes a new file in the place of the link leaves it. Ours goes from it; the other is out of our folders:
        it stays, it is named, and by its folder it goes too."""
        name, theirs = ".claude/settings.json", {"model": "mine"}
        for times in (0, 2):
            with self.subTest(installed_again=times):
                self.everything_on()
                self.put("dotfiles/settings.json", theirs)
                self.link(name, self.at("dotfiles/settings.json"))
                self.install()
                self.put("copy", self.text(name))
                os.replace(self.at("copy"), self.at(name))
                for again in range(times):
                    out = self.install().out
                self.assertFalse(times and "my-herdr changes:" in out)
                out = self.uninstall().out
                self.assertEqual(self.json(name), theirs)
                self.assertEqual(self.guards("dotfiles/settings.json"), 4)
                self.assertIn(f"what this checkout put in {self.at('dotfiles')}, where this run does not look", out)
                self.assertNotIn("my-unlink --force takes them out", out)       # it has just been run
                self.uninstall(CLAUDE_CONFIG_DIR=self.at("dotfiles"))
                self.assertEqual(self.json("dotfiles/settings.json"), theirs)
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_the_folder_of_a_profile_became_a_link(self):
        self.two_profiles()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.install()
        os.makedirs(self.at("dotfiles"))
        os.rename(self.at(".claude"), self.at("dotfiles/claude"))
        self.link(".claude", self.at("dotfiles/claude"))
        self.install()
        self.assertNotIn("my-herdr changes:", self.install().out)
        self.assertEqual([u for u in self.units() if os.path.join(self.home, ".claude", "") in json.dumps({**u, "target": ""})], [])
        self.assertNotIn("deny rules", self.uninstall().out)
        self.assertEqual({p for p in self.tree() if p.startswith("dotfiles")}, {"dotfiles", "dotfiles/claude", "dotfiles/claude/CLAUDE.md"})
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_a_link_to_nothing_stops_it(self):
        self.a_link_to_nothing_stops_them([*self.WRITTEN, ".claude", ".codex", ".config/herdr-app", ".config/herdr-app/mods", ".claude/skills"])

    def test_what_is_gone_with_no_link_does_not(self):
        for name in (".claude/settings.json", ".claude"):
            self.what_is_gone_with_no_link_does_not_stop_them(name)

    def test_a_link_to_nothing_with_nothing_of_ours_behind_it_does_not(self):
        name = ".claude/settings.json"
        self.everything_on()
        self.link(name, self.at("dotfiles/new.json"))
        self.install()
        self.install()
        self.assertNotIn("my-herdr changes:", self.install().out)
        self.assertEqual(self.guards("dotfiles/new.json"), 4)
        for theirs in (".codex", ".config/herdr-app/programs.json", ".claude/skills/mine", ".local/bin/mine"):
            self.link(theirs, "/nowhere/theirs")
        self.install()
        self.assertNotIn("deny rules", self.uninstall().out)
        self.everything_on()        # herdr's configuration was theirs, with the same in it: nobody would take it out
        self.put(".config/herdr-app/settings.json", self.herdrs())
        self.install()
        self.assertEqual({u["origin"] for u in self.units() if u.get("file") == self.at(".config/herdr-app/settings.json")}, {"unknown"})
        os.remove(self.at(".config/herdr-app/settings.json"))
        self.link(".config/herdr-app/settings.json", "/nowhere/theirs")
        self.install()
        self.uninstall()

    def herdrs(self):
        with open(os.path.join(self.one.path, "herdr", "config", "settings.json"), encoding="utf-8") as f:
            return f.read()

    def test_every_link_to_the_same_nothing_is_named(self):
        self.two_profiles()
        self.put("disk/s.json", {})
        for name in (".claude", ".claude-two"):
            self.link(name + "/settings.json", self.at("disk/s.json"))
        self.install()
        rmtree(self.at("disk"))
        for out in (self.install(code=1).err, self.uninstall(code=1).err):
            for name in (".claude", ".claude-two"):
                self.assertIn(self.at(name + "/settings.json") + " leads to nothing", out)

    def test_two_profiles_whose_settings_are_one_file_now(self):
        """A rule that was theirs in one of the two is theirs."""
        one, two = ".claude/settings.json", ".claude-two/settings.json"
        for theirs, linked in ((two, two), (one, one), (one, two), (two, one)):
            for times in (0, 2):
                with self.subTest(theirs=theirs, linked=linked, installed_again=times):
                    self.two_profiles()
                    self.put(theirs, {"permissions": {"deny": [RULE]}})
                    self.install()
                    os.remove(self.at(linked))
                    self.link(linked, self.at(one if linked == two else two))
                    for again in range(times):
                        out = self.install().out
                    self.assertFalse(times and "my-herdr changes:" in out)
                    self.uninstall()
                    self.assertEqual(self.json(linked), {"permissions": {"deny": [RULE]}})

    def test_deny_rules_of_another_version(self):
        """One that this version had goes with --force; of one it never had, only the record says it is ours, and that is not enough."""
        name, retired = ".claude/settings.json", self.one.program.settings.ours()["retired"]["deny"][0]
        self.everything_on()
        self.install()
        for rule in (retired, "Read(~/never/**)", "Read(~/mine/**)"):
            settings = self.json(name)
            settings["permissions"]["deny"].append(rule)
            self.put(name, settings)
            if "mine" not in rule:
                self.record(lambda units: units.append({**next(u for u in units if u.get("rule") == RULE), "rule": rule}))
        self.install()
        out = self.run_it("--unlink", "--force", confirmed=True).out
        self.assertEqual(self.json(name), {"permissions": {"deny": ["Read(~/never/**)", "Read(~/mine/**)"]}})
        self.assertRegex(out, r"stays: 1 deny rules in \S+settings\.json: .*this version does not know them.* by hand: Read\(~/never/\*\*\)\n")
        self.assertNotIn("--force takes them out", out)
    def test_the_temporary_files_of_a_run_that_was_cut_go(self):
        self.full()
        before = self.tree()
        self.install()
        tmp = ".my-herdr-tmp"
        written = [".claude/settings.json", ".claude-two/settings.json", ".claude/CLAUDE.md", "dotfiles/claude.md", ".codex/AGENTS.md",
                   ".config/herdr-app/programs.json", ".config/herdr-app/settings.json", ".config/my-herdr/modules",
                   ".config/my-herdr/installed.json", ".claude/settings.json.bak", ".claude-two/CLAUDE.md.bak"]
        for name in written:
            self.put(name + tmp, KEY)
        os.chmod(self.at(written[-1] + tmp), 0o400)
        r = self.uninstall()
        self.assertNotIn(KEY, r.out)
        self.same(self.theirs(self.tree()), self.theirs(before))
        # Only those names: not another file, not what a link leads to, not a folder.
        self.install()
        self.put("mine/notes", "mine")
        self.link(".claude/settings.json" + tmp, "../mine/notes")
        self.put(".claude/settings.json.bak" + tmp + "/notes", "mine")
        for name in (".claude/other" + tmp, ".local/bin/fric" + tmp):
            self.put(name, "mine")
        keys = os.path.join(self.one.path, "herdr", "config", "keys.json")      # another name of the checkout's own file
        with open(keys, encoding="utf-8") as f:
            had = f.read(), os.stat(keys).st_mtime_ns
        os.link(keys, self.at(".config/herdr-app/programs.json" + tmp))
        self.uninstall()
        self.assertFalse(os.path.lexists(self.at(".config/herdr-app/programs.json" + tmp)))
        with open(keys, encoding="utf-8") as f:
            self.assertEqual((f.read(), os.stat(keys).st_mtime_ns), had)
        self.assertFalse(os.path.lexists(self.at(".claude/settings.json" + tmp)))
        for name in ("mine/notes", ".claude/settings.json.bak" + tmp + "/notes", ".claude/other" + tmp, ".local/bin/fric" + tmp):
            self.assertEqual(self.text(name), "mine")

    def test_the_guards_of_every_settings_file_are_asked_about(self):
        """Also of one that is not of a profile of this run."""
        for name, put, out in ((".claude/settings.json", {}, {"CLAUDE_CONFIG_DIR": self.home}),
                               (".claude/alt/settings.json", {"CLAUDE_CONFIG_DIR": self.at(".claude/alt")}, {})):
            with self.subTest(name):
                self.everything_on()
                self.install(**put)
                before = self.tree()
                self.assertEqual(self.guards(name), 4)
                r = self.run_it("--unlink", code=None, **out)
                self.assertEqual(self.guards(name), 4)
                self.assertEqual(r.code, 1)
                self.assertIn(f"{self.at(name)} would have no publish gate", r.err)
                self.uninstall(confirmed=None, code=1, **out)
                self.same(self.tree(), before)
                r = self.uninstall(**out)
                self.assertIn("deny rules", str(r.asked))
                self.assertEqual(self.guards(name), 0)

    def test_an_edited_record_does_not_take_a_settings_file_whole(self):
        """The guards of the other checkout are in it: nobody is asked, and they stay."""
        def add(units):
            with open(self.at(".claude/settings.json"), "rb") as f:
                digest = self.one.program.installed.digest(f.read())
            units[:] = [u for u in units if (u["kind"], u.get("file")) != ("file", self.at(".claude/settings.json"))]
            units.append({"kind": "file", "file": self.at(".claude/settings.json"), "digest": digest, "module": "core",
                          "checkout": self.one.path, "origin": "ours"})
        for env in ({}, {"HERDR_APP_HOME": self.at(".claude")}):       # nor by the name of herdr's
            with self.subTest(env):
                self.everything_on()
                self.install(checkout=self.one)
                self.install(checkout=self.two)
                self.record(add)
                self.run_it("--unlink", code=None, **env)
                self.assertEqual(self.guards(), 4)

    def test_an_edited_record_does_not_turn_a_link_into_a_folder(self):
        for name, target in ((".claude/settings.json", "dotfiles/settings.json"), (".claude/agents", "dotfiles/skills")):
            with self.subTest(name):
                self.two_profiles()
                self.put("dotfiles/settings.json", {"env": {"A": "1"}})
                self.put("dotfiles/skills/mine/SKILL.md", "mine")
                self.link(name, self.at(target))
                self.install()

                def add(units):
                    for u in units:
                        if u["kind"] == "hook":
                            u["origin"] = "there"
                    units.append({"kind": "memory", "path": self.at(name), "target": self.at(target), "module": "accounts",
                                  "checkout": self.one.path, "origin": "ours"})
                self.record(add)
                r = self.uninstall()
                self.assertEqual(os.readlink(self.at(name)), self.at(target))
                self.assertIn(f"stays: {self.at(name)}: not something that this checkout puts there", r.out)

    def test_no_kind_of_unit_takes_a_settings_file_whole(self):
        """Nor by a name that is ours, if what is in it is a profile's."""
        def named(name, kind):
            def change(units):
                with open(self.at(name), "rb") as f:
                    digest = self.one.program.installed.digest(f.read())
                units[:] = [u for u in units if u.get("file") != self.at(name) or u["checkout"] != self.one.path]
                units.append({"kind": kind, "path" if kind == "hardlink" else "file": self.at(name), "digest": digest, "module": "core",
                              "checkout": self.one.path, "origin": "ours"})
            return change
        self.everything_on()
        self.install(checkout=self.one)
        self.install(checkout=self.two)
        self.record(named(".claude/settings.json", "hardlink"))
        self.run_it("--unlink", code=None)
        self.assertEqual(self.guards(), 4)
        self.everything_on()
        self.install(CLAUDE_CONFIG_DIR=self.at(".claude-x"))
        self.record(named(".claude-x/settings.json", "file"))
        r = self.run_it("--unlink", code=None, HERDR_APP_HOME=self.at(".claude-x"))
        self.assertEqual(self.guards(".claude-x/settings.json"), 4)
        self.assertIn(f"stays: {self.at('.claude-x/settings.json')}: not something", r.out)

    @posix_only("folder permissions")
    @unittest.skipIf(getattr(os, "geteuid", lambda: 1)() == 0, "root reads every folder")
    def test_what_a_run_cannot_read_or_give_back_stays_in_the_record(self):
        profile = {"CLAUDE_CONFIG_DIR": self.at(".claude-x")}
        self.everything_on()
        for name in ("CLAUDE.md", "CLAUDE.md.bak"):
            self.put(".claude-x/" + name, "theirs\n")
        self.put(".claude-x/skills/mine/SKILL.md", "mine")
        before = self.tree()
        self.install(**profile)

        def there():
            return {(u["kind"], u.get("rule"), u.get("script"), u.get("path")) for u in self.units() if self.at(".claude-x") in u.get("file", u.get("path", ""))
                    and u["kind"] != "folder"}
        want = there()
        os.remove(self.at(".claude-x/CLAUDE.md.bak"))       # ours: theirs is still beside it
        for name, code in ((".claude-x", 1), (".claude-x/skills", 0)):      # 1: it stops, and nothing is touched
            mode = stat.S_IMODE(os.stat(self.at(name)).st_mode)
            os.chmod(self.at(name), 0)
            try:
                self.run_it("--unlink", code=code)
            finally:
                os.chmod(self.at(name), mode)
            self.assertEqual(there(), want)
        self.run_it("--unlink")
        self.assertEqual(there(), want)
        self.uninstall(**profile)
        self.same(self.tree(), before)

    def test_the_settings_of_herdr_that_nobody_knows_are_named(self):
        """Without a record; with one that a later link.sh made; and the ones that a stranger had."""
        path = self.at(".config/herdr-app/settings.json")
        for start in ("no record", "a later one", "a stranger"):
            with self.subTest(start):
                self.everything_on()
                if start == "a stranger":
                    self.put(".config/herdr-app/settings.json", '{"zoom": 3}')
                self.install()
                if start != "a stranger":
                    os.remove(self.at(".config/my-herdr/installed.json"))
                if start == "a later one":
                    self.install()
                for args in (("--dry-run",), ()):
                    out = self.uninstall(*args).out
                    self.assertEqual([x for x in out.splitlines() if "may be yours" in x and "deny" not in x], [f"stays: {path}: a copy that may be yours"])
                self.assertTrue(os.path.isfile(path))
        self.everything_on()
        self.install()
        self.assertNotIn("a copy that may be", self.uninstall().out)       # ours, and it goes

    def test_what_was_the_persons_is_known_after_a_my_unlink_of_another_profile(self):
        rules = ["Bash(git push --force*)", "Bash(mine*)"]
        self.everything_on()
        self.put(".claude/settings.json", {"permissions": {"ask": rules}})
        before = self.tree()
        self.install()
        for checkout in (self.one.path, self.two.path, "/gone"):        # the last one that installed, with nothing else there
            self.record(lambda units: [u.update(checkout=checkout) for u in units if u.get("rule") == rules[0]])        # noqa: B023
            r = self.run_it("--unlink", CLAUDE_CONFIG_DIR=self.at(".claude-x"))
            self.assertEqual({u["origin"] for u in self.units() if u.get("rule") == rules[0]}, {"there"})
            self.assertNotIn("another checkout", r.out)
            self.assertNotIn("/gone", r.out)
        self.assertTrue(os.path.exists(self.at(".config/my-herdr/modules")))
        self.install()
        self.assertEqual(self.json(".claude/settings.json")["permissions"]["ask"], rules)
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_a_bak_of_theirs_when_the_file_itself_was_not_there(self):
        piece = os.path.join(self.one.path, "claude", "global", "10-core.md")
        self.addCleanup(_checkout.write, piece, "new block\n")
        self.everything_on()
        for name in ("settings.json", "CLAUDE.md"):
            self.put(f".claude/{name}.bak", "theirs, " + name)
        before = self.tree()
        for _ in range(2):
            self.install()
            _checkout.write(piece, "a newer block\n")
            self.put(".config/my-herdr/preferences", ALL_ON.replace("module.machines=on", "module.machines=off"))
        self.assertEqual(self.text(".claude/CLAUDE.md.bak.before-my-herdr"), "theirs, CLAUDE.md")
        self.assertNotIn("a copy of yours", self.uninstall("--dry-run").out)        # they come back
        self.uninstall()
        self.put(".config/my-herdr/preferences", ALL_ON)
        self.same(self.tree(), before)

    def test_a_bak_from_before_the_record_is_not_said_to_be_theirs(self):
        self.everything_on()
        self.put(".config/my-herdr/modules", "guards=on\n")
        self.put(".claude/CLAUDE.md.bak", "it may be ours")
        self.install()
        self.assertNotIn("copy", {u["kind"] for u in self.units()})

    def test_the_modules_stay_while_a_hook_of_a_my_herdr_does(self):
        self.everything_on()
        self.install()
        settings = self.json(".claude/settings.json")
        script = "/older/my-herdr/claude/hooks/secrets_guard.py"
        settings["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": f"python3 {script}"}]})
        self.put(".claude/settings.json", settings)
        self.uninstall()
        self.assertIn(script, self.text(".claude/settings.json"))
        self.assertTrue(os.path.exists(self.at(".config/my-herdr/modules")))
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_a_bak_that_is_a_link_is_not_written_through(self):
        self.everything_on()
        self.put("dotfiles/old", "theirs")
        for name, text in (("settings.json", "{}"), ("CLAUDE.md", "mine\n")):
            self.put(".claude/" + name, text)
        self.link(".claude/settings.json.bak", "../dotfiles/old")
        self.link(".claude/CLAUDE.md.bak", "/nowhere/old")
        before = self.tree()
        piece = os.path.join(self.one.path, "claude", "global", "10-core.md")
        self.addCleanup(_checkout.write, piece, "new block\n")
        for text in ("new block\n", "a newer block\n"):
            _checkout.write(piece, text)
            self.install()
            self.assertEqual(self.text("dotfiles/old"), "theirs")
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))
        self.install()          # nor on a computer from before the record, where a .bak may be ours
        for name in (".config/my-herdr/installed.json", ".claude/settings.json.bak"):
            os.remove(self.at(name))
        self.link(".claude/settings.json.bak", "../dotfiles/old")
        self.put(".config/my-herdr/preferences", ALL_ON.replace("module.machines=on", "module.machines=off"))
        self.install()
        self.assertEqual(self.text("dotfiles/old"), "theirs")

    def test_where_theirs_is_when_it_does_not_come_back(self):
        self.everything_on()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.put(".claude/CLAUDE.md.bak", "theirs")
        self.install()
        self.put(".claude/CLAUDE.md", self.text(".claude/CLAUDE.md").replace("new block\n", "new block\ntheir line\n"))
        self.install()
        r = self.uninstall()
        for name in (".claude/CLAUDE.md.bak", ".claude/CLAUDE.md.bak.before-my-herdr"):
            self.assertIn(f"stays: {self.at(name)} (a copy of yours)", r.out)

    def test_two_checkouts_with_other_modules(self):
        """The last one that goes takes what both left: also the folders that the other one had written down."""
        for order in ((self.one, self.two), (self.two, self.one)):
            for last in (self.uninstall, lambda **how: [self.uninstall(**how), self.uninstall(**how)][1]):
                self.everything_on()
                before = self.tree()
                self.install(checkout=self.one)
                self.put(".config/my-herdr/preferences", ALL_ON.replace("module.versions=on", "module.versions=off"))
                self.install(checkout=self.two)
                self.put(".config/my-herdr/preferences", ALL_ON)
                self.uninstall(checkout=order[0])
                r = last(checkout=order[1])
                self.assertNotIn("another checkout", r.out)
                self.same(self.tree(), before)

    def test_a_link_unit_without_a_target_stops_nothing(self):
        self.everything_on()
        self.install()
        self.link(".claude/skills/mine", "/theirs/mine")
        self.record(lambda units: units.append({"kind": "link", "path": self.at(".claude/skills/mine"), "module": "core",
                                                "checkout": self.one.path, "origin": "ours"}))
        self.uninstall()
        self.assertEqual(os.readlink(self.at(".claude/skills/mine")), "/theirs/mine")

    def test_what_the_person_wrote_in_our_block_is_not_lost(self):
        self.everything_on()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.install()
        edited = self.text(".claude/CLAUDE.md").replace("new block\n", "new block\ntheir line\n")
        self.put(".claude/CLAUDE.md", edited)
        r = self.uninstall()
        self.assertEqual(self.text(".claude/CLAUDE.md"), edited)
        self.assertIn(f"stays: the my-herdr block in {self.at('.claude/CLAUDE.md')}: it is not as my-herdr left it", r.out)
        # An install puts the block as it has to be, and says so; what it had is in the copy, which is never ours to delete.
        self.start()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.install()
        self.put(".claude/CLAUDE.md", edited)
        self.assertEqual(len(self.install(terminal=True, answer="n", code=1).asked), 1)
        r = self.install()
        self.assertIn("the my-herdr block, which had something you wrote", r.out)
        self.assertNotIn("their line", self.text(".claude/CLAUDE.md"))
        self.assertEqual(self.text(".claude/CLAUDE.md.bak"), edited)
        piece = os.path.join(self.one.path, "claude", "global", "10-core.md")
        self.addCleanup(_checkout.write, piece, "new block\n")
        _checkout.write(piece, "a newer block\n")      # and another version does not write over it
        self.install()
        self.assertEqual(self.text(".claude/CLAUDE.md.bak.before-my-herdr"), edited)
        self.uninstall()
        self.assertEqual((self.text(".claude/CLAUDE.md"), self.text(".claude/CLAUDE.md.bak")), ("mine\n", edited))

    def test_a_block_from_before_the_record_leaves_a_copy(self):
        self.everything_on()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.install()
        edited = self.text(".claude/CLAUDE.md").replace("new block\n", "new block\ntheir line\n")
        self.put(".claude/CLAUDE.md", edited)
        os.remove(self.at(".config/my-herdr/installed.json"))
        self.uninstall()
        self.assertEqual((self.text(".claude/CLAUDE.md"), self.text(".claude/CLAUDE.md.bak")), ("mine\n", edited))
        # Also if there is a record, but it does not know what we wrote.
        self.start()
        self.put(".claude/CLAUDE.md", "mine\n")
        self.install()
        self.put(".claude/CLAUDE.md", edited)
        self.record(lambda units: [u.pop("digest", None) for u in units if u["kind"] == "block"])
        self.uninstall()
        self.assertEqual((self.text(".claude/CLAUDE.md"), self.text(".claude/CLAUDE.md.bak")), ("mine\n", edited))

    def test_the_block_of_another_checkout_stays(self):
        """A rollback: the old checkout installs over the new one, which goes."""
        self.everything_on()
        piece = os.path.join(self.two.path, "claude", "global", "10-core.md")
        self.addCleanup(_checkout.write, piece, "new block\n")
        _checkout.write(piece, "an older block\n")
        self.install(checkout=self.one)
        mine = self.units()
        self.install(checkout=self.two)
        self.record(lambda units: units.__setitem__(slice(None), mine))     # as if the older one did not know of the record
        r = self.run_it("--unlink", checkout=self.one)
        self.assertIn("an older block", self.text(".claude/CLAUDE.md"))
        self.assertEqual(self.guards(), 4)
        self.assertNotIn(self.at(".local/bin/fric"), r.out)
        self.assertNotIn(" hook ", r.out)
        self.assertRegex(r.out, r"stays: \d+ links and hooks of ours that another checkout of my-herdr has replaced with its own")

    def test_a_checkout_that_is_no_longer_on_disk(self):
        self.everything_on()
        before = self.tree()
        old = self.checkout("old")
        self.install(checkout=old)
        os.rename(old.path, old.path + "-renamed")      # and installed again, by its new name
        self.install()
        r = self.uninstall()
        self.assertNotIn("another checkout", r.out)
        self.same(self.tree(), before)
        # Something of it is still there: the record stays, with the true reason.
        self.start()
        third = self.checkout("third")
        self.install(checkout=third)
        rmtree(third.path)
        r = self.run_it("--unlink")
        self.assertNotIn("another checkout of my-herdr is installed", r.out)
        self.assertIn(f"stays: {self.at('.config/my-herdr/installed.json')}: {third.path} is no longer on disk, and what it put is still in", r.out)
        self.assertIn(self.at(".local"), r.out)
        # What the person already had keeps no record; a file that cannot be read may still have something of it.
        def only(origin, file):
            unit = {"kind": "rule", "file": self.at(file), "list": "deny", "rule": RULE, "module": "core", "checkout": third.path, "origin": origin}
            self.start()
            self.install()
            self.record(lambda units: units.append(unit))
            self.put(file, "{broken" if origin == "ours" else {"permissions": {"deny": [RULE]}})
            self.uninstall()
            return os.path.exists(self.at(".config/my-herdr/installed.json"))
        self.assertEqual((only("there", "other/settings.json"), only("ours", "other/settings.json")), (False, True))

    def test_what_a_checkout_that_is_gone_left(self):
        self.what_a_checkout_that_is_gone_left()

    def test_why_the_record_stays(self):
        self.everything_on()
        self.install()
        self.install(HERDR_APP_HOME=self.at("try"))
        r = self.uninstall()
        self.assertRegex(r.out, re.escape(f"stays: {self.at('.config/my-herdr/installed.json')}: ") + ".*" + re.escape(self.at("try")) + ".*HERDR_APP_HOME")
        rmtree(self.at("try"))      # nothing of ours is there any more
        self.uninstall()
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_a_tampered_record_takes_nothing_else(self):
        self.everything_on()
        self.install()
        self.put("mine/settings.json", {"permissions": {"deny": [RULE]}})
        self.put("mine/tool", "mine")
        record = self.json(".config/my-herdr/installed.json")
        digest = self.one.program.installed.digest(b"mine")
        who = {"module": "core", "checkout": self.one.path, "origin": "ours"}
        record["units"] += [{"kind": "rule", "file": self.at("mine/settings.json"), "list": "deny", "rule": RULE, **who},
                            {"kind": "file", "file": self.at("mine/tool"), "digest": digest, **who}]
        self.put(".config/my-herdr/installed.json", record)
        self.uninstall()
        self.assertEqual((self.json("mine/settings.json"), self.text("mine/tool")), ({"permissions": {"deny": [RULE]}}, "mine"))


class Apart(Case):
    """Codex, the shared memory and git: a failure there warns, is undone alone, and the record does not name it."""
    def test_a_failure_there_does_not_stop_the_rest(self):
        real = {"link": self.one.program.installed.Link.do, "git": self.one.program.installed.Git.do}

        def link(op):
            real["link"](op)
            if ".codex" in op.path:
                raise OSError("made-up failure")
        failing = {"Codex": ("Link", link), "git pulls": ("Git", mock.Mock(side_effect=OSError("made-up failure"))),
                   "Claude memory": ("Memory", mock.Mock(side_effect=OSError("made-up failure")))}
        self.shared_memory()
        self.install()
        whole = self.units()
        kinds = {"Codex": lambda u: ".codex" in str(u), "git pulls": lambda u: u["kind"] == "git", "Claude memory": lambda u: u["kind"] == "memory"}
        for what, (kind, do) in failing.items():
            with self.subTest(what):
                self.shared_memory()
                with mock.patch.object(getattr(self.one.program.installed, kind), "do", do):
                    r = self.install()
                self.assertRegex(r.err, rf"WARNING: .*{what}.*: made-up failure")
                self.assertTrue(os.path.islink(self.at(".local/bin/fric")))
                names = {self.one.program.installed.identity(u) for u in self.units()}
                self.assertEqual(names, {self.one.program.installed.identity(u) for u in whole if not kinds[what](u)})
                self.assertFalse(os.path.lexists(self.at(".codex/skills")) and what == "Codex")
                self.install()      # once it works, it is there
                self.assertEqual({self.one.program.installed.identity(u) for u in self.units()}, {self.one.program.installed.identity(u) for u in whole})

    def test_what_the_record_said_before_a_failure_stays(self):
        self.two_profiles()
        self.install()
        before = [u for u in self.units() if u["kind"] == "block" and ".codex" in u["file"]]
        _checkout.write(os.path.join(self.one.path, "claude", "global", "codex", "10-tests.md"), "another rule\n")
        self.addCleanup(_checkout.write, os.path.join(self.one.path, "claude", "global", "codex", "10-tests.md"), "codex rule\n")
        real = self.one.program.installed.Write.do

        def do(op):
            real(op)
            if op.path.endswith("AGENTS.md"):
                raise OSError("made-up failure")
        with mock.patch.object(self.one.program.installed.Write, "do", do):
            self.install()
        self.assertIn("codex rule", self.text(".codex/AGENTS.md"))
        self.assertEqual([u for u in self.units() if u["kind"] == "block" and ".codex" in u["file"]], before)
        self.uninstall()
        self.assertFalse(os.path.exists(self.at(".codex/AGENTS.md")))

    def test_one_that_cannot_be_written_is_left_out(self):
        self.two_profiles()
        self.put(".codex/AGENTS.md", "mine\n", 0o400)
        r = self.install()
        self.assertIn("read-only: " + self.at(".codex/AGENTS.md"), r.err)
        self.assertNotIn(".codex", r.out)
        self.assertFalse(any(".codex" in str(u) for u in self.units()))

    def test_a_failure_later_undoes_them_too(self):
        self.shared_memory()
        main, second = self.memories()
        self.put(main + "/a.md", "one")
        self.put(second + "/b.md", "two")
        before = self.tree()
        with mock.patch.object(self.one.program.settings, "once_written", side_effect=ValueError("made-up failure")):
            self.assertIn("nothing was changed", self.install(code=1).err)
        self.same(self.tree(), before)


class Steps(Case):
    CALLS = [(os, name) for name in ("replace", "rename", "makedirs", "mkdir", "symlink", "unlink", "remove", "rmdir", "utime")]

    @contextlib.contextmanager
    def at_call(self, n, after, act):
        """Runs act at the n-th change of the disk, before it or after it. Yields the calls seen."""
        seen = []

        def wrap(real):
            def call(*args, **kwargs):
                seen.append(args)
                here = len(seen)
                if here == n and not after:
                    act()
                got = real(*args, **kwargs)
                if here == n and after:
                    act()
                return got
            return call
        with contextlib.ExitStack() as stack:
            for where, name in self.CALLS:
                stack.enter_context(mock.patch.object(where, name, wrap(getattr(where, name))))
            yield seen

    def points(self, run, every):
        with self.at_call(0, False, None) as seen:
            run()
        self.assertGreater(len(seen), 40)
        return [(n, bool(n % 2)) for n in range(1, len(seen) + 1, every)]

    def broken(self):
        raise OSError("made-up failure")

    def failures(self, start, run, prepare, every):
        start()
        prepare()
        for n, after in self.points(run, every):
            start()
            prepare()
            before = self.tree()
            with self.at_call(n, after, self.broken):
                r = run(code=None)
            self.assertNotIn("could not restore", r.err, (n, after))
            if r.code:
                self.same(self.tree(), before, (n, after))
            else:       # a part apart, or the cleaning of a temporary file: what is there is in the record
                run()
            hit = r.code
        return hit

    @slow
    def test_a_failure_at_any_step_puts_everything_back(self):
        for start in (self.shared_memory, self.full):
            with self.subTest(start.__name__):
                self.failures(start, self.install, lambda: None, 3)
                self.failures(start, self.uninstall, self.install, 3)

    @slow
    def test_killed_at_any_step_the_next_run_ends_well(self):
        for start in (self.everything_on, self.full):
            with self.subTest(start.__name__):
                start()
                before = self.tree()
                points, killed = self.points(self.install, 5), 0
                want = self.tree()
                for n, after in points:
                    start()
                    pid = os.fork()
                    if not pid:
                        with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                            self.install()
                        os._exit(0)
                    killed += os.WTERMSIG(os.waitpid(pid, 0)[1]) == signal.SIGKILL
                    self.install()
                    self.same(self.tree(), want, (n, after))
                    self.uninstall()
                    self.same(self.theirs(self.tree()), self.theirs(before), (n, after))
                self.assertGreater(killed, len(points) / 2)

    @slow
    def test_killed_at_any_step_my_unlink_alone_gives_back_the_home(self):
        """Without installing again first. At a terminal, so that what is of the person's is replaced and has to come back."""
        self.full()
        before, bad, killed = self.theirs(self.tree()), [], 0
        points = self.points(lambda: self.install(terminal=True), 1)
        for n in range(1, len(points) + 1):
            for after in (False, True):
                self.full()
                pid = os.fork()
                if not pid:
                    with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                        self.install(terminal=True)
                    os._exit(0)
                killed += os.WTERMSIG(os.waitpid(pid, 0)[1]) == signal.SIGKILL
                r = self.uninstall(code=None)
                now = self.theirs(self.tree())
                if r.code or now != before:
                    bad.append((n, after, r.code, r.err[-200:] if r.code else sorted(p for p in {*now, *before} if now.get(p) != before.get(p))))
        self.assertGreater(killed, len(points))
        self.assertFalse(bad, f"{len(bad)} of {killed} cuts")

    @slow
    def test_the_names_of_now_and_an_installation_killed_at_any_step(self):
        for how, linked in (("moved", False), ("a file again", True)):
            self.renamed(how, linked)
            with self.at_call(0, False, None) as seen:
                self.install()
            points, killed = [(n, after, again) for n in range(1, len(seen) + 1) for after in (False, True) for again in (False, True)], 0
            for n, after, again in points:
                with self.subTest(how, n=n, after=after, installed_again=again):
                    self.renamed(how, linked)
                    pid = os.fork()
                    if not pid:
                        with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                            self.install()
                        os._exit(0)
                    killed += os.WTERMSIG(os.waitpid(pid, 0)[1]) == signal.SIGKILL
                    if again:
                        self.install()
                        self.assertNotIn("my-herdr changes:", self.install().out)
                        self.assertEqual([u["file"] for u in self.units() if "file" in u and u["kind"] != "copy" and not os.path.isfile(u["file"])], [])
                    self.assertNotIn("deny rules", self.uninstall().out)
                    self.only_theirs()
            self.assertGreater(killed, len(points) / 2)

    def test_killed_before_the_file_of_the_modules_goes(self):
        """Nothing of ours is left by then, but the record says that this checkout was here."""
        self.full()
        before = self.tree()
        self.install()
        with self.at_call(0, False, None) as seen:
            self.uninstall()
        n = next(i for i, args in enumerate(seen, 1) if str(args[0]).endswith("/my-herdr/modules"))
        self.full()
        self.install()
        pid = os.fork()
        if not pid:
            with contextlib.suppress(BaseException), self.at_call(n, False, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                self.uninstall()
            os._exit(0)
        os.waitpid(pid, 0)
        self.assertTrue(os.path.exists(self.at(".config/my-herdr/modules")))
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_a_tmp_file_of_the_persons_stays(self):
        self.full()
        self.put(".claude/settings.json.tmp", "mine")
        self.install()
        self.uninstall()
        self.assertEqual(self.text(".claude/settings.json.tmp"), "mine")

    @slow
    def test_a_my_unlink_killed_at_any_step_can_be_run_again(self):
        saved, config = os.path.join(self.top, "installed"), os.path.join(self.one.path, ".git", "config")
        for start, every in ((self.full, 5), (self.everything_on, 1), (self.nothing_chosen, 1)):
            start()
            before = self.theirs(self.tree())
            self.install()
            rmtree(saved)
            shutil.copytree(self.home, saved, symlinks=True)
            shutil.copy2(config, saved + "-config")
            cuts = self.points(self.uninstall, every)
            if every == 1:
                cuts = [(n, after) for n, _ in cuts for after in (False, True)]
            for n, after in cuts:
                rmtree(self.home)       # a copy: installing each time takes longer
                shutil.copytree(saved, self.home, symlinks=True)
                shutil.copy2(saved + "-config", config)
                pid = os.fork()
                if not pid:
                    with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                        self.uninstall()
                    os._exit(0)
                os.waitpid(pid, 0)
                known = os.path.exists(self.at(".config/my-herdr/installed.json"))
                out, now = self.uninstall().out, self.theirs(self.tree())
                if not known:       # accepted: without the record, nobody knows whose its empty folder is
                    now = {p: x for p, x in now.items() if p in before or p not in (".config", ".config/my-herdr")}
                with self.subTest(start.__name__, n=n, after=after):
                    self.same(now, before)
                    self.assertNotIn("deny rules", out)


class Window(Case):
    """The Windows app's folder, from WSL. PowerShell is a Python program here that does what the real one does there."""
    PUT = """
import os, shutil, sys
app, top, fail = sys.argv[1:]
for folder in ("mods", "layouts", "themes"):
    os.makedirs(os.path.join(app, folder), exist_ok=True)
for name, source in (("layouts/my.json", "herdr/layouts/my.json"), ("keys.json", "herdr/config/keys.json")):
    path = os.path.join(app, name)
    if os.path.isfile(path) and not os.path.islink(path):
        back, n = path + ".before-my-herdr", 1
        while os.path.lexists(back):
            n += 1
            back = path + ".before-my-herdr-%d" % n
        shutil.copy(path, back)
        os.remove(path)
    if not os.path.lexists(path):
        os.symlink(os.path.join(top, source), path)
shutil.copyfile(os.path.join(top, "herdr/themes/a-theme.json"), os.path.join(app, "themes/a-theme.json"))
if not os.path.exists(os.path.join(app, "settings.json")):
    with open(os.path.join(app, "settings.json"), "w") as f:
        f.write('{"wsl": "U"}')
sys.exit(int(fail))
"""
    OUT = """
import os, sys
for name in ("layouts/my.json", "keys.json"):
    path = os.path.join(sys.argv[1], name)
    if os.path.islink(path):
        os.remove(path)
sys.exit(int(sys.argv[3]))
"""

    def setUp(self):
        super().setUp()
        self.install()
        os.makedirs(self.at("win/themes"))

    def window(self, out=False, fail=0, **how):
        return self.run_it("--window", self.at("win"), *["--unlink"] * out, sys.executable, "-c", self.OUT if out else self.PUT,
                           self.at("win"), self.one.path, str(fail), **{"code": fail, **how})

    def win(self):
        return {p: x for p, x in self.tree().items() if p.startswith("win/")}

    def test_out_it_is_as_it_was(self):
        for theirs in (False, True):
            with self.subTest(theirs=theirs):
                self.start()
                self.install()
                for folder in ("mods", "layouts", "themes"):
                    os.makedirs(self.at("win/" + folder))
                if theirs:
                    self.put("win/keys.json", '{"mine": 1}')
                    self.put("win/settings.json", '{"zoom": 3}')
                    self.put("win/themes/a-theme.json", '{"theirs": 1}')
                before = self.win()
                self.window()
                self.assertNotEqual(self.win(), before)
                again = self.tree()
                self.window()
                self.same(self.tree(), again)
                self.install()          # Linux's own does not lose them
                self.uninstall()
                self.assertTrue(all("window" in u or u["kind"] == "folder" for u in self.units()))
                self.window(out=True)
                self.same(self.win(), before)
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_an_older_copy_there_is_not_ours_to_write_over(self):
        self.put("win/keys.json", '{"mine": 1}')
        self.put("win/keys.json.before-my-herdr", "an older one")
        os.makedirs(self.at("win/layouts"))
        os.makedirs(self.at("win/mods"))
        before = self.win()
        self.window()
        self.window(out=True)
        self.same(self.win(), before)

    def test_a_failure_is_one_line_that_says_whether_the_command_ran(self):
        for out in (False, True):
            with mock.patch.dict(os.environ, self.env, clear=True), self.one.program.installed.lock():
                r = self.window(out=out, code=1)
            self.assertIn("ERROR: another my-herdr installer is running", r.err)
            self.assertIn("did not run", r.err)
        self.put("win/themes/a-theme.json", '{"theirs": 1}', 0o400)
        r = self.window(code=1)
        self.assertIn("read-only", r.err)
        self.assertIn("did not run", r.err)
        self.assertFalse(os.path.lexists(self.at("win/keys.json")))
        os.chmod(self.at("win/themes/a-theme.json"), 0o600)
        self.window()
        os.chmod(self.at("win/themes/a-theme.json.before-my-herdr"), 0o400)
        r = self.window(out=True, code=1)
        self.assertIn("read-only", r.err)
        self.assertRegex(r.err, "the command .* ran")
        self.assertFalse(os.path.lexists(self.at("win/keys.json")))

    def test_a_cut_does_not_lose_their_theme(self):
        self.put("win/themes/a-theme.json", '{"theirs": 1}')
        pid = os.fork()
        if not pid:
            with contextlib.suppress(BaseException), mock.patch.object(subprocess, "call", lambda c: os.kill(os.getpid(), signal.SIGKILL)):
                self.window()
            os._exit(0)
        self.assertEqual(os.WTERMSIG(os.waitpid(pid, 0)[1]), signal.SIGKILL)
        for again in (False, True):
            if again:
                self.window()
            self.window(out=True)
            self.assertEqual(self.text("win/themes/a-theme.json"), '{"theirs": 1}')
            self.assertEqual(os.listdir(self.at("win/themes")), ["a-theme.json"])

    def test_what_changed_there_stays(self):
        self.window()
        self.put("win/settings.json", '{"zoom": 2}')
        r = self.window(out=True)
        self.assertEqual(self.json("win/settings.json"), {"zoom": 2})
        self.assertIn("herdr's configuration", r.out)
        self.assertFalse(os.path.exists(self.at("win/themes/a-theme.json")))
        self.assertFalse(any("window" in u for u in self.units()))
        self.assertTrue(os.path.islink(self.at(".local/bin/fric")))     # and Linux stays installed

    def test_a_failure_there_changes_no_record(self):
        self.window()
        before = self.units()
        self.window(out=True, fail=7)
        self.assertEqual(self.units(), before)

    def test_without_a_record_it_only_runs_the_command(self):
        os.remove(self.at(".config/my-herdr/installed.json"))
        self.window()
        self.assertTrue(os.path.islink(self.at("win/keys.json")))
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/installed.json")))

    def test_copies_that_the_record_does_not_have_are_named(self):
        """From before the record, or of somebody who had them already: nobody knows, so they stay, and it says so."""
        record, theirs = self.text(".config/my-herdr/installed.json"), "stays: {}: a copy that may be yours"
        copies = [self.at("win/settings.json"), self.at("win/themes/a-theme.json")]
        for known in (False, True):
            with self.subTest(record=known):
                os.path.exists(self.at(".config/my-herdr/installed.json")) and os.remove(self.at(".config/my-herdr/installed.json"))
                self.window()
                if known:       # one of Linux only: it was written after those copies
                    self.put(".config/my-herdr/installed.json", record)
                self.assertNotIn("may be yours", self.window(out=True, fail=7).out)
                r = self.window(out=True)
                self.assertEqual([x for x in r.out.splitlines() if "may be yours" in x], [theirs.format(p) for p in copies])
                self.assertTrue(all(map(os.path.isfile, copies)))
                self.assertFalse(os.path.lexists(self.at("win/keys.json")))

    def test_what_an_older_one_left_beside_its_links_is_named(self):
        """keys.json and the layouts are links there, and what the person had is beside: without a record nobody gives it back."""
        record = self.text(".config/my-herdr/installed.json")
        for known in (False, True):
            with self.subTest(record=known):
                rmtree(self.at("win"))
                os.path.exists(self.at(".config/my-herdr/installed.json")) and os.remove(self.at(".config/my-herdr/installed.json"))
                self.put("win/keys.json", '{"mine": 1}')
                self.put("win/layouts/my.json", '{"mine": 2}')
                self.window()
                if known:       # one of Linux, and linked again: it was written after that
                    self.put(".config/my-herdr/installed.json", record)
                    self.window()
                out = self.window(out=True).out
                for name in ("keys.json", "layouts/my.json"):
                    beside = self.at("win/" + name) + ".before-my-herdr"
                    self.assertIn(f"stays: {beside} (a copy of yours)", out)
                    self.assertTrue(os.path.isfile(beside))
        self.start()
        self.install()
        self.put("win/keys.json", '{"mine": 1}')        # with the record it comes back, and there is nothing to name
        self.window()
        self.assertNotIn("keys.json", "".join(x for x in self.window(out=True).out.splitlines() if x.startswith("stays:")))
        self.assertEqual(self.json("win/keys.json"), {"mine": 1})

    def test_the_settings_that_a_stranger_had_there_are_named(self):
        self.put("win/settings.json", '{"zoom": 3}')
        self.window()
        r = self.window(out=True)
        self.assertEqual([x for x in r.out.splitlines() if "may be yours" in x], [f"stays: {self.at('win/settings.json')}: a copy that may be yours"])
        self.assertEqual(self.text("win/settings.json"), '{"zoom": 3}')
        self.assertFalse(os.path.exists(self.at("win/themes/a-theme.json")))


if __name__ == "__main__":
    unittest.main()
