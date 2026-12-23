"""scripts/installed.py, what native Windows needs: hard links (layouts and keys.json; they work the same on Linux, so those
tests run everywhere), junctions, and files that another program has open."""
import builtins, contextlib, ctypes, json, os, subprocess, sys, tempfile, time, unittest
from unittest import mock
import test_installed_units as common
from test_installed_units import SOURCE, Case

installed, claude_memory, modules = common.installed, common.installed.claude_memory, common.modules
if os.name == "nt":
    import _winapi
windows_only = unittest.skipUnless(os.name == "nt", "native Windows only: junctions, and files opened without sharing")
LAYOUT, MOD = "herdr/layouts/my.json", "herdr/mods/my-files"


class Cut(BaseException):
    """The computer goes off."""


class Windows(Case):
    """What an installer changes, with a failure or a cut at every step. In a folder with spaces and accents."""
    CALLS = ((os, "replace"), (os, "rename"), (os, "link"), (os, "mkdir"), (os, "unlink"), (os, "remove"), (os, "rmdir"),
             (os, "utime"), (os, "symlink")) + (((claude_memory, "junction_to"), (_winapi, "CreateJunction")) if os.name == "nt" else ())
    at_call, points, broken, failed = (getattr(common.Failures, n) for n in ("at_call", "points", "broken", "failed"))

    def setUp(self):
        real = tempfile.mkdtemp
        with mock.patch.object(tempfile, "mkdtemp", lambda: real(prefix="dos palabras ñ ")):
            super().setUp()

    def checkout(self, name):
        path = super().checkout(name)
        self.put(os.path.join(path, *LAYOUT.split("/")), "layout of " + name)
        self.put(os.path.join(path, *MOD.split("/"), "mod.js"), "mod of " + name)
        return path

    def start(self):
        super().start()
        for name in ("layouts", "mods"):
            os.makedirs(self.path("app", name))

    def whole(self):
        """(the home, the record and the checkouts; which files are one)."""
        tree, same = self.tree(self.top), {}
        for path in tree:
            if os.path.isfile(path):
                same.setdefault((os.stat(path).st_dev, os.stat(path).st_ino), set()).add(path)
        return tree, sorted(sorted(s) for s in same.values() if len(s) > 1)

    def cut(self, act, n, after):
        """Whether it was cut there: from then on nothing else changes in the disk, not even to undo what was done."""
        dead, real_open = [], builtins.open

        def off():
            dead.append(1)
            raise Cut

        def no_more(real):
            def call(*args, **kwargs):
                if dead:
                    raise Cut
                return real(*args, **kwargs)
            return call

        def only_read(file, mode="r", *args, **kwargs):
            if dead and set(mode) & set("wax+"):
                raise Cut
            return real_open(file, mode, *args, **kwargs)
        with contextlib.ExitStack() as stack:
            stack.enter_context(self.at_call(n, after, off))
            for where, name in self.CALLS:
                stack.enter_context(mock.patch.object(where, name, no_more(getattr(where, name))))
            stack.enter_context(mock.patch.object(builtins, "open", only_read))
            with contextlib.suppress(Cut):
                act()
        return bool(dead)

    def fails_and_is_cut_everywhere(self, begin, add):
        """begin(): what there is before. If installing or uninstalling fails at a step, all is as it was; if it is cut at a
        step, the next run ends well."""
        def restart(installing):
            self.start()
            begin()
            before = self.whole()
            if not installing:
                self.install(add)
            return before
        for installing in (True, False):
            act = (lambda: self.install(add)) if installing else self.uninstall
            restart(installing)
            points, hit = self.points(act), 0
            for n, after in points:
                with self.subTest(installing=installing, n=n, after=after):
                    before = restart(installing)
                    now = self.whole()
                    if self.failed(act, n, after):
                        hit += 1
                        self.assertEqual(self.whole(), now)
                    restart(installing)
                    if not self.cut(act, n, after):     # after a call that fails there is nothing
                        self.assertTrue(after)
                    self.install(add)
                    self.assertEqual(self.install(add), [])
                    self.uninstall()
                    self.assertEqual(installed.load()[1]["units"], [])
                    config = os.path.join(self.top, "config")
                    self.assertEqual({p: v for p, v in self.whole()[0].items() if not p.startswith(config)}, before[0])
            self.assertGreater(hit, 1)


