"""scripts/preferences.py: the person's choices outside the repo, and what a missing name means on each computer."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "scripts")]
import preferences
from _home import home_env

SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "preferences.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.env = home_env(self.home)
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.env.pop("MY_HERDR_PRIVATE", None)
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = preferences.default_path()

    def write(self, data):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "wb") as f:
            f.write(data)

    def read(self):
        with open(self.path, "rb") as f:
            return f.read()

    def git(self, *args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd, check=True,
                       timeout=60, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def repo(self, name, tracked):
        folder = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(os.path.join(folder, tracked)))
        self.git("init", "-q", ".", cwd=folder)
        with open(os.path.join(folder, tracked), "w") as f:
            f.write("x\n")
        self.git("add", "-A", cwd=folder)
        self.git("commit", "-qm", "x", cwd=folder)
        return folder


class File(Base):
    def test_no_file_is_no_preferences(self):
        self.assertEqual(preferences.load(), {})

    def test_a_notepad_file_is_read_and_the_rest_survives_a_change(self):
        self.write(b"\xef\xbb\xbf# mine\r\nfuture.option = a=b\r\n\r\nfeedback.mode=local\r\n")
        self.assertEqual(preferences.load(), {"future.option": "a=b", "feedback.mode": "local"})
        preferences.save({"feedback.mode": "off", "module.codex": "on"})
        self.assertEqual(self.read(), b"# mine\nfuture.option = a=b\n\nfeedback.mode=off\nmodule.codex=on\n")
        preferences.save({"feedback.mode": None})
        self.assertNotIn("feedback.mode", preferences.load())

    def test_a_broken_file_is_an_error_and_is_not_rewritten(self):
        for data in (b"feedback.mode\n", b"=x\n", b"a=1\na=2\n", "a=año\n".encode("cp1252")):
            self.write(data)
            with self.assertRaises(ValueError, msg=data):
                preferences.load()
            with self.assertRaises(ValueError, msg=data):
                preferences.save({"feedback.mode": "off"})
            self.assertEqual(self.read(), data)

    def test_a_value_cannot_add_a_line(self):
        odd = "/x\u2028module.guards=off\x0b\x85y"
        preferences.save({"feedback.path": odd})
        preferences.save({"module.codex": "on"})
        self.assertEqual(preferences.load(), {"feedback.path": odd, "module.codex": "on"})
        os.unlink(self.path)
        with self.assertRaises(ValueError):
            preferences.save({"feedback.path": "/x\nmodule.guards=off"})
        self.assertFalse(os.path.exists(self.path))


class FeedbackChoice(Base):
    def setUp(self):
        super().setUp()
        self.public = self.repo("public", "scripts/a.sh")
        self.old = self.repo("old", "feedback/work/frictions.md")
        self.notes = self.repo("mis notas ñ", "README.md")

    def test_on_a_new_clone_naming_the_computer_turns_nothing_on(self):
        for name in ("", "personal", "server", "work"):
            f = preferences.feedback({}, name, self.public)
            self.assertEqual((f.mode, f.root, f.push, f.problem), ("off", "", "off", ""), name)

    def test_a_computer_from_before_works_as_before(self):
        for name, push in (("personal", "auto"), ("server", "auto"), ("work", "ask"), ("", "ask")):
            f = preferences.feedback({}, name, self.old)
            self.assertEqual(f, ("repo", os.path.join(self.old, "feedback"), self.old, "", push, ""), name)
        with mock.patch.dict(os.environ, MY_HERDR_PRIVATE="1"):
            self.assertEqual(preferences.feedback({}, "personal", self.old).push, "ask")

    def test_a_computer_from_before_can_turn_it_off(self):
        self.assertEqual(preferences.feedback({"feedback.mode": "off"}, "personal", self.old).mode, "off")

    def test_local_folder(self):
        f = preferences.feedback({"feedback.mode": "local"}, "personal", self.public)
        self.assertEqual(f.root, os.path.join(self.home, ".local", "share", "my-herdr", "feedback"))
        self.assertEqual((f.repo, f.push), ("", "off"))
        f = preferences.feedback({"feedback.mode": "local", "feedback.path": "~/mis notas ñ"}, "", self.public)
        self.assertEqual(f.root, os.path.join(self.home, "mis notas ñ"))

    def test_own_repo(self):
        p = {"feedback.mode": "repo", "feedback.path": self.notes}
        f = preferences.feedback(p, "personal", self.public)
        self.assertEqual(f, ("repo", os.path.join(self.notes, "feedback"), self.notes, "", "off", ""))
        p["feedback.remote"] = "https://example.invalid/notes.git"
        self.assertEqual(preferences.feedback(p, "personal", self.public).push, "ask")   # the name no longer decides
        p["feedback.push"] = "auto"
        self.assertEqual(preferences.feedback(p, "work", self.public).push, "auto")
        with mock.patch.dict(os.environ, MY_HERDR_PRIVATE="1"):
            self.assertEqual(preferences.feedback(p, "work", self.public).push, "ask")

    def test_the_code_checkout_and_its_worktrees_are_refused(self):
        tree = os.path.join(self.tmp, "tree")
        self.git("worktree", "add", "-q", "--detach", tree, cwd=self.public)
        for folder in (self.public, tree):
            f = preferences.feedback({"feedback.mode": "repo", "feedback.path": folder}, "", self.public)
            self.assertIn("code checkout", f.problem)
            self.assertEqual((f.root, f.push), ("", "off"))
            for inside in (folder, os.path.join(folder, "scripts"), os.path.join(folder, "new", "notes")):
                f = preferences.feedback({"feedback.mode": "local", "feedback.path": inside}, "", self.public)
                self.assertIn("code checkout", f.problem, inside)
        f = preferences.feedback({"feedback.mode": "local", "feedback.path": self.public + "-notes"}, "", self.public)
        self.assertEqual(f.problem, "")

    def test_another_repo_in_the_environment_changes_nothing(self):
        with mock.patch.dict(os.environ, GIT_DIR=os.path.join(self.notes, ".git"), GIT_WORK_TREE=self.notes):
            self.assertTrue(preferences.from_before(self.old))
        with mock.patch.dict(os.environ, GIT_LITERAL_PATHSPECS="1"):      # as fric.sh exports it
            self.assertTrue(preferences.from_before(self.old))
        with mock.patch.dict(os.environ, GIT_DIR=os.path.join(self.notes, ".git"), GIT_WORK_TREE=self.notes):
            f = preferences.feedback({"feedback.mode": "repo", "feedback.path": self.public}, "", self.public)
            self.assertIn("code checkout", f.problem)

    def test_a_wrong_choice_is_a_problem_not_a_default(self):
        for p in ({"feedback.mode": "on"}, {"feedback.mode": ""}, {"feedback.push": "yes"}, {"feedback.push": "auto"},
                  {"feedback.path": self.notes}, {"feedback.mode": "repo"},
                  {"feedback.mode": "local", "feedback.path": "notes"},
                  {"feedback.mode": "repo", "feedback.path": self.tmp},
                  {"feedback.mode": "repo", "feedback.path": os.path.join(self.public, "scripts")}):
            f = preferences.feedback(p, "personal", self.public)
            self.assertTrue(f.problem, p)
            self.assertEqual((f.root, f.push), ("", "off"), p)

    @unittest.skipUnless(os.name == "nt", "drive letters only exist on native Windows")
    def test_git_bash_drive_paths(self):
        p = {"feedback.mode": "local", "feedback.path": "/d/mis notas"}
        self.assertEqual(preferences.feedback(p, "", self.public).root, "d:\\mis notas")
        self.assertTrue(preferences.feedback({**p, "feedback.path": "/notes"}, "", self.public).problem)

    def test_a_drive_that_is_not_there_ends(self):
        with mock.patch.object(preferences.os.path, "isdir", return_value=False):
            self.assertFalse(preferences._in_code(os.path.join(self.tmp, "x", "y"), self.public))


class Modules(Base):
    def test_defaults_of_a_new_person_and_of_a_computer_from_before(self):
        on = [m for m, v in preferences.modules({}, before=False).items() if v]
        self.assertEqual(on, ["core", "guards", "parallel", "tests"])
        self.assertTrue(all(preferences.modules({}, before=True).values()))

    def test_the_choice_wins_and_a_wrong_one_is_an_error(self):
        self.assertTrue(preferences.modules({"module.codex": "on"}, before=False)["codex"])
        self.assertFalse(preferences.modules({"module.codex": "off"}, before=True)["codex"])
        for p in ({"module.codex": "yes"}, {"module.core": "off"}, {"module.machines": "on", "module.guards": "off"}):
            with self.assertRaises(ValueError, msg=p):
                preferences.modules(p, before=False)

    def test_feedback_has_one_switch(self):
        self.assertTrue(preferences.modules({"feedback.mode": "local"}, before=False)["feedback"])
        self.assertFalse(preferences.modules({"feedback.mode": "off"}, before=True)["feedback"])
        with self.assertRaises(ValueError):
            preferences.modules({"module.feedback": "on"}, before=False)

    def test_a_git_failure_is_never_a_new_computer(self):
        broken = os.path.join(self.tmp, "broken")
        os.makedirs(broken)
        self.assertFalse(preferences.from_before(broken))       # a downloaded copy
        with open(os.path.join(broken, ".git"), "w") as f:
            f.write("gitdir: nowhere\n")
        with self.assertRaises(ValueError):
            preferences.from_before(broken)

    def test_a_module_of_a_newer_version_is_left_alone(self):
        self.assertNotIn("future", preferences.modules({"module.future": "on"}, before=False))


class Accounts(Base):
    def test_a_new_person_sees_neutral_names_and_a_computer_from_before_its_own(self):
        self.assertEqual(preferences.accounts({}, before=False), {"main": "main", "second": "second"})
        self.assertEqual(preferences.accounts({}, before=True), {"main": "work", "second": "personal"})
        self.assertEqual(preferences.tool_accounts({}, before=False), {"codex": "main", "agy": "main"})
        self.assertEqual(preferences.tool_accounts({}, before=True), {"codex": "work", "agy": "personal"})

    def test_the_chosen_label_wins(self):
        for before, second in ((False, "second"), (True, "personal")):
            self.assertEqual(preferences.accounts({"account.main": "office"}, before), {"main": "office", "second": second})
        self.assertEqual(preferences.accounts({"account.main": "main", "account.second": "a" * 20}, True),
                         {"main": "main", "second": "a" * 20})
        self.assertEqual(preferences.tool_accounts({"account.codex": "team"}, True), {"codex": "team", "agy": "personal"})

    def test_a_bad_label_is_an_error(self):
        for bad in ("", "Office", "a b", "a" * 21, "ñ", "-x", "a/b", "a.b"):
            with self.assertRaises(ValueError, msg=bad):
                preferences.accounts({"account.second": bad}, before=False)
            with self.assertRaises(ValueError, msg=bad):
                preferences.tool_accounts({"account.agy": bad}, before=False)
        for p, before in (({"account.main": "second"}, False), ({"account.second": "main"}, True),
                          ({"account.main": "x", "account.second": "x"}, False), ({"account.main": "personal"}, True)):
            with self.assertRaises(ValueError, msg=p):
                preferences.accounts(p, before)

    def test_from_before_without_git_gives_the_same_answer(self):
        old, public = self.repo("old", "feedback/work/frictions.md"), self.repo("public", "docs/feedback/a.md")
        tree = os.path.join(self.tmp, "tree")
        self.git("worktree", "add", "-q", "--detach", tree, cwd=old)
        for n in range(3):      # names of several lengths: every padding, and a shared prefix for version 4
            for folder in (old, public):
                with open(os.path.join(folder, "feedbac" + "k" * n + ".txt"), "w") as f:
                    f.write("x\n")
                self.git("add", "-A", cwd=folder)
        for version in ("2", "3", "4"):
            for folder, want in ((old, True), (public, False)):
                self.git("update-index", "--index-version", version, cwd=folder)
                with mock.patch.object(preferences.subprocess, "run", side_effect=AssertionError("git started")):
                    self.assertIs(preferences.from_before(folder, git=False), want, (version, folder))
                self.assertIs(preferences.from_before(folder), want)
        with mock.patch.object(preferences.subprocess, "run", side_effect=AssertionError("git started")):
            self.assertTrue(preferences.from_before(tree, git=False))
            self.assertFalse(preferences.from_before(self.tmp, git=False))      # a downloaded copy

    def test_an_index_that_cannot_be_read_is_an_error_not_an_answer(self):
        folder = self.repo("public", "a.txt")
        index = os.path.join(folder, ".git", "index")
        with open(index, "rb") as f:
            data = f.read()
        for bad in (b"", data[:-30], data[:20] + b"\xff" + data[21:]):
            with open(index, "wb") as f:
                f.write(bad)
            with self.assertRaises(ValueError):
                preferences.from_before(folder, git=False)
        os.unlink(index)
        with self.assertRaises(ValueError):
            preferences.from_before(folder, git=False)

    def test_a_split_index_is_not_read_as_a_new_computer(self):
        folder = self.repo("old", "feedback/work/frictions.md")
        self.git("update-index", "--split-index", cwd=folder)
        with self.assertRaises(ValueError):
            preferences.from_before(folder, git=False)

    def test_labels_file_for_the_mods(self):
        path = os.path.join(self.home, ".cache", "my-herdr", "account-labels.json")
        self.assertTrue(preferences.write_labels({"account.agy": "home"}, before=True))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(json.loads(text), {"v": 1, "main": "work", "second": "personal", "codex": "work", "agy": "home"})
        self.assertEqual(text.count("\n"), 1)       # the mods read it as one line
        self.assertFalse(preferences.write_labels({"account.agy": "home"}, before=True))    # the same: not written


class Cli(Base):
    def run_it(self, *args):
        r = subprocess.run([sys.executable, "-I", SCRIPT, *args], env=self.env, capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout.decode("utf-8")

    def test_set_get_and_the_lines_scripts_read(self):
        self.assertEqual(self.run_it("get", "feedback.mode"), (1, ""))
        self.assertEqual(self.run_it("set", "feedback.path", "~/ñ x")[0], 0)
        self.assertEqual(self.run_it("get", "feedback.path"), (0, "~/ñ x\n"))
        self.assertEqual(self.run_it("set", "feedback.mode", "local")[0], 0)
        self.assertEqual(self.run_it("feedback"), (0, f"local\n{os.path.join(self.home, 'ñ x')}\n\n\noff\n\n"))
        self.assertIn("guards on\n", self.run_it("modules")[1])
        self.assertEqual(self.run_it("unset", "feedback.mode")[0], 0)
        self.assertEqual(self.run_it("get", "feedback.mode")[0], 1)

    def test_how_it_is_used(self):
        for args, code in ((), 2), (("--help",), 0), (("-h",), 0):
            r = subprocess.run([sys.executable, "-I", SCRIPT, *args], env=self.env, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
            said, nothing = (r.stdout, r.stderr) if code == 0 else (r.stderr, r.stdout)
            self.assertEqual((r.returncode, nothing), (code, b""), args)
            self.assertIn("preferences.py set module.<name> on|off", said.decode("utf-8"))

    def test_unset_says_what_happens_to_the_module(self):
        """Only off takes it out: a file of choices that was lost must not."""
        def said(*args):
            out = io.StringIO()
            with mock.patch.object(preferences, "from_before", return_value=False), contextlib.redirect_stdout(out):      # a clone of the public edition
                self.assertEqual(preferences.main(list(args)), 0)
            return out.getvalue()
        self.assertRegex(said("set", "module.codex", "on"), "codex on.*nothing is changed yet: run the installer again")
        text = said("unset", "module.codex")
        self.assertIn("what is installed of it stays", text)
        self.assertIn("set module.codex off", text)
        text = said("unset", "module.tests")        # on for everybody
        self.assertIn("tests is on", text)
        self.assertNotIn("stays", text)
        self.assertEqual(said("unset", "account.main"), "")

    def test_set_an_account_label(self):
        labels = os.path.join(self.home, ".cache", "my-herdr", "account-labels.json")
        for name, value in (("account.main", "office"), ("account.second", "home"), ("account.codex", "team"), ("account.agy", "me")):
            self.assertEqual(self.run_it("set", name, value)[0], 0, name)
            self.assertEqual(self.run_it("get", name), (0, value + "\n"))
        with open(labels, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"v": 1, "main": "office", "second": "home", "codex": "team", "agy": "me"})
        for name, value in (("account.main", "home"), ("account.second", "main"), ("account.codex", "A B"), ("account.third", "x")):
            self.assertEqual(self.run_it("set", name, value)[0], 1, (name, value))
        self.assertEqual(self.run_it("get", "account.main"), (0, "office\n"))

    def test_set_refuses_what_would_not_work(self):
        for args in (("feedback.mode", "on"), ("feedback.mod", "off"), ("module.core", "off")):
            self.assertEqual(self.run_it("set", *args)[0], 1, args)
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.run_it()[0], 2)



class Installed(unittest.TestCase):
    def test_everything_is_on_without_a_word(self):
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "modules")
            self.assertTrue(preferences.installed("machines", path))
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("core=on\r\nmachines=off\r\n# codex=off\n")
            self.assertFalse(preferences.installed("machines", path))
            for name in ("core", "codex", "guards", "machine"):
                self.assertTrue(preferences.installed(name, path), name)


if __name__ == "__main__":
    unittest.main()
