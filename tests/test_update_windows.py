"""scripts/update.py on native Windows: files that another program has open while git or the installer want to change them, Ctrl+C and
programs that start others, and a whole journey with the real link.ps1. What is the same everywhere is in test_update.py."""
import contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock
import _checkout
import _home
from _marks import slow
from _platform import rmtree
from test_update import make_version

windows_only = unittest.skipUnless(os.name == "nt", "native Windows only: open files that nobody can replace, consoles and link.ps1")
LET_GO = 0.7        # seconds: after the first try, before the last one
VERSIONS = {"A": {"same.txt": "same\n", "changes.txt": "one\n", "goes.txt": "one\n", "folder/goes.txt": "one\n", "script.sh": "sleep 20\n", "herdr/themes/one.json": "1",
                  "scripts/modules.tsv": "core\tcommand\tone\tscript.sh\t-\n"},
            "B": {"same.txt": "same\n", "changes.txt": "two\n", "comes.txt": "two\n", "script.sh": "sleep 21\n", "herdr/themes/one.json": "2",
                  "scripts/modules.tsv": "core\tcommand\ttwo\tscript.sh\t-\n"}}


def git(top, *args):
    env = _home.home_env(os.path.join(top, "no-home"), {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_NOSYSTEM": "1"})
    r = subprocess.run(["git", "-C", top, "-c", "user.name=x", "-c", "user.email=x@example.com", *args], env=env, capture_output=True, text=True,
                       timeout=120, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise AssertionError((args, r.stderr))
    return r.stdout.strip()


class Temp(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="it's ñ [x] "))
        self.addCleanup(rmtree, self.temp)
        self.home = os.path.join(self.temp, "home")
        os.makedirs(self.home)
        self.env = {**_home.home_env(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def said(self, do, *args, **how):
        """(what it gives, what it says)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = do(*args, **how)
        return got, out.getvalue()


@windows_only
class Trial(Temp):
    def test_it_has_the_python_that_runs_it(self):
        """The py of Python's install manager looks for its Pythons in LOCALAPPDATA, which is another one in the trial: it found none, and
        by itself it downloads one."""
        program = _checkout.load(_checkout.REPO, self.env).update
        with mock.patch.dict(os.environ, {"PATH": r"C:\somewhere"}):
            got = program.trial_env(os.path.join(self.temp, "x"))
        self.assertEqual([v for k, v in got.items() if k.upper() == "PATH"], [os.path.dirname(sys.executable) + os.pathsep + r"C:\somewhere"])
        self.assertEqual(got["PYTHON_MANAGER_AUTOMATIC_INSTALL"], "false")


@windows_only
class Busy(Temp):
    """A small checkout that goes from a version to another."""
    def setUp(self):
        super().setUp()
        self.program = _checkout.load(_checkout.REPO, self.env).update
        self.top = self.program.TOP = os.path.join(self.temp, "top")
        os.makedirs(self.top)
        git(self.top, "init", "-q", "-b", "main")
        for name, files in VERSIONS.items():
            for old in VERSIONS["A"]:
                if name == "B":
                    os.unlink(self.at(old))
            for file, text in files.items():
                _checkout.write(self.at(file), text)
            git(self.top, "add", "-A")
            git(self.top, "commit", "-qm", name)
            git(self.top, "tag", name)
        git(self.top, "switch", "-q", "--detach", "A")
        self.where = {v: {"commit": git(self.top, "rev-parse", v), "branch": "", "version": v} for v in "AB"}
        self.both = [w["commit"] for w in self.where.values()]

    def at(self, name):
        return os.path.join(self.top, *name.split("/"))

    def hold(self, path, alone=False, let_go=None):
        """Another program has it open: one that lets it be read but not replaced, as Python and many others, or not even read (alone).
        Gives what lets it go; let_go: by itself, after so many seconds."""
        held = contextlib.ExitStack()
        held.enter_context(self.program.installed.claude_memory.opened(path, 0x80000000, 0) if alone else open(path, "rb"))
        self.addCleanup(held.close)
        if let_go:
            timer = threading.Timer(let_go, held.close)
            timer.start()
            self.addCleanup(timer.join, 10)
        return held.close

    def move(self, to, first=False):
        return self.said(self.program.move, self.where[to], self.both, first)[1]

    def is_in(self, version, *left):
        self.assertEqual(git(self.top, "rev-parse", "HEAD"), self.where[version]["commit"])
        found = {os.path.relpath(os.path.join(d, n), self.top).replace(os.sep, "/") for d, _, names in os.walk(self.top) if ".git" not in d for n in names}
        self.assertEqual(found, {*VERSIONS[version], *left})
        for name, text in VERSIONS[version].items():
            with open(self.at(name), encoding="utf-8") as f:
                self.assertEqual(f.read(), text, name)

    def test_a_file_that_changes_and_is_let_go(self):
        self.hold(self.at("changes.txt"), let_go=LET_GO)
        self.move("B", first=True)
        self.is_in("B")

    def test_a_file_that_goes_and_is_let_go(self):
        """git says that all went well, and leaves it there."""
        for name in ("goes.txt", "folder/goes.txt"):
            with self.subTest(name):
                self.hold(self.at(name), let_go=LET_GO)
                self.assertEqual(self.move("B", first=True), "")
                self.is_in("B")
                self.assertFalse(os.path.exists(self.at("folder")))
                self.move("A")

    def test_a_file_that_goes_and_is_never_let_go(self):
        let_go = self.hold(self.at("goes.txt"))
        said = self.move("B", first=True)
        self.is_in("B", "goes.txt")
        self.assertIn("goes.txt", said)
        self.assertIn("delete", said)
        self.assertIn("goes.txt", self.move("B"))       # nor does it stop who goes on after a cut
        let_go()
        self.move("A")
        self.is_in("A")

    def test_a_file_that_goes_and_somebody_writes_in(self):
        """It is theirs from then on: it stays, and it is said."""
        f = open(self.at("goes.txt"), "r+b", buffering=0)

        def write():
            with f:
                f.write(b"theirs\n")
        timer = threading.Timer(LET_GO, write)
        timer.start()
        said = self.move("B", first=True)
        timer.join(10)
        self.is_in("B", "goes.txt")
        self.assertEqual(said.count("goes.txt"), 1, said)

    def test_a_file_that_goes_and_somebody_writes_in_once_it_was_read(self):
        """Between looking at it and deleting it: it is theirs too."""
        f, read = open(self.at("goes.txt"), "r+b", buffering=0), self.program.hashes
        self.addCleanup(f.close)

        def hashes(names):
            got = read(names)
            if "goes.txt" in got and not f.closed:
                f.write(b"theirs\n")
                f.close()
            return got
        with mock.patch.object(self.program, "hashes", hashes):
            said = self.move("B", first=True)
        self.assertTrue(f.closed)
        self.is_in("B", "goes.txt")
        self.assertEqual(said.count("goes.txt"), 1, said)

    def test_after_a_cut_somebody_writes_in_what_git_had_left(self):
        """Once it was read, and before it is deleted: it is theirs, and the update stops and names it."""
        _checkout.write(self.at("comes.txt"), "two\n")        # of B, and git was cut before it knew it
        read, wrote = self.program.hashes, []

        def hashes(names):
            got = read(names)
            if "comes.txt" in got and not wrote:
                wrote.append(1)
                _checkout.write(self.at("comes.txt"), "theirs\n")
            return got
        with mock.patch.object(self.program, "hashes", hashes), self.assertRaisesRegex(self.program.Stop, "may be yours: comes.txt"):
            self.move("B")
        with open(self.at("comes.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "theirs\n")

    def test_a_name_that_changes_only_in_its_capitals(self):
        """It is one file there, with what one of the two has."""
        for name, text in (("Name.txt", "one\n"), ("NAME.txt", "two\n")):
            for old in ("Name.txt", "NAME.txt"):
                if os.path.exists(self.at(old)):
                    git(self.top, "rm", "-q", "--cached", old)
                    os.unlink(self.at(old))
            _checkout.write(self.at(name), text)
            git(self.top, "add", "-A")
            git(self.top, "commit", "-qm", name)
            self.where[name] = {"commit": git(self.top, "rev-parse", "HEAD"), "branch": "", "version": ""}
        self.both = [self.where[n]["commit"] for n in ("Name.txt", "NAME.txt")]
        git(self.top, "switch", "-q", "--detach", self.both[0])
        for to, first, text in (("NAME.txt", True, "two\n"), ("NAME.txt", False, "two\n"), ("Name.txt", False, "one\n"), ("NAME.txt", False, "two\n")):
            self.move(to, first)
            self.assertEqual(git(self.top, "rev-parse", "HEAD"), self.where[to]["commit"])
            with open(self.at(to)) as f:
                self.assertEqual(f.read(), text)
        _checkout.write(self.at("Name.txt"), "theirs\n")
        with self.assertRaisesRegex(self.program.Stop, "(?i)name.txt"):
            self.move("Name.txt")

    def test_what_the_update_left_is_not_of_the_person(self):
        git(self.top, "switch", "-q", "--detach", "B")
        want = self.program.tree("A")
        _checkout.write(self.at("goes.txt"), "one\n")
        self.program.refuse_in_the_way(want, "A", left=True)
        with self.assertRaisesRegex(self.program.Stop, "goes.txt"):      # who goes to a version by its name keeps what is there
            self.program.refuse_in_the_way(want, "A")
        _checkout.write(self.at("goes.txt"), "theirs\n")
        with self.assertRaisesRegex(self.program.Stop, "goes.txt"):
            self.program.refuse_in_the_way(want, "A", left=True)

    def test_a_file_that_nobody_else_can_read(self):
        """git says that it changed, for it cannot read it."""
        let_go = self.hold(self.at("changes.txt"), alone=True)
        with mock.patch.object(self.program, "WAITS", (0, None)):
            with self.assertRaisesRegex(self.program.Stop, "another program.*changes.txt"):
                self.program.edited()
            with self.assertRaisesRegex(self.program.Unmoved, "another program.*changes.txt"):
                self.move("B", first=True)
        let_go()
        self.is_in("A")
        self.hold(self.at("changes.txt"), alone=True, let_go=LET_GO)
        self.move("B", first=True)
        self.is_in("B")
        self.hold(self.at("changes.txt"), alone=True, let_go=LET_GO)
        self.move("A")
        self.is_in("A")

    def test_a_file_that_changed_is_still_said_to(self):
        _checkout.write(self.at("changes.txt"), "theirs\n")
        self.assertEqual(self.program.edited(), ["changes.txt"])

    def test_what_is_open_is_said_before_anything_moves(self):
        """units: what is installed. The installer could not replace a hard link that git had just broken, there nor back."""
        app = os.path.join(self.temp, "app")
        units = []
        for name in ("same.txt", "changes.txt"):
            os.makedirs(app, exist_ok=True)
            os.link(self.at(name), os.path.join(app, name))
            units.append({"kind": "hardlink", "path": os.path.join(app, name), "target": self.at(name), "checkout": self.top.replace("\\", "/"), "origin": "ours"})
        theme = os.path.join(app, "themes", "one.json")
        for name in (os.path.join(app, "one.cmd"), os.path.join(app, "both.cmd"), theme):       # a launcher that goes, one that stays, and a copy
            _checkout.write(name, "x\n")
            units.append({"kind": "file", "file": name, "checkout": self.top.replace("\\", "/"), "origin": "ours"})
        there = lambda: self.program.nothing_open(self.where["A"], self.where["B"])      # noqa: E731
        with mock.patch.object(self.program.installed, "load", lambda: ("fine", {"units": units}, None)):
            there()
            for path, alone in ((os.path.join(app, "changes.txt"), False), (self.at("changes.txt"), False), (self.at("goes.txt"), False),
                                (os.path.join(app, "one.cmd"), False), (theme, False), (self.at("changes.txt"), True)):
                with self.subTest(path=path, alone=alone):
                    let_go = self.hold(path, alone)
                    with self.assertRaises(self.program.Stop) as e:
                        there()
                    self.assertIn(path, str(e.exception))
                    let_go()
            for path in (os.path.join(app, "same.txt"), self.at("same.txt"), os.path.join(app, "both.cmd")):       # it stays as it is
                let_go = self.hold(path)
                there()
                let_go()
        # git can take away the script that a shell is running: that one is not in the way.
        bash = os.path.join(os.path.dirname(self.program.shell()), "bash.exe")
        p = subprocess.Popen([bash, self.at("script.sh")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.5)
            self.assertIsNone(p.poll())
            there()
            self.move("B", first=True)
            self.is_in("B")
        finally:
            self.program.end(p)
            p.wait(timeout=20)


CONSOLE = """
import ctypes, os, signal, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import update
kernel = ctypes.windll.kernel32
kernel.SetConsoleCtrlHandler(None, False)       # whoever runs the tests may have told its programs not to listen
slow = [sys.executable, "-c", "import sys, time; time.sleep(2); open(sys.argv[1], 'a').write(sys.argv[2])", sys.argv[2]]
with update.whole_steps():
    for name, do in (("run ", lambda a: update.run(a)), ("there ", lambda a: subprocess.call(a, **update.apart(False))),
                     ("back ", lambda a: subprocess.call(a, **update.apart(True)))):
        import threading
        threading.Timer(1, kernel.GenerateConsoleCtrlEvent, (0, 0)).start()
        do([*slow, name])
        try:
            update.pressed()
        except update.Stop:
            open(sys.argv[2], "a").write("pressed ")
"""


@windows_only
class Programs(Temp):
    def setUp(self):
        super().setUp()
        self.program = _checkout.load(_checkout.REPO, self.env).update

    def test_ctrl_c_is_only_for_this_program(self):
        """A console gives it to every program in it, but the ones apart. PowerShell would end with 0, half way."""
        log, hidden = os.path.join(self.temp, "log"), subprocess.STARTUPINFO()
        hidden.dwFlags = subprocess.STARTF_USESHOWWINDOW
        r = subprocess.run([sys.executable, "-c", CONSOLE, _checkout.SCRIPTS, log], creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=hidden, timeout=120)
        self.assertEqual(r.returncode, 0)
        with open(log) as f:
            self.assertEqual(f.read(), "run pressed there pressed back pressed ")

    def test_what_takes_too_long_ends_with_what_it_started(self):
        log = os.path.join(self.temp, "log")
        child = f"import time; time.sleep(4); open({log!r}, 'w').write('still there')"
        parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
        with self.assertRaisesRegex(self.program.Stop, "it did not end in 2 s"):
            self.program.run([sys.executable, "-c", parent], timeout=2)
        time.sleep(4)
        self.assertFalse(os.path.exists(log))

    def test_a_git_that_takes_too_long_ends_with_what_it_started(self):
        """What it left running would keep its pipes open, and with them this program."""
        git(self.temp, "init", "-q")
        start = time.monotonic()
        with self.assertRaisesRegex(self.program.GitFailed, "timed out"):
            self.program.git("-c", "alias.slow=!sleep 60", "slow", top=self.temp, timeout=2)
        self.assertLess(time.monotonic() - start, 40)

    def test_what_a_git_that_ended_left_running_is_not_waited_for(self):
        """It has the pipes, and nobody can tell that it was git's."""
        git(self.temp, "init", "-q")
        start = time.monotonic()
        with self.assertRaisesRegex(self.program.GitFailed, "timed out"):
            self.program.git("-c", "alias.slow=!cd / && sleep 60 &", "slow", top=self.temp, timeout=2)
        self.assertLess(time.monotonic() - start, 40)

    def typed(self, line, **env):
        """In a PowerShell window, as it is written."""
        script = os.path.join(self.temp, "typed.ps1")
        with open(script, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(line + "\nexit $LASTEXITCODE\n")
        r = subprocess.run([*self.program.installer(self.temp)[:-1], script], env={**self.env, **env}, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, (line, r.stdout, r.stderr))

    def test_a_profile_is_taken_out_and_not_put_back(self):
        """The variable is only for my-unlink: the installer after it has the one of before, or none."""
        top, tools, log = (os.path.join(self.temp, n) for n in ("top", "tools", "log"))
        _checkout.write(os.path.join(top, "scripts", "link.ps1"), 'Add-Content -LiteralPath "$PSScriptRoot\\..\\..\\log" "link [$env:CLAUDE_CONFIG_DIR]"\n')
        for name in ("my-unlink", "my-update"):
            _checkout.write(os.path.join(tools, name + ".cmd"), f'@echo {name} %* [%CLAUDE_CONFIG_DIR%]>>"%~dp0..\\log"\n')
        self.program.TOP = top
        folder = os.path.join(self.home, ".other")
        for before in ("", "C:\\one"):
            for others, sign, want in ((set(), "so this is enough: ", [f"my-update  [{folder}]"]),
                                       ({"x"}, "there any more: ", [f"my-unlink --force [{folder}]", f"link [{before}]"])):
                with self.subTest(before=before, others=others), mock.patch.object(self.program, "not_seen", lambda: [os.path.join(folder, "settings.json")]), \
                        mock.patch.object(self.program, "seen_files", lambda: ["x"]), mock.patch.object(self.program, "called_by", lambda _: others):
                    with self.assertRaises(self.program.Stop) as e:
                        self.program.every_profile()
                    line = str(e.exception).partition(sign)[2].replace("<the folder of that profile>", folder.replace("'", "''"))
                    self.assertTrue(line)
                    self.typed(line.replace(", and then ", "\n"), PATH=tools + os.pathsep + os.environ["PATH"], **({"CLAUDE_CONFIG_DIR": before} if before else {}))
                    with open(log, encoding="utf-8", errors="replace") as f:
                        got = [re.sub(r"[^\x00-\x7f]+", "?", x.rstrip()) for x in f]
                    os.unlink(log)
                    self.assertEqual(got, [re.sub(r"[^\x00-\x7f]+", "?", x) for x in want])

    def test_what_it_says_to_reload_the_window_runs(self):
        self.program.TOP = os.path.join(self.temp, "top")
        log = os.path.join(self.home, "reloads")
        _checkout.write(os.path.join(self.program.TOP, "scripts", "reload.sh"), 'echo reloaded >> "$HOME/reloads"\n')
        for text, sign in (("No other layout", "could not be reloaded: run "), ("Reloaded: my\nThere are errors", "to see them, run ")):
            with mock.patch.object(self.program, "run", lambda *_, **__: (1, text)):
                said = self.said(self.program.reload_window)[1]
            self.assertIn(sign, said)
            self.typed(said.partition(sign)[2].strip())
            self.assertTrue(os.path.exists(log))
            os.unlink(log)

    def test_the_programs_it_starts_are_there(self):
        """Whatever the PATH: in a PowerShell window there may be no sh."""
        command = self.program.installer(_checkout.REPO)
        self.assertTrue(os.path.isabs(command[0]) and os.path.isfile(command[0]), command)
        self.assertEqual(command[-1], os.path.join(_checkout.REPO, "scripts", "link.ps1"))
        folder = os.path.dirname(shutil.which("git"))
        with mock.patch.dict(os.environ, {"PATH": folder}):
            if shutil.which("sh"):
                self.skipTest("git and sh are in one folder here")
            self.assertTrue(os.path.isfile(self.program.shell()))
            self.assertNotIn("system32", self.program.shell().lower())

    def test_what_it_says_to_type_is_for_powershell(self):
        with mock.patch.object(self.program, "not_seen", lambda: [os.path.join(self.home, ".other", "settings.json")]), \
                mock.patch.object(self.program, "called_by", lambda _: set()), self.assertRaises(self.program.Stop) as e:
            self.program.every_profile()
        self.assertIn("$env:CLAUDE_CONFIG_DIR = '<the folder of that profile>'; my-update", str(e.exception))
        with self.assertRaisesRegex(self.program.Stop, r"scripts\\link\.ps1"):     # nothing is installed in this home
            self.program.is_the_installed_one()

    def test_a_cmd_that_is_written_while_it_runs(self):
        """cmd reads it line by line, and would go on in the middle of the new one."""
        install, name = _checkout.load(_checkout.REPO, self.env), os.path.join(self.temp, "my-update.cmd")
        waits = os.path.join(self.temp, "my-update")
        _checkout.write(waits, "echo began\nsleep 2\necho ended\nexit 3\n")
        with open(name, "wb") as f:
            f.write(install.cmd_text("my-update", os.path.join(os.path.dirname(self.program.shell()), "bash.exe")))
        p = subprocess.Popen([name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(p.stdout.readline(), "began\n")
        with open(name, "wb") as f:
            f.write(b"@echo another\r\n" * 40)
        self.assertEqual(p.communicate(timeout=60)[0], "ended\n")
        self.assertEqual(p.returncode, 3)


@slow
@windows_only
class Journey(Temp):
    """Two made-up versions, a local origin, and link.ps1 as a person runs it."""
    def setUp(self):
        super().setUp()
        work, self.origin, self.top = (os.path.join(self.temp, n) for n in ("work", "origin.git", "my-herdr"))
        os.makedirs(work)
        git(work, "init", "-q", "-b", "main")
        for name in ("v0.1.0", "v0.2.0"):
            for entry in os.listdir(work):
                if entry != ".git":
                    path = os.path.join(work, entry)
                    rmtree(path) if os.path.isdir(path) else os.unlink(path)
            _checkout.make(work)
            shutil.copyfile(os.path.join(_checkout.SCRIPTS, "link.ps1"), os.path.join(work, "scripts", "link.ps1"))
            make_version(work, name)
            _checkout.write(os.path.join(work, ".gitignore"), "__pycache__/\n")
            _checkout.write(os.path.join(work, ".gitattributes"), "* text=auto eol=lf\n*.ps1 text eol=crlf\n")
            _checkout.write(os.path.join(work, "scripts", "reload.sh"), 'echo reloaded >> "$HOME/reloads"\n')
            _checkout.write(os.path.join(work, "herdr", "config", "settings.json"), '{"zoom": 1}\n')
            _checkout.write(os.path.join(work, "herdr", "layouts", "my.json"), json.dumps({"of": name}))
            git(work, "add", "-A")
            git(work, "commit", "-qm", name)
            git(work, "tag", name)
        git(self.temp, "clone", "-q", "--bare", work, self.origin)
        git(self.temp, "clone", "-q", self.origin, self.top)
        git(self.top, "switch", "-q", "--detach", "v0.1.0")
        self.program = _checkout.load(self.top, self.env).update
        os.makedirs(os.path.join(self.home, ".claude"))
        r = subprocess.run(self.program.installer(self.top), stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def update(self, *args, code=0):
        def call(argv, **how):
            r = subprocess.run(argv, **{**how, "stdin": subprocess.DEVNULL}, capture_output=True, text=True, errors="replace", timeout=300)     # PowerShell: the console's code page
            print(r.stdout + r.stderr)
            return r.returncode
        self.program.TOP = self.top
        with mock.patch.object(self.program.modules, "at_terminal", lambda: True), mock.patch("builtins.input", lambda _: "y"), \
                mock.patch.object(self.program.subprocess, "call", call):
            got, out = self.said(self.program.main, list(args))
        self.assertEqual(got, code, out)
        return out

    def is_in(self, version):
        self.assertEqual(git(self.top, "describe", "--tags"), version)
        self.assertEqual(git(self.top, "status", "--porcelain"), "")
        app, who = os.path.join(self.home, ".config", "herdr-app"), {"v0.1.0": "old", "v0.2.0": "new"}
        self.assertTrue(os.path.samefile(self.layout, os.path.join(self.top, "herdr", "layouts", "my.json")))
        with open(self.layout) as f:
            self.assertEqual(json.load(f), {"of": version})
        for name, one in who.items():
            for path in (os.path.join(app, "layouts", one + ".json"), os.path.join(app, "mods", one + "-mod"),
                         *(os.path.join(self.home, ".local", "bin", one + "-command" + end) for end in ("", ".cmd"))):
                self.assertEqual(os.path.exists(path), name == version, path)

    def test_there_and_back(self):
        self.layout = os.path.join(self.home, ".config", "herdr-app", "layouts", "my.json")
        self.is_in("v0.1.0")
        with open(self.layout):
            self.assertIn(self.layout, self.update(code=1))
            self.is_in("v0.1.0")
            self.assertFalse(os.path.exists(self.program.path()))
        out = self.update()
        self.is_in("v0.2.0")
        self.assertNotRegex(out, r"stays: [^\n]*my-herdr-links")
        with open(self.layout):
            self.assertIn(self.layout, self.update("--back", code=1))
            self.is_in("v0.2.0")
        _checkout.write(os.path.join(self.top, "scripts", "old-command.sh"), "#!/bin/sh\n")        # as if it had been open when git took it away
        self.update("--back")
        self.is_in("v0.1.0")
        with open(os.path.join(self.home, "reloads")) as f:
            self.assertEqual(f.read(), "reloaded\n" * 2)

    def test_going_back_by_hand(self):
        """What update.json says, copied from the file as it is and typed in PowerShell."""
        self.layout = os.path.join(self.home, ".config", "herdr-app", "layouts", "my.json")
        self.update()
        with open(self.program.path(), encoding="utf-8") as f:
            text = f.read()
        says = [line.strip().rstrip(",")[1:-1] for line in text.partition('"by_hand": [\n')[2].partition("\n ]")[0].splitlines()]
        self.assertEqual(says, json.loads(text)["by_hand"])
        script = os.path.join(self.temp, "by hand.ps1")
        with open(script, "w", encoding="utf-8-sig", newline="\r\n") as f:
            for line in says[3:6]:
                f.write(line + "\nif ($LASTEXITCODE) { exit $LASTEXITCODE }\n")
        r = subprocess.run([*self.program.installer(self.top)[:-1], script], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(r.returncode, 0, (says, r.stdout, r.stderr))
        self.is_in("v0.1.0")

    def test_what_is_opened_later_is_named(self):
        """Nobody had it open when it was looked at, and then neither way can end: once it is let go, it goes back."""
        self.layout = os.path.join(self.home, ".config", "herdr-app", "layouts", "my.json")
        held, real = contextlib.ExitStack(), self.program.begin
        self.addCleanup(held.close)

        def begin(*args):
            held.enter_context(open(self.layout))
            return real(*args)
        with mock.patch.object(self.program, "begin", begin):
            out = self.update(code=1)
        self.assertIn("it is half done", out)
        self.assertIn("another program has open", out)
        self.assertIn(self.layout, out[out.index("it is half done"):])
        held.close()
        with mock.patch.object(self.program, "ask", lambda _: "b"):
            self.update()
        self.is_in("v0.1.0")


if __name__ == "__main__":
    unittest.main()