class HardLinks(Windows):
    def setUp(self):
        super().setUp()
        self.app = self.path("app", "layouts", "my.json")
        self.how = {}

    def source(self, checkout=None):
        return os.path.join(checkout or self.a, *LAYOUT.split("/"))

    def add(self, had, checkout, **how):
        unit, ops = installed.add_hardlink(had, self.app, checkout, LAYOUT, checkout=checkout, **{**self.how, **how})
        return [unit] if unit else [], ops

    def both(self):
        """On the drive of the checkout, and on another one."""
        for drive, link in (("the same", os.link), ("another", mock.Mock(side_effect=OSError(18, "another drive")))):
            with self.subTest(drive=drive), mock.patch.object(os, "link", link), \
                    mock.patch.object(installed, "one_drive", lambda *_: drive == "the same"):       # noqa: B023
                self.start()
                self.pull("layout of one")
                yield drive == "the same"

    def pull(self, text="a newer one"):
        """As git does it: another file with that name."""
        self.put(self.source() + ".new", text)
        os.replace(self.source() + ".new", self.source())

    def test_in_and_out(self):
        for one in self.both():
            before = self.tree()
            self.assertEqual(len(self.install(self.add)), 1)
            self.assertEqual((self.text(self.app), os.path.samefile(self.app, self.source())), ("layout of one", one))
            self.assertEqual(self.unit("hardlink")["origin"], "ours")
            self.assertEqual(self.install(self.add), [])
            self.assertEqual(self.uninstall(), {"hardlink": "remove"})
            self.assertEqual(self.tree(), before)
            self.assertEqual(self.text(self.source()), "layout of one")

    def test_an_edit_in_the_checkout(self):
        for one in self.both():
            self.install(self.add)
            self.put(self.source(), "edited")
            self.assertEqual(self.text(self.app), "edited" if one else "layout of one")
            self.assertEqual([what for _, what in self.fates()], ["remove"])
            self.assertEqual(len(self.install(self.add)), 0 if one else 1)
            self.assertEqual(self.text(self.app), "edited")
            self.pull()         # what the app has now is what the last installation wrote down
            self.assertEqual(self.uninstall(), {"hardlink": "remove"})
            self.assertFalse(os.path.exists(self.app))

    def test_a_pull(self):
        for one in self.both():
            self.install(self.add)
            self.pull()
            self.assertEqual(self.text(self.app), "layout of one")
            self.assertEqual([what for _, what in self.fates()], ["remove"])
            op, = self.install(self.add)
            self.assertFalse(op.theirs)
            self.assertEqual((self.text(self.app), os.path.samefile(self.app, self.source())), ("a newer one", one))
            self.assertEqual(self.install(self.add), [])
            self.assertEqual(self.uninstall(), {"hardlink": "remove"})
            self.assertEqual(self.text(self.source()), "a newer one")

    def test_the_checkout_does_not_have_it_any_more(self):
        self.install(self.add)
        os.remove(self.source())
        self.assertEqual(self.uninstall(), {"hardlink": "remove"})

    def test_what_the_person_changed_stays(self):
        for _ in self.both():
            self.install(self.add)
            os.remove(self.app)
            self.put(self.app, "mine")
            self.assertEqual(self.install(self.add), [])
            self.assertEqual(self.uninstall(), {"hardlink": "changed"})
            self.assertEqual(self.text(self.app), "mine")

    def test_a_folder_in_its_place_stays(self):
        self.install(self.add)
        os.remove(self.app)
        os.mkdir(self.app)
        self.how = {"replace": True}
        self.assertEqual(self.install(self.add), [])
        self.assertEqual(self.uninstall(), {"hardlink": "changed"})

    def test_a_file_of_theirs(self):
        self.put(self.app, "mine")
        self.assertEqual(self.install(self.add), [])
        self.assertEqual(installed.load()[1]["units"], [])
        for _ in self.both():
            self.put(self.app, "mine")
            before = self.tree()
            ops = self.install(lambda had, c: self.add(had, c, replace=True))
            self.assertTrue(ops[0].theirs)
            self.assertEqual((self.text(self.app), self.text(self.app + ".before-my-herdr")), ("layout of one", "mine"))
            self.pull()
            self.install(self.add)
            self.assertEqual(self.uninstall(), {"hardlink": "remove"})
            self.assertEqual(self.tree(), before)

    def test_one_of_theirs_that_is_equal(self):
        self.put(self.app, "layout of one")
        self.assertEqual(self.install(self.add), [])
        self.assertEqual((self.unit("hardlink")["origin"], "digest" in self.unit("hardlink")), ("there", False))
        self.assertEqual(self.uninstall(), {"hardlink": "keep"})
        self.assertEqual(self.text(self.app), "layout of one")

    def test_two_checkouts(self):
        """The second one gives back what there was before both."""
        for _ in self.both():
            self.put(self.app, "mine")
            before = self.tree()
            self.how = {"replace": True}
            self.install(self.add)
            self.put(self.source(), "edited in the first")
            self.assertEqual([op.theirs for op in self.install(self.add, self.b)], [False])
            self.assertEqual(self.text(self.app), "layout of two")
            self.assertEqual(self.uninstall(self.a), {"hardlink": "keep"})
            self.assertEqual(self.uninstall(self.b), {"hardlink": "remove"})
            self.assertEqual(self.tree(), before)

    def test_before_the_record_what_the_list_names_is_ours(self):
        for name, text in ((".my-herdr-links", "other.json\r\nmy.json\r\nconfig/keys.json\r\n"),
                           (".mi-herdr-links", chr(0xFEFF) + "my.json\n")):
            for now in ("layout of one", "an older one, or edited"):
                with self.subTest(name=name, now=now):
                    self.start()
                    self.put(self.path("app", "layouts", name), text)
                    self.put(self.app, now)
                    self.how = {"listed": installed.listed_before(self.path("app"))}
                    ops = self.install(self.add)
                    self.assertEqual([op.theirs for op in ops], [False] * (1 if now == "layout of one" else 2))
                    self.assertEqual((self.text(self.app), self.unit("hardlink")["origin"]), ("layout of one", "ours"))
                    self.assertEqual(self.install(self.add), [])
                    self.uninstall()
                    # Who wrote it cannot be told: it comes back. The same as ours: nothing to give back.
                    self.assertEqual(os.path.exists(self.app) and self.text(self.app), now if len(ops) == 2 else False)

    def test_before_the_record_and_not_in_the_list(self):
        self.how = {"listed": installed.listed_before(self.path("app"))}
        self.assertEqual(self.how["listed"], set())
        os.link(self.source(), self.app)        # nobody else makes one
        self.assertEqual(self.install(self.add), [])
        self.assertEqual(self.unit("hardlink")["origin"], "ours")
        self.start()
        self.put(self.app, "mine")
        self.assertEqual(self.install(self.add), [])
        self.assertEqual(installed.load()[1]["units"], [])

    def test_the_list_names_what_goes_in_the_folder_of_the_app(self):
        self.put(self.path("app", "layouts", ".my-herdr-links"), "my.json\r\nconfig/keys.json\r\n\r\n")
        self.assertEqual(installed.listed_before(self.path("app")), {os.path.normcase(p) for p in (self.app, self.path("app", "keys.json"))})

    def test_its_fate(self):
        self.install(self.add)
        unit = self.unit("hardlink")
        for change, want in (({}, "remove"), ({"origin": "there"}, "keep"), ({"origin": "unknown"}, "keep"), ({"checkout": self.b}, "keep"),
                             ({"target": self.path("mine.json")}, "keep"), ({"digest": "0"}, "remove")):
            new = {**unit, **change}
            self.assertEqual(installed.fate(new, installed.current(new), self.a, SOURCE, [self.home], exact=self.exact()), want, change)
        self.assertEqual(installed.fate(unit, installed.current(unit), self.a, SOURCE, [], exact=self.exact()), "keep")
        os.remove(self.app)
        self.assertEqual(installed.fate(unit, installed.current(unit), self.a, SOURCE, [self.home], exact=self.exact()), "gone")

    def test_a_record_with_another_type_in_it_is_broken(self):
        self.install(self.add)
        good = installed.load()[1]
        for key in ("path", "target", "digest", "earlier", "copy"):
            self.put(installed.path(), json.dumps({**good, "units": [{**good["units"][0], key: ["x"]}]}))
            self.assertEqual(installed.load()[0], "broken", key)

    def test_the_checkout_changes_after_the_list_was_made(self):
        _, ops = self.add({}, self.a)
        self.put(self.source(), "edited")
        with self.assertRaisesRegex(ValueError, "run the installer again"):
            installed.run(ops)
        self.assertFalse(os.path.exists(self.app))

    def test_a_failure_or_a_cut_at_every_step(self):
        def nothing():
            self.how = {}

        def theirs():
            self.put(self.app, "mine")
            self.how = {"replace": True}
        for _ in self.both():
            for begin in (nothing, theirs):
                with self.subTest(begin=begin.__name__):
                    self.fails_and_is_cut_everywhere(begin, self.add)

    def test_a_failure_while_replacing_ours_leaves_the_same_hard_link(self):
        """To the file of the first checkout, when the second one installs."""
        def again():
            self.start()
            self.install(self.add)
        again()
        act, hit = lambda: self.install(self.add, self.b), 0
        for n, after in self.points(act):
            again()
            before = self.whole()
            self.assertTrue(os.path.samefile(self.app, self.source()))
            if self.failed(act, n, after):
                hit += 1
                self.assertEqual(self.whole(), before, (n, after))
        self.assertGreater(hit, 1)

    def test_a_cut_while_replacing_ours(self):
        def again():
            self.start()
            self.pull("layout of one")
            self.install(self.add)
            self.pull()
        again()
        act = lambda: self.install(self.add)        # noqa: E731
        for n, after in self.points(act):
            again()
            if not self.cut(act, n, after):     # after a call that fails there is nothing
                self.assertTrue(after)
            self.assertIn([what for _, what in self.fates()], (["remove"],))
            self.assertEqual(self.text(self.source()), "a newer one")
            self.install(self.add)
            self.assertTrue(os.path.samefile(self.app, self.source()))
            self.assertEqual(os.listdir(os.path.dirname(self.app)), ["my.json"], (n, after))

    def test_a_branch_changed_and_back_is_one_file_again(self):
        for one in self.both():
            self.install(self.add)
            self.pull()
            self.pull("layout of one")
            self.assertFalse(os.path.samefile(self.app, self.source()))
            self.assertEqual(len(self.install(self.add)), one)
            self.assertEqual(os.path.samefile(self.app, self.source()), one)
            self.assertEqual(self.install(self.add), [])
            self.assertEqual(self.uninstall(), {"hardlink": "remove"})

    def test_two_checkouts_with_the_same_layout(self):
        """It is the last one's: an edit there reaches herdr, and that one takes it out."""
        for one in self.both():
            self.put(self.source(self.b), "layout of one")
            self.install(self.add)
            self.assertEqual(len(self.install(self.add, self.b)), one)
            self.assertEqual((os.path.samefile(self.app, self.source(self.b)), os.path.samefile(self.app, self.source())), (one, False))
            self.assertEqual(self.install(self.add, self.b), [])
            self.put(self.source(), "edited in the first one")
            self.assertEqual(self.uninstall(self.b), {"hardlink": "remove"})
            self.assertEqual(self.text(self.source()), "edited in the first one")

    def test_a_failure_while_making_them_one_file_again_leaves_the_dates_of_both(self):
        def a_branch_changed_and_back():
            self.pull()
            self.pull("layout of one")
            return self.a

        def another_checkout():
            self.put(self.source(self.b), "layout of one")
            return self.b

        def state():
            files = self.app, self.source(), self.source(self.b)
            return self.whole(), [(os.stat(f).st_mtime_ns, os.stat(f).st_mode) for f in files]
        for change in (a_branch_changed_and_back, another_checkout):
            def again():
                self.start()
                self.pull("layout of one")
                self.install(self.add)
                checkout = change()
                for n, file in enumerate((self.app, self.source(checkout)), 1):
                    os.utime(file, ns=(n * 10**18, n * 10**18))
                return checkout
            checkout, hit = again(), 0
            act = lambda: self.install(self.add, checkout)      # noqa: B023, E731
            for n, after in self.points(act):
                again()
                before = state()
                if self.failed(act, n, after):
                    hit += 1
                    self.assertEqual(state(), before, (change.__name__, n, after))
            self.assertGreater(hit, 1)

    def test_the_first_one_of_theirs_comes_back(self):
        """Ours was changed later, and that one was moved aside too."""
        self.how = {"replace": True}
        for app, add in ((self.app, self.add), (self.path("bin", "tool"), self.add_ours_instead)):
            for first in (True, False):
                self.start()
                self.put(app, "mine")
                self.install(add)
                os.remove(app)      # it is saved as another file, not in the checkout's
                self.put(app, "ours, edited")
                if not first:
                    os.remove(app + ".before-my-herdr")
                ops = self.install(add)
                self.assertIsInstance(ops[0], installed.Move)
                self.assertEqual(self.text(ops[0].to), "ours, edited")
                self.assertEqual(self.install(add), [])
                self.assertEqual(list(self.uninstall().values()), ["remove"])
                self.assertEqual(self.text(app), "mine" if first else "ours, edited")
                self.assertEqual(os.path.exists(ops[0].to), first)

    @windows_only
    def test_a_file_that_windows_does_not_let_have_another_name(self):
        """The checkout is on the same drive, but of another account: a copy, once."""
        def rule(*args):
            subprocess.run(["icacls", self.source(), *args], capture_output=True, timeout=60, stdin=subprocess.DEVNULL, check=True)
        rule("/deny", "*S-1-1-0:(WA)")
        self.addCleanup(rule, "/remove:d", "*S-1-1-0")
        try:
            os.link(self.source(), self.path("x"))
            self.skipTest("Windows lets this user do it all the same: an administrator")
        except PermissionError:
            pass
        self.assertEqual([len(self.install(self.add)) for _ in range(3)], [1, 0, 0])
        self.assertEqual(self.text(self.app), "layout of one")

    def test_the_undo_of_making_them_one_file_again_says_what_to_do_if_it_fails(self):
        self.install(self.add)
        self.pull()
        self.pull("layout of one")
        op, = self.add(installed.known(installed.load()[1]), self.a)[1]
        op.do()
        with mock.patch.object(modules, "replace", side_effect=PermissionError("in use")), self.assertRaises(PermissionError):
            op.undo()
        self.assertEqual(op.by_hand(), "run the installer again")

    def test_without_the_folder_it_is_one_file_too(self):
        os.rmdir(os.path.dirname(self.app))
        before = self.whole()
        with self.assertRaisesRegex(OSError, "made-up"):
            installed.run([*self.add({}, self.a)[1], mock.Mock(do=mock.Mock(side_effect=OSError("made-up")))])
        self.assertEqual(self.whole(), before)
        self.install(self.add)
        self.assertTrue(os.path.samefile(self.app, self.source()))

    def test_what_a_cut_left_beside_it_is_never_written_in(self):
        """It has the name of our temporary file, and may be another name of the checkout's file, a link or a folder."""
        beside, theirs, source = self.app + ".my-herdr-tmp", self.path("theirs"), self.source()

        def link_to_a_folder():
            os.mkdir(theirs)
            (os.symlink if os.name != "nt" else _winapi.CreateJunction)(theirs, beside)
        old = 10**18
        for left in (lambda: os.link(source, beside), lambda: self.put(beside, "half of a file", 0o400), link_to_a_folder):
            for change in (lambda: modules.replace(self.app, b"new"), lambda: installed.hard_link(self.source(self.b), self.app, b"layout of two")):
                self.start()
                os.utime(source, ns=(old, old))
                left()
                change()
                self.assertNotEqual(self.text(self.app), "layout of one")
                self.assertEqual((self.text(source), os.stat(source).st_mtime_ns), ("layout of one", old))
                self.assertEqual(os.listdir(os.path.dirname(self.app)), ["my.json"])
                self.assertEqual(os.listdir(theirs) if os.path.exists(theirs) else [], [])
        self.start()
        self.put(os.path.join(beside, "x"), "somebody's")
        self.assertRaises(OSError, modules.replace, self.app, b"new")
        self.assertEqual((self.text(os.path.join(beside, "x")), os.path.exists(self.app)), ("somebody's", False))

    def test_a_read_only_file_of_the_checkout_stays_read_only(self):
        """Windows does not delete a name of one, and then nothing is written; Linux does."""
        source = self.source()
        os.chmod(source, 0o444)
        self.addCleanup(os.chmod, source, 0o644)
        os.link(source, self.app + ".my-herdr-tmp")
        with self.assertRaises(PermissionError) if os.name == "nt" else contextlib.nullcontext():
            modules.replace(self.app, b"new")
        self.assertTrue(modules.read_only(source))
        self.assertEqual(self.text(source), "layout of one")

    def test_a_file_that_appears_with_the_name_of_our_temporary_one_stays(self):
        beside, real = self.app + ".my-herdr-tmp", os.makedirs

        def late(path, **how):
            real(path, **how)
            with open(beside, "w") as f:
                f.write("somebody's")
        self.put(self.app + ".tmp", "theirs")
        with mock.patch.object(modules, "remove_leftover", create=True), mock.patch.object(modules.os, "makedirs", late):
            self.assertRaises(FileExistsError, modules.replace, self.app, b"new")
        os.remove(beside)
        modules.replace(self.app, b"new")
        self.assertEqual((self.text(self.app + ".tmp"), self.text(self.app)), ("theirs", "new"))

    def test_a_record_without_its_target(self):
        self.install(self.add)
        record = installed.load()[1]
        del record["units"][0]["target"]
        self.put(installed.path(), json.dumps(record))
        self.assertEqual(self.uninstall(), {"hardlink": "remove"})
        self.assertFalse(os.path.exists(self.app))


