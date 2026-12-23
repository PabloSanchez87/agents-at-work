"""Tests of spawn-child.sh (--durable, plan limit, --check, --clean, reused names, the real
agent log, Claude Code profile) and issue.sh (plan limit). hc, gh and sleep are fakes, as in
test_scripts_a3.py: nothing is really launched.
"""
import json, os, shutil, subprocess, time, unittest

from test_scripts_a3 import Base, executable, read, write
from _home import home_env
from _platform import posix_only
from _marks import slow

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeHc(Base):
    """Fake hc: `get X` answers with hc/get-X.json (or fails if missing), `ls` with hc/ls.json."""

    def setUp(self):
        super().setUp()
        self.hc = os.path.join(self.tmp, "hc"); os.makedirs(self.hc)
        executable(os.path.join(self.bin, "hc"), f"""#!/bin/sh
printf 'hc' >> {self.log}; for a in "$@"; do printf ' [%s]' "$a" >> {self.log}; done; echo >> {self.log}
case "$1" in
  run) echo '{{"address":"w:7"}}' ;;
  get) [ -f "{self.hc}/get-$2.json" ] || exit 1; cat "{self.hc}/get-$2.json" ;;
  ls) cat "{self.hc}/ls.json" ;;
  rm) exit 0 ;;
  read) echo "screen" ;;
  wait) [ -f "{self.hc}/ls-after-wait.json" ] && cp "{self.hc}/ls-after-wait.json" "{self.hc}/ls.json"; exit 0 ;;
  *) exit 1 ;;
esac
""")

    def get(self, name, data):
        with open(os.path.join(self.hc, f"get-{name}.json"), "w") as f:
            json.dump(data, f)

    def plan(self, pct, reset=None, v=4):
        cc = os.path.join(self.home, ".cache", "my-herdr", "cc"); os.makedirs(cc, exist_ok=True)
        with open(os.path.join(cc, "t1.json"), "w") as f:
            json.dump({"v": v, "lim_5h_pct": pct, "lim_5h_reset": reset}, f)

    def hc_lines(self, sub):
        return [l for l in self.read_log().splitlines() if l.startswith(f"hc [{sub}]")]


