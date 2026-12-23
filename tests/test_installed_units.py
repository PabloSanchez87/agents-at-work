"""scripts/installed.py: each kind of thing an installer puts, one by one: putting it, putting it again, a failure or a cut at
every step, and taking it out.
What is inside settings.json: test_installed.py."""
import contextlib, io, json, os, shutil, signal, stat, subprocess, sys, tempfile, unittest
from unittest import mock
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)
from _platform import posix_only, rmtree

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import claude_account  # noqa: E402
import installed  # noqa: E402
import modules  # noqa: E402

SOURCE = {"permissions": {}, "remove": {}, "hooks": {}, "statusLine": {}}
STATES = {m: "on" for m in modules.NAMES}
ENTRY = {"name": "Claude Code (second)", "icon": "icons/claude.svg", "run": ["my-claude", "second"]}
BLOCK = "the rules\n\nof my-herdr\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.top)
        self.home = os.path.join(self.top, "home")
        self.a, self.b = (self.checkout(n) for n in ("one", "two"))
        labels = mock.patch.dict(claude_account._labels, {"main": "main", "second": "second"})
        labels.start()
        self.addCleanup(labels.stop)
        config = mock.patch.object(installed.preferences, "config_dir", lambda: os.path.join(self.top, "config"))
        config.start()
        self.addCleanup(config.stop)
        self.start()

    def checkout(self, name):
        path = os.path.join(self.top, name)
        self.put(os.path.join(path, "claude", "settings.my-herdr.json"), "{}")
        self.put(os.path.join(path, "scripts", "fric.sh"), name)
        return path

    def start(self):
        """The home of a person, and no record."""
        rmtree(self.home)
        rmtree(os.path.join(self.top, "config"))
        os.makedirs(os.path.join(self.home, "bin"))

    def path(self, *names):
        return os.path.join(self.home, *names)

    def put(self, path, text, mode=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode:
            os.chmod(path, mode)

    def text(self, path):
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def tree(self, *tops):
        """{path: (mode, content, target or None)} of the home, or of these folders."""
        out = {}
        for top, folders, names in (x for t in tops or [self.home] for x in os.walk(t)):
            for path in (os.path.join(top, n) for n in folders + names):
                target = installed.link_at(path)
                out[path] = target if target else (stat.S_IMODE(os.lstat(path).st_mode), None if os.path.isdir(path) else self.text(path))
        return out

    def everything(self):
        """The home and the record, and the git configuration of the checkouts."""
        git = {c: sorted(self.git("config", "--local", "--list", checkout=c).splitlines()) for c in (self.a, self.b)
               if os.path.exists(os.path.join(c, ".git"))}
        return self.tree(self.home, os.path.join(self.top, "config")), git

    def quiet(self):
        return contextlib.redirect_stdout(io.StringIO())

    def install(self, add, checkout=None):
        """What an installer does with a list: add(had, checkout) gives units and operations. Gives the operations."""
        checkout = checkout or self.a
        loaded = installed.load()
        units, ops = add(installed.known(loaded[1]), checkout)
        first, last = installed.save(loaded, installed.updated(loaded[1], [], units, STATES, checkout, "c0"))
        with self.quiet():
            installed.run([*first, *ops, *last])
        return ops

    def exact(self):
        """The only places that an uninstaller of these would take something out whole from."""
        return {"file": [self.path("bin", "tool")], "memory": [self.path("second", "p", "memory")], "hardlink": [self.path("app", "layouts", "my.json")]}

    def fates(self, checkout=None):
        """[(unit, what uninstalling does with it)]. A settings file goes if nothing is left: that is looked at when it goes."""
        out = []
        for u in installed.load()[1]["units"]:
            settings = {}
            if u["kind"] == "entry":
                data = installed.read(u["file"])
                settings = None if data is None else json.loads(data)
            out.append((u, installed.fate(u, installed.current(u, settings), checkout or self.a, SOURCE, [self.home], exact=self.exact())))
        return out

    def uninstall(self, checkout=None):
        """What an uninstaller does with the record. Gives the fate of each kind."""
        loaded, fates = installed.load(), self.fates(checkout)
        folders = [u for u, _ in fates if u["kind"] == "folder"]
        fates = [(u, what) for u, what in fates if u["kind"] != "folder"]
        going = [u for u, what in fates if what == "remove"]
        inside = [u for u in going if u["kind"] == "entry" or u["kind"] == "file" and "digest" not in u]
        ops = [op for f in {u["file"] for u in inside} for op in installed.taking_out_of_json(f, [u for u in inside if u["file"] == f])]
        ops += [op for u in going if u not in inside for op in installed.taking_out(u)]
        for path, names in installed.left_in(folders, ops).items():
            unit = next(u for u in folders if u["path"] == path)
            fates.append((unit, installed.fate(unit, names, checkout or self.a, SOURCE, [self.home])))
            if fates[-1][1] == "remove":
                ops += installed.taking_out(unit)
        left = {**loaded[1], "units": installed.ordered(u for u, what in fates if what not in ("remove", "gone"))}
        with self.quiet():
            installed.run([*ops, *(op for part in installed.save(loaded, left) for op in part)])
        return {u["kind"]: what for u, what in fates}

    def unit(self, kind):
        got = [u for u in installed.load()[1]["units"] if u["kind"] == kind]
        self.assertEqual(len(got), 1, got)
        return got[0]

    # ---------- What there is before, and what is put ----------

    def add_link(self, had, checkout):
        unit, ops = installed.add_link(had, self.path("bin", "fric"), checkout, "scripts/fric.sh", checkout=checkout)
        return [unit] if unit else [], ops

    def add_file(self, had, checkout, data=b"a launcher\n", **how):
        unit, ops = installed.add_file(had, self.path("bin", "tool"), data, checkout=checkout, **how)
        return [unit] if unit else [], ops

    def add_ours_instead(self, had, checkout):
        return self.add_file(had, checkout, replace=True)

    def add_block(self, had, checkout, text=BLOCK):
        path = self.path("CLAUDE.md")
        unit, ops = installed.add_block(had, path, text.encode(), checkout=checkout)
        copied, aside = installed.copy_of(had, path, ops[0] if ops else None, checkout=checkout)
        return [unit] + ([copied] if copied else []), aside + ops

    def add_entry(self, had, checkout):
        path = self.path("programs.json")
        data = installed.read(path)
        before = None if data is None else json.loads(data)
        after = json.loads(json.dumps(before or {}))
        there = after.setdefault("programs", {}).get("claude-second", {})
        after["programs"]["claude-second"] = {**ENTRY, **there}
        return installed.add_entry(had, path, before, after, "claude-second", ENTRY, checkout=checkout)

    def add_folders(self, had, checkout):
        return installed.add_folders(had, self.path("app", "mods", "deep"), checkout=checkout)

    def add_git(self, had, checkout):
        both = [installed.add_git(had, key, checkout=checkout) for key in installed.GIT]
        return [u for u, _ in both if u], [op for _, ops in both for op in ops]

    def add_memory(self, had, checkout):
        self.main, self.second = self.path("main", "p", "memory"), self.path("second", "p", "memory")
        unit, ops = installed.add_memory(had, self.second, self.main, checkout=checkout)
        return [unit], ops

    def nothing(self):
        pass

    def their_link(self):
        self.put(self.path("mine.sh"), "mine")
        os.symlink("../mine.sh", self.path("bin", "fric"))

    def their_file(self):
        self.put(self.path("bin", "tool"), "mine", 0o600)

    def their_text(self):
        self.put(self.path("CLAUDE.md"), "mine\n\n", 0o600)

    def their_text_without_a_line_break(self):
        self.put(self.path("CLAUDE.md"), "mine\r\n\nñ")

    def an_empty_file(self):
        self.put(self.path("CLAUDE.md"), "")

    def their_entries(self):
        self.put(self.path("programs.json"), installed.as_json({"programs": {"x": {"run": ["x"]}}, "other": [1]}).decode(), 0o600)

    def a_folder(self):
        os.makedirs(self.path("app"))

    def git(self, *args, checkout=None):
        return subprocess.run(["git", "-C", checkout or self.a, *args], capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL, env=_home.home_env(self.home)).stdout.strip()

    def a_git_checkout(self):
        for c in (self.a, self.b):
            rmtree(os.path.join(c, ".git"))
            self.git("init", "-q", checkout=c)

    def two_profiles(self):
        os.makedirs(self.path("main"))
        os.makedirs(self.path("second"))

    def two_memories(self):
        for name, text in (("main", "- [A](a.md)\n"), ("second", "- [B](b.md)\n")):
            self.put(self.path(name, "p", "memory", "MEMORY.md"), text)
            self.put(self.path(name, "p", "memory", "only-" + name + ".md"), name)

    def only_the_seconds_memory(self):
        self.put(self.path("second", "p", "memory", "b.md"), "b")

    def an_empty_memory(self):
        for name in ("main", "second"):
            os.makedirs(self.path(name, "p", "memory"))

    def each(self, links=os.name != "nt", memory=True):
        """What there is before × what is put. Links need no permission only on POSIX."""
        for before, add in ((self.nothing, self.add_link), (self.their_link, self.add_link), (self.nothing, self.add_file),
                            (self.their_file, self.add_ours_instead), (self.nothing, self.add_block), (self.their_text, self.add_block),
                            (self.their_text_without_a_line_break, self.add_block), (self.an_empty_file, self.add_block),
                            (self.nothing, self.add_entry), (self.their_entries, self.add_entry), (self.nothing, self.add_folders),
                            (self.a_folder, self.add_folders), (self.a_git_checkout, self.add_git), (self.two_profiles, self.add_memory),
                            (self.two_memories, self.add_memory), (self.only_the_seconds_memory, self.add_memory),
                            (self.an_empty_memory, self.add_memory)):
            if add == self.add_link and not links or add == self.add_memory and not memory:
                continue
            with self.subTest(add=add.__name__, before=before.__name__):
                self.start()
                before()
                yield before, add


class Cycle(Case):
    def test_out_it_is_as_it_was(self):
        for _, add in self.each(memory=False):
            before = self.everything()
            self.assertTrue(self.install(add))
            self.assertNotEqual(self.everything(), before)
            self.assertEqual({u["origin"] for u in installed.load()[1]["units"]}, {"ours"})
            self.assertEqual(set(self.uninstall().values()), {"remove"})
            self.assertEqual(installed.load()[1]["units"], [])
            shutil.rmtree(os.path.join(self.top, "config"))
            self.assertEqual(self.everything(), before)

    def test_the_second_time_there_is_nothing_to_do(self):
        for _, add in self.each():
            self.install(add)
            before = self.everything()
            self.assertEqual(self.install(add), [])
            self.assertEqual(self.everything(), before)

    def test_the_preview_names_each_path_that_changes(self):
        for _, add in self.each():
            before = self.tree()
            _, ops = add({}, self.a)
            with contextlib.redirect_stdout(io.StringIO()) as shown:
                installed.show(ops)
            self.assertTrue(shown.getvalue())
            self.assertEqual(self.tree(), before)
            self.install(add)
            after, paths = self.tree(), {p for op in ops for p in op.paths()}
            for path in {p for p in {*before, *after} if before.get(p) != after.get(p)}:
                self.assertTrue(any(path == p or p.startswith(path + os.sep) or add == self.add_memory and path.startswith(p)
                                    for p in paths), path)
            for op in ops:
                self.assertIn(os.path.basename(op.path), shown.getvalue())

    def test_what_is_only_added_goes_in_one_line_and_what_is_replaced_in_its_own(self):
        ops = [installed.Link(self.path("bin", n), None, "/x/" + n) for n in ("one", "two")]
        ops += [installed.Link(self.path("bin", "three"), "/theirs", "/x/three", theirs=True), installed.Link(self.path("mods", "four"), None, "/x")]
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            installed.show(ops)
        self.assertEqual(shown.getvalue().splitlines()[1:], [
            f"  {self.path('bin')}: 2 new links: one, two",
            f"  ~ {self.path('bin', 'three')}: a link to /x/three, instead of yours, to /theirs", f"  {self.path('mods')}: 1 new link: four"])


class Failures(Case):
    CALLS = ((os, "replace"), (os, "rename"), (os, "makedirs"), (os, "mkdir"), (os, "symlink"), (os, "unlink"), (os, "remove"),
             (os, "rmdir"), (os, "utime"), (shutil, "copy2"), (installed.Git, "put"))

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

    def broken(self):
        raise OSError("made-up failure")

    def points(self, act):
        with self.at_call(0, False, None) as seen:
            act()
        self.assertTrue(seen)
        return [(n, after) for n in range(1, len(seen) + 1) for after in (False, True)]

    def failed(self, act, n, after):
        """Whether it failed: the cleaning of a temporary file may fail without a word."""
        with contextlib.redirect_stderr(io.StringIO()), self.at_call(n, after, self.broken):
            try:
                act()
            except installed.NotRestored as e:
                self.fail(e)
            except OSError:
                return True
        return False

    def test_putting_it_fails_at_every_step(self):
        for start, add in self.each():
            points = self.points(lambda: self.install(add))
            hit = 0
            for n, after in points:
                self.start()
                start()
                before = self.everything()
                if self.failed(lambda: self.install(add), n, after):
                    hit += 1
                    self.assertEqual(self.everything(), before, (n, after))
            self.assertGreater(hit, 1)

    def test_taking_it_out_fails_at_every_step(self):
        for start, add in self.each():
            self.install(add)
            points = self.points(self.uninstall)
            hit = 0
            for n, after in points:
                self.start()
                start()
                self.install(add)
                before = self.everything(), self.fates()
                if self.failed(self.uninstall, n, after):
                    hit += 1
                    self.assertEqual((self.everything(), self.fates()), before, (n, after))
            self.assertGreater(hit, 1)

    @posix_only("SIGKILL and fork")
    def test_killed_at_every_step_the_next_run_ends_well(self):
        for start, add in self.each(memory=False):
            before = self.everything()
            points, killed = self.points(lambda: self.install(add)), 0
            for n, after in points:
                self.start()
                start()
                pid = os.fork()
                if not pid:
                    with contextlib.suppress(BaseException), self.at_call(n, after, lambda: os.kill(os.getpid(), signal.SIGKILL)):
                        self.install(add)
                    os._exit(0)
                killed += os.WTERMSIG(os.waitpid(pid, 0)[1]) == signal.SIGKILL      # not after a call that fails
                self.install(add)
                self.assertEqual(self.install(add), [])
                self.uninstall()
                self.assertEqual(installed.load()[1]["units"], [], (n, after))
                shutil.rmtree(os.path.join(self.top, "config"))
                self.assertEqual(self.everything(), before, (n, after))
            self.assertGreater(killed, len(points) / 2)

    def test_a_memory_that_cannot_be_moved_is_an_error(self):
        self.two_memories()
        before = self.everything()
        with mock.patch.object(os, "rename", side_effect=PermissionError("in use")), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertRaisesRegex(OSError, "could not change where", self.install, self.add_memory)
        self.assertIn("could not move", said.getvalue())
        self.assertEqual(self.everything(), before)

    @posix_only("permission bits")
    def test_a_private_file_comes_back_private_from_the_first_moment(self):
        self.their_file()
        op, real, modes = installed.Write(self.path("bin", "tool"), b"mine", None), os.replace, []
        op.do()
        with mock.patch.object(os, "replace", lambda a, b: (modes.append(stat.S_IMODE(os.stat(a).st_mode)), real(a, b))):
            op.undo()
        self.assertEqual(modes, [0o600])

    def test_a_copy_of_the_memory_that_is_not_whole_does_not_take_its_place(self):
        self.two_memories()
        _, (op,) = self.add_memory({}, self.a)
        with self.quiet():
            op.do()
        copied, = [p for p in op.beside() if p.startswith(self.main + ".bak-")]
        os.remove(os.path.join(copied, "only-main.md"))
        self.assertRaisesRegex(OSError, "not whole", op.undo)
        self.assertEqual(self.text(os.path.join(self.main, "only-main.md")), "main")

    def test_what_another_program_wrote_meanwhile_stays(self):
        """The last operation fails, after somebody changed what the first ones did."""
        fail = installed.Folder(self.path("no", "such", "place"))
        for start, add in self.each():
            if add == self.add_folders:
                continue
            _, ops = add({}, self.a)
            path, real = ops[-1].path, fail.do

            def meanwhile():
                if add == self.add_git:
                    self.git("config", "pull.rebase", "theirs")
                elif add == self.add_memory:
                    self.put(os.path.join(path, "new.md"), "theirs")
                else:
                    os.remove(path)
                    self.put(path, "theirs")
                real()
            with mock.patch.object(fail, "do", meanwhile), self.quiet(), self.assertRaises(installed.NotRestored) as why:
                installed.run([*ops, fail])
            self.assertIn("meanwhile", str(why.exception).replace("with that name now", "meanwhile"))
            if add == self.add_git:
                self.assertEqual(self.git("config", "pull.rebase"), "theirs")
            else:
                self.assertEqual(self.text(os.path.join(path, "new.md") if add == self.add_memory else path), "theirs")

    def test_what_changed_since_the_list_was_made_stops_it(self):
        for start, add in self.each(memory=False):
            if add == self.add_folders:
                continue
            _, ops = add({}, self.a)
            path = ops[0].path
            if add == self.add_git:
                self.git("config", "pull.rebase", "theirs")
            elif add == self.add_ours_instead:
                self.put(ops[0].to, "theirs")
            else:
                if os.path.lexists(path):
                    os.remove(path)
                self.put(path, "theirs")
            before = self.everything()
            with self.assertRaisesRegex(ValueError, "run the installer again"):
                installed.run(ops)
            self.assertEqual(self.everything(), before)

    @posix_only("permission bits of a folder")
    @unittest.skipIf(getattr(os, "getuid", lambda: 1)() == 0, "root writes anywhere")
    def test_what_cannot_be_changed_is_named_before_anything_is_touched(self):
        for start, add in self.each(memory=False):
            if add == self.add_git:
                continue
            _, ops = add({}, self.a)
            installed.refuse_blocked(ops)
            folder = self.path("bin") if os.path.dirname(ops[0].path) == self.path("bin") else self.path("app") if start == self.a_folder else self.home
            os.chmod(folder, 0o500)
            self.addCleanup(lambda f=folder: os.path.isdir(f) and os.chmod(f, 0o700))
            with self.assertRaisesRegex(ValueError, f"read-only: {folder}"):
                installed.refuse_blocked(ops)
            os.chmod(folder, 0o700)

    def test_a_read_only_file_stops_the_uninstall_too(self):
        self.their_text()
        self.install(self.add_block)
        path = self.path("CLAUDE.md")
        os.chmod(path, stat.S_IREAD)
        with self.assertRaisesRegex(ValueError, "CLAUDE.md"):
            installed.refuse_blocked(installed.taking_out(self.unit("block")))


class Fate(Case):
    """Each kind, by its origin and by what there is now."""
    KINDS = ("link", "file", "copy", "block", "entry", "folder", "memory", "git")

    def put_all(self):
        """One of each kind, all ours. Gives {kind: unit}."""
        self.start()
        self.a_git_checkout()
        self.their_text()
        self.two_memories()
        for add in (self.add_link, self.add_file, self.add_block, self.add_entry, self.add_folders, self.add_git, self.add_memory):
            self.install(add)
        units = {u["kind"]: u for u in installed.load()[1]["units"] if u["kind"] != "folder" and (u["kind"] != "file" or "digest" in u)}
        units["folder"] = next(u for u in installed.load()[1]["units"] if u["kind"] == "folder" and u["path"].endswith("deep"))
        return units

    def fate(self, unit, checkout=None, roots=None):
        settings = json.loads(self.text(unit["file"])) if unit["kind"] == "entry" and os.path.exists(unit["file"]) else None
        return installed.fate(unit, installed.current(unit, settings), checkout or self.a, SOURCE, [self.home] if roots is None else roots,
                              exact=self.exact())

    def test_what_goes_whole_goes_only_from_the_places_told(self):
        """Any kind that nothing else limits, also one that is new; and never a file with settings of Claude Code."""
        path = self.path("app", "layouts", "my.json")
        for text, want in (("{}", "remove"), ('{"hooks": {"Stop": []}}', "keep"), ('{"permissions": {"deny": ["Read(x)"]}}', "keep"),
                           ('{"permissions": {"deny": []}}', "remove"), ("[1]", "remove"), ("not json", "remove")):
            self.put(path, text)
            for kind, place in (("file", "file"), ("hardlink", "path")):
                unit = {"kind": kind, place: path, "digest": installed.digest(text.encode()), "module": "core", "checkout": self.a, "origin": "ours"}
                for exact, fate in (({kind: [path]}, want), ({kind: [path + "x"]}, "keep"), ({}, "keep"), ((), "keep")):
                    with self.subTest(kind=kind, text=text, exact=exact):
                        self.assertEqual(installed.fate(unit, installed.current(unit), self.a, SOURCE, [self.home], exact=exact), fate)
        with mock.patch.dict(installed.IDENTITY, {"new": ("path",)}), mock.patch.dict(installed.WROTE, {"new": "digest"}), \
                mock.patch.object(installed, "installable", return_value=True):
            unit = {"kind": "new", "path": path, "digest": "1", "checkout": self.a, "origin": "ours"}
            self.assertEqual(installed.fate(unit, "1", self.a, SOURCE, [self.home]), "keep")

    def change(self, unit):
        """The person puts something else there."""
        kind, path = unit["kind"], installed.where(unit)
        if kind == "git":
            self.git("config", unit["key"], "false")
        elif kind == "entry":
            settings = json.loads(self.text(path))
            settings["programs"]["claude-second"]["icon"] = "mine.svg"
            self.put(path, json.dumps(settings))
        elif kind == "folder":
            self.put(os.path.join(path, "mine"), "mine")
        elif kind in ("link", "memory"):
            installed.put_link(path, None)
            os.symlink(self.path("bin"), path)
        else:
            self.put(path, "mine")
            os.utime(path, (1, 1))

    def remove(self, unit):
        kind, path = unit["kind"], installed.where(unit)
        if kind == "git":
            self.git("config", "--unset", unit["key"])
        elif kind == "folder":
            shutil.rmtree(path)
        elif installed.link_at(path):
            installed.put_link(path, None)
        else:
            os.remove(path)

    @posix_only("symbolic links")
    def test_every_row(self):
        units = self.put_all()
        self.assertEqual(set(units), set(self.KINDS))
        for kind in self.KINDS:
            with self.subTest(kind):
                unit = self.put_all()[kind]
                self.assertEqual(self.fate(unit), "remove")
                self.assertEqual(self.fate({**unit, "origin": "there"}), "keep")
                # What cannot be told goes only if it leads here, or runs our command.
                self.assertEqual(self.fate({**unit, "origin": "unknown"}), "remove" if kind in ("link", "entry") else "keep")
                self.assertEqual(self.fate(unit, checkout=self.b), "keep")
                self.assertEqual(self.fate(unit, roots=[]), "remove" if kind == "git" else "keep")
                self.change(unit)
                # Without our markers there is no block; a folder with something in it just stays.
                self.assertEqual(self.fate(unit), {"block": "gone", "folder": "keep"}.get(kind, "changed"))
                self.assertEqual(self.fate({**unit, "origin": "unknown"}), {"block": "gone", "entry": "remove"}.get(kind, "keep"))
                self.remove(unit)
                self.assertEqual(self.fate(unit), "gone")

    @posix_only("symbolic links")
    def test_something_else_in_its_place(self):
        for kind in ("link", "file", "folder", "memory"):
            unit = self.put_all()[kind]
            self.remove(unit)
            if kind in ("file", "folder"):      # what we wrote, but through a link of the person's
                there = self.path("elsewhere")
                self.put(there, "a launcher\n") if kind == "file" else os.makedirs(there)
                os.symlink(there, installed.where(unit))
            else:
                self.put(installed.where(unit), "mine")
            self.assertIn(self.fate(unit), ("changed", "keep"), kind)

    @posix_only("symbolic links")
    def test_a_link_to_the_same_place_by_another_name_is_the_same(self):
        os.symlink(self.a, self.path("alias"))
        self.install(self.add_link)
        installed.put_link(self.path("bin", "fric"), self.path("alias", "scripts", "fric.sh"))
        self.assertEqual(self.fate(self.unit("link")), "remove")

    @posix_only("symbolic links")
    def test_a_tampered_record(self):
        """Not even with everything else right: what is there is what the record says, and it stays."""
        units = self.put_all()
        mine, outside = self.path("bin", "mine"), os.path.join(self.top, "outside")
        os.symlink("/bin/sh", mine)
        self.put(outside, "mine")
        os.makedirs(os.path.join(self.top, "empty"))
        os.symlink(self.top, os.path.join(self.top, "empty", "in"))
        os.symlink(os.path.join(self.top, "empty"), self.path("way-out"))
        self.put(os.path.join(self.top, "x"), "mine")
        self.put(self.path("programs.json"), json.dumps({"programs": {"mine": {"run": ["mine"]}}}))
        self.git("config", "user.name", "me")
        self.put(self.path("notes"), "mine")
        self.put(self.path("notes.bak"), "mine")
        os.symlink(self.path("bin"), self.path("notes-link"))
        digest = installed.digest(b"mine")
        for unit in ({**units["link"], "path": mine, "target": "/bin/sh"},                      # not to a checkout
                     {**units["file"], "file": outside, "digest": digest},                       # not where we install
                     {**units["file"], "file": self.path("..", "outside"), "digest": digest},
                     {**units["file"], "file": self.path("way-out", "in", "outside"), "digest": digest},
                     {**units["file"], "file": self.path("way-out", "..", "x"), "digest": digest},      # not what it looks like
                     {**units["file"], "file": "outside", "digest": digest},
                     {**units["file"], "file": self.path("notes"), "digest": digest},            # nor what we write whole
                     {**units["memory"], "path": self.path("notes-link"), "target": self.path("bin")},
                     {**units["copy"], "file": outside, "time": os.stat(outside).st_mtime_ns},
                     {**units["copy"], "file": self.path("bin", "tool"), "time": os.stat(self.path("bin", "tool")).st_mtime_ns},
                     {**units["copy"], "file": self.path("notes.bak"), "time": os.stat(self.path("notes.bak")).st_mtime_ns},
                     {**units["folder"], "path": os.path.join(self.top, "empty")},
                     {**units["entry"], "name": "mine", "entry": {"run": ["mine"]}},
                     {**units["memory"], "path": os.path.join(self.top, "empty", "in"), "target": self.top},
                     {**units["git"], "key": "user.name", "value": "me"}):
            self.assertEqual(self.fate(unit), "keep", unit)

    @posix_only("symbolic links")
    def test_a_tampered_record_brings_nothing_back_from_elsewhere(self):
        self.install(self.add_file)
        self.put(self.path("theirs"), "theirs")
        os.symlink(self.path("theirs"), self.path("bin", "tool.link"))
        for back in (self.path("theirs"), self.path("bin", "tool"), self.path("bin", "tool.link"), self.path("bin", "tool.missing"),
                     self.path("bin", "tool.x", "..", "..", "theirs")):
            self.assertEqual(len(installed.taking_out({**self.unit("file"), "copy": back})), 1, back)
        self.install(self.add_link)
        op, = installed.taking_out({**self.unit("link"), "was": os.path.join(self.a, "scripts", "fric.sh")})
        self.assertIsNone(op.after)


class WhatThereWas(Case):
    """What was there before us, and a computer from before the record."""
    def test_their_file_is_left_alone_unless_it_is_to_be_replaced(self):
        self.their_file()
        before = self.tree()
        self.assertEqual(self.install(self.add_file), [])
        self.assertEqual((installed.load()[1]["units"], self.tree()), ([], before))
        ops = self.install(self.add_ours_instead)
        self.assertTrue(any(op.theirs for op in ops))
        self.assertEqual(self.unit("file")["copy"], self.path("bin", "tool.before-my-herdr"))

    def test_a_copy_never_takes_the_name_of_another(self):
        self.their_file()
        self.put(self.path("bin", "tool.before-my-herdr"), "an older one")
        self.install(self.add_ours_instead)
        self.assertEqual(self.text(self.path("bin", "tool.before-my-herdr")), "an older one")
        self.uninstall()
        self.assertEqual((self.text(self.path("bin", "tool")), self.text(self.path("bin", "tool.before-my-herdr"))), ("mine", "an older one"))

    def test_the_same_file_that_was_there_is_not_ours(self):
        for before_record, origin in ((False, "there"), (True, "unknown")):
            self.start()
            self.put(self.path("bin", "tool"), "a launcher\n")
            for _ in range(2):      # and it goes on being so
                self.assertEqual(self.install(lambda had, c: self.add_file(had, c, before_record=before_record)), [])
                self.assertEqual(self.unit("file")["origin"], origin)
                self.assertNotIn("digest", self.unit("file"))       # it may be the person's
            self.assertEqual(self.uninstall(), {"file": "keep"})

    def test_a_file_of_ours_is_brought_up_to_date(self):
        self.their_file()
        self.install(self.add_ours_instead)
        self.install(lambda had, c: self.add_file(had, c, b"a newer one\n"))
        self.assertEqual(self.text(self.path("bin", "tool")), "a newer one\n")
        # Cut short between the record and the file, what is there is what we wrote before.
        self.put(self.path("bin", "tool"), "a launcher\n")
        self.assertEqual({u["kind"]: w for u, w in self.fates()}, {"file": "remove"})
        self.assertEqual(len(self.install(lambda had, c: self.add_file(had, c, b"a newer one\n"))), 1)
        self.uninstall()
        self.assertEqual(self.text(self.path("bin", "tool")), "mine")

    def test_a_seed_is_the_persons_once_it_is_there(self):
        seed = lambda had, c: self.add_file(had, c, b"newer\n", seed=True)     # noqa: E731
        self.install(self.add_file)
        self.assertEqual(self.install(seed), [])
        self.assertEqual(self.uninstall(), {"file": "remove"})      # as we wrote it
        self.install(self.add_file)
        self.put(self.path("bin", "tool"), "changed")
        self.assertEqual(self.install(seed), [])
        self.assertEqual(self.uninstall(), {"file": "changed"})
        self.assertEqual(self.text(self.path("bin", "tool")), "changed")

    @posix_only("symbolic links")
    def test_a_link_of_ours_where_a_file_goes_now(self):
        os.symlink(os.path.join(self.a, "scripts", "fric.sh"), self.path("bin", "tool"))
        self.install(lambda had, c: self.add_file(had, c, seed=True))
        self.assertFalse(os.path.islink(self.path("bin", "tool")))
        self.assertEqual(self.text(os.path.join(self.a, "scripts", "fric.sh")), "one")
        self.start()
        self.their_link()
        os.rename(self.path("bin", "fric"), self.path("bin", "tool"))
        self.assertEqual(self.install(self.add_ours_instead), [])       # theirs: left alone

    @posix_only("symbolic links")
    def test_a_link_from_before_the_record_is_ours_and_replaced_nothing(self):
        for checkout in (self.a, self.b):
            self.start()
            os.symlink(os.path.join(checkout, "scripts", "fric.sh"), self.path("bin", "fric"))
            ops = self.install(self.add_link)
            self.assertEqual((len(ops), [op.theirs for op in ops if op.theirs]), (int(checkout == self.b), []))
            self.assertEqual((self.unit("link")["origin"], "was" in self.unit("link")), ("ours", False))

    @posix_only("symbolic links")
    def test_replacing_a_link_of_theirs_is_said(self):
        self.their_link()
        op, = self.install(self.add_link)
        self.assertTrue(op.theirs)
        self.assertIn("yours", op.describe()[0])
        self.assertEqual(self.unit("link")["was"], "../mine.sh")

    @posix_only("symbolic links")
    def test_whose_link_it_is(self):
        path, gone = self.path("bin", "fric"), os.path.join(self.top, "gone")
        for target, ours in ((os.path.join(self.b, "scripts", "fric.sh"), True), (os.path.join(self.b, "scripts", "renamed.sh"), True),
                             (os.path.join(gone, "scripts", "fric.sh"), True), (os.path.join(gone, "mine", "fric.sh"), False),
                             ("/bin/sh", False), ("../mine.sh", False)):
            self.assertIs(installed.of_a_checkout(path, target, "scripts/fric.sh"), ours, target)
        self.put(os.path.join(gone, "scripts", "fric.sh"), "mine")      # it is there, and it is no checkout
        self.assertFalse(installed.of_a_checkout(path, os.path.join(gone, "scripts", "fric.sh"), "scripts/fric.sh"))

    @posix_only("symbolic links")
    def test_a_folder_or_a_file_where_a_link_goes_is_left_alone(self):
        self.put(self.path("bin", "fric"), "mine")
        self.assertEqual(self.install(self.add_link), [])
        self.assertEqual(installed.load()[1]["units"], [])

    @posix_only("symbolic links")
    def test_one_place_by_two_names_is_one_unit(self):
        os.symlink(self.path("bin"), self.path("other-name"))
        self.install(self.add_link)
        unit, ops = installed.add_link(installed.known(installed.load()[1]), self.path("other-name", "fric"), self.a, "scripts/fric.sh", checkout=self.a)
        self.assertEqual((unit, ops), (self.unit("link"), []))

    def test_two_checkouts(self):
        """The second one gives back what there was before both, and the first one takes nothing out any more."""
        for _, add in self.each(memory=False):
            before = self.everything()
            for order in ((self.a, self.b), (self.b, self.a)):
                for checkout in order:
                    self.install(add, checkout)
                if add == self.add_git:     # each checkout has its own
                    self.assertEqual({u["checkout"] for u in installed.load()[1]["units"]}, set(order))
                else:
                    now = self.everything()[0]
                    self.assertEqual({u["checkout"] for u in installed.load()[1]["units"]}, {order[1]})
                    self.assertEqual(set(self.uninstall(order[0]).values()), {"keep"})
                    self.assertEqual(self.everything()[0], now)
                for checkout in order:
                    self.uninstall(checkout)
                self.assertEqual(installed.load()[1]["units"], [])
                shutil.rmtree(os.path.join(self.top, "config"))
                self.assertEqual(self.everything(), before)

    def test_a_copy_that_was_there_is_not_ours(self):
        self.their_text()
        self.put(self.path("CLAUDE.md.bak"), "an older copy")
        self.install(self.add_block)
        self.install(lambda had, c: self.add_block(had, c, "another text\n"))
        self.assertEqual(self.unit("copy")["origin"], "there")
        self.assertEqual(self.uninstall(), {"block": "remove", "copy": "keep"})
        self.assertTrue(os.path.exists(self.path("CLAUDE.md.bak")))

    def test_our_copy_from_before_a_cut_is_still_ours(self):
        self.their_text()
        self.install(self.add_block)
        first = self.unit("copy")["time"]
        os.utime(self.path("CLAUDE.md"), ns=(first + 10 ** 9, first + 10 ** 9))
        real = installed.run
        with mock.patch.object(installed, "run", lambda ops: real(ops[:1])):     # the record is written, and nothing else
            self.install(lambda had, checkout: self.add_block(had, checkout, "other rules\n"))
        self.assertNotEqual(self.unit("copy")["time"], os.stat(self.path("CLAUDE.md.bak")).st_mtime_ns)
        self.install(lambda had, checkout: self.add_block(had, checkout, "other rules\n"))
        self.assertEqual(self.unit("copy")["origin"], "ours")

    def test_our_copy_goes_unless_somebody_changed_it(self):
        self.their_text()
        self.install(self.add_block)
        self.install(lambda had, c: self.add_block(had, c, "another text\n"))
        self.assertEqual(self.unit("copy")["origin"], "ours")
        self.put(self.path("CLAUDE.md.bak"), "mine now")
        later = self.unit("copy")["time"] + 10**9       # a copy is known by its date, and both writes may be in one tick of the clock
        os.utime(self.path("CLAUDE.md.bak"), ns=(later, later))
        self.assertEqual(self.uninstall()["copy"], "changed")

    def test_the_block_goes_and_what_the_person_wrote_stays(self):
        self.install(self.add_block)
        path = self.path("CLAUDE.md")
        self.put(path, self.text(path) + "mine, later\n")
        self.uninstall()
        self.assertEqual(self.text(path), "mine, later\n")

    def test_a_block_with_nothing_else_from_before_the_record(self):
        self.put(self.path("CLAUDE.md"), installed.with_block(b"", BLOCK.encode()).decode())
        self.assertEqual(self.install(self.add_block), [])
        self.assertNotIn("created", self.unit("block"))     # it cannot be told; as always, the file goes
        self.uninstall()
        self.assertFalse(os.path.exists(self.path("CLAUDE.md")))

    def test_an_entry_that_the_person_changed(self):
        self.put(self.path("programs.json"), json.dumps({"programs": {"claude-second": {**ENTRY, "icon": "mine.svg"}}}))
        self.assertEqual(self.install(self.add_entry), [])
        self.assertEqual(self.unit("entry")["origin"], "unknown")
        self.assertNotIn("mine.svg", json.dumps(installed.load()[1]))
        self.assertEqual(self.uninstall(), {"entry": "remove"})     # today's rule: it runs our command

    def test_a_folder_that_was_there_is_not_ours(self):
        self.a_folder()
        self.install(self.add_folders)
        self.assertEqual({os.path.basename(u["path"]) for u in installed.load()[1]["units"]}, {"mods", "deep"})
        self.put(self.path("app", "mods", "mine"), "mine")
        self.uninstall()
        self.assertEqual(sorted(os.listdir(self.path("app"))), ["mods"])
        self.assertEqual(os.listdir(self.path("app", "mods")), ["mine"])

    def test_a_folder_above_the_ones_we_write_in(self):
        self.install(self.add_folders)
        unit = next(u for u in installed.load()[1]["units"] if u["path"] == self.path("app"))
        for root, want in ((self.path("app", "mods"), "remove"), (self.path("bin"), "keep"), (self.path("app-two"), "keep")):
            self.assertEqual(installed.fate(unit, [], self.a, SOURCE, [root]), want)

    def test_a_folder_where_a_file_of_theirs_comes_back_stays(self):
        self.install(self.add_folders)
        deep = self.path("app", "mods", "deep")
        self.put(os.path.join(deep, "ours"), "x")
        self.put(os.path.join(deep, "ours.before-my-herdr"), "mine")
        ops = installed.taking_out({"kind": "file", "file": os.path.join(deep, "ours"), "digest": installed.digest(b"x"),
                                    "copy": os.path.join(deep, "ours.before-my-herdr"), "checkout": self.a})
        folders = [u for u in installed.load()[1]["units"] if u["kind"] == "folder"]
        self.assertEqual(installed.left_in(folders, ops[:1])[deep], ["ours.before-my-herdr"])
        self.assertEqual(installed.left_in(folders, ops)[self.path("app")], ["mods"])

    def test_a_git_value_of_the_persons_stays(self):
        self.a_git_checkout()
        self.git("config", "pull.rebase", "false")
        self.install(self.add_git)
        self.assertEqual(self.unit("git")["key"], "rebase.autoStash")
        self.uninstall()
        self.assertEqual(self.git("config", "--local", "pull.rebase"), "false")
        rmtree(os.path.join(self.a, ".git"))        # a downloaded copy
        self.assertEqual(self.install(self.add_git), [])

    def test_no_memory_is_lost(self):
        self.two_memories()
        self.install(self.add_memory)
        self.put(os.path.join(self.second, "later.md"), "written from the second profile")
        self.assertEqual(self.uninstall(), {"memory": "remove"})
        self.assertFalse(installed.link_at(self.second))
        for folder in (self.main, self.second):
            for name in ("only-main.md", "only-second.md", "later.md", "MEMORY.md"):
                self.assertTrue(os.path.exists(os.path.join(folder, name)), name)


class Block(unittest.TestCase):
    TEXT = installed.with_block(b"", b"x\n").decode()

    def test_a_marker_without_its_pair_is_an_error_that_says_where(self):
        for text, line in ((f"a\n{installed.BEGIN}\nx\n", 2), (f"a\n{installed.END}\nb\n{installed.BEGIN}\nx", 4), (self.TEXT + installed.BEGIN, 5)):
            for do in (lambda t: installed.with_block(t, b"x\n"), installed.without_block):
                with self.subTest(text), self.assertRaisesRegex(ValueError, "no end marker"):
                    do(text.encode())
            with self.assertRaisesRegex(ValueError, f"line {line} "):
                installed.with_block(text.encode(), b"x\n")

    def test_it_is_replaced_where_it_is(self):
        new = f"{installed.BEGIN}\nnew\n{installed.END}\n"
        old = "<!-- mi-herdr:inicio (x) -->\nold\n<!-- mi-herdr:fin -->\n"
        for text in (self.TEXT.lstrip(), old, old + self.TEXT.lstrip(), self.TEXT.lstrip().replace("\n", "\r\n")):
            self.assertEqual(installed.with_block(f"a\n{text}b\n".encode(), b"new\n").decode(), f"a\n{new}b\n")

    def test_what_is_not_utf_8_stays_as_it_is(self):
        self.assertEqual(installed.without_block(installed.with_block(b"\xff\x00\n", b"x\n")), b"\xff\x00\n")


class Record(Case):
    def test_one_from_before_these_kinds(self):
        """As scripts/claude-settings.py alone wrote it."""
        file = self.path("settings.json")
        common = {"file": file, "module": "core", "checkout": self.a, "origin": "ours"}
        units = [{"kind": "file", **common}, {"kind": "hook", **common, "event": "Stop", "matcher": None, "script": "x.py", "command": "x"},
                 {"kind": "rule", **common, "list": "deny", "rule": "r"}, {"kind": "setting", **common, "key": "k", "value": 1}]
        self.put(installed.path(), json.dumps({"v": 1, "checkouts": {self.a: "c"}, "modules": STATES, "units": units}))
        self.assertEqual(installed.load()[0], "fine")
        self.install(self.add_file)
        got = installed.load()[1]["units"]
        self.assertEqual([u for u in got if u in units], installed.ordered(units))
        self.assertEqual(len(got), 5)

    @posix_only("symbolic links; on native Windows they need a permission")
    def test_the_names_of_now(self):
        """What the record says of a file goes to the one that its name leads to now, only as far as that one says so itself."""
        old, now, other = (self.path(n, "settings.json") for n in ("old", "now", "other"))
        command = f'python3 "{self.a}/claude/hooks/x.py"'

        def units(file, origin="ours", **change):
            common = {"file": file, "module": "core", "checkout": self.a, "origin": origin}
            return [{"kind": "file", **common}, {"kind": "hook", **common, "event": "Stop", "matcher": None, "script": "x.py", "command": command, **change},
                    {"kind": "rule", **common, "list": "deny", "rule": "r"}, {"kind": "setting", **common, "key": "k", "value": 1}]

        def settings(run=command):
            return json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": run}]}]}, "permissions": {"deny": ["r"]}, "k": 1})

        def got(units, **names):
            """{(folder of the file, kind): origin}, and that doing it again changes nothing."""
            record = installed.joined({"v": 1, "checkouts": {}, "modules": {}, "units": units, **names})
            self.assertEqual(installed.joined(record), record)
            return {(os.path.basename(os.path.dirname(u["file"])), u["kind"]): u["origin"] for u in record["units"]}

        def all_of(name, rule="ours", hook="ours", file=()):
            return {(name, "hook"): hook, (name, "rule"): rule, (name, "setting"): rule, **{(name, "file"): x for x in file}}
        self.put(now, settings())
        os.makedirs(self.path("old"))
        os.symlink(now, old)
        self.assertEqual(got(units(old)), all_of("now"))        # the file itself is not one that we made
        self.assertEqual(got(units(old, "there")), all_of("now", "there", "there"))
        self.assertEqual(got(units(old) + units(now, "unknown")), all_of("now", "unknown", "unknown", ["unknown"]))     # what is known of that one
        self.assertEqual(got(units(old, command=command + " --mine")), all_of("now", "unknown"))
        self.assertEqual(got([u for u in units(old) if u["kind"] != "hook"]), {("now", "rule"): "unknown", ("now", "setting"): "unknown"})
        os.makedirs(self.path("other"))
        os.symlink(now, other)
        for both in (units(old) + units(other, "there"), units(old, "there") + units(other)):
            self.assertEqual(got(both), all_of("now", "there", "there"))
        self.assertEqual(got(units(old, "there") + units(now)), all_of("now", "there", file=["ours"]))      # also with one that was here already
        for text in ("{", "[]", '{"hooks": 1}'):        # it cannot be told: nothing is forgotten
            self.put(now, text)
            self.assertEqual(got(units(old)), all_of("old", file=["ours"]), text)
        self.put(now, "{}")
        self.assertEqual(got(units(old)), {})
        os.remove(now)
        self.assertEqual(got(units(old)), all_of("old", file=["ours"]))
        os.remove(old)
        self.assertEqual(got(units(old)), all_of("old", file=["ours"]))     # it is gone, and no name led to it
        self.put(now, settings())
        self.assertEqual(got(units(old), names={now: old}), all_of("now"))
        self.assertEqual(got(units(old), names={now: old, "now": old, old: 1}), all_of("now"))
        self.put(old, settings())
        self.assertEqual(got(units(old), names={now: old}), {**all_of("now"), **all_of("old", file=["ours"])})      # ours is in the two
        os.symlink(self.path("old"), self.path("folder"))
        self.assertEqual(got(units(self.path("folder", "settings.json"))), all_of("old", file=["ours"]))
        for odd in (self.path("folder", "..", "old", "settings.json"), "settings.json"):       # not as we write them: as it is, and never taken out
            self.assertEqual({u["file"] for u in installed.joined({"units": units(odd)})["units"]}, {odd})

    def test_one_with_something_of_another_type_is_broken(self):
        for add in (self.add_file, self.add_block, self.add_entry, self.add_folders):
            self.install(add)
        good = installed.load()
        self.assertEqual(good[0], "fine")
        for i, unit in enumerate(good[1]["units"]):
            for key in {*installed.IDENTITY[unit["kind"]], *installed.HOLDS.get(unit["kind"], {})} & set(unit):
                units = [{**u, key: ["x"]} if n == i else u for n, u in enumerate(good[1]["units"])]
                self.put(installed.path(), json.dumps({**good[1], "units": units}))
                self.assertEqual(installed.load()[0], "broken", (unit["kind"], key))
        for names in (["x"], *({"/x/settings.json": odd} for odd in (["x"], {}, 1, None))):
            self.put(installed.path(), json.dumps({**good[1], "names": names}))
            self.assertEqual(installed.load()[0], "broken", names)


if __name__ == "__main__":
    unittest.main()
