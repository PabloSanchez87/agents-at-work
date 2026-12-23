"""Fail-closed deadline of the guard hooks and inputs that used to run past it.

Claude Code runs a tool call unchecked when a hook outlives its timeout (claude/settings.my-herdr.json), so each
guard (publish_gate, remote_gate, secrets_guard) runs its analysis in a child process under
claude/hooks/deadline.py: past the deadline the parent kills it and answers ask.
- Each guard's TIMEOUT is its timeout in settings, so the deadline lands before it.
- A stall inside one long `re` call (it holds the GIL, so no thread could answer) in a copy of each real script,
  run through its own __main__, gets exactly one complete ask line; an active grant does not lift it.
- The inputs that once took 12-50 s (eval tails, substitutions x folders, a long
  line of #, many pushes, a quoted 100 KB text, many heredocs on one line, long lines for the fallback regexes)
  answer in-process well under the deadline; past the work budget the answer is ask.
- Folders are never normalised before git reads them (a link followed by .. is another checkout)."""
import contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _home import home_env
from _platform import posix_only, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "claude", "hooks")
sys.path.insert(0, HOOKS)
import deadline, publish_gate, remote_gate, secrets_guard, zsh_words  # noqa: E402

GUARDS = ("publish_gate", "remote_gate", "secrets_guard")
BUDGET = 4   # seconds: the shortest deadline is 15 (20 - MARGIN); these once took 12-50 s


