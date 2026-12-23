"""Turning the guards off needs a person at a terminal. The terminal is a fake one here; tests with a real one (pty) are POSIX only."""
import contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, types, unittest
from unittest import mock
import _home
from _marks import slow
from _platform import posix_only
from _pty import on_a_pty, right_code
from test_claude_settings import ALL_ON, MERGE, cs, modules

OFF = ALL_ON.replace("module.guards=on", "module.guards=off").replace("module.machines=on", "module.machines=off")
GUARDS = {"secrets_guard.py", "publish_gate.py", "remote_gate.py", "shared_checkout.py"}
MINE = {"permissions": {"deny": ["Read(~/mine/**)"]},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/bin/mine"}]}]}}


class Out(io.StringIO):
    terminal = True

    def isatty(self):
        return self.terminal


class Typed(io.StringIO):
    """What the person types: "code" (the one on the screen), another text, or an exception."""
    def __init__(self, answer, out):
        super().__init__()
        self.answer, self.out, self.terminal, self.asked = answer, out, True, 0

    def isatty(self):
        return self.terminal

    def readline(self, *_):
        self.asked += 1
        if not isinstance(self.answer, str):
            raise self.answer
        return (re.search(r"Type (\d{4}) ", self.out.getvalue()).group(1) if self.answer == "code" else self.answer) + "\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.a, self.b = (os.path.join(self.home, x) for x in (".claude", ".claude-two"))

    def install(self, *folders, prefs=OFF, answer=None, stdin=True, stdout=True, **env):
        """answer None: no terminal. stdin, stdout: which of the two is one."""
        out, err = Out(), io.StringIO()
        typed = Typed(answer if answer is not None else "never", out)
        typed.terminal, out.terminal = answer is not None and stdin, answer is not None and stdout
        base = _home.home_env(self.home)
        base.pop("CLAUDECODE", None)
        path = os.path.join(self.home, ".config", "my-herdr", "preferences")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(prefs)
        with mock.patch.dict(os.environ, {**base, **env}, clear=True), mock.patch.object(cs, "run_guards", lambda c: []), \
                mock.patch.object(modules, "is_terminal", lambda stream: stream.isatty()), \
                mock.patch.object(sys, "stdin", typed), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cs.main(list(folders) or [self.a])
        return types.SimpleNamespace(code=code, out=out.getvalue(), err=err.getvalue(), asked=typed.asked)

    def settings(self, folder=None):
        try:
            with open(os.path.join(folder or self.a, "settings.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def write(self, folder, settings):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(settings, f)

    def guards(self, folder=None):
        return modules.scripts_in(self.settings(folder)) & GUARDS

    def installed(self):
        with open(os.path.join(self.home, ".config", "my-herdr", "modules"), encoding="utf-8") as f:
            return dict(x.strip().split("=") for x in f)["guards"]


class Table(Case):
    """Each way of turning them off, with one profile and with two."""
    def each(self):
        for folders in ((self.a,), (self.a, self.b)):
            with self.subTest(profiles=len(folders)):
                shutil.rmtree(self.home)
                os.makedirs(self.home)
                yield folders

    def test_on_never_asks(self):
        for folders in self.each():
            r = self.install(*folders, prefs=ALL_ON, answer="code")
            self.assertEqual((r.code, r.asked, self.installed()), (0, 0, "on"))
            self.assertTrue(all(self.guards(f) == GUARDS for f in folders))

    def test_off_with_guards_and_a_terminal_asks(self):
        for folders in self.each():
            self.install(*folders, prefs=ALL_ON)
            r = self.install(*folders, answer="code")
            self.assertEqual((r.code, r.asked, self.installed()), (0, 1, "off"), r.err)
            for f in folders:
                self.assertEqual(self.guards(f), set())
                self.assertIn(f, r.out)     # it said where from
                self.assertIn("herdr_context.py", modules.scripts_in(self.settings(f)))

    def test_off_on_a_new_computer(self):
        for folders in self.each():
            r = self.install(*folders)
            self.assertEqual((r.code, self.installed()), (0, "on"))
            self.assertTrue(all(self.guards(f) == GUARDS for f in folders))
        for folders in self.each():
            r = self.install(*folders, answer="code")
            self.assertEqual((r.code, r.asked, self.installed()), (0, 1, "off"))
            self.assertTrue(all(self.guards(f) == set() for f in folders))

    def test_off_without_a_terminal_keeps_them_and_says_it(self):
        for folders in self.each():
            for f in folders:
                self.write(f, MINE)
            self.install(*folders, prefs=ALL_ON)
            before = [self.settings(f) for f in folders]
            r = self.install(*folders)
            self.assertEqual((r.code, r.asked, self.installed()), (0, 0, "on"))
            self.assertIn("the guards stay", r.out)
            for f, was in zip(folders, before):
                now = self.settings(f)
                self.assertEqual(self.guards(f), GUARDS)
                self.assertEqual(now["permissions"], was["permissions"])
                self.assertIn(MINE["hooks"]["PreToolUse"][0], now["hooks"]["PreToolUse"])

    def test_once_confirmed_it_does_not_ask_nor_put_them_back(self):
        for folders in self.each():
            self.install(*folders, answer="code")
            for answer in (None, "code"):
                before = [self.settings(f) for f in folders]
                r = self.install(*folders, answer=answer)
                self.assertEqual((r.code, r.asked, self.installed()), (0, 0, "off"))
                self.assertNotIn("the guards stay", r.out)
                self.assertEqual([self.settings(f) for f in folders], before)

    def test_on_again_needs_nobody(self):
        for folders in self.each():
            self.install(*folders, answer="code")
            r = self.install(*folders, prefs=ALL_ON)
            self.assertEqual((r.code, self.installed()), (0, "on"))
            self.assertTrue(all(self.guards(f) == GUARDS for f in folders))


class Question(Case):
    def test_only_the_code_on_the_screen(self):
        self.write(self.a, MINE)
        self.install(prefs=ALL_ON)
        before = self.settings()
        for answer in ("yes", "", "12345", EOFError(), KeyboardInterrupt()):
            r = self.install(answer=answer)
            self.assertEqual((r.code, r.asked), (1, 1), repr(answer))
            self.assertIn("nothing was changed", r.err)
            self.assertEqual((self.settings(), self.installed()), (before, "on"))
        self.assertEqual(self.install(answer="code").code, 0)
        self.assertEqual(self.guards(), set())

    def test_the_code_changes(self):
        self.assertGreater(len({modules.new_code() for _ in range(50)}), 1)
        self.assertRegex(modules.new_code(), r"^\d{4}$")

    def test_nobody_to_ask(self):
        # An agent's session, or only one of the two is a terminal: no question, and nothing goes.
        self.install(prefs=ALL_ON)
        for how in ({"CLAUDECODE": "1"}, {"CLAUDECODE": ""}, {"stdin": False}, {"stdout": False}):
            r = self.install(answer="code", **how)
            self.assertEqual((r.code, r.asked, self.installed()), (0, 0, "on"), how)
            self.assertIn("the guards stay", r.out)
            self.assertEqual(self.guards(), GUARDS)

    def test_half_an_installation_asks(self):
        for name in ("remote_gate.py", "guardian_secretos.py"):     # one guard, also by a name from before
            self.install(answer="code", prefs=OFF)
            half = self.settings()
            half["hooks"].setdefault("PreToolUse", []).append({"matcher": "Bash", "hooks": [
                {"type": "command", "command": f'python3 -I "/other/checkout/claude/hooks/{name}"'}]})
            self.write(self.a, half)
            r = self.install(answer="code")
            self.assertEqual((r.code, r.asked), (0, 1), name)
            self.assertEqual(self.guards(), set())

    def test_one_loose_profile_does_not_speak_for_the_others(self):
        # CLAUDE_CONFIG_DIR=<other> with no second account: ~/.claude keeps its guards, and needs the command that
        # grants permission to one of them.
        other = os.path.join(self.home, "other")
        self.install(self.a, prefs=ALL_ON)
        r = self.install(other, answer="code")
        self.assertEqual((r.code, r.asked), (0, 1), r.err)
        self.assertEqual((self.guards(other), self.guards(self.a)), (set(), GUARDS))
        self.assertEqual(self.installed(), "on")
        self.assertIn(f"the guards are off in {other}", r.out)
        self.assertIn(f"{self.a} keeps them", r.out)
        r = self.install(other)         # again: nothing to ask, and the same
        self.assertEqual((r.code, r.asked, self.installed(), self.guards(other)), (0, 0, "on", set()))
        # The second account counts too.
        with open(os.path.join(self.home, ".config", "my-herdr", "second-profile"), "w", encoding="utf-8") as f:
            f.write(self.b)
        self.install(self.b, prefs=ALL_ON)
        r = self.install(self.a, answer="code")
        self.assertEqual((r.code, self.installed()), (0, "on"), r.err)
        self.assertIn(f"{self.b} keeps them", r.out)
        r = self.install(self.a, self.b, answer="code")
        self.assertEqual((r.code, self.installed()), (0, "off"), r.err)

    def test_a_profile_that_shares_the_settings_file_is_named_and_counts(self):
        # CLAUDE_CONFIG_DIR=<other>, whose settings.json is a link to ~/.claude's, or the other way round.
        other = os.path.join(self.home, "other")
        for real, link in ((self.a, other), (other, self.a)):
            for f in (self.a, other):
                shutil.rmtree(f, ignore_errors=True)
            self.install(real, prefs=ALL_ON)
            os.makedirs(link)
            try:
                os.symlink(os.path.join(real, "settings.json"), os.path.join(link, "settings.json"))
            except OSError:
                self.skipTest("this Windows user cannot make symbolic links")
            r = self.install(other, answer="code")
            self.assertEqual((r.code, r.asked, self.installed()), (0, 1, "off"), r.err)
            question = r.out[:r.out.index("Type ")]
            for f in (self.a, other):
                self.assertEqual(self.guards(f), set())
                self.assertIn(f"{f}: ", question)
            self.assertNotIn("keeps them", r.out)
            self.assertIn("off in every profile", r.out)
        # The whole folder is the link.
        self.install(self.a, prefs=ALL_ON)
        linked = os.path.join(self.home, "linked")
        os.symlink(self.a, linked, target_is_directory=True)
        r = self.install(linked, answer="code")
        self.assertEqual((r.code, self.installed(), self.guards()), (0, "off", set()), r.err)
        for f in (self.a, linked):
            self.assertIn(f"{f}: ", r.out[:r.out.index("Type ")])

    def test_deny_rules_stay(self):
        self.write(self.a, MINE)
        self.install(prefs=ALL_ON)
        rules = self.settings()["permissions"]["deny"]
        self.assertIn("Read(~/mine/**)", rules)
        r = self.install(answer="code")
        self.assertEqual(self.settings()["permissions"]["deny"], rules)
        self.assertIn("deny rules stay", r.out)

    def test_settings_changed_while_it_waited_are_not_lost(self):
        self.install(prefs=ALL_ON)
        real = modules.confirm_guards_off

        def slow_person(lost):
            self.write(self.a, {**self.settings(), "model": "chosen meanwhile"})
            return real(lost)
        with mock.patch.object(modules, "confirm_guards_off", slow_person):
            self.assertEqual(self.install(answer="code").code, 0)
        self.assertEqual((self.settings()["model"], self.guards()), ("chosen meanwhile", set()))


class Terminal(unittest.TestCase):
    """modules.at_terminal, in a process of its own."""
    def ask(self, **how):
        with tempfile.TemporaryDirectory() as tmp:
            answer = os.path.join(tmp, "answer")
            env = {k: v for k, v in _home.home_env(tmp).items() if k != "CLAUDECODE"}
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import modules; "
                    "open(sys.argv[2], 'w').write(str(modules.at_terminal()))")
            subprocess.run([sys.executable, "-I", "-c", code, os.path.dirname(MERGE), answer], env=env, check=True, timeout=60, **how)
            with open(answer, encoding="utf-8") as f:
                return f.read()

    def test_the_null_device_is_nobody(self):
        # On Windows, isatty() says yes for NUL: a scheduled task is not a person.
        self.assertEqual(self.ask(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL), "False")

    @unittest.skipUnless(os.name == "nt", "a Windows console; on POSIX, RealTerminal")
    def test_a_console_is_a_terminal(self):
        hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE)
        self.assertEqual(self.ask(creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=hidden), "True")


@slow
@posix_only("pty; on native Windows the question is tried by hand")
class RealTerminal(Case):
    def run_program(self, answer, **extra):
        env = _home.home_env(self.home)
        env.pop("CLAUDECODE", None)
        return on_a_pty([sys.executable, "-I", MERGE, self.a], {**env, **extra}, answer)

    def test_the_program_on_a_terminal(self):
        self.install(prefs=ALL_ON)
        self.install(prefs=OFF)     # leaves module.guards=off, not confirmed
        code, text = self.run_program(right_code, CLAUDECODE="1")
        self.assertEqual((code, self.guards()), (0, GUARDS), text)
        self.assertIn("the guards stay", text)
        code, text = self.run_program(lambda _: "yes")
        self.assertEqual((code, self.guards()), (1, GUARDS), text)
        code, text = self.run_program(right_code)
        self.assertEqual((code, self.guards()), (0, set()), text)


if __name__ == "__main__":
    unittest.main()
