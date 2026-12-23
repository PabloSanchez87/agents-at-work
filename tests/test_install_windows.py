"""scripts/install.py on native Windows, the whole list in a home of its own: what scripts/link.ps1 did by itself before (its
launchers, copies, hard links and list of files), the same as before, put again, taken out, and cut at every step. The program
around it, scripts/link.ps1: test_link_ps1.py. What is the same on every platform: test_install.py."""
import contextlib, io, json, os, re, shutil, subprocess, sys, unittest
from unittest import mock
import _checkout
import _home  # noqa: F401  (this process's home is a temporary one)
import test_install as common
from _marks import slow
from _platform import WINDOWS, rmtree

if WINDOWS:
    import _winapi
BASH = next((p for p in (os.path.join(os.environ.get(v, ""), "Git", "bin", "bash.exe") for v in ("ProgramFiles", "ProgramW6432"))
             if os.path.isfile(p)), "") if WINDOWS else ""
APP, BIN = ".config/herdr-app", ".local/bin"
RECORD = ".config/my-herdr/installed.json"
CUT = "a cut"
NOT_HERE = re.compile("WARNING: not found on the PATH of this terminal: .*\n")     # claude and hc may not be in this computer


def sh(path):
    return "/" + path[0].lower() + path[2:].replace("\\", "/")