def bash(c, cwd):
    return {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": cwd}


def entry(mod, event):
    """(decision or None, reason, seconds) of a hook's main(), in process."""
    out = io.StringIO()
    t = time.perf_counter()
    with mock.patch("sys.stdin", io.StringIO(json.dumps(event))), mock.patch("sys.argv", ["hook"]), \
            contextlib.redirect_stdout(out):
        try:
            mod.main()
        except SystemExit:
            pass
    took = time.perf_counter() - t
    text = out.getvalue().strip()
    o = json.loads(text)["hookSpecificOutput"] if text else {}
    return o.get("permissionDecision"), o.get("permissionDecisionReason", ""), took


def clean_env(home):
    """home_env without any GIT_* override (GIT_CONFIG_GLOBAL, GIT_CONFIG_COUNT/KEY_n/VALUE_n, GIT_TEMPLATE_DIR, GIT_DIR…)."""
    env = {k: v for k, v in home_env(home).items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    return env


def git(cwd, *args):
    no_hooks = os.path.join(os.path.dirname(cwd), "no-hooks")   # a folder that does not exist: no commit hooks run
    subprocess.run(["git", "-c", "core.hooksPath=" + no_hooks, "-C", cwd, *args], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL, timeout=60)


def repo(path, branch):
    os.makedirs(path)
    git(path, "init", "-q", "--template=")
    git(path, "checkout", "-q", "-b", branch)
    git(path, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--no-verify", "--allow-empty", "-m", "x")


class Settings(unittest.TestCase):
    def test_each_guard_deadline_lands_before_its_settings_timeout(self):
        with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
            pre = json.load(f)["hooks"]["PreToolUse"]
        timeouts = {re.search(r"(\w+)\.py", h["command"]).group(1): h["timeout"]
                    for group in pre for h in group["hooks"]}
        for name in GUARDS:
            mod = sys.modules[name]
            self.assertEqual(mod.TIMEOUT, timeouts[name], name)
            self.assertGreaterEqual(mod.TIMEOUT - deadline.MARGIN, 15, name)   # native Windows took 9.2 s under load


class Supervisor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.env = clean_env(self.tmp)

    def run_hook(self, path, event):
        r = subprocess.run([sys.executable, "-I", path], input=json.dumps(event), capture_output=True, text=True,
                           encoding="utf-8", timeout=60, env=self.env, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout == "" or r.stdout.endswith("\n"), repr(r.stdout))   # one complete line or none
        lines = r.stdout.splitlines()
        self.assertLessEqual(len(lines), 1, r.stdout)
        return json.loads(lines[0])["hookSpecificOutput"] if lines else {}

    def copies(self, stall):
        """Copies of the real scripts with a 0.5 s deadline; with stall, main() first leaves a mark in HOME (it got to
        the analysis) and then runs an exponential regex (C code: the GIL stays held). There the deadline is 2 s: the
        guard has to start and leave the mark before it, also on a loaded computer (0.15 s on a quiet one)."""
        hooks = os.path.join(self.tmp, "hooks")
        shutil.copytree(HOOKS, hooks, ignore=shutil.ignore_patterns("__pycache__"))
        for name in GUARDS:
            path = os.path.join(hooks, name + ".py")
            with open(path, encoding="utf-8") as f:
                src = f.read()
            src = re.sub(r"(?m)^TIMEOUT = \d+", "TIMEOUT = %s" % (deadline.MARGIN + (2 if stall else 0.5)), src, count=1)
            if stall:
                src = src.replace("\ndef main():\n", "\ndef main():\n    open(os.path.join(os.path.expanduser('~'), "
                                  "%r), 'w').close(); import re; re.match(r'(a|aa)*c', 'a' * 64)\n" % (name + ".reached"), 1)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(src)
        return hooks

    def test_a_stall_in_one_re_call_answers_ask_through_each_real_main(self):
        hooks = self.copies(stall=True)
        state = os.path.join(self.tmp, ".local", "state", "my-herdr")   # an active grant: it must not lift the ask
        os.makedirs(state)
        with open(os.path.join(state, "publish-grant.json"), "w", encoding="utf-8") as f:
            json.dump({"from": time.time() - 60, "until": time.time() + 3600}, f)
        for name in GUARDS:
            o = self.run_hook(os.path.join(hooks, name + ".py"), bash("git push origin main; hc exec --on m ls", self.tmp))
            self.assertEqual(o.get("permissionDecision"), "ask", name)
            self.assertIn("took too long", o["permissionDecisionReason"], name)
            self.assertTrue(os.path.exists(os.path.join(self.tmp, name + ".reached")), name)   # not a launch failure

    def test_stdin_left_open_answers_ask_within_the_deadline(self):
        hooks = self.copies(stall=False)
        for name in GUARDS:
            out = os.path.join(self.tmp, name + ".out")
            with open(out, "w+b") as f:
                p = subprocess.Popen([sys.executable, "-I", os.path.join(hooks, name + ".py")], stdin=subprocess.PIPE,
                                     stdout=f, stderr=subprocess.DEVNULL, env=self.env, cwd=self.tmp)
                try:
                    self.assertEqual(p.wait(timeout=60), 0, name)   # stdin never closed: the event never ends
                finally:
                    p.stdin.close()
                    if p.poll() is None:
                        p.kill()
                        p.wait(timeout=60)
                f.seek(0)
                lines = f.read().decode("utf-8").splitlines()
            self.assertEqual(len(lines), 1, name)
            self.assertEqual(json.loads(lines[0])["hookSpecificOutput"]["permissionDecision"], "ask", name)

    def test_a_guard_that_answers_in_time_gives_its_own_answer(self):
        o = self.run_hook(os.path.join(HOOKS, "publish_gate.py"), bash("my-grant 2h", self.tmp))
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertEqual(self.run_hook(os.path.join(HOOKS, "secrets_guard.py"), bash("ls", self.tmp)), {})

    def test_a_child_answer_that_is_not_one_json_object_becomes_ask(self):
        ok = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}})
        for out in ("{", "[1]", "{}", '{"a": 1}', ok + "\n" + ok, "x",
                    json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "maybe"}}),
                    json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "permissionDecision": "allow"}})):
            self.assertIsNone(deadline.answer_of(out), out)
        self.assertEqual(deadline.answer_of(" \n"), ("", None, None))
        self.assertEqual(deadline.answer_of(ok + "\n"), (ok, "deny", None))


class SlowInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = mock.patch.dict(os.environ, dict(clean_env(self.tmp), SHELL="/bin/zsh"), clear=True)
        e.start()
        self.addCleanup(e.stop)
        h = mock.patch.object(remote_gate, "hc_json", return_value=None)   # no hc: no linked machines
        h.start()
        self.addCleanup(h.stop)
        self.work = os.path.join(self.tmp, "work")   # a repo on a work branch: a bare `git push` there passes
        repo(self.work, "work")

    def check(self, mod, c, want, cwd=None):
        decision, reason, took = entry(mod, bash(c, cwd or self.work))
        self.assertEqual(decision, want, c[:80])
        self.assertLess(took, BUDGET, c[:80])
        return reason

    def test_publish_gate(self):
        push = "git push origin HEAD:main"
        self.check(publish_gate, "eval " * 75 + push, "ask")                     # eval tails re-read to MAX_DEPTH
        self.check(publish_gate, "cd .; $(false && git push); " * 130, None)    # substitutions x folders
        self.check(publish_gate, "#" * 20000, None)                              # one long line of #
        # one git call per push in a folder (not a repo here: its branch is unknown, so each push asks)
        self.check(publish_gate, "true" + " || git push" * 7000, "ask", self.tmp)
        self.check(publish_gate, "git push origin main; eval eval eval eval : " + "git " * 20000, "ask")   # FALLBACK

    def test_publish_gate_work_budget_asks(self):
        reason = self.check(publish_gate, "eval " * 200 + "true", "ask")
        self.assertIn("too many nested parts", reason)

    def test_remote_gate(self):
        self.check(remote_gate, "eval " * 100 + "hc exec --on m ls", "ask")
        self.check(remote_gate, "cat <<'E'\nit's\n" + "hc send " * 1500 + "\nE\nhc exec --on m ls", "ask")
        self.check(remote_gate, "hc send t1 x" + " " * publish_gate.MAX_COMMAND, "deny")   # the size cap

    def test_remote_gate_keeps_a_deny_past_the_work_budget(self):
        # a wrong address (the host form of a connected machine) found first stays a deny
        machines = {"machines": [{"name": "laptop", "target": "laptop", "host": "lapt-x", "via": False,
                                  "state": "connected"}]}
        with mock.patch.object(remote_gate, "hc_json", side_effect=lambda *a: machines if a[0] == "machine" else None):
            self.check(remote_gate, "hc send lapt-x/t35 hi " + "eval " * 12000, "deny")

    def test_secrets_guard(self):
        self.check(secrets_guard, "echo '" + "; git commit -m x" * 6200 + "'", None)

    def test_zsh_words(self):
        self.check(zsh_words, "cat <<E " * 25000 + "\n" + "E\n" * 25000, None)


class Folders(unittest.TestCase):
    """A link followed by .. is read where git reads it (normpath turned these asks into passes)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = mock.patch.dict(os.environ, clean_env(self.tmp), clear=True)
        e.start()
        self.addCleanup(e.stop)
        self.a, b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        repo(self.a, "feature")
        repo(b, "main")
        os.makedirs(os.path.join(b, "sub"))
        os.makedirs(os.path.join(self.a, "sub"))

    @posix_only("symbolic links need extra rights on native Windows")
    def test_a_link_then_dotdot_reads_the_linked_checkout(self):
        os.symlink(os.path.join(self.tmp, "b", "sub"), os.path.join(self.a, "link"))
        for c in ("git -C link/.. push", 'cd link/..; echo "$(git push)"'):
            self.assertEqual(publish_gate.classify(c, self.a), "main", c)

    def test_a_missing_folder_then_dotdot_is_what_git_reads(self):
        # POSIX git -C missing/.. fails (branch unknown: ask), so a key that resolved .. would reuse the feature
        # branch; native Windows git resolves .. lexically: it is the feature checkout itself
        want = None if os.name == "nt" else "main"
        self.assertEqual(publish_gate.classify("git push; git -C missing/.. push", self.a), want)

    def test_folder_keys_follow_git_on_each_platform(self):
        a = self.a
        with mock.patch.object(publish_gate, "NT", False):
            self.assertNotEqual(publish_gate.folder_key(a + "/missing/.."), publish_gate.folder_key(a))
            self.assertNotEqual(publish_gate.folder_key(a + "/link/.."), publish_gate.folder_key(a))
        with mock.patch.object(publish_gate, "NT", True):
            self.assertEqual(publish_gate.folder_key(a + "/missing/.."), publish_gate.folder_key(a))
            self.assertEqual(publish_gate.folder_key("C:\\X\\Repo\\."), publish_gate.folder_key("c:/x/repo"))
            mark = publish_gate.UNKNOWN_DIR + "/x/.."
            self.assertEqual(publish_gate.folder_key(mark), mark)

    def test_one_git_call_per_folder_on_each_platform(self):
        # cd . x130 with substitutions: native Windows reads each spelling of the folder once (a git call is ~45 ms
        # there); POSIX reads each spelling, since there they may differ
        c = "cd .; $(false && git push); " * 130
        for nt, calls in ((True, 1), (False, 131)):
            seen = []
            with mock.patch.object(publish_gate, "NT", nt), \
                    mock.patch.object(publish_gate, "_git_branch", side_effect=lambda cwd: seen.append(cwd) or "work"):
                self.assertIsNone(publish_gate.classify(c, self.a), nt)
            self.assertEqual(len(seen), calls, nt)

    def test_the_unknown_folder_mark_survives_substitutions(self):
        for c in ("GIT_DIR=x hc run --cwd .. 'echo \"$(git push)\"'", "env -C /x hc exec --cwd .. 'echo \"$(git push)\"'"):
            self.assertEqual(publish_gate.classify(c, os.path.join(self.a, "sub")), "main", c)


if __name__ == "__main__":
    unittest.main()