@slow
class TestSpawnChildB2(FakeHc):
    def setUp(self):
        super().setUp()
        self.script = self.copy("spawn-child.sh")
        self.work = os.path.join(self.tmp, "work"); os.makedirs(self.work)
        self.brief = os.path.join(self.work, "brief.md")
        with open(self.brief, "w") as f:
            f.write("# Brief\nReport with hc send {{PARENT}} hello\n")

    def spawn(self, *extra, **env):
        return self.run_sh([self.script, "child", self.work, self.brief, *extra], cwd=self.tmp, **env)

    def test_not_durable_by_default_and_no_spawning_agents(self):
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.hc_lines("run")[0]
        self.assertNotIn("[--keep]", run); self.assertNotIn("[--outlive-parent]", run)
        self.assertIn("[--label] [my.owner=t1] [--] [claude]", run)
        self.assertIn("Do not spawn agents unless your brief says so.", run)
        self.assertIn("fric -t annoying", run)
        # Feedback not installed: its command is not named to the child, and the rest of the message stays.
        conf = os.path.join(self.home, ".config", "my-herdr")
        os.makedirs(conf, exist_ok=True)
        with open(os.path.join(conf, "modules"), "w", encoding="utf-8") as f:
            f.write("core=on\nfeedback=off\n")
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        now = self.hc_lines("run")[1]
        self.assertNotIn("fric", now)
        self.assertIn("when you finish or get stuck. Do not spawn agents unless your brief says so.", now)

    @posix_only("the fake hc is an sh script: Windows Python would run the real hc.exe")
    def test_brief_carries_identity(self):
        # scripts/my_name.py labels the child and its parent (session names).
        shutil.copy(os.path.join(REPO, "scripts", "my_name.py"), self.scripts)
        hooks = os.path.join(os.path.dirname(self.scripts), "claude", "hooks"); os.makedirs(hooks, exist_ok=True)
        shutil.copy(os.path.join(REPO, "claude", "hooks", "hc_common.py"), hooks)
        conf = os.path.join(self.home, ".config", "my-herdr"); os.makedirs(conf, exist_ok=True)
        with open(os.path.join(conf, "machine-name"), "w") as f:
            f.write("desktop\n")
        self.get("t1", {"address": "t1", "name": None, "labels": {"my.name": "conexion"}, "parent": None})
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Identity: you are desktop · child; your parent is desktop · conexion (t1). "
                      "Start every hc send with your name.", self.read_log())

    def fake_uname(self, system):
        executable(os.path.join(self.bin, "uname"), f"#!/bin/sh\necho {system}\n")

    def test_claude_profile(self):
        self.fake_uname("Linux")
        prof = self.profile()
        r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=prof)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"[env] [CLAUDE_CONFIG_DIR={prof}] [claude]", self.hc_lines("run")[0])
        # The brief goes whole in the message: the child reads nothing outside its folder (no permission dialogs).
        self.assertIn("[claude] [--permission-mode] [auto]", self.hc_lines("run")[0])
        self.assertNotIn("--add-dir", self.read_log())
        self.assertIn("=====\n# Brief\nReport with hc send t1 hello\n=====", self.read_log())
        r = self.spawn("--no-wait")
        self.assertNotIn("CLAUDE_CONFIG_DIR", self.hc_lines("run")[-1])

    @posix_only("on native Windows node_path.sh adds nothing (tested apart)")
    def test_claude_child_gets_nvm_node_when_the_path_has_none(self):
        # The core's PATH has no nvm node; the child's command appends the newest nvm bin folder.
        self.fake_uname("Linux")
        dirs = self.fake_nvm("v9.11.2", "v22.1.0", "v10.0.0")
        r = self.spawn("--no-wait", PATH=self.no_node_path())
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.hc_lines("run")[0]
        self.assertIn("[--] [sh] [-c] [", run)
        self.assertIn(f"] [sh] [{dirs['v22.1.0']}] [claude] [--permission-mode]", run)
        # $NVM_BIN wins, as in run.py's find_node(); with a profile, env comes after the wrapper.
        prof = self.profile()
        r = self.spawn("--no-wait", PATH=self.no_node_path(), NVM_BIN=dirs["v9.11.2"], MY_HERDR_CLAUDE_CONFIG=prof)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"] [sh] [{dirs['v9.11.2']}] [env] [CLAUDE_CONFIG_DIR={prof}] [claude]", self.hc_lines("run")[-1])
        # Only an absolute $NVM_BIN: a relative one is ignored (the newest nvm folder instead).
        rel = os.path.relpath(dirs["v9.11.2"], self.tmp)                 # it resolves from the script's cwd
        r = self.spawn("--no-wait", PATH=self.no_node_path(), NVM_BIN=rel)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"] [sh] [{dirs['v22.1.0']}] [claude]", self.hc_lines("run")[-1])

    @posix_only("on native Windows node_path.sh adds nothing (tested below)")
    def test_wrapper_even_when_the_caller_path_has_node(self):
        # A main session's interactive zsh has nvm's node on PATH, the core's has none: the wrapper still goes in
        # (it checks the core's PATH at run time).
        self.fake_uname("Linux")
        dirs = self.fake_nvm("v22.1.0")
        executable(os.path.join(self.bin, "node"), "#!/bin/sh\necho bin\n")
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"] [sh] [{dirs['v22.1.0']}] [claude]", self.hc_lines("run")[-1])

    def test_no_node_wrapper_without_nvm_or_on_native_windows(self):
        self.fake_uname("Linux")
        r = self.spawn("--no-wait", PATH=self.no_node_path())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[--] [claude]", self.hc_lines("run")[-1])
        self.fake_nvm("v22.1.0")
        self.fake_uname("MINGW64_NT-10.0-26300")
        r = self.spawn("--no-wait", PATH=self.no_node_path())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[--] [claude]", self.hc_lines("run")[-1])
        self.assertNotIn(".nvm", self.hc_lines("run")[-1])

    def long_brief(self, sections=60):
        """A brief of ~15 K characters whose last line carries a token."""
        body = "".join(f"## Section {i}\n" + f"Line {i} of the long brief, with some words to fill it up.\n" * 4
                       for i in range(1, sections + 1))
        with open(self.brief, "w", encoding="utf-8", newline="") as f:
            f.write("# Brief\nReport with hc send {{PARENT}} hello\n" + body + "Last line: TOKEN-286-END\n")

    def fake_send(self, started="true"):
        """hc send records its text in hc/sent-<pid>.txt and answers {"started": <started>}."""
        with open(os.path.join(self.bin, "hc"), encoding="utf-8") as f:
            src = f.read()
        src = src.replace("  rm) exit 0 ;;", "  send) for a; do last=$a; done; printf '%s' \"$last\" > \"" + self.hc
                          + "/sent-$$.txt\"; echo '{\"started\":" + started + "}' ;;\n  rm) exit 0 ;;")
        executable(os.path.join(self.bin, "hc"), src)

    def sent(self):
        texts = []
        for n in os.listdir(self.hc):
            if n.startswith("sent-"):
                with open(os.path.join(self.hc, n), encoding="utf-8", newline="") as f:
                    texts.append(f.read())
        return sorted(texts, key=lambda t: int(t.split("/", 1)[0].split()[-1]))

    def test_long_brief_goes_in_parts_never_whole_in_argv(self):
        # Interactive Claude Code on native Windows keeps only ~8 K characters of its initial message.
        self.long_brief(); self.fake_send()
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.hc_lines("run")[0]
        task = run.rsplit("] [", 1)[-1]
        self.assertLess(len(task), 7500)
        self.assertNotIn("TOKEN-286-END", self.read_log().split("hc [send]")[0])
        self.assertIn("comes in 3 parts", task)
        parts = self.sent()
        self.assertEqual(len(parts), 3)
        for k, p in enumerate(parts, 1):
            self.assertTrue(p.startswith(f"Part {k}/3 of your brief:\n\n=====\n"), p[:60])
            self.assertTrue(p.endswith("\n====="))
            self.assertLess(len(p), 7500)
        # Each part is cut at a line break, which the shell's $(cat …) drops at its end.
        whole = "\n".join(p.split("=====\n", 1)[1][:-len("\n=====")] for p in parts)
        resolved = os.path.join(self.home, ".cache", "my-herdr", "briefs", "brief.child.resolved.md")
        with open(resolved, encoding="utf-8", newline="") as f:
            self.assertEqual(whole, f.read().rstrip("\n"))
        self.assertIn("TOKEN-286-END", parts[-1])
        # The child answers its initial message first; every part but the last waits for its "ok".
        sends = self.hc_lines("send"); log = self.read_log()
        self.assertLess(log.index("hc [wait] [w:7]"), log.index("hc [send]"))
        self.assertEqual([("[--wait]" in s) for s in sends], [True, True, False])
        self.assertIn("brief sent in 3 parts", r.stdout)

    def test_long_brief_part_not_started_fails_loudly(self):
        self.long_brief(); self.fake_send("false")
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 2)
        self.assertIn("part 1/3 of the brief may not have reached child", r.stderr)
        self.assertEqual(len(self.sent()), 1)

    def test_claude_profile_on_native_windows_uses_full_env_path(self):
        # Git Bash: env.exe is in Git\usr\bin, outside the core's PATH; hc run gets its full Windows path.
        self.fake_uname("MINGW64_NT-10.0-26300")
        executable(os.path.join(self.bin, "cygpath"), "#!/bin/sh\nfor a; do last=$a; done\n[ \"$1\" = -w ] && printf '%s\\n' 'C:\\Git\\usr\\bin\\env.exe' || printf '%s\\n' \"$last\"\n")
        prof = self.profile()
        r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=prof)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"[C:\\Git\\usr\\bin\\env.exe] [CLAUDE_CONFIG_DIR={prof}] [claude]", self.hc_lines("run")[0])

    def test_unprotected_claude_profile_is_refused_unless_force(self):
        for prof in (self.profile(guarded=False), os.path.join(self.tmp, "no-such-profile")):
            r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=prof)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("is not protected by my-herdr's hooks and rules", r.stderr)
            self.assertIn("in a terminal", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])
        # A hook that only names the guard but whose script does not exist does not count.
        broken = self.profile(guarded=False)
        with open(os.path.join(broken, "settings.json"), "w") as f:
            json.dump({"hooks": {"PreToolUse": [{"hooks": [{"command": "python3 /gone/claude/hooks/secrets_guard.py"},
                                                           {"command": "python3 /gone/claude/hooks/publish_gate.py"}]}]}}, f)
        self.assertEqual(self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=broken).returncode, 2)
        r = self.spawn("--no-wait", "--force", MY_HERDR_CLAUDE_CONFIG=broken)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: the Claude profile", r.stderr)

    def test_a_profile_without_guards_once_the_person_turned_them_off(self):
        def hooks(folder, name):
            write(os.path.join(folder, "settings.json"), json.dumps({"hooks": {"Stop": [{"hooks": [
                {"type": "command", "command": f'python3 -I "/x/claude/hooks/{name}"'}]}]}}))
        prof, main = self.profile(guarded=False), os.path.join(self.home, ".claude")
        with open(self.preferences, "a", encoding="utf-8") as f:
            f.write("module.guards=off\n")
        hooks(prof, "herdr_context.py")
        hooks(main, "remote_gate.py")       # asked for, not confirmed: another profile still has one
        r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=prof)
        self.assertEqual((r.returncode, self.hc_lines("run")), (2, []), r.stderr)
        hooks(main, "herdr_context.py")
        r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=prof)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr.count("module.guards=off"), 1, r.stderr)
        self.assertEqual(len(self.hc_lines("run")), 1)

    def test_guards_count_only_if_their_matcher_covers_bash(self):
        for matcher in ("Edit|Write", "NoSuchTool"):
            self.assertEqual(self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=self.profile(matcher=matcher)).returncode, 2, matcher)
        for matcher in (None, "*", "Bash|Edit"):
            r = self.spawn("--no-wait", MY_HERDR_CLAUDE_CONFIG=self.profile(matcher=matcher))
            self.assertEqual(r.returncode, 0, (matcher, r.stderr))

    def test_durable(self):
        r = self.spawn("--no-wait", "--durable")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[--keep] [--outlive-parent]", self.hc_lines("run")[0])
        r = self.spawn("--dry-run", "--durable")
        self.assertIn("hc run --bg --json --keep --outlive-parent --name child", r.stdout)

    def test_plan_warns_at_70(self):
        self.plan(75)
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: the 5-hour limit of the work account is at 75 %", r.stderr)

    def test_plan_refuses_at_90_unless_force(self):
        self.plan(93.4)
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is at 93 %: not spawning", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])
        r = self.spawn("--no-wait", "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.hc_lines("run")), 1)

    def test_plan_reset_counts_as_zero(self):
        self.plan(99, reset=int(time.time()) - 60)
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("plan", r.stderr)

    def test_plan_ignores_other_snapshot_versions(self):
        self.plan(99, v=2)
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("plan", r.stderr)

    def test_plan_without_data_or_broken_does_not_get_in_the_way(self):
        cc = os.path.join(self.home, ".cache", "my-herdr", "cc"); os.makedirs(cc)
        with open(os.path.join(cc, "t1.json"), "w") as f:
            f.write("not json")
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_reuses_the_name_of_a_finished_child(self):
        self.get("child", {"state": "finished"})
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.read_log()
        self.assertIn("hc [rm] [child]", log)
        self.assertLess(log.index("hc [rm] [child]"), log.index("hc [run]"))

    def test_rejects_the_name_of_a_live_terminal(self):
        self.get("child", {"state": "live"})
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 2)
        self.assertIn("there is already a live terminal named 'child'", r.stderr)
        self.assertEqual(self.hc_lines("rm") + self.hc_lines("run"), [])

    def test_agent_log_live_but_without_agent_log_py_warns(self):
        self.get("agent-log", {"state": "live", "foreground": {"argv": ["zsh", "-l"]}})
        r = self.spawn("--no-wait")
        self.assertIn("warning: the agent log is not running", r.stderr)

    def test_real_agent_log_does_not_warn(self):
        self.get("agent-log", {"state": "live", "foreground": {"argv": ["python3", "-I", "/x/scripts/agent_log.py"]}})
        r = self.spawn("--no-wait")
        self.assertNotIn("agent log", r.stderr)

    def test_check_several_with_one_wait(self):
        self.get("a", {"state": "live", "status": {"app": "claude-code", "state": "working"}})
        self.get("b", {"state": "live", "status": {"app": "claude-code", "state": "blocked"}})
        r = self.run_sh([self.script, "--check", "a", "b", "c"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1)
        self.assertIn("✔ a still working after 20 s.", r.stdout)
        self.assertIn("✘ b is BLOCKED", r.stderr)
        self.assertIn("✘ c does not exist", r.stderr)
        self.get("b", {"state": "live", "status": {"state": "idle"}})
        r = self.run_sh([self.script, "--check", "a", "b"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_clean_removes_only_the_callers_finished_children(self):
        with open(os.path.join(self.hc, "ls.json"), "w") as f:
            json.dump({"terminals": [{"address": "t5", "name": "old", "state": "finished"},
                                     {"address": "t6", "name": "alive", "state": "live"}]}, f)
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hc [ls] [--all] [--json] [--label] [my.owner=t1]", self.read_log())
        self.assertEqual(self.hc_lines("rm"), ["hc [rm] [t5]"])
        self.assertIn("removed: old (t5)", r.stdout)


    def ls(self, terminals, after_wait=None):
        with open(os.path.join(self.hc, "ls.json"), "w") as f:
            json.dump({"terminals": terminals}, f)
        if after_wait is not None:
            with open(os.path.join(self.hc, "ls-after-wait.json"), "w") as f:
                json.dump({"terminals": after_wait}, f)

    def test_close_waits_for_a_child_ending_its_turn(self):
        self.ls([{"address": "t5", "name": "rev", "state": "live", "status": {"state": "working"}}],
                after_wait=[{"address": "t5", "name": "rev", "state": "live", "status": {"state": "done"}}])
        r = self.run_sh([self.script, "--close", "rev"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hc [wait] [t5] [--timeout] [60]", self.read_log())
        self.assertEqual(self.hc_lines("rm"), ["hc [rm] [t5]"])
        self.assertIn("closed: rev (t5)", r.stdout)

    def test_close_still_refuses_a_child_that_keeps_working(self):
        busy = [{"address": "t5", "name": "rev", "state": "live", "status": {"state": "working"}}]
        self.ls(busy, after_wait=busy)
        r = self.run_sh([self.script, "--close", "rev"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1)
        self.assertIn("rev is working; not closing it", r.stderr)
        self.assertEqual(self.hc_lines("rm"), [])

    def test_close_does_not_wait_for_a_blocked_child(self):
        self.ls([{"address": "t5", "name": "rev", "state": "live", "status": {"state": "blocked"}}])
        r = self.run_sh([self.script, "--close", "rev"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.hc_lines("wait"), [])
        self.assertIn("rev is blocked; not closing it", r.stderr)


@slow
class TestSpawnChildWorktreeSpace(FakeHc):
    """A Claude child whose folder is a git worktree shows as a herdr space, like my-issue."""

    def setUp(self):
        super().setUp()
        self.script = self.copy("spawn-child.sh")
        env = {**home_env(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
        g = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True, env=env, timeout=60,
                                      stdin=subprocess.DEVNULL)
        self.main = os.path.join(self.tmp, "project"); self.wt = os.path.join(self.tmp, "wt")
        g("init", "-q", "-b", "main", self.main)
        g("-C", self.main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        g("-C", self.main, "worktree", "add", "-q", "-b", "feature", self.wt)
        self.brief = os.path.join(self.tmp, "brief.md")
        with open(self.brief, "w") as f:
            f.write("# Brief\nReport with hc send {{PARENT}} hello\n")

    def window(self):
        executable(os.path.join(self.scripts, "herdr-window"), f"""#!/bin/sh
echo "window $*" >> {self.log}
case "$1" in status) exit 0 ;; do) [ "$2" = space.new ] && echo '{{"space":"sp1","tab":"tb1","terminal":"t9"}}' ;; esac
exit 0
""")

    def spawn(self, folder, *extra):
        return self.run_sh([self.script, "child", folder, self.brief, "--no-wait", *extra], cwd=self.tmp,
                           GIT_CONFIG_NOSYSTEM="1")

    def test_worktree_with_a_window_opens_a_space_named_after_the_child(self):
        self.window()
        r = self.spawn(self.wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("window do space.new --name child --folder", self.read_log())
        self.assertIn("--focus false", self.read_log())
        run = self.hc_lines("run")[0]
        self.assertIn("[--label] [my.owner=t1] [--label] [herdr.space=sp1] [--label] [herdr.tab=tb1] [--] [claude]", run)
        # The empty terminal the space comes with goes, after the child is in its tab.
        self.assertTrue(self.hc_lines("kill") and "[t9]" in self.hc_lines("kill")[0], self.read_log())
        self.assertIn("[t9]", self.hc_lines("rm")[-1])
        self.assertIn('space: a new one, "child"', r.stdout)

    def test_worktree_already_shown_gets_a_tab_in_that_space(self):
        self.window()
        with open(os.path.join(self.hc, "ls.json"), "w") as f:
            json.dump({"terminals": [{"address": "t5", "state": "live", "cwd": self.wt},
                                     {"address": "pc/t6", "state": "live", "cwd": self.wt}]}, f)
        self.get("t5", {"address": "t5", "labels": {"herdr.space": "spX", "herdr.tab": "tbX"}})
        r = self.spawn(self.wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("space.new", self.read_log())
        run = self.hc_lines("run")[0]
        self.assertIn("[--label] [herdr.space=spX] [--] [claude]", run)
        self.assertNotIn("herdr.tab", run)
        self.assertEqual(self.hc_lines("kill"), [])

    def test_main_checkout_or_no_window_runs_in_the_background(self):
        self.window()
        r = self.spawn(self.main)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("space.new", self.read_log())
        self.assertIn("[--label] [my.owner=t1] [--] [claude]", self.hc_lines("run")[0])
        # A worktree, but no herdr window (the base fake fails status).
        executable(os.path.join(self.scripts, "herdr-window"), f'#!/bin/sh\necho "window $*" >> {self.log}\nexit 1\n')
        r = self.spawn(self.wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("space.new", self.read_log())
        self.assertNotIn("herdr.space", self.hc_lines("run")[-1])


class TestIssueB2(FakeHc):
    def setUp(self):
        super().setUp()
        self.script = self.copy("issue.sh")
        executable(os.path.join(self.bin, "gh"), "#!/bin/sh\nexit 0\n")

    def test_plan_refuses_at_90_before_touching_anything(self):
        self.plan(95)
        repo = os.path.join(self.tmp, "project")
        subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True, timeout=60)
        r = self.run_sh([self.script, "7"], cwd=repo)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("is at 95 %: not launching agents (--force", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])

    def test_static_force_and_warning(self):
        t = read(self.script)
        self.assertIn("--force) force=1", t)
        self.assertIn("is at $pct %\"", t)


if __name__ == "__main__":
    unittest.main()
