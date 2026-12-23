"""Tests of scripts/claude-settings.py: replace old my-herdr hooks, warn about broken ones, leave others alone."""
import contextlib, copy, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, types, unittest
from unittest import mock
import _home  # (the decision log and reports.csv off, also when this file runs alone)
from _marks import slow
from _platform import posix_only

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/")   # as the merge writes it
MERGE = os.path.join(REPO, "scripts", "claude-settings.py")
sys.path.insert(0, os.path.join(REPO, "scripts"))
import installed  # noqa: E402
import modules  # noqa: E402
import preferences  # noqa: E402


def load_program():
    """scripts/claude-settings.py as a module. In a home of its own: older versions wrote the settings when imported, so
    this test on an older checkout would write the person's."""
    spec = importlib.util.spec_from_file_location("claude_settings", MERGE)
    program = importlib.util.module_from_spec(spec)
    with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, _home.home_env(home), clear=True):
        spec.loader.exec_module(program)
    return program


cs = load_program()
ALL_ON = "".join(f"module.{m}=on\n" for m in preferences.MODULES) + "feedback.mode=local\n"


def install(home, *folders, prefs=ALL_ON, py="", run_guards=lambda commands: []):
    """The settings program in this process, with a home of its own and no guard started unless asked."""
    out, err = io.StringIO(), io.StringIO()
    env = {**_home.home_env(home), "MY_HERDR_PYTHON": py}
    env.pop("CLAUDECODE", None)
    path = os.path.join(home, ".config", "my-herdr", "preferences")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(prefs)
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(cs, "run_guards", run_guards), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cs.main(list(folders) or [home])
    return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

def cmd(py, path, name):
    return f'{py} -I "{path}/claude/hooks/{name}"'

def installed_cmd(py, name):
    """The command that is installed now: a guard that blocks when it fails says the way out after it (GuardFailure)."""
    return cmd(py, REPO, name) + (WAY_OUT if name in BLOCKING else "")