@unittest.skipUnless(WINDOWS, "native Windows: launchers, junctions and hard links instead of symbolic links")
class Case(common.Case):
    __unittest_skip__ = False       # the other one is for POSIX

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        keep = ("ProgramFiles", "LOCALAPPDATA", "TEMP", "TMP", "SystemRoot")
        cls.env.update({k: os.environ[k] for k in keep if k in os.environ}, CLAUDE_CODE_GIT_BASH_PATH=BASH, MY_HERDR_PYTHON=sys.executable)

    @classmethod
    def checkout(cls, name):
        made = super().checkout(name)
        _checkout.write(os.path.join(made.path, "herdr", "config", "settings.json"), '{"zoom": 1, "wsl": "Debian"}\n')
        return made

    def link(self, name, target):
        os.makedirs(os.path.dirname(self.at(name)), exist_ok=True)
        _winapi.CreateJunction(os.path.normpath(target), self.at(name))

    def tree(self):
        out, installed = {}, self.one.program.installed

        def walk(top):
            for name in sorted(os.listdir(top)):
                path = os.path.join(top, name)
                at = os.path.relpath(path, self.home).replace(os.sep, "/")
                if at == ".cache":
                    continue
                if installed.link_at(path):
                    out[at] = "-> " + installed.link_at(path)
                elif os.path.isdir(path):
                    out[at] = None
                    walk(path)
                else:
                    with open(path, "rb") as f:
                        what = re.sub(rb',\s*"earlier": \d+', b"", re.sub(rb'"time": \d+', b'"time": 0', f.read()))
                    out[at] = os.stat(path).st_mode, what
        walk(self.home)
        for c in (self.one, self.two):
            out[c.path] = sorted(self.git(c.path, "config", "--local", "--list").splitlines())
        return out

    def changed(self, before, after):
        return {p for p in {*before, *after} if before.get(p, 0) != after.get(p, 0)}

    def two_profiles(self):
        super().two_profiles()
        self.put(APP + "/programs.json", {"programs": {"lazygit": {"name": "Git"}}})

    def full(self):
        """Things of the person's in every place we write in."""
        self.two_profiles()
        self.put(".claude/CLAUDE.md", "mine\n\nwithout a last line break")
        self.put(".codex/AGENTS.md", "mine too\r\n")
        self.put(".claude/skills/herdr/SKILL.md", "a skill of theirs with one of our names")
        self.put("tools/x", "theirs")
        self.link(APP + "/mods/my-files", self.at("tools"))
        self.put(BIN + "/my-env", "#!/bin/sh\necho mine\n")
        self.put(BIN + "/my-web.cmd", "@echo mine\r\n")
        self.put(APP + "/settings.json", '{"zoom": 1.5}\n')
        self.put(APP + "/keys.json", '{"mine": 1}')
        self.put(APP + "/layouts/my.json", '{"mine": 2}')
        self.put(APP + "/themes/a-theme.json", '{"mine": 3}')

    def commands(self, *skip):
        modules = self.one.program.modules
        return {r.name: r.source for r in modules.load() if r.kind == "command" and r.platform != "posix" and r.name not in skip}

    def before_the_record(self, python=sys.executable, repo=None, bash="%ProgramFiles%\\Git\\bin\\bash.exe", settings=False):
        """As the link.ps1 of before left a computer: what it did by itself, byte by byte; the profiles were always the settings
        program's. settings: a later one, whose settings program wrote a record of its part."""
        if settings:
            program = self.one.program
            with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(program.settings, "run_guards", lambda c: []), \
                    contextlib.redirect_stdout(io.StringIO()):
                program.settings.install(program.profiles(program.places()[1]))
            record = self.text(RECORD)
        self.install()
        os.remove(self.at(RECORD))
        if settings:
            self.put(RECORD, record)
        for n in ("my-unlink", "my-unlink.cmd"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(self.at(BIN + "/" + n))
        repo, head = sh(repo or self.one.path), "#!/bin/sh\n# my-herdr launcher (scripts/link.ps1): do not edit.\n"
        for name, source in self.commands("my-unlink").items():
            run = f'exec "{sh(python)}" -X utf8 -I "{repo}/{source}" "$@"\n' if source.endswith(".py") else \
                f'MY_HERDR_PYTHON=${{MY_HERDR_PYTHON:-"{sh(python)}"}}; export MY_HERDR_PYTHON\nexec sh "{repo}/{source}" "$@"\n'
            self.put(f"{BIN}/{name}", head + run)
            self.put(f"{BIN}/{name}.cmd", f'@echo off\r\nrem my-herdr launcher (scripts/link.ps1): do not edit.\r\n"{bash}" "%~dp0{name}" %*\r\n')
        self.put(APP + "/layouts/.my-herdr-links", "my.json\r\nconfig/keys.json\r\nconfig/settings.json\r\n")

    def theirs(self, tree):
        """programs.json comes back with the same content, not with its line breaks."""
        return {p: json.loads(x[1]) if p.endswith("programs.json") else x for p, x in tree.items() if p != ".claude/settings.json.bak"}

    CALLS = ("replace", "rename", "link", "mkdir", "unlink", "remove", "rmdir")

    def cut(self, act, n=0, at="nowhere"):
        """From the n-th change of the disk on, or the first one of a path that ends so, nothing else changes. Gives how many
        there were."""
        program, seen, stopped, real_open = self.one.program, [], [], open

        def stops(path):
            if n and len(seen) >= n or os.fspath(path).endswith(at) or stopped:
                stopped.append(1)
            return bool(stopped)

        def wrap(real):
            def call(*args, **kwargs):
                if stops(args[0]):
                    raise KeyboardInterrupt(CUT)
                seen.append(1)
                return real(*args, **kwargs)
            return call

        def only_read(file, mode="r", *args, **kwargs):
            if set(mode) & set("wax+") and stops(file):
                raise KeyboardInterrupt(CUT)
            return real_open(file, mode, *args, **kwargs)
        with contextlib.ExitStack() as stack:
            for name in self.CALLS:
                stack.enter_context(mock.patch.object(os, name, wrap(getattr(os, name))))
            stack.enter_context(mock.patch.object(program.claude_memory, "junction_to", wrap(program.claude_memory.junction_to)))
            stack.enter_context(mock.patch.object(_winapi, "CreateJunction", wrap(_winapi.CreateJunction)))
            stack.enter_context(mock.patch("builtins.open", only_read))
            with contextlib.suppress(KeyboardInterrupt):
                act()
        return len(seen)


class Whole(Case):
    def test_a_cut_before_the_file_of_the_modules_goes(self):
        self.two_profiles()
        before = self.tree()
        self.install()
        self.cut(lambda: self.uninstall(code=None), at=os.path.join("my-herdr", "modules"))
        self.assertTrue(os.path.exists(self.at(".config/my-herdr/modules")))
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_out_it_is_as_it_was(self):
        for name in self.each():
            before = self.tree()
            for terminal in (False, True):
                self.install(terminal=terminal)
                self.assertGreater(len(self.tree()), len(before) + 30)
                r = self.uninstall()
                after = self.tree()
                if name == "shared_memory":
                    after, before = ({p: x for p, x in t.items() if "/projects" not in p} for t in (after, before))
                self.same(self.theirs(after), self.theirs(before), r.out)

    @slow
    def test_the_second_time_nothing_changes_and_nothing_is_said(self):
        for _ in self.each():
            self.install()
            before = self.tree()
            for args in ((), ("--dry-run",)):
                self.assertNotIn("my-herdr changes", self.install(*args).out)
                self.assertEqual(self.changed(before, self.tree()), set())

    def test_the_preview_writes_nothing_and_is_what_happens(self):
        self.full()
        for run in (self.install, self.uninstall):
            before = self.tree()
            shown = run("--dry-run").out
            self.same(self.tree(), before)
            self.assertIn("\nThis was --dry-run: nothing was ", shown)
            shown = re.split("\nstays:|\nThis was --dry-run", shown[shown.index("my-herdr changes"):])[0].strip()
            self.assertIn(shown, run().out)

    def test_what_is_theirs_stays_and_is_named(self):
        self.full()
        err = self.install().err
        for name, why in ((BIN + "/my-env", "exists and is not a my-herdr launcher"), (BIN + "/my-web.cmd", "exists and is not a my-herdr launcher"),
                          (APP + "/themes/a-theme.json", "is not as my-herdr has it"), (APP + "/layouts/my.json", "is not as my-herdr has it"),
                          (APP + "/mods/my-files", "links somewhere else"), (".claude/skills/herdr", "exists and is not a link")):
            self.assertIn(f"WARNING: {self.at(name)} {why}; leaving it alone", err)
        self.assertFalse(os.path.exists(self.at(BIN + "/my-env.cmd")))      # it would run theirs
        self.assertEqual(self.text(APP + "/settings.json"), '{"zoom": 1.5}\n')
        self.assertEqual(self.text(APP + "/keys.json.before-my-herdr"), '{"mine": 1}')
        self.assertEqual(self.text(APP + "/layouts/.my-herdr-links"), "config/keys.json\r\nconfig/settings.json\r\n")


@slow
class Cuts(Case):
    """Whatever the step, my-unlink alone gives the home back."""
    POINTS = 6      # of each one; with more it takes minutes

    def sweep(self, name, out):
        def begin():
            getattr(self, name)()
            before = self.tree()
            if out:
                self.install()
            return before
        act = (lambda: self.uninstall(code=None)) if out else (lambda: self.install(code=None))
        begin()
        calls = self.cut(act)
        self.assertGreater(calls, 40)
        for n in sorted({1 + i * (calls - 1) // (self.POINTS - 1) for i in range(self.POINTS)}):
            before = begin()
            self.cut(act, n)
            r = self.uninstall()
            with self.subTest(n=n):
                self.same(self.theirs(self.tree()), self.theirs(before), r.out)

    def test_installing_in_an_empty_home(self):
        self.sweep("two_profiles", False)

    def test_installing_over_things_of_theirs(self):
        self.sweep("full", False)

    def test_uninstalling(self):
        self.sweep("two_profiles", True)

    def test_uninstalling_what_was_over_things_of_theirs(self):
        self.sweep("full", True)


class FromBefore(Case):
    """A computer with what the link.ps1 from before the record installed."""
    @slow
    def test_the_first_run_only_adds_the_record_and_my_unlink(self):
        for start, settings in (("everything_on", False), ("two_profiles", False), ("shared_memory", False), ("two_profiles", True)):
            with self.subTest(start, settings=settings):
                getattr(self, start)()
                self.before_the_record(settings=settings)
                before = self.tree()
                r = self.install(terminal=True)
                self.assertEqual((r.asked, NOT_HERE.sub("", r.err)), ([], ""))
                new = {BIN + "/my-unlink", BIN + "/my-unlink.cmd"} if "my-unlink" in self.commands() else set()
                new |= {BIN + "/my-update.cmd"} if "my-update" in self.commands() else set()        # with what lets it be written while it runs
                self.assertEqual(self.changed(before, self.tree()), {RECORD, *new})
                self.assertNotIn("my-herdr changes", self.install().out)
                self.assertEqual({(u["file"], u["origin"]) for u in self.units() if u["kind"] == "file" and u["origin"] != "ours"
                                  and u["file"].startswith((self.at(APP), self.at(BIN)))}, {(self.at(APP + "/settings.json"), "unknown")})

    def test_a_launcher_with_another_python_or_another_name_of_the_checkout_is_brought_up_to_date(self):
        self.two_profiles()
        self.install()
        want = self.text(BIN + "/fric")
        other = os.path.join(self.top, "by another name")
        _winapi.CreateJunction(self.one.path, other)
        self.addCleanup(os.rmdir, other)
        self.before_the_record(python="C:\\old\\python.exe", repo=other)
        r = self.install()
        self.assertNotIn("not a my-herdr launcher", r.err)
        self.assertEqual(self.text(BIN + "/fric"), want)
        self.put(BIN + "/fric", want.replace("my-herdr launcher", "Lanzador de mi-herdr"))      # with a record too
        self.install()
        self.assertEqual(self.text(BIN + "/fric"), want)

    def test_a_theme_that_differs_is_updated_and_kept(self):
        """Ours, but older, or one that the person edited: they look the same."""
        self.two_profiles()
        self.before_the_record()
        self.put(APP + "/themes/a-theme.json", '{"older": 1}')
        r = self.install(terminal=True)
        self.assertEqual((r.asked, self.text(APP + "/themes/a-theme.json")), ([], "{}\n"))
        self.assertEqual(self.text(APP + "/themes/a-theme.json.before-my-herdr"), '{"older": 1}')
        self.uninstall()
        self.assertEqual(self.text(APP + "/themes/a-theme.json"), '{"older": 1}')

    def test_without_a_record_what_is_of_this_checkout_goes(self):
        self.two_profiles()
        before = self.tree()
        self.before_the_record()
        r = self.uninstall()
        after = self.tree()
        settings = {p for p in after if p.endswith("settings.json") or p.endswith(".bak")}     # herdr's, and our deny rules: they may be theirs
        self.assertEqual({p for p in self.changed(before, after) if not isinstance(after.get(p, 0), type(None))} - settings
                         - {self.one.path, ".config/my-herdr/installer.lock", APP + "/programs.json"}, set(), r.out)
        self.assertFalse([p for p in after if p.startswith(BIN + "/") or "/themes/" in p or "/layouts/" in p or p.endswith("keys.json")])

    def test_without_a_record_what_is_not_of_this_checkout_stays(self):
        self.two_profiles()
        self.before_the_record(repo="D:\\another\\checkout")
        self.put(APP + "/themes/a-theme.json", "{}")
        self.assertNotIn("fric: a copy", self.uninstall().out)      # a launcher says whose it is
        self.assertTrue(os.path.exists(self.at(BIN + "/fric")) and os.path.exists(self.at(BIN + "/fric.cmd")))
        self.assertEqual(self.text(APP + "/themes/a-theme.json"), "{}")
        self.two_profiles()     # the mods too: its layouts have the same in them as ours, and they are not
        self.install(checkout=self.two)
        os.remove(self.at(RECORD))
        self.put(APP + "/layouts/.my-herdr-links", "my.json\n")
        now = self.tree()
        self.assertNotIn("-links: a copy", self.uninstall().out)
        after = self.changed(now, self.tree()) - {APP + "/programs.json"}       # the + menu entry does not say whose it is
        self.assertEqual({p for p in after if p.startswith((APP, BIN))}, set())

    def test_copies_that_may_be_the_persons_are_named(self):
        """Without a record; with one that a later link.ps1 made; and the settings.json that a stranger had."""
        def named(*args):
            return {x[len("stays: "):].split(": a copy")[0] for x in self.uninstall(*args).out.splitlines() if "may be yours" in x and "deny" not in x}
        settings, theme, layout = (self.at(APP + name) for name in ("/settings.json", "/themes/a-theme.json", "/layouts/my.json"))
        for start in ("no record", "a later one", "a stranger"):
            with self.subTest(start):
                self.two_profiles()
                if start == "a stranger":
                    self.put(APP + "/settings.json", '{"zoom": 3}')
                    self.install()
                else:
                    self.before_the_record()
                want = {settings}       # the record, if there is one, does not know whose it is
                if start == "a later one":
                    self.install()
                if start == "no record":
                    os.remove(layout)       # another file, not the hard link
                    self.put(APP + "/layouts/my.json", '{"edited": 1}')
                    self.put(APP + "/themes/a-theme.json", '{"edited": 1}')
                    want = {settings, theme, layout}
                self.assertEqual(named("--dry-run"), want)
                self.assertEqual(named(), want)
                self.assertTrue(all(map(os.path.isfile, {settings, *want})))

    def test_a_launcher_that_the_person_edited_stays(self):
        """Ours is only the text that we write, with any path of Python, of this checkout or of bash."""
        for start in (self.install, self.before_the_record):
            with self.subTest(start.__name__):
                self.two_profiles()
                start()
                self.put(BIN + "/fric", self.text(BIN + "/fric") + "# mine\n")
                self.put(BIN + "/my-env.cmd", "@set MINE=1\r\n" + self.text(BIN + "/my-env.cmd"))
                out = self.uninstall().out
                self.assertEqual(sorted(os.listdir(self.at(BIN))), ["fric", "my-env.cmd"])
                for name in ("fric", "my-env.cmd"):
                    self.assertIn(f"stays: {self.at(BIN + '/' + name)}: it is not as my-herdr left it", out)
        self.two_profiles()
        self.install()
        text = self.text(BIN + "/my-web") + "# mine\n"
        self.put(BIN + "/my-web", text)
        self.put(".config/my-herdr/preferences", common.ALL_ON.replace("module.machines=on", "module.machines=off"))
        self.assertIn(f"{self.at(BIN + '/my-web')} is not as my-herdr left it; leaving it alone", self.install().err)
        self.assertEqual(self.text(BIN + "/my-web"), text)

    def test_the_keys_that_an_older_one_put_aside_come_back(self):
        for between in (True, False):
            for changed in (False, True):
                with self.subTest(installed_after=between, changed=changed):
                    self.two_profiles()
                    self.before_the_record()
                    self.put(APP + "/keys.json.before-my-herdr", '{"mine": 1}')
                    if changed and not between:
                        continue        # it is not as we have it: it stays, and is named
                    if changed:
                        os.remove(self.at(APP + "/keys.json"))
                        self.put(APP + "/keys.json", '{"an older one of ours": 1}')
                    if between:
                        self.install()
                    self.uninstall()
                    self.assertEqual(self.json(APP + "/keys.json"), {"mine": 1})
                    self.assertFalse(os.path.exists(self.at(APP + "/keys.json.before-my-herdr")))

    def test_what_older_ones_left_beside_is_named(self):
        self.two_profiles()
        self.before_the_record()
        self.put(APP + "/settings.json.before-my-herdr", '{"theirs": 1}')
        self.put(APP + "/layouts/mi.json", "{}")
        self.assertIn("mi.json exists and is not ours", self.install("--dry-run").err)
        self.put(APP + "/layouts/.mi-herdr-links", "mi.json\r\n")
        os.remove(self.at(".config/my-herdr/modules"))      # older still
        self.put(APP + "/settings.json", '{"zoom": 3}')
        r = self.install()
        self.assertNotIn("mi.json", r.err)
        self.assertNotIn("as you have it", r.out)       # this is no new computer
        out = self.uninstall().out
        self.assertIn(f"stays: {self.at(APP + '/settings.json.before-my-herdr')} (a copy of yours)", out)
        self.assertIn(f"stays: {self.at(APP + '/layouts/mi.json')}: a copy that may be yours", out)

    def test_an_older_one_wrote_its_launchers_later_and_my_unlink_alone(self):
        self.two_profiles()
        before = self.tree()
        self.install()
        for name in ("fric", "my-env"):
            self.put(f"{BIN}/{name}", self.text(f"{BIN}/{name}").replace(sh(sys.executable), "/c/old/python.exe"))
        self.put(APP + "/layouts/.my-herdr-links", "my.json\n")
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_launchers_that_another_checkout_wrote_later_stay(self):
        self.two_profiles()
        self.install()
        text = self.text(BIN + "/fric").replace(sh(self.one.path), sh(self.two.path))
        self.put(BIN + "/fric", text)
        self.put(BIN + "/my-web", "of the person's")
        out = self.uninstall().out
        self.assertEqual(sorted(os.listdir(self.at(BIN))), ["fric", "fric.cmd", "my-web"])
        self.assertIn("another checkout of my-herdr has replaced", out)
        self.assertIn(f"stays: {self.at(BIN + '/my-web')}: it is not as my-herdr left it", out)
        self.assertEqual(self.text(BIN + "/fric"), text)

    def test_two_checkouts_one_after_the_other(self):
        self.two_profiles()
        before = self.tree()
        self.install()
        self.install(checkout=self.two)
        between = self.tree()
        self.uninstall()        # nothing is of the first one any more
        self.assertEqual({p for p in self.changed(between, self.tree()) if p.startswith((APP, BIN))}, set())
        self.uninstall(checkout=self.two)
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_an_older_link_ps1_that_ran_later(self):
        """It writes its list again: ours all the same."""
        self.two_profiles()
        before = self.tree()
        self.install()
        self.put(APP + "/layouts/.my-herdr-links", "my.json\nconfig/keys.json\nconfig/settings.json\nother.json\n")
        self.put(APP + "/layouts/.mi-herdr-links", "mi.json\r\n")
        now = self.tree()
        self.install()
        self.assertEqual(self.changed(now, self.tree()), {RECORD})      # it is ours as it is now
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))


class Pieces(Case):
    def test_a_list_with_more_names_is_left_as_it_is(self):
        self.two_profiles()
        self.install()
        name, more = APP + "/layouts/.my-herdr-links", "my.json\nconfig/keys.json\nconfig/settings.json\nother.json\n"
        self.put(name, more)
        self.install()
        self.assertEqual(self.text(name), more)
        self.put(name, "my.json\n")
        self.install()
        self.assertEqual(self.text(name), "my.json\r\nconfig/keys.json\r\nconfig/settings.json\r\n")

    def test_once_it_has_brought_something_up_to_date_nothing_is_left_to_do(self):
        """my-update takes anything that the installer would still do as a failure."""
        self.two_profiles()
        self.install()
        self.put(APP + "/layouts/.my-herdr-links", "my.json\n")
        self.put(BIN + "/my-env", self.text(BIN + "/my-env") + "# another\n")
        self.install()
        now = self.tree()
        self.install()
        self.assertEqual(self.changed(now, self.tree()), set())

    def test_a_launcher_that_the_person_edited_is_never_taken_for_one_of_before(self):
        """The installer writes over it; if they put theirs back, my-unlink leaves it."""
        self.two_profiles()
        self.install()
        mine = self.text(BIN + "/my-queue") + "# mine\n"
        self.put(BIN + "/my-queue", mine)
        self.install()
        self.install()
        self.put(BIN + "/my-queue", mine)
        self.uninstall()
        self.assertEqual(self.text(BIN + "/my-queue"), mine)

    def test_launchers(self):
        self.two_profiles()
        self.install()
        py = sh(sys.executable)
        self.assertEqual(self.text(BIN + "/fric"), "#!/bin/sh\n# my-herdr launcher (scripts/link.ps1): do not edit.\n"
                         f'MY_HERDR_PYTHON=${{MY_HERDR_PYTHON:-"{py}"}}; export MY_HERDR_PYTHON\nexec sh "{sh(self.one.path)}/scripts/fric.sh" "$@"\n')
        self.assertTrue(self.text(BIN + "/my-env").endswith(f'exec "{py}" -X utf8 -I "{sh(self.one.path)}/scripts/my_env.py" "$@"\n'))
        if not BASH:
            self.skipTest("the .cmd ones need Git for Windows in its usual folder")
        bash = '"%ProgramFiles%\\Git\\bin\\bash.exe"'
        self.assertEqual(self.text(BIN + "/fric.cmd"), '@echo off\r\nrem my-herdr launcher (scripts/link.ps1): do not edit.\r\n'
                         f'{bash} "%~dp0fric" %*\r\n')
        leaving = {n for n in os.listdir(self.at(BIN)) if n.endswith(".cmd") and "(goto)" in self.text(f"{BIN}/{n}")}
        self.assertEqual(leaving, {"my-unlink.cmd", "my-update.cmd"} & {n + ".cmd" for n in self.commands()})
        self.assertFalse(os.path.exists(self.at(BIN + "/my-try")))

    def test_without_git_bash_there_is_no_cmd_and_the_ones_there_stay(self):
        self.two_profiles()
        self.install(CLAUDE_CODE_GIT_BASH_PATH="")
        self.assertEqual([n for n in os.listdir(self.at(BIN)) if n.endswith(".cmd")], [])
        self.assertNotIn("claude-second", self.text(APP + "/programs.json"))
        self.install()
        self.assertIn("my-claude", self.text(APP + "/programs.json"))
        self.install(CLAUDE_CODE_GIT_BASH_PATH="")
        self.assertTrue(os.path.exists(self.at(BIN + "/fric.cmd")))
        self.uninstall()
        self.assertFalse(os.path.exists(self.at(BIN)))

    def test_the_menu_entry_needs_our_my_claude(self):
        for name in ("my-claude", "my-claude.cmd"):
            self.two_profiles()
            self.put(f"{BIN}/{name}", "theirs")
            self.install()
            self.assertEqual(list(self.json(APP + "/programs.json")["programs"]), ["lazygit"], name)

    def test_the_same_that_the_person_had_already_is_theirs(self):
        self.two_profiles()
        for name in ("layouts/my.json", "keys.json"):
            self.put(f"{APP}/{name}", "{}")
        self.put(APP + "/themes/a-theme.json", "{}\n")
        self.assertEqual(NOT_HERE.sub("", self.install().err), "")
        there = {u.get("file") or u["path"]: u["origin"] for u in self.units() if u["kind"] in ("file", "hardlink")}
        self.assertEqual([there[self.at(f"{APP}/{n}")] for n in ("layouts/my.json", "keys.json", "themes/a-theme.json")], ["there"] * 3)

    def test_the_settings_of_herdr(self):
        self.everything_on()
        self.install()
        self.assertEqual(self.json(APP + "/settings.json"), {"zoom": 1})
        source = os.path.join(self.one.path, "herdr", "config", "settings.json")
        os.remove(self.at(APP + "/settings.json"))
        os.link(source, self.at(APP + "/settings.json"))        # as a very old link.ps1 left it: herdr would write in the checkout
        self.install()
        self.assertFalse(os.path.samefile(source, self.at(APP + "/settings.json")))
        self.assertEqual(self.json(APP + "/settings.json"), {"zoom": 1})
        with open(source, encoding="utf-8") as f:
            self.assertIn("wsl", f.read())
        self.assertNotIn("my-herdr changes", self.install().out)

    def test_a_module_turned_off(self):
        self.two_profiles()
        self.install()
        want = self.text(BIN + "/my-web")
        off = common.ALL_ON.replace("module.machines=on", "module.machines=off")
        self.put(".config/my-herdr/preferences", off)
        self.install()
        self.assertFalse([n for n in os.listdir(self.at(BIN)) if n.startswith(("my-web", "my-orchestrator"))])
        self.assertNotIn("my-web", self.text(RECORD))
        self.put(".config/my-herdr/preferences", common.ALL_ON)
        self.install()
        os.remove(self.at(BIN + "/my-web"))         # as a run cut short leaves it
        self.put(".config/my-herdr/preferences", off)
        self.install()
        self.assertFalse(os.path.exists(self.at(BIN + "/my-web.cmd")))
        for text in ("mine", want.replace(sh(self.one.path), "/d/another")):       # the person's, or another checkout's
            self.put(BIN + "/my-web", text)
            self.put(BIN + "/my-web.cmd", "rem my-herdr launcher")
            self.install()
            self.assertEqual((self.text(BIN + "/my-web"), self.text(BIN + "/my-web.cmd")), (text, "rem my-herdr launcher"))

    def test_the_checkout_by_another_name_is_the_same(self):
        self.two_profiles()
        other = os.path.join(self.top, "a junction")
        _winapi.CreateJunction(self.one.path, other)
        self.addCleanup(os.rmdir, other)
        program = _checkout.load(other, self.env)
        self.assertEqual((program.TOP, program.REPO), (self.one.program.TOP, self.one.program.REPO))
        self.install()
        mod = self.at(APP + "/mods/my-files")
        os.rmdir(mod)
        _winapi.CreateJunction(os.path.join(other, "herdr", "mods", "my-files"), mod)
        self.assertNotIn("links somewhere else", self.install().err)
        self.assertEqual(self.one.program.installed.link_at(mod), os.path.join(self.one.path, "herdr", "mods", "my-files"))

    def test_on_another_drive_it_says_that_it_copies(self):
        self.two_profiles()
        with mock.patch.object(self.one.program, "same_drive", lambda path: False):
            err = self.install().err
            for name in ("layouts/my.json", "keys.json"):
                self.assertRegex(err, re.escape(self.at(f"{APP}/{name}")) + " is a copy.*another drive")
            self.assertNotIn("is a copy", self.install().err)

    @slow
    def test_herdr_had_its_settings(self):
        self.herdr_had_its_settings()

    def test_a_new_computer_is_told_that_it_has_no_guards(self):
        self.a_new_computer_is_told_that_it_has_no_guards()

    def test_a_file_in_utf_16_stops_it(self):
        self.a_file_in_utf_16_stops_it()

    def test_the_order_that_the_error_of_utf_16_gives(self):
        self.the_order_that_the_error_of_utf_16_gives()

    def test_a_second_profile_that_cannot_be_read_is_said_and_the_rest_goes_on(self):
        self.two_profiles()
        handle = _winapi.CreateFile(self.at(".config/my-herdr/second-profile"), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
        try:
            err = self.install().err
        finally:
            _winapi.CloseHandle(handle)
        self.assertRegex(err, "WARNING: .*second-profile cannot be read .*: no second profile")
        self.assertTrue(self.guards())

    def test_what_a_checkout_that_is_gone_left(self):
        self.what_a_checkout_that_is_gone_left()

    def symlink(self, name, target):
        try:
            os.symlink(target, self.at(name))
        except OSError as e:
            self.skipTest(f"this computer makes no symbolic links without administrator rights: {e}")

    def test_a_symbolic_link_to_a_file_in_the_folder_of_herdr(self):
        """As link-windows-from-wsl.sh leaves them, to a checkout; or to the person's dotfiles, with the same in them."""
        sources = {"/keys.json": "herdr/config/keys.json", "/layouts/my.json": "herdr/layouts/my.json", "/themes/a-theme.json": "herdr/themes/a-theme.json"}
        for to in ("checkout", "dotfiles"):
            with self.subTest(to):
                self.two_profiles()
                for folder in ("mods", "layouts", "themes"):
                    os.makedirs(self.at(APP + "/" + folder))
                for source in sources.values():
                    with open(os.path.join(self.one.path, source), encoding="utf-8") as f:
                        self.put("dotfiles/" + source, f.read())
                before = self.tree()
                for name, source in sources.items():
                    self.symlink(APP + name, os.path.join(self.one.path if to == "checkout" else self.at("dotfiles"), *source.split("/")))
                linked = self.tree()
                with mock.patch.object(self.one.program.settings, "once_written", side_effect=OSError("cut")):
                    self.install(code=1)
                self.same(self.tree(), linked)
                self.assertTrue(all(os.path.islink(self.at(APP + name)) for name in sources))
                self.install()
                self.assertTrue(self.guards())
                self.assertNotIn("my-herdr changes", self.install().out)
                self.uninstall()        # ours go, the person's stay
                self.same(self.theirs(self.tree()), self.theirs(before if to == "checkout" else linked))

    def test_such_a_link_in_the_place_of_ours(self):
        """The Windows app in WSL mode puts it after us: my-unlink still gives back what was there before."""
        self.two_profiles()
        self.put(APP + "/keys.json", '{"mine": 1}')
        before = self.tree()
        self.install()
        for again in (False, True):
            with self.subTest(installed_again=again):
                for name, source in (("/keys.json", "config/keys.json"), ("/themes/a-theme.json", "themes/a-theme.json")):
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(self.at(APP + name))
                    self.symlink(APP + name, os.path.join(self.one.path, "herdr", *source.split("/")))
                self.install()
                self.assertFalse(os.path.islink(self.at(APP + "/keys.json")))
        self.uninstall()
        self.same(self.theirs(self.tree()), self.theirs(before))

    def test_undoing_brings_back_a_symbolic_link_and_no_junction(self):
        self.start()
        installed = self.one.program.installed
        self.put("d/a.json", "{}")
        for target in (self.at("d/a.json"), "a.json"):
            path = self.at("d/link.json")
            self.symlink("d/link.json", target)
            was = os.readlink(path)
            op = installed.Link(path, installed.link_at(path), None)
            op.do()
            self.assertFalse(os.path.lexists(path))
            op.undo()
            self.assertTrue(os.path.islink(path) and os.path.samefile(path, self.at("d/a.json")))
            self.assertEqual(os.readlink(path), was)
            os.remove(path)

    def test_a_junction_that_cannot_be_made_is_named(self):
        """In a network folder Windows only says "Access is denied"."""
        self.start()
        with mock.patch.object(self.one.program.installed.claude_memory, "make_link", side_effect=PermissionError(13, "Access is denied", None, 5)):
            err = self.install(code=1).err
        self.assertRegex(err, r"ERROR: cannot link .*herdr-app.mods.* to .*herdr.mods.*Access is denied")
        self.assertIn("nothing was changed", err)

    def test_my_unlink_does_not_name_the_installer(self):
        self.two_profiles()
        self.install()
        handle = _winapi.CreateFile(self.at(APP + "/keys.json"), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
        try:
            err = self.uninstall(code=1).err
        finally:
            _winapi.CloseHandle(handle)
        self.assertIn("Close that program and run my-unlink again", err)
        self.assertNotIn("the installer", err)

    def test_a_checkout_in_a_folder_that_git_bash_does_not_convert(self):
        """With one of these in its name, a program of Windows would get /c/... as it is."""
        program = self.one.program
        for folder in ("C:/Users/O'Brien/my-herdr", "C:/a;b/my-herdr", "C:/[x]/my-herdr"):
            with self.subTest(folder), mock.patch.object(program, "REPO", folder), mock.patch.object(program, "TOP", folder.replace("/", "\\")):
                env, sh_one = (program.sh_launcher("scripts/" + n) for n in ("my_env.py", "fric.sh"))
                self.assertIn(f'-I "{folder}/scripts/my_env.py"'.encode(), env)
                self.assertIn(f'exec sh "{sh(folder)}/scripts/fric.sh"'.encode(), sh_one)
                for name, source, data in (("my-env", "scripts/my_env.py", env), ("fric", "scripts/fric.sh", sh_one)):
                    self.assertTrue(program.runs_this(data, source) and program.runs_this(data) and program.as_written(name, data))

    def test_one_account_again_stays_so(self):
        """The profile of before keeps its guards; without second-profile it is not one of ours any more."""
        self.everything_on()
        self.install()
        shutil.copytree(self.at(".claude"), self.at(".claude-personal"))
        for name in ("installed.json", "modules"):
            os.remove(self.at(".config/my-herdr/" + name))
        self.assertNotIn("claude-personal", self.install().out)
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/second-profile")))

    def test_a_second_profile_that_is_none_is_said(self):
        self.a_second_profile_that_is_none_is_said()

    def test_a_junction_to_nothing_stops_them(self):
        self.a_link_to_nothing_stops_them([".claude", ".codex", APP, APP + "/mods", ".claude/skills"])

    def test_a_symbolic_link_to_nothing_stops_them(self):
        self.a_link_to_nothing_stops_them(self.WRITTEN, self.symlink)

    def test_what_is_gone_with_no_link_does_not_stop_them(self):
        self.what_is_gone_with_no_link_does_not_stop_them(".claude")

    def test_the_second_profile_is_made(self):
        for share in (False, True):
            self.everything_on()
            os.makedirs(self.at(".claude"))
            self.put(".config/my-herdr/second-profile", "~/.claude-two\n")
            if share:
                self.put(".config/my-herdr/share-memory", "")
            before = self.tree()
            self.assertNotIn("does not exist", self.install().err)
            self.assertIn("hooks", self.json(".claude-two/settings.json"))
            self.assertEqual(os.path.exists(self.at(self.memories()[1])), share)
            self.assertNotIn("my-herdr changes", self.install().out)
            self.uninstall()
            self.assertEqual({p for p in self.changed(before, self.tree()) if "/projects" not in p}, {".claude-two"} if share else set())

    def test_keys_in_use_stop_it_whole_and_say_which(self):
        self.two_profiles()
        self.put(APP + "/keys.json", '{"mine": 1}')
        self.put(".claude/settings.json", {"model": "x"})
        before = self.tree()
        for shared in (3, 0):       # to read and write, as most programs; with nobody, not even to read
            handle = _winapi.CreateFile(self.at(APP + "/keys.json"), _winapi.GENERIC_READ, shared, 0, _winapi.OPEN_EXISTING, 0, 0)
            try:
                err = self.install(code=1).err
            finally:
                _winapi.CloseHandle(handle)
            self.assertIn(f"another program has it open: {self.at(APP + '/keys.json')}. Close that program and run the installer again", err)
            self.assertIn("nothing was changed", err)
            self.assertIn("no guards yet in", err)
            self.same(self.tree(), before)
        self.install()
        with open(self.at(APP + "/keys.json"), encoding="utf-8"):       # it does not change: nobody looks
            self.assertNotIn("my-herdr changes", self.install().out)

    def test_a_broken_block_stops_it_and_the_guards_that_were_there_stay(self):
        self.two_profiles()
        self.install()
        self.put(".claude-two/CLAUDE.md", common.BEGIN + " (managed by my-herdr/scripts/link.sh) -->\nno end\n")
        os.remove(self.at(BIN + "/fric"))
        before = self.tree()
        err = self.install(code=1).err
        self.assertRegex(err, r"\.claude-two.CLAUDE\.md: the my-herdr block starting at line 1 has no end marker .*Add it where the block ends")
        self.same(self.tree(), before)
        self.assertIn("secrets_guard.py", self.text(".claude/settings.json"))

    def test_the_old_names_go(self):
        self.two_profiles()
        old = os.path.join(self.top, "mi-herdr")
        os.makedirs(os.path.join(old, "herdr", "mods", "archivos"), exist_ok=True)
        self.link(APP + "/mods/archivos", os.path.join(old, "herdr", "mods", "archivos"))
        self.link(APP + "/mods/visor", self.at(".codex"))
        self.put(BIN + "/mi-cola", "#!/bin/sh\n# Lanzador de mi-herdr\n")
        self.put(BIN + "/mi-cola.cmd", "@echo off\r\nrem Lanzador de mi-herdr\r\n")
        self.put(BIN + "/mi-env.cmd", "theirs")
        err = self.install().err
        self.assertFalse([n for n in (*os.listdir(self.at(BIN)), *os.listdir(self.at(APP + "/mods"))) if n in ("archivos", "mi-cola", "mi-cola.cmd")])
        self.assertTrue(os.path.lexists(self.at(APP + "/mods/visor")))
        self.assertEqual(self.text(BIN + "/mi-env.cmd"), "theirs")
        self.assertIn("mi-env.cmd exists and is not ours", err)

    def test_taking_the_guards_out_says_what_to_type(self):
        self.two_profiles()
        self.install()
        err = self.run_it("--unlink", code=1).err
        self.assertIn("my-unlink --force", err)
        self.assertNotIn("old checkout", err)

    def test_a_folder_in_use_stays_and_is_named_last(self):
        self.two_profiles()
        self.install()
        inside = subprocess.Popen(["cmd", "/d", "/c", "echo ready& pause"], cwd=self.at(BIN), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            inside.stdout.readline()
            out = self.uninstall().out
        finally:
            inside.communicate(b"\r\n", timeout=60)
        self.assertEqual(os.listdir(self.at(BIN)), [])
        lines = [x for x in out.splitlines() if x.startswith("stays: ") and "removed" in x]
        self.assertEqual([x.split(": ")[1] for x in lines], [self.at(BIN), self.at(".local")])
        self.assertFalse(os.path.exists(self.at(RECORD)))

    def test_what_the_checkout_does_not_have_any_more_goes_too(self):
        layout = os.path.join(self.one.path, "herdr", "layouts", "a-gone.json")
        for others in ("", "z-new.json"):       # a new one: the list is written again
            self.two_profiles()
            before = self.tree()
            _checkout.write(layout, "{}")
            self.install()
            os.remove(layout)
            record = self.json(RECORD)
            for old, new in ((BIN + "/fric", BIN + "/my-gone"), (BIN + "/fric.cmd", BIN + "/my-gone.cmd")):
                self.put(new, self.text(old).replace("fric", "my-gone"))
                with open(self.at(new), "rb") as f:
                    digest = self.one.program.installed.digest(f.read())
                unit = next(u for u in record["units"] if u.get("file") == self.at(old))
                record["units"].append({**unit, "file": self.at(new), "digest": digest})
            self.put(RECORD, record)
            if others:
                _checkout.write(os.path.join(os.path.dirname(layout), others), "{}")
                self.addCleanup(os.remove, os.path.join(os.path.dirname(layout), others))
            self.install()
            self.assertTrue(os.path.exists(self.at(APP + "/layouts/a-gone.json")) and os.path.exists(self.at(BIN + "/my-gone.cmd")))
            r = self.uninstall()
            self.same(self.theirs(self.tree()), self.theirs(before), r.out)

    def test_an_edited_record_names_nothing_else(self):
        self.two_profiles()
        self.install()
        record, digest = self.json(RECORD), self.one.program.installed.digest(b"theirs")
        for name, kind in ((APP + "/layouts/theirs.json", "hardlink"), (BIN + "/theirs", "file"), (BIN + "/theirs.cmd", "file")):
            self.put(name, "theirs")
            unit = {"kind": kind, "digest": digest, "module": "core", "checkout": self.one.program.REPO, "origin": "ours"}
            where = {"file": self.at(name)} if kind == "file" else \
                {"path": self.at(name), "target": os.path.join(self.one.path, "herdr", "layouts", "theirs.json")}
            record["units"].append({**unit, **where})
        self.put(RECORD, record)
        self.uninstall()
        self.assertEqual((os.listdir(self.at(APP + "/layouts")), sorted(os.listdir(self.at(BIN)))), (["theirs.json"], ["theirs", "theirs.cmd"]))

    def test_what_a_cut_left_beside_ours_goes(self):
        self.two_profiles()
        before = self.tree()
        self.install()
        source = os.path.join(self.one.path, "herdr", "layouts", "my.json")
        for name in (APP + "/layouts/my.json", APP + "/keys.json", APP + "/themes/a-theme.json", BIN + "/fric", BIN + "/fric.cmd"):
            os.link(source, self.at(name + ".my-herdr-tmp"))
        self.link(APP + "/mods/my-files.my-herdr-tmp", self.at(".codex"))
        self.put(BIN + "/theirs.my-herdr-tmp", "theirs")
        self.uninstall()
        self.assertEqual(self.changed(self.theirs(before), self.theirs(self.tree())), {".local", BIN, BIN + "/theirs.my-herdr-tmp"})
        with open(source, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")


if __name__ == "__main__":
    unittest.main()