class CutAndOut(Windows):
    """The computer goes off, and what comes next is uninstalling: what the person had is there again."""
    def setUp(self):
        super().setUp()
        self.app = self.path("app", "layouts", "my.json")

    def add_layout(self, had, checkout):
        unit, ops = installed.add_hardlink(had, self.app, checkout, LAYOUT, replace=True, checkout=checkout)
        return [unit], ops

    def their_layout(self):
        self.put(self.app, "mine")

    def their_link(self):
        if os.name != "nt":
            return super().their_link()
        os.mkdir(self.path("theirs"))
        _winapi.CreateJunction(self.path("theirs"), self.path("bin", "fric"))

    def add_link(self, had, checkout):
        if os.name != "nt":
            return super().add_link(had, checkout)
        unit, ops = installed.add_link(had, self.path("bin", "fric"), checkout, MOD, checkout=checkout)
        return [unit], ops

    def files(self):
        """Without the temporary ones that a cut may leave."""
        return {p: v for p, v in self.tree().items() if not p.endswith("tmp") and (installed.link_at(p) or os.path.isfile(p))}

    def test_each_kind_that_keeps_something_of_theirs(self):
        for begin, add in ((self.their_layout, self.add_layout), (self.their_file, self.add_ours_instead), (self.their_link, self.add_link)):
            for installing in (True, False):
                def restart():
                    self.start()
                    begin()             # noqa: B023
                    before = self.files()
                    if not installing:  # noqa: B023
                        self.install(add)       # noqa: B023
                    return before
                act = (lambda: self.install(add)) if installing else self.uninstall     # noqa: B023
                restart()
                for n, after in self.points(act):
                    with self.subTest(begin=begin.__name__, installing=installing, n=n, after=after):
                        before = restart()
                        self.cut(act, n, after)
                        fates = self.uninstall()        # changed: theirs was never touched, or is back already
                        self.assertEqual(self.files(), before)
                        self.assertLessEqual(set(fates.values()), {"remove", "changed"})

    def test_only_what_is_beside_it_comes_back(self):
        """Whatever the record says; and only over nothing."""
        self.their_layout()
        self.install(self.add_layout)
        unit = self.unit("hardlink")
        os.remove(self.app)
        self.put(self.path("other"), "somebody's")
        for change, want in (({}, "remove"), ({"copy": self.path("other")}, "gone"), ({"copy": self.app + ".x"}, "gone"),
                             ({"origin": "unknown"}, "gone"), ({"origin": "there"}, "keep"), ({"checkout": self.b}, "keep")):
            new = {**unit, **change}
            self.assertEqual(installed.fate(new, None, self.a, SOURCE, [self.home], exact=self.exact()), want, change)
        self.assertEqual(installed.fate(unit, None, self.a, SOURCE, [], exact=self.exact()), "keep")

    def test_what_is_not_ours_by_the_time_of_the_list_is_not_removed(self):
        """Somebody wrote it after fate() looked."""
        for begin, add, kind, app in ((self.their_layout, self.add_layout, "hardlink", self.app),
                                      (self.their_file, self.add_ours_instead, "file", self.path("bin", "tool"))):
            self.start()
            begin()
            self.install(add)
            unit = self.unit(kind)
            self.assertEqual(len(installed.taking_out(unit)), 2)
            os.remove(app)
            self.put(app, "somebody's")
            self.assertEqual(installed.taking_out(unit), [])
            os.remove(app)
            os.remove(unit["copy"])
            self.assertEqual(installed.taking_out(unit), [])

    def test_the_folder_where_it_comes_back_is_not_left_empty(self):
        self.their_layout()
        self.install(self.add_layout)
        os.remove(self.app)
        folder = installed._unit("folder", path=os.path.dirname(self.app))
        ops = installed.taking_out(self.unit("hardlink"))
        self.assertEqual(installed.left_in([folder], ops), {folder["path"]: ["my.json"]})