class Hooks(unittest.TestCase):
    def run_merge(self, home, py=""):
        return install(home, py=py)

    def load(self, home):
        with open(os.path.join(home, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def write(self, home, cur):
        with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(cur, f)

    def commands(self, cur, event):
        return [h["command"] for g in cur["hooks"][event] for h in g["hooks"]]

    def test_the_preview_names_the_commands_that_are_turned_off(self):
        with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
            rules = json.load(f)["permissions"]["deny"]
        with tempfile.TemporaryDirectory() as home:
            out = self.run_merge(home).stdout
            line = next(x for x in out.splitlines() if "turned off for agents" in x)
            names = [x.strip() for x in line.split(":", 1)[1].split(",")]
            self.assertEqual(self.run_merge(home).stdout.strip(), "")       # they are there: nothing to say
        self.assertIn("gh repo create", names)
        self.assertIn(f"{len(rules) - len(names)} of the deny rules: files", out)
        with open(os.path.join(REPO, "docs", "guide", "modules", "guards.md"), encoding="utf-8") as f:
            guide = f.read()
        for name in names:                                                  # and the guide says why
            self.assertIn("The PowerShell tool" if name == "PowerShell" else f"`{name}`", guide)

    def test_replaces_old_path_and_old_python_without_piling_up(self):
        with tempfile.TemporaryDirectory() as home:
            foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/bin/my-own-hook"}]}
            self.write(home, {"hooks": {
                "PreToolUse": [foreign, {"matcher": "Bash|Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Glob", "hooks": [
                    {"type": "command", "command": cmd("python3", "/old/my-herdr", "secrets_guard.py"), "timeout": 10}]}],
                "SessionStart": [{"hooks": [{"type": "command", "command": cmd('"C:/Py/python.exe"', "C:/old", "herdr_context.py")}]}]}})
            r = self.run_merge(home)
            self.assertEqual(r.returncode, 0, r.stderr)
            cur = self.load(home)
            guards = [c for c in self.commands(cur, "PreToolUse") if "secrets_guard.py" in c]
            self.assertEqual(guards, [installed_cmd("python3", "secrets_guard.py")])
            self.assertIn("/usr/bin/my-own-hook", self.commands(cur, "PreToolUse"))   # the foreign one, intact
            self.assertEqual(cur["hooks"]["PreToolUse"][0], foreign)                  # and in its place
            self.assertEqual([c for c in self.commands(cur, "SessionStart") if "herdr_context.py" in c],
                             [cmd("python3", REPO, "herdr_context.py")])
            self.assertEqual(self.run_merge(home).stdout.strip(), "")   # repeating neither writes nor warns

    def test_old_script_names_in_the_old_checkout_are_replaced(self):
        # Glossary §6: a hook that points to an old name, in any checkout (also ~/mi-herdr), becomes the new one.
        old_repo = os.path.expanduser("~/mi-herdr")
        old = {
            "SessionStart": [{"hooks": [{"type": "command", "command": cmd("python3", old_repo, "contexto_herdr.py"), "timeout": 15}]}],
            "PreToolUse": [
                {"matcher": "Bash|Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Glob", "hooks": [
                    {"type": "command", "command": cmd("python3", old_repo, "guardian_secretos.py"), "timeout": 10}]},
                {"matcher": "Bash", "hooks": [
                    {"type": "command", "command": cmd("python3", old_repo, "zsh_palabras.py"), "timeout": 5}]},
                {"matcher": "Bash|Write|Edit|MultiEdit|NotebookEdit", "hooks": [
                    {"type": "command", "command": cmd("python3", old_repo, "permiso_publicar.py"), "timeout": 10}]},
                # an old guard under another matcher, and an old gate with a Windows path, Python and backslashes
                {"matcher": "Bash", "hooks": [
                    {"type": "command", "command": cmd("python3", old_repo, "guardian_secretos.py"), "timeout": 10}]},
                {"matcher": "Bash|Write", "hooks": [{"type": "command", "timeout": 10,
                    "command": '"C:/Py/python.exe" -I "C:\\Users\\me\\mi-herdr\\claude\\hooks\\permiso_publicar.py"'}]}],
            "SessionEnd": [{"hooks": [{"type": "command",
                                       "command": f'python3 -I "{old_repo}/claude/statusline.py" fin', "timeout": 5}]}]}
        with tempfile.TemporaryDirectory() as home:
            self.write(home, {"hooks": old})
            r = self.run_merge(home)
            self.assertEqual(r.returncode, 0, r.stderr)
            cur = self.load(home)
            every = [c for ev in cur["hooks"] for c in self.commands(cur, ev)]
            for name in ("guardian_secretos.py", "permiso_publicar.py", "contexto_herdr.py", "zsh_palabras.py", " fin"):
                self.assertFalse(any(name in c for c in every), (name, every))
            for group in cur["hooks"]["PreToolUse"]:
                self.assertTrue(group["hooks"], group)   # emptied old groups are removed, not left behind
            pre = self.commands(cur, "PreToolUse")
            for name in ("secrets_guard.py", "publish_gate.py", "zsh_words.py", "remote_gate.py", "shared_checkout.py", "visible_agents.py"):
                self.assertEqual([c for c in pre if name in c], [installed_cmd("python3", name)], name)
            self.assertEqual(self.commands(cur, "SessionStart"),
                             [cmd("python3", REPO, "herdr_context.py"), cmd("python3", REPO, "peer_links.py")])
            self.assertEqual(self.commands(cur, "UserPromptSubmit"), [cmd("python3", REPO, "peer_links.py")])
            self.assertEqual(self.commands(cur, "SessionEnd"), [f'python3 -I "{REPO}/claude/statusline.py" end'])
            self.assertEqual(self.run_merge(home).stdout.strip(), "")

    def test_foreign_statusline_session_end_hook_stays(self):
        # A user's own claude/statusline.py (e.g. in dotfiles) is not ours: only our `end`/`fin` argument makes it ours.
        foreign = {"hooks": [{"type": "command", "command": 'python3 "/home/me/dotfiles/claude/statusline.py"'}]}
        foreign_arg = {"hooks": [{"type": "command", "command": 'python3 "/home/me/dotfiles/claude/statusline.py" --save'}]}
        with tempfile.TemporaryDirectory() as home:
            self.write(home, {"hooks": {"SessionEnd": [foreign, foreign_arg]}})
            r = self.run_merge(home)
            self.assertEqual(r.returncode, 0, r.stderr)
            cur = self.load(home)
            self.assertEqual(cur["hooks"]["SessionEnd"][:2], [foreign, foreign_arg])
            self.assertEqual(self.commands(cur, "SessionEnd")[2:], [f'python3 -I "{REPO}/claude/statusline.py" end'])
            self.assertEqual(self.run_merge(home).stdout.strip(), "")

    def test_windows_python_replaces_python3(self):
        with tempfile.TemporaryDirectory() as home:
            self.run_merge(home)   # install with python3
            self.run_merge(home, py="C:/Py/python.exe")
            cs = self.commands(self.load(home), "PreToolUse")
            # -X utf8: -I ignores PYTHONUTF8, and hook output with emoji would die on cp1252.
            self.assertEqual([c for c in cs if "secrets_guard.py" in c], [installed_cmd('"C:/Py/python.exe" -X utf8', "secrets_guard.py")])
            self.assertTrue(self.load(home)["statusLine"]["command"].startswith('"C:/Py/python.exe" -X utf8 -I '))
            # An older Windows install (the real Python without -X utf8) is updated in place, not duplicated.
            cur = self.load(home)
            for g in cur["hooks"]["PreToolUse"]:
                for h in g["hooks"]:
                    h["command"] = h["command"].replace(" -X utf8", "")
            self.write(home, cur)
            self.run_merge(home, py="C:/Py/python.exe")
            cs = self.commands(self.load(home), "PreToolUse")
            self.assertEqual([c for c in cs if "secrets_guard.py" in c], [installed_cmd('"C:/Py/python.exe" -X utf8', "secrets_guard.py")])
            self.assertEqual(self.run_merge(home, py="C:/Py/python.exe").stdout.strip(), "")

    def test_removes_old_duplicates(self):
        with tempfile.TemporaryDirectory() as home:
            self.write(home, {"hooks": {"SessionStart": [
                {"hooks": [{"type": "command", "command": cmd("python3", "/a", "herdr_context.py")}]},
                {"hooks": [{"type": "command", "command": cmd("python3", "/b", "contexto_herdr.py")}]}]}})
            self.run_merge(home)
            cs = self.commands(self.load(home), "SessionStart")
            self.assertEqual(cs, [cmd("python3", REPO, "herdr_context.py"), cmd("python3", REPO, "peer_links.py")])

    def test_warns_about_broken_hook_and_leaves_foreign_ones(self):
        with tempfile.TemporaryDirectory() as home:
            self.run_merge(home)
            cur = self.load(home)
            # hooks of ours that the script does not replace (another event) pointing to something missing,
            # under the new and the old name
            cur["hooks"].setdefault("Stop", []).append({"hooks": [
                {"type": "command", "command": cmd("python3", "/does/not/exist", "secrets_guard.py")},
                {"type": "command", "command": cmd("python3", "/old/missing", "guardian_secretos.py")}]})
            cur["hooks"]["PostToolUse"] = [{"hooks": [{"type": "command", "command": 'python3 "/other/claude/hooks/foreign.py"'}]}]
            self.write(home, cur)
            r = self.run_merge(home)
            self.assertIn("/does/not/exist/claude/hooks/secrets_guard.py", r.stdout)
            self.assertIn("/old/missing/claude/hooks/guardian_secretos.py", r.stdout)
            self.assertNotIn("foreign.py", r.stdout)   # what is not my-herdr's is not even looked at
            self.assertEqual(self.load(home)["hooks"]["PostToolUse"][0], cur["hooks"]["PostToolUse"][0])

    def test_retired_hooks_are_removed(self):
        # fric_auto.py is retired: its hook goes from settings that still have it, any path or Python.
        with tempfile.TemporaryDirectory() as home:
            mine = {"type": "command", "command": "/usr/bin/fric_auto_of_mine.sh"}
            self.write(home, {"hooks": {"PostToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": cmd("python3", "/old/my-herdr", "fric_auto.py"), "timeout": 10}]},
                {"matcher": "Bash", "hooks": [mine, {"type": "command", "command": cmd('"C:/Py/python.exe"', "C:/x", "fric_auto.py")}]}]}})
            r = self.run_merge(home)
            self.assertEqual(r.returncode, 0, r.stderr)
            cur = self.load(home)
            cmds = self.commands(cur, "PostToolUse")
            self.assertFalse([c for c in cmds if "fric_auto.py" in c], cmds)
            self.assertIn("/usr/bin/fric_auto_of_mine.sh", cmds)          # not ours: kept
            self.assertNotIn("hooks", cur.get("permissions", {}))         # remove.hooks is not a permission kind
            self.assertEqual(self.run_merge(home).stdout.strip(), "")    # repeating: nothing to do

    def test_retired_fric_auto_is_a_no_op_for_one_cycle(self):
        import subprocess as sp
        p = os.path.join(REPO, "claude", "hooks", "fric_auto.py")
        r = sp.run([sys.executable, "-I", p], input='{"tool_name": "Bash"}', capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_deny_rules_keep_old_names_and_add_new_ones(self):
        with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
            src = json.load(f)
        self.assertIn("_comment", src)
        self.assertIn("remove", src)
        self.assertNotIn("_comentario", src)
        self.assertNotIn("retirar", src)
        deny = src["permissions"]["deny"]
        for rule in ("PowerShell",      # no hook reads that tool
                     "Bash(fric --push*)", "Bash(fric --review*)",
                     "Read(~/.config/herdr-app/" + "archivos" + "-drafts/**)",
                     "Read(~/.config/herdr-app/my-files-drafts/**)"):
            self.assertIn(rule, deny)
        with tempfile.TemporaryDirectory() as home:
            self.run_merge(home)
            installed = self.load(home)["permissions"]["deny"]
            for rule in deny:
                self.assertIn(rule, installed)

    def test_a_deny_rule_that_goes_is_written_down(self):
        """my-unlink --force only takes out the ones that a version has had: "retired" has the ones that this one does not."""
        name = "claude/settings.my-herdr.json"

        def git(*args, **how):
            return subprocess.run(["git", "-C", REPO, *args], capture_output=True, timeout=60, **how).stdout
        with open(os.path.join(REPO, *name.split("/")), encoding="utf-8") as f:
            src = json.load(f)
        had, now, data = set(), src["permissions"]["deny"], git("log", "--format=%H:" + name, "--", name)
        if not data:
            self.skipTest("no git history of the settings here")
        out = git("cat-file", "--batch", input=data)
        while out:
            head, _, out = out.partition(b"\n")
            if not head.endswith(b" missing"):      # the commit that took the file away
                size = int(head.split()[-1])
                had.update(json.loads(out[:size])["permissions"].get("deny", []))
                out = out[size + 1:]
        self.assertLessEqual(had - {*now}, {*src["retired"]["deny"]})
        self.assertFalse({*now} & {*src["retired"]["deny"]})

    def test_plain_settings_are_the_persons(self):
        with tempfile.TemporaryDirectory() as home:
            self.run_merge(home)
            self.assertEqual(set(self.load(home)), {"permissions", "hooks", "statusLine"})
        for mine in (True, False):      # one an older version of ours wrote, or the person: it stays
            with tempfile.TemporaryDirectory() as home:
                self.write(home, {"autoContinueAtUsageLimit": mine, "model": "x"})
                self.run_merge(home)
                cur = self.load(home)
                self.assertIs(cur["autoContinueAtUsageLimit"], mine)
                self.assertEqual(cur["model"], "x")
                self.assertNotIn("updated", self.run_merge(home).stdout)   # nothing missing: no write


class ProfileCase(unittest.TestCase):
    """A home with one profile of the person's own (a) and a new one (b)."""
    MINE = {"model": "x", "permissions": {"deny": ["Read(~/mine/**)"], "allow": ["Bash(ls*)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/bin/mine"}]}],
                      "Stop": [{"hooks": [{"type": "command", "command": 'python3 "/me/claude/hooks/of_mine.py"'}]}]},
            "statusLine": {"type": "command", "command": "my-line"}}

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.a, self.b = (os.path.join(self.home, x) for x in (".claude", ".claude-two"))
        self.write(self.a, self.MINE)

    def write(self, folder, settings):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as f:
            f.write(settings if isinstance(settings, str) else json.dumps(settings))

    def text(self, folder):
        try:
            with open(os.path.join(folder, "settings.json"), encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def scripts(self, folder):
        return modules.scripts_in(json.loads(self.text(folder)))

    def installed(self):
        with open(os.path.join(self.home, ".config", "my-herdr", "modules"), encoding="utf-8") as f:
            return dict(x.strip().split("=") for x in f)


class Profiles(ProfileCase):
    """Several profiles in one call, and modules that are off."""
    def test_both_profiles_and_what_is_installed(self):
        r = install(self.home, self.a, self.b, self.a)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(self.scripts(self.a) - {"of_mine.py"}, self.scripts(self.b))
        self.assertEqual(r.stdout.count("updated:"), 2)
        self.assertEqual(set(self.installed().values()), {"on"})

    def test_a_module_that_is_off_loses_its_hooks_and_nothing_else(self):
        install(self.home, self.a)
        before = json.loads(self.text(self.a))
        r = install(self.home, self.a, prefs=ALL_ON.replace("module.parallel=on", "module.parallel=off"))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        after = json.loads(self.text(self.a))
        self.assertEqual(self.installed()["parallel"], "off")
        before["hooks"]["PreToolUse"] = [g for g in before["hooks"]["PreToolUse"] if "visible_agents" not in str(g)]
        self.assertEqual(after, before)

    def test_a_missing_choice_removes_nothing(self):
        install(self.home, self.a)
        before = self.text(self.a)
        with mock.patch.object(preferences, "from_before", return_value=False):     # machines, feedback: off by default
            r = install(self.home, self.a, self.b, prefs="")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(self.text(self.a), before)
        self.assertEqual(self.scripts(self.a) - self.scripts(self.b), {"of_mine.py", "peer_links.py", "permission_denied.py"})
        self.assertEqual(self.installed()["machines"], "off")

    def test_what_cannot_be_read_changes_nothing(self):
        def broken(*_):
            raise ValueError("git cannot read it")
        cases = (("module.guards=maybe\n", None, "module.guards"), ("module.guards\n", None, "expected name=value"),
                 ("", "from_before", "git cannot read it"), (ALL_ON, "problems", "manifest"))
        for prefs, fails, why in cases:
            target = {"from_before": mock.patch.object(preferences, "from_before", broken),
                      "problems": mock.patch.object(modules, "problems", return_value=["hook new_guard.py: no line in the manifest"])}
            with target.get(fails) or contextlib.nullcontext():
                r = install(self.home, self.a, self.b, prefs=prefs)
            self.assertEqual(r.returncode, 1, why)
            self.assertIn(why, r.stderr)
            self.assertEqual(json.loads(self.text(self.a)), self.MINE)
            self.assertIsNone(self.text(self.b))
            self.assertFalse(os.path.exists(os.path.join(self.home, ".config", "my-herdr", "modules")))

    def test_a_worktree_never_writes_a_real_home(self):
        # The home of this test is temporary: say that it is not, as for a person's.
        with mock.patch.object(modules, "worktree_refusal", return_value="a git worktree") as refusal:
            r = install(self.home, self.a, self.b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("a git worktree", r.stderr)
        self.assertEqual((json.loads(self.text(self.a)), self.text(self.b)), (self.MINE, None))
        self.assertEqual([os.path.normpath(p) for p in refusal.call_args.args[0]],
                         [self.a, self.b, os.path.join(self.home, ".config", "my-herdr")])

    def test_one_broken_profile_stops_all(self):
        for text in ("{ not json", "[]", '{"hooks": {"PreToolUse": 3}}'):
            self.write(self.b, text)
            r = install(self.home, self.a, self.b)
            self.assertEqual(r.returncode, 1, text)
            self.assertIn(self.b, r.stderr)
            self.assertEqual((json.loads(self.text(self.a)), self.text(self.b)), (self.MINE, text))

    def test_the_second_profile_cannot_be_written(self):
        before = self.text(self.a)
        os.makedirs(os.path.join(self.b, "settings.json.my-herdr-tmp"))      # in the way of the new file
        r = install(self.home, self.a, self.b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("as they were", r.stderr)
        self.assertEqual((self.text(self.a), self.text(self.b)), (before, None))

    def test_a_profile_that_was_not_changed_is_not_reported_as_broken(self):
        # The second one exists and cannot be replaced (open in another program on Windows, a read-only folder).
        self.write(self.b, {"model": "y"})
        before, real = (self.text(self.a), self.text(self.b)), os.replace

        def in_use(src, dst):
            if os.path.dirname(os.path.realpath(dst)) == os.path.realpath(self.b):
                raise PermissionError("in use")
            real(src, dst)
        with mock.patch.object(os, "replace", in_use):
            r = install(self.home, self.a, self.b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("as they were", r.stderr)
        self.assertNotIn("could not restore", r.stderr)
        self.assertEqual((self.text(self.a), self.text(self.b)), before)
        self.assertEqual([n for f in (self.a, self.b) for n in os.listdir(f) if n.endswith("tmp")], [])

    def test_a_restore_that_fails_does_not_say_that_nothing_changed(self):
        self.write(self.b, {"model": "y"})
        real, calls = os.replace, []

        def in_use(src, dst):
            if os.path.basename(dst) == "settings.json":    # of any profile: other files are written too
                calls.append(dst)
            if len(calls) > 1:      # the first profile is written; the second one, and putting the first back, fail
                raise PermissionError("in use")
            real(src, dst)
        with mock.patch.object(os, "replace", in_use):
            r = install(self.home, self.a, self.b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not restore " + os.path.join(self.a, "settings.json"), r.stderr)
        self.assertIn("in use", r.stderr)
        self.assertNotIn("nothing was changed", r.stderr)
        self.assertNotIn("as they were", r.stderr)

    def test_the_guards_are_tried_before_anything_is_written(self):
        # Killed while it tries them (up to minutes with a Python that hangs), it must not leave a broken command behind.
        before, tried, answer = self.text(self.a), [], ["publish_gate.py: exit 2"]

        def silent(commands):
            tried.extend(commands)
            self.assertEqual((self.text(self.a), self.text(self.b)), (before, None))
            self.assertFalse(os.path.exists(os.path.join(self.a, "settings.json.bak")))
            return answer
        r = install(self.home, self.a, self.b, run_guards=silent)
        self.assertEqual(r.returncode, 1)
        self.assertIn("publish_gate.py: exit 2", r.stderr)
        self.assertEqual((self.text(self.a), self.text(self.b)), (before, None))
        self.assertEqual({name for name, _ in tried}, modules.hook_names(modules.load(), "guards"))
        # What was tried is what is written.
        answer.clear()
        self.assertEqual(install(self.home, self.a, self.b, run_guards=silent).returncode, 0)
        for folder in (self.a, self.b):
            written = {h["command"] for _, _, h in cs.hooks_of(json.loads(self.text(folder)))}
            self.assertLessEqual({command for _, command in tried}, written)

    def test_settings_changed_while_the_guards_are_tried_are_not_lost(self):
        def slow(_):
            self.write(self.a, {**self.MINE, "model": "chosen meanwhile"})
            return []
        self.assertEqual(install(self.home, self.a, run_guards=slow).returncode, 0)
        self.assertEqual(json.loads(self.text(self.a))["model"], "chosen meanwhile")

    def test_a_read_that_fails_never_deletes_the_settings(self):
        # Another program holds the file for a moment, or Ctrl+C, just when the original is kept to put it back.
        before = self.text(self.a)
        for error in (PermissionError("in use"), KeyboardInterrupt()):
            def flaky(path, mode="r", *args, **kwargs):
                if mode == "rb" and os.path.basename(path) == "settings.json":
                    raise error
                return open(path, mode, *args, **kwargs)
            with self.subTest(repr(error)), mock.patch.object(cs, "open", flaky, create=True):
                try:
                    self.assertEqual(install(self.home, self.a).returncode, 1)
                except KeyboardInterrupt:
                    pass
                self.assertEqual(self.text(self.a), before)

    def test_two_profiles_with_one_settings_file(self):
        before = self.text(self.a)
        os.makedirs(self.b)
        try:
            os.symlink(os.path.join(self.a, "settings.json"), os.path.join(self.b, "settings.json"))
        except OSError:
            self.skipTest("this Windows user cannot make symbolic links")
        with mock.patch.object(modules, "write_installed", side_effect=OSError("disk full")):   # after both are written
            r = install(self.home, self.a, self.b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("as they were", r.stderr)
        self.assertEqual((self.text(self.a), self.text(self.b)), (before, before))
        self.assertEqual(install(self.home, self.a, self.b).returncode, 0)
        with open(os.path.join(self.a, "settings.json.bak"), encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertTrue(os.path.islink(os.path.join(self.b, "settings.json")))

    def test_a_stale_guard_in_another_event_does_not_stop_it(self):
        stale = {"type": "command", "command": cmd("python3", "/gone", "secrets_guard.py")}
        self.write(self.a, {"hooks": {"Stop": [{"hooks": [stale]}]}})
        r = install(self.home, self.a, run_guards=lambda commands: [c for _, c in commands if "/gone/" in c])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/gone/claude/hooks/secrets_guard.py, which does not exist", r.stdout)
        self.assertLessEqual(modules.hook_names(modules.load(), "guards"), self.scripts(self.a))

    def test_settings_behind_a_link_stay_a_link(self):
        real, link = os.path.join(self.home, "dotfiles.json"), os.path.join(self.a, "settings.json")
        os.replace(link, real)
        try:
            os.symlink(real, link)
        except OSError:
            self.skipTest("this Windows user cannot make symbolic links")
        self.assertEqual(install(self.home, self.a).returncode, 0)
        self.assertTrue(os.path.islink(link))
        self.assertIn("publish_gate.py", self.scripts(self.a))


class Checks(ProfileCase):
    """The checks do not trust plan(): each one stops a plan with that mistake, before anything is written."""
    def broken_plan(self, spoil):
        real = cs.plan

        def plan(*args):
            new, changes = real(*args)
            spoil(new)
            return new, changes
        return mock.patch.object(cs, "plan", plan)

    def refused(self, spoil, why, prefs=ALL_ON, folder=None):
        folder = folder or self.b
        before = self.text(folder)
        with self.broken_plan(spoil):
            r = install(self.home, folder, prefs=prefs)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(why, r.stderr)
        self.assertEqual(self.text(folder), before)

    @staticmethod
    def without(script):
        def spoil(new):
            for groups in new["hooks"].values():
                groups[:] = [g for g in groups if script not in str(g)]
        return spoil

    def test_3_a_guard_left_out_of_a_new_profile(self):
        self.refused(self.without("remote_gate.py"), "remote_gate.py is missing")

    def test_3_a_guard_under_another_matcher(self):
        def spoil(new):
            for g in new["hooks"]["PreToolUse"]:
                if "secrets_guard.py" in str(g):
                    g["matcher"] = "Read"
        self.refused(spoil, "secrets_guard.py is missing")

    def test_3_a_deny_rule_ours_or_the_persons(self):
        install(self.home, self.a)
        for rule in ("Read(**/.env)", "Read(~/mine/**)"):
            self.refused(lambda new: new["permissions"]["deny"].remove(rule), rule, folder=self.a)

    def test_4_what_goes_is_ours_and_off(self):
        install(self.home, self.a)
        self.refused(self.without("peer_links.py"), "peer_links.py", folder=self.a)
        self.refused(self.without("of_mine.py"), "of_mine.py", folder=self.a)
        self.refused(self.without("/usr/bin/mine"), "/usr/bin/mine", folder=self.a)
        self.refused(lambda new: new.pop("model"), "model", folder=self.a)
        self.refused(lambda new: new.pop("statusLine"), "statusLine", folder=self.a)
        self.refused(lambda new: new["permissions"].pop("allow"), "allow", folder=self.a)

    def test_plan_does_not_touch_what_it_gets(self):
        rows = modules.load()
        states = {m: "on" for m in modules.NAMES}
        given = copy.deepcopy(self.MINE)
        cs.plan(given, cs.ours(), rows, states)
        self.assertEqual(given, self.MINE)


BLOCKING = {"secrets_guard.py", "publish_gate.py", "remote_gate.py"}   # shared_checkout.py lets through what it doubts
WAY_OUT = (' || { echo "my-herdr: a guard could not start, so this call is blocked. An agent cannot fix it, a person can: '
           'see docs/guard-limits.md in the my-herdr repo." >&2; exit 2; }')


class GuardFailure(ProfileCase):
    """A guard that cannot start blocks the call: the field of Claude Code, and a text that says the way out."""
    PUSH = {"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}}
    WAY_OUT = "docs/guard-limits.md"

    def hooks(self, settings):
        return [(modules.command_script(h), h) for _, _, h in modules.hooks_of(settings)]

    def test_only_the_three_guards_block(self):
        found = self.hooks(cs.ours())
        self.assertEqual({n for n, h in found if h.get("onFailure") == "block"}, BLOCKING)
        self.assertEqual({n for n, h in found if "onFailure" in h}, BLOCKING)
        self.assertEqual({n for n, h in found if "||" in h["command"]}, BLOCKING)
        for n, h in found:
            if n in BLOCKING:
                self.assertIn(self.WAY_OUT, h["command"])
                # the installer shows the last 300 characters of what a guard says: the real error has to fit
                self.assertLess(len(h["command"].split('echo "')[1]), 200)

    def test_an_older_install_gets_it_once(self):
        """The guards of before, without the field nor the text, become the new ones: one of each, and it is found by
        its script when installing, in the record and when uninstalling."""
        old = json.loads(json.dumps(cs.ours()["hooks"]))
        for _, h in self.hooks({"hooks": old}):
            h.pop("onFailure", None)
            h["command"] = h["command"].split(" ||")[0]
        self.write(self.a, {"hooks": old})
        self.assertEqual(install(self.home, self.a).returncode, 0)
        text = self.text(self.a)
        found = [(n, h) for n, h in self.hooks(json.loads(text)) if n in BLOCKING]
        self.assertEqual(sorted(n for n, _ in found), sorted(BLOCKING))
        for n, h in found:
            self.assertEqual((h.get("onFailure"), self.WAY_OUT in h["command"]), ("block", True), n)
        self.assertEqual(install(self.home, self.a).returncode, 0)
        self.assertEqual(self.text(self.a), text)
        with open(os.path.join(self.home, ".config", "my-herdr", "installed.json"), encoding="utf-8") as f:
            units = [u for u in json.load(f)["units"] if u.get("script") in BLOCKING]
        self.assertEqual(sorted(u["script"] for u in units), sorted(BLOCKING))
        for u in units:
            now = installed.current(u, json.loads(text))
            self.assertIn(self.WAY_OUT, now)
            self.assertEqual(installed.fate(u, now, REPO, cs.ours(), [self.a], confirmed=True), "remove")
        off = ALL_ON.replace("module.guards=on", "module.guards=off").replace("module.machines=on", "module.machines=off")
        with mock.patch.object(cs, "without_guards", lambda *a: True):      # as if a person had typed the code
            r = install(self.home, self.a, prefs=off)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(BLOCKING & self.scripts(self.a))

    def run_hook(self, command, data):
        return subprocess.run(command, input=data, capture_output=True, timeout=120, cwd=self.home,
                              env={**_home.home_env(self.home), "MY_HERDR_NO_DECISION_LOG": "1"})

    @slow
    def test_a_broken_guard_ends_blocked_and_says_the_way_out(self):
        """Without what it imports, a guard ends with a code that Claude Code takes for a failure (not 0 nor 2) and
        decides nothing. The whole command of the settings ends with 2, which blocks in any version."""
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no sh to run the command as Claude Code does")
        py = sys.executable.replace("\\", "/")
        with mock.patch.dict(os.environ, {"MY_HERDR_PYTHON": py}):
            commands = {n: h["command"] for n, h in self.hooks(cs.ours()) if n in BLOCKING}
        self.assertEqual(set(commands), BLOCKING)
        alone = os.path.join(self.home, "alone").replace("\\", "/")
        os.makedirs(alone + "/claude/hooks")
        data = json.dumps(self.PUSH).encode()
        for name, command in commands.items():
            shutil.copy(os.path.join(REPO, "claude", "hooks", name), alone + "/claude/hooks")
            r = self.run_hook([py, "-I", f"{alone}/claude/hooks/{name}"], data)
            self.assertNotIn(r.returncode, (0, 2), name)
            self.assertNotIn(b"permissionDecision", r.stdout, name)
            for broken in (command.replace(REPO, alone), command.replace(py, "/no/such/python")):
                r = self.run_hook([sh, "-c", broken], data)
                self.assertEqual((r.returncode, r.stdout), (2, b""), name)
                self.assertIn(self.WAY_OUT, r.stderr.decode("utf-8", "replace"), name)
            r = self.run_hook([sh, "-c", command], data)      # whole, it does not say it
            self.assertEqual((r.returncode, r.stderr), (0, b""), name)

    @slow
    def test_no_guard_ends_with_2_on_purpose(self):
        """Or its command would show the way out of a broken guard for a call that it only stopped."""
        calls = [cs.calls(self.home)[n] for n in sorted(BLOCKING)] + [self.PUSH, {"tool_name": "Bash", "tool_input": {"command": "ls"}}]
        for data in [json.dumps(c).encode() for c in calls] + [b"", b"{", b"[1]", b"\xff\x00", b'{"tool_input": 5}']:
            for name in sorted(BLOCKING):
                r = self.run_hook([sys.executable, "-I", os.path.join(REPO, "claude", "hooks", name)], data)
                self.assertEqual(r.returncode, 0, (name, data[:80], r.stderr[-200:]))


@slow
class RunGuards(unittest.TestCase):
    """Check 5 for real: the guards, by the command written in the settings."""
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.py = sys.executable.replace("\\", "/")

    def run_program(self, py, *folders):
        env = _home.home_env(self.home)
        for name in ("MY_HERDR_NO_DECISION_LOG", "CLAUDECODE"):     # as in real use: it must not need them
            env.pop(name, None)
        return subprocess.run([sys.executable, "-I", MERGE, *folders], env={**env, "MY_HERDR_PYTHON": py}, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL)

    def test_the_real_program(self):
        two = os.path.join(self.home, "a profile")
        r = self.run_program(self.py, os.path.join(self.home, ".claude"), two)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        with open(os.path.join(two, "settings.json"), encoding="utf-8") as f:
            self.assertLessEqual(modules.hook_names(modules.load(), "guards"), modules.scripts_in(json.load(f)))
        # Nothing in the decision log: the made-up calls had a home of their own.
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_a_python_that_is_not_there(self):
        r = self.run_program("/no/such/python", os.path.join(self.home, ".claude"))
        self.assertEqual(r.returncode, 1)
        for name in modules.hook_names(modules.load(), "guards"):
            self.assertIn(name, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "settings.json")))

    def test_its_folder_never_stops_the_install(self):
        class Python39(tempfile.TemporaryDirectory):
            def __init__(self, suffix=None, prefix=None, dir=None):     # ignore_cleanup_errors came with 3.10
                super().__init__(suffix, prefix, dir)
        held = []

        def holding(name, command, calls, repo, env, fake_hc):
            held.append(open(os.path.join(repo, "held"), "w"))      # Windows cannot delete the folder meanwhile
            return ""
        try:
            with mock.patch.object(tempfile, "TemporaryDirectory", Python39), mock.patch.object(cs, "_run_guard", holding):
                self.assertEqual(cs.run_guards({("publish_gate.py", "x")}), [])
        finally:
            for f in held:
                f.close()
                shutil.rmtree(os.path.dirname(os.path.dirname(f.name)), ignore_errors=True)

    def guard(self, name, py="python3"):
        return {(name, f'{py} -I "{REPO}/claude/hooks/{name}"')}

    @posix_only("a fake hc that cannot be run; Windows never has one")
    def test_a_temporary_folder_where_nothing_can_be_run(self):
        # /tmp mounted noexec, on a hardened server: that the guard runs is all that can be checked.
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}), mock.patch.object(cs.os, "chmod"):
            self.assertEqual(cs.run_guards(self.guard("shared_checkout.py", self.py)), [])

    @posix_only("a python3 that is a shim of asdf or mise")
    def test_the_python_of_a_version_manager(self):
        # The shim looks for the chosen version in the home folder, and the guards run in another one.
        shims, config = os.path.join(self.home, "shims"), os.path.join(self.home, ".config", "mise")
        os.makedirs(shims)
        os.makedirs(config)
        shim = os.path.join(shims, "python3")
        env = {**_home.home_env(self.home), "PATH": shims + os.pathsep + os.environ["PATH"]}
        for chosen, where in ((os.path.join(self.home, ".tool-versions"), "$HOME/.tool-versions"),
                              (os.path.join(config, "config.toml"), "${MISE_CONFIG_DIR:-$HOME/.config/mise}/config.toml")):
            with open(shim, "w", encoding="utf-8") as f:
                f.write(f'#!/bin/sh\n[ -f "{where}" ] || {{ echo "no version is set for python3" >&2; exit 126; }}\nexec "{self.py}" "$@"\n')
            os.chmod(shim, 0o755)
            with self.subTest(where), mock.patch.dict(os.environ, env, clear=True):
                got = cs.run_guards(self.guard("secrets_guard.py"))
                self.assertEqual(len(got), 1)
                for part in ("no version is set", f'python3 -I "{REPO}/claude/hooks/secrets_guard.py"', "MY_HERDR_PYTHON"):
                    self.assertIn(part, got[0])     # what failed, the command and the way out
                with open(chosen, "w", encoding="utf-8") as f:
                    f.write("python 3\n")
                self.assertEqual(cs.run_guards(self.guard("secrets_guard.py")), [])
                os.remove(chosen)

    def test_every_guard_has_a_made_up_call(self):
        self.assertEqual(set(cs.calls("/x")), modules.hook_names(modules.load(), "guards"))

    def test_a_guard_that_lets_it_through(self):
        quiet = os.path.join(self.home, "quiet.py")
        with open(quiet, "w", encoding="utf-8") as f:
            f.write("import sys; sys.stdin.read()")
        got = cs.run_guards({("publish_gate.py", f'"{self.py}" -I "{quiet}"'.replace("\\", "/"))})
        self.assertEqual(len(got), 1)
        self.assertIn("publish_gate.py", got[0])


if __name__ == "__main__":
    unittest.main()