@windows_only
class Junctions(Windows):
    def setUp(self):
        super().setUp()
        self.mod = self.path("app", "mods", "my-files")
        self.theirs = os.path.join(self.top, "their móds")
        self.put(os.path.join(self.theirs, "mine.js"), "mine")

    def target(self, checkout):
        return os.path.join(checkout, *MOD.split("/"))

    def add(self, had, checkout):
        """With the checkout as modules.REPO names it."""
        unit, ops = installed.add_link(had, self.mod, checkout.replace("\\", "/"), MOD, checkout=checkout)
        return [unit] if unit else [], ops

    def nothing(self):
        pass

    def one_of_theirs(self):
        _winapi.CreateJunction(self.theirs, self.mod)

    def one_of_theirs_to_nothing(self):
        gone = os.path.join(self.top, "gone")
        os.mkdir(gone)
        _winapi.CreateJunction(gone, self.mod)
        os.rmdir(gone)

    def each(self):
        for begin in (self.nothing, self.one_of_theirs, self.one_of_theirs_to_nothing):
            with self.subTest(begin=begin.__name__):
                self.start()
                begin()
                yield begin

    def test_in_and_out(self):
        for begin in self.each():
            before = self.whole()[0]
            op, = self.install(self.add)
            self.assertEqual(op.theirs, begin != self.nothing)
            self.assertEqual((installed.link_at(self.mod), os.listdir(self.mod)), (self.target(self.a), ["mod.js"]))
            self.assertEqual(self.install(self.add), [])
            self.assertEqual(self.uninstall(), {"link": "remove"})
            self.assertEqual({p: v for p, v in self.whole()[0].items() if not p.startswith(os.path.join(self.top, "config"))}, before)

    def test_the_same_place_in_other_letters_is_the_same(self):
        self.install(self.add)
        for checkout in (self.a[0].lower() + self.a[1:], self.a[0].upper() + self.a[1:]):
            unit, ops = installed.add_link({}, self.mod, checkout, MOD, checkout=self.a)
            self.assertEqual((unit["target"], ops), (installed.link_at(self.mod), []))       # the record does not change either

    def test_the_checkout_is_gone(self):
        """Its junction leads to nothing: it is still ours, another checkout takes it, and it goes."""
        self.install(self.add)
        os.rename(self.a, self.a + "-moved")
        self.assertTrue(os.path.lexists(self.mod) and not os.path.exists(self.mod))
        self.assertEqual([op.theirs for op in self.install(self.add, self.b)], [False])
        self.assertEqual(os.listdir(self.mod), ["mod.js"])
        os.rename(self.b, self.b + "-moved")
        self.assertEqual(self.uninstall(self.b), {"link": "remove"})
        self.assertFalse(os.path.lexists(self.mod))

    def test_two_checkouts(self):
        for _ in self.each():
            before = self.tree()
            self.install(self.add)
            self.install(self.add, self.b)
            self.assertEqual(self.uninstall(self.a), {"link": "keep"})
            self.assertEqual(self.uninstall(self.b), {"link": "remove"})
            self.assertEqual(self.tree(), before)

    def test_one_of_theirs_written_with_a_separator_at_the_end(self):
        """As mklink and PowerShell leave it: if uninstalling fails later, ours is there again."""
        _winapi.CreateJunction(self.theirs + "\\", self.mod)
        self.assertEqual(installed.link_at(self.mod), self.theirs + "\\")
        self.install(self.add)
        with self.assertRaisesRegex(OSError, "made-up"):
            installed.run([*installed.taking_out(self.unit("link")), mock.Mock(do=mock.Mock(side_effect=OSError("made-up")))])
        self.assertEqual(installed.link_at(self.mod), self.target(self.a))
        self.assertEqual(self.uninstall(), {"link": "remove"})
        self.assertEqual(os.listdir(self.mod), ["mine.js"])

    def test_one_of_theirs_to_a_volume_without_a_letter_is_left_alone(self):
        """What is read of it does not say where it leads, so it could not be given back."""
        name = ctypes.create_unicode_buffer(60)
        drive = os.path.splitdrive(self.theirs)[0] + "\\"
        self.assertTrue(ctypes.WinDLL("kernel32").GetVolumeNameForVolumeMountPointW(drive, name, 60))
        subprocess.run(["cmd", "/d", "/c", "mklink", "/J", self.mod, name.value + self.theirs[len(drive):]], capture_output=True,
                       timeout=60, stdin=subprocess.DEVNULL, check=True)
        there = os.readlink(self.mod)
        self.assertIn("Volume{", there)
        self.assertEqual(self.add({}, self.a), ([], []))
        self.assertEqual((os.readlink(self.mod), os.listdir(self.mod)), (there, ["mine.js"]))

    def test_a_failure_or_a_cut_at_every_step(self):
        for winapi in (_winapi, None):
            for begin in (self.nothing, self.one_of_theirs, self.one_of_theirs_to_nothing):
                with self.subTest(winapi=bool(winapi), begin=begin.__name__), mock.patch.dict(sys.modules, _winapi=winapi):
                    self.fails_and_is_cut_everywhere(begin, self.add)

    def test_replacing_one_has_a_single_step(self):
        for begin in (self.one_of_theirs, self.one_of_theirs_to_nothing):
            self.start()
            begin()
            self.assertEqual(self.points(lambda: installed.put_link(self.mod, self.target(self.a))), [(1, False), (1, True)])

    def test_a_cut_while_making_one_leaves_nothing_where_it_goes(self):
        """It is made beside it, as an empty folder first. The next run takes that one away; no other folder, empty or not."""
        beside = self.mod + ".my-herdr-tmp"
        for left in (lambda: os.mkdir(beside), lambda: _winapi.CreateJunction(self.theirs, beside)):
            self.start()
            left()
            self.install(self.add)
            self.assertEqual(os.listdir(os.path.dirname(self.mod)), ["my-files"])
            self.assertEqual(os.listdir(self.theirs), ["mine.js"])
        self.start()
        self.put(os.path.join(beside, "x"), "somebody's")
        with self.assertRaises(OSError):
            self.install(self.add)
        self.assertEqual(self.text(os.path.join(beside, "x")), "somebody's")
        self.assertIsNone(installed.link_at(self.mod))

    def test_a_folder_of_theirs_stays_empty_or_not_also_if_the_record_names_a_link_there(self):
        for recorded in (False, True):
            for inside in ((), ("x",)):
                self.start()
                if recorded:
                    self.install(self.add)
                    os.rmdir(self.mod)
                os.mkdir(self.mod)
                for name in inside:
                    self.put(os.path.join(self.mod, name), "mine")
                self.assertEqual(self.install(self.add), [])
                self.assertEqual(self.uninstall(), {"link": "changed"} if recorded else {})
                self.assertEqual(os.listdir(self.mod), list(inside))

    def test_a_symbolic_link_of_theirs_is_left_alone(self):
        try:
            os.symlink(self.theirs, self.mod, target_is_directory=True)
        except OSError as e:
            self.skipTest(f"no permission to make a symbolic link: {e}")
        unit, ops = installed.add_link({}, self.mod, self.a, MOD, checkout=self.a)
        self.assertEqual((unit, ops), (None, []))
        with self.assertRaisesRegex(OSError, "not a junction"):
            installed.put_link(self.mod, self.target(self.a))
        self.assertTrue(os.path.islink(self.mod))
        self.assertEqual(os.listdir(self.mod), ["mine.js"])


@windows_only
class JunctionTo(Windows):
    """claude_memory.junction_to and make_link."""
    def setUp(self):
        super().setUp()
        self.link, self.there = self.path("a línk"), self.path("the tárget")
        self.put(os.path.join(self.there, "x"), "x")

    def test_only_what_is_a_junction(self):
        full, empty = self.path("full"), self.path("empty")
        self.put(os.path.join(full, "mine"), "mine")
        os.mkdir(empty)
        before = self.tree()
        for path in (full, empty, os.path.join(full, "mine"), self.path("nothing")):
            with self.assertRaisesRegex(OSError, "not a junction"):
                claude_memory.junction_to(path, self.there)
        self.assertEqual(self.tree(), before)

    def test_no_network_target(self):
        claude_memory.make_link(self.there, self.link)
        away = r"\\server\share\x"
        for do in (lambda: claude_memory.junction_to(self.link, away), lambda: claude_memory.make_link(away, self.path("new"))):
            with self.assertRaisesRegex(OSError, "network"):
                do()
        self.assertEqual(os.listdir(self.link), ["x"])
        self.assertFalse(os.path.lexists(self.path("new")))

    def test_what_it_wrote_is_read_back(self):
        claude_memory.make_link(self.there, self.link)
        with mock.patch.object(claude_memory, "points_to", return_value=False), self.assertRaisesRegex(OSError, "could not link"):
            claude_memory.junction_to(self.link, self.home)

    def test_other_programs_read_it(self):
        """What is written is what Windows itself writes."""
        claude_memory.make_link(self.home, self.link)
        claude_memory.junction_to(self.link, self.there)
        self.assertEqual(os.path.realpath(self.link), self.there)
        r = subprocess.run(["cmd", "/d", "/c", "dir", "/al", "/b", self.home], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(len(r.stdout.split(b"\r\n")), 2, r)
        self.assertEqual(self.text(os.path.join(self.link, "x")), "x")

    def test_made_without_winapi_or_to_nothing(self):
        for winapi, target in ((None, self.there), (_winapi, self.path("nothing")), (None, self.path("nothing"))):
            with mock.patch.dict(sys.modules, _winapi=winapi):
                claude_memory.make_link(target, self.link)
            self.assertEqual(claude_memory.link_target(self.link), target)
            claude_memory.remove_link(self.link)
        self.assertEqual(os.listdir(self.there), ["x"])

    def test_a_failure_leaves_no_folder(self):
        def half(src, dst):
            os.mkdir(dst)
            raise OSError("made-up failure")
        with mock.patch.object(_winapi, "CreateJunction", half), self.assertRaisesRegex(OSError, "made-up"):
            claude_memory.make_link(self.there, self.link)
        self.assertFalse(os.path.lexists(self.link))
        with mock.patch.object(claude_memory, "junction_to", side_effect=OSError("made-up")), self.assertRaisesRegex(OSError, "made-up"):
            claude_memory.make_link(self.path("nothing"), self.link)
        self.assertFalse(os.path.lexists(self.link))
        for winapi, where, name in ((_winapi, _winapi, "CreateJunction"), (None, os, "mkdir")):     # somebody else's, made meanwhile
            real, make = getattr(where, name), os.mkdir

            def late(*args):
                make(self.link)         # noqa: B023
                real(*args)             # noqa: B023
            with mock.patch.dict(sys.modules, _winapi=winapi), mock.patch.object(where, name, late), self.assertRaises(FileExistsError):
                claude_memory.make_link(self.there, self.link)
            self.assertTrue(os.path.isdir(self.link))
            os.rmdir(self.link)
        os.mkdir(self.link)         # one that was there is not ours to remove
        with self.assertRaises(OSError):
            claude_memory.make_link(self.there, self.link)
        self.assertTrue(os.path.isdir(self.link))


NOT_DELETE, ALL = 3, 7       # what the one who holds a file lets others do


@windows_only
class Held(Windows):
    """A file that another program has open."""
    def setUp(self):
        super().setUp()
        self.file = self.path("settings.json")
        self.put(self.file, "before")

    @contextlib.contextmanager
    def hold(self, path, share=NOT_DELETE):
        handle = _winapi.CreateFile(path, _winapi.GENERIC_READ, share, 0, _winapi.OPEN_EXISTING, 0, 0)
        done = []

        def release():
            if not done:
                done.append(1)
                _winapi.CloseHandle(handle)
        try:
            yield release
        finally:
            release()

    def write(self, after=b"after", **how):
        return installed.Write(self.file, installed.read(self.file), after, ["x"], **how)

    def test_the_table(self):
        """What each check says, and what happens."""
        for share, renames in ((NOT_DELETE, False), (ALL, True), (None, True)):
            with self.subTest(share=share), self.hold(self.file, share) if share else contextlib.nullcontext():
                try:
                    os.rename(self.file, self.file)
                    renamed = True
                except PermissionError:
                    renamed = False
                self.assertEqual(renamed, renames)
                self.assertEqual(installed.blocked(self.write()), (self.file, installed.HELD) if share else None)
                if share:
                    self.assertRaises(PermissionError, installed.run, [self.write()])
                else:
                    installed.run([self.write()])
        self.assertEqual(self.text(self.file), "after")
        self.assertEqual(sorted(os.listdir(self.home)), ["app", "bin", "settings.json"])

    def test_the_message_says_who_and_not_read_only(self):
        with self.hold(self.file), self.assertRaises(ValueError) as why:
            installed.refuse_blocked([self.write()])
        self.assertRegex(str(why.exception), "another program")
        self.assertIn(self.file, str(why.exception))
        self.assertNotIn("read-only", str(why.exception))
        other = self.path("other.json")
        self.put(other, "x")
        os.chmod(other, 0o400)
        ops = [self.write(), installed.Write(other, b"x", b"y")]
        with self.hold(self.file), self.assertRaises(ValueError) as why:
            installed.refuse_blocked(ops)
        self.assertRegex(str(why.exception), "read-only: .*other.json.*another program.*settings.json")
        with self.assertRaisesRegex(ValueError, "^read-only: [^:]*:[^:]*other.json. Make it writable and run the installer again$"):
            installed.refuse_blocked(ops)

    def test_every_operation_on_a_file(self):
        source = os.path.join(self.a, *LAYOUT.split("/"))
        self.put(self.file + ".bak", "an older copy")
        for op, path in ((self.write(copy=True), self.file + ".bak"), (self.write(None), self.file),
                         (installed.Move(self.file, self.file + ".x", ["x"]), self.file),
                         (installed.HardLink(self.file, b"before", b"layout of one", ["x"], source), self.file)):
            self.assertIsNone(installed.blocked(op))
            with self.hold(path, ALL):
                self.assertEqual(installed.blocked(op), (path, installed.HELD))
        os.chmod(self.file + ".bak", 0o400)     # ours: made writable
        self.assertIsNone(installed.blocked(self.write(copy=True)))

    def test_a_hard_link_held_by_its_other_name(self):
        source = os.path.join(self.a, *LAYOUT.split("/"))
        os.link(source, self.path("my.json"))
        with self.hold(source, ALL):
            op = installed.Write(self.path("my.json"), b"layout of one", None)
            self.assertEqual(installed.blocked(op), (op.path, installed.HELD))

    def test_a_file_that_the_person_may_not_write(self):
        user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
        def rule(*args):
            subprocess.run(["icacls", self.file, *args], capture_output=True, timeout=60, stdin=subprocess.DEVNULL, check=True)
        rule("/deny", f"{user}:(WD)")
        self.addCleanup(rule, "/remove:d", user)
        self.assertEqual(installed.blocked(self.write()), (self.file, installed.READ_ONLY))

    def test_what_is_not_a_file_is_not_opened(self):
        os.mkdir(self.path("folder"))
        for op in (installed.Folder(self.path("folder"), make=False), installed.Link(self.path("app", "mods", "x"), None, self.a),
                   installed.Memory(self.path("folder"), self.path("app")), installed.Write(self.path("new.json"), None, b"x")):
            self.assertIsNone(installed.blocked(op))

    def test_held_only_for_a_moment(self):
        with self.hold(self.file) as release, mock.patch.object(time, "sleep", lambda _: release()):
            self.assertIsNone(installed.blocked(self.write()))

    def test_taken_after_the_check(self):
        """Let go in time, it is written; if not, all is as it was."""
        other = self.path("other.json")
        self.put(other, "x")
        source = os.path.join(self.a, *LAYOUT.split("/"))
        for op in (lambda: self.write(), lambda: self.write(None), lambda: installed.Move(self.file, self.file + ".x", ["x"]),
                   lambda: installed.HardLink(self.file, b"before", b"layout of one", ["x"], source)):
            ops = [installed.Write(other, b"x", b"y"), op()]
            installed.refuse_blocked(ops)
            before = self.whole()
            with self.hold(self.file), self.assertRaises(PermissionError):
                installed.run(ops)
            self.assertEqual(self.whole(), before)
            with self.hold(self.file) as release, mock.patch.object(time, "sleep", lambda _: release()):
                installed.run([op()])
            self.assertNotEqual(self.whole(), before)
            for name in os.listdir(self.home):
                if name.startswith("settings.json"):
                    os.remove(self.path(name))
            self.put(self.file, "before")

    def test_a_move_undone_while_somebody_has_it_for_a_moment(self):
        op = installed.Move(self.file, self.file + ".x", ["x"])
        op.do()
        with self.hold(op.to) as release, mock.patch.object(time, "sleep", lambda _: release()):
            op.undo()
        self.assertEqual((self.text(self.file), os.path.lexists(op.to)), ("before", False))


class FoldersInUse(Windows):
    """An empty folder of ours that cannot be removed stays, and nothing is undone for it."""
    def setUp(self):
        super().setUp()
        self.inner, self.outer = self.path("app", "mods", "deep"), self.path("app", "mods")
        os.makedirs(self.inner)
        self.file = self.path("app", "x.json")
        self.put(self.file, "ours")

    def ops(self):
        return [installed.Write(self.file, b"ours", None), *(installed.Folder(p, make=False) for p in (self.inner, self.outer))]

    def in_use(self, path, meanwhile=lambda: None):
        real = os.rmdir

        def rmdir(p):
            if p == path:
                meanwhile()
                raise PermissionError(13, "in use")
            real(p)
        return contextlib.ExitStack(), mock.patch.object(os, "rmdir", rmdir), mock.patch.object(time, "sleep")

    def stay(self, ops):
        self.assertFalse(os.path.exists(self.file))
        self.assertEqual((os.listdir(self.outer), os.listdir(self.inner)), (["deep"], []))
        self.assertEqual([op.path for op in ops if getattr(op, "left", "")], [self.inner, self.outer])
        self.assertRegex(ops[1].left, "is empty.*by hand")

    def test_it_stays_and_so_does_the_one_it_is_in(self):
        stack, rmdir, sleep = self.in_use(self.inner)
        ops = self.ops()
        with stack, rmdir, sleep:
            installed.run(ops)
        self.stay(ops)

    @windows_only
    def test_a_terminal_in_it(self):
        ops = self.ops()
        inside = subprocess.Popen(["cmd", "/d", "/c", "echo ready& pause"], cwd=self.inner, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            self.assertEqual(inside.stdout.readline().strip(), b"ready")
            installed.run(ops)
            self.stay(ops)
            self.assertIn(installed.HELD, ops[1].left)
        finally:
            inside.communicate(b"\r\n", timeout=60)

    def test_let_go_in_time_it_goes(self):
        free, real = [], os.rmdir

        def rmdir(path):
            if not free:
                raise PermissionError(13, "in use")
            real(path)
        ops = self.ops()
        with mock.patch.object(os, "rmdir", rmdir), mock.patch.object(time, "sleep", lambda _: free.append(1)):
            installed.run(ops)
        self.assertFalse(os.path.exists(self.outer))
        self.assertFalse(any(getattr(op, "left", "") for op in ops))

    def test_undone_later_it_is_neither_made_nor_removed(self):
        before = self.whole()
        stack, rmdir, sleep = self.in_use(self.inner)
        with stack, rmdir, sleep, mock.patch.object(os, "mkdir", wraps=os.mkdir) as made, self.assertRaisesRegex(OSError, "made-up"):
            installed.run([*self.ops(), mock.Mock(do=mock.Mock(side_effect=OSError("made-up")))])
        self.assertEqual(self.whole(), before)
        self.assertFalse({call.args[0] for call in made.call_args_list} & {self.inner, self.outer})

    def test_with_something_nobody_expected_it_fails(self):
        before = self.whole()
        stack, rmdir, sleep = self.in_use(self.inner, lambda: self.put(os.path.join(self.inner, "theirs"), "x"))
        with stack, rmdir, sleep, self.assertRaises(PermissionError):
            installed.run(self.ops())
        self.assertEqual(self.text(os.path.join(self.inner, "theirs")), "x")
        os.remove(os.path.join(self.inner, "theirs"))
        self.assertEqual(self.whole(), before)

    def test_one_with_something_of_theirs_stays_without_a_word(self):
        self.put(os.path.join(self.outer, "theirs"), "x")
        stack, rmdir, sleep = self.in_use(self.inner)
        ops = self.ops()
        with stack, rmdir, sleep:
            installed.run(ops)
        self.assertEqual((bool(ops[1].left), ops[2].left), (True, ""))


class Moves(Windows):
    """What another program writes between two tries is never overwritten nor deleted."""
    def setUp(self):
        super().setUp()
        self.file, self.to = self.path("keys.json"), self.path("keys.json.x")
        self.put(self.file, "mine")

    def appears(self, path, n=1):
        """The n-th try to change it fails, and meanwhile somebody writes there."""
        real, tries = {n: getattr(os, n) for n in ("rename", "replace", "unlink")}, []

        def busy(name):
            def call(*args):
                if args[-1] == path:
                    tries.append(args)
                    if len(tries) == n:
                        raise PermissionError("in use")
                return real[name](*args)
            return call
        stack = contextlib.ExitStack()
        for name in real:
            stack.enter_context(mock.patch.object(os, name, busy(name)))
        stack.enter_context(mock.patch.object(time, "sleep", lambda _: self.put(path, "theirs")))
        return stack

    def test_doing_it(self):
        with self.appears(self.to), self.assertRaisesRegex(ValueError, "run the installer again"):
            installed.run([installed.Move(self.file, self.to, ["x"])])
        self.assertEqual((self.text(self.file), self.text(self.to)), ("mine", "theirs"))

    def test_undoing_it(self):
        op = installed.Move(self.file, self.to, ["x"])
        op.do()
        with self.appears(self.file), self.assertRaisesRegex(OSError, "another file"):
            op.undo()
        self.assertEqual((self.text(self.file), self.text(self.to)), ("theirs", "mine"))

    def changes(self):
        """What changes a file, one that is there or not."""
        source = os.path.join(self.a, *LAYOUT.split("/"))
        for had in (b"mine", None):
            for op in (lambda: installed.Write(self.file, had, b"ours"), lambda: installed.Write(self.file, had, None),     # noqa: B023
                       lambda: installed.HardLink(self.file, had, b"layout of one", ["x"], source),     # noqa: B023
                       lambda: installed.HardLink(self.file, had, None, ["x"])):      # noqa: B023
                self.start()
                self.put(source, "layout of one")       # who saves in a hard link saves in it too
                if had:
                    self.put(self.file, "mine")
                op = op()
                if op.before != op.after:
                    with self.subTest(op=type(op).__name__, had=had, after=op.after):
                        yield op

    def test_a_file_saved_while_it_is_in_use(self):
        for op in self.changes():
            with self.appears(self.file), self.assertRaisesRegex(ValueError, "run the installer again"):
                installed.run([op])
            self.assertEqual((self.text(self.file), sorted(os.listdir(self.home))), ("theirs", ["app", "bin", "keys.json"]))

    def test_a_file_saved_while_it_is_in_use_and_this_is_undone(self):
        for op in self.changes():
            op.do()
            with self.appears(self.file), self.assertRaisesRegex(OSError, "changed it meanwhile"):
                op.undo()
            self.assertEqual((self.text(self.file), sorted(os.listdir(self.home))), ("theirs", ["app", "bin", "keys.json"]))
            self.assertIn("it is left as it is now", op.by_hand())

    def test_a_file_saved_while_the_hard_link_of_before_is_made_again(self):
        one, two = (os.path.join(c, *LAYOUT.split("/")) for c in (self.a, self.b))
        os.remove(self.file)
        os.link(two, self.file)
        op = installed.HardLink(self.file, b"layout of two", b"layout of one", ["x"], one, two)
        op.do()
        with self.appears(self.file, 2):        # after it has what it had, in a file of its own
            op.undo()
        self.assertEqual([self.text(p) for p in (self.file, one, two)], ["theirs", "layout of one", "layout of two"])

    def test_a_file_saved_while_ours_is_made_beside_it(self):
        real = os.link
        for op in self.changes():
            if isinstance(op, installed.HardLink) and op.after:
                with mock.patch.object(os, "link", lambda *args: (real(*args), self.put(self.file, "theirs"))), \
                        self.assertRaisesRegex(ValueError, "run the installer again"):
                    installed.run([op])
                self.assertEqual(self.text(self.file), "theirs")

    def test_only_what_is_in_use_is_tried_again(self):
        op = installed.Move(self.file, self.to, ["x"])
        with mock.patch.object(os, "rename", side_effect=OSError("no")), mock.patch.object(os, "replace", side_effect=OSError("no")), \
                mock.patch.object(time, "sleep") as slept, self.assertRaises(OSError):
            installed.run([op])
        slept.assert_not_called()


if __name__ == "__main__":
    unittest.main()
