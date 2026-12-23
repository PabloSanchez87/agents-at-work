"""Tests of spawn-child.sh --agent=codex: a Codex child in a clean clone, behind the probe and the folder
dialog. hc, the probe (MY_HERDR_AGENT_PROBE) and sleep are fakes, git is real: nothing is launched and
the real Codex is never run. Without --agent everything stays as before (the other spawn tests).
"""
import json, os, shlex, shutil, subprocess, sys, unittest
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)
from _platform import path_eq, path_in, ENV_ARGV, SH, posix_only

# On a real native Windows spawn-child asks Codex for its MXC sandbox (see test_native_windows_branch).
MXC = '[-c] [windows.sandbox="mxc"] ' if os.name == "nt" else ""

from test_scripts_a3 import Base, executable, read, write
from _marks import slow

FAKE_PROBE = '''import json, os, sys
with open({log!r}, "a") as f:
    f.write("probe" + "".join(" [%s]" % a for a in sys.argv[1:]) + "\\n")
mode = os.environ.get("FAKE_PROBE", "ok")
if mode == "crash":
    sys.exit(1)
binary = None if mode == "nobinary" else "/opt/codex/bin/codex"
# The argv the probe checked: npm's codex.cmd on Windows is replaced by node and codex.js (FAKE_PROBE=node).
command = (None if mode == "nobinary" else "/opt/codex/bin/codex" if mode == "notalist"
           else ["/opt/node js/node", "/opt/codex/bin/codex.js"] if mode == "node" else [binary])
if mode == "unavailable":
    print(json.dumps({{"agent": "codex", "version": "0.174.0", "profile_file": None, "quota": "unknown",
                      "why": "sandbox self-check failed: write (it was not refused)"}}))
    sys.exit(3)
print(json.dumps({{"agent": "codex", "version": "0.174.0", "binary": binary, "command": command,
                  "profile_file": "/x/my-herdr.config.toml", "quota": "ok", "why": "5h 10 % · 7d 2 %"}}))
'''

RESTRICTED = """  Folder access
  /home/u/.cache/my-herdr/agents/child

  Config, hooks, and exec policies from untrusted folders stay disabled. Opening will not change saved trust.

› 1. Open restricted
  2. Back to Agent Command Center

  enter continue · esc back · ^c quit
"""
TRUST = """  Folder access

  Trust this folder? Your trust decision will be saved.

› 1. Trust and continue
  2. Back to Agent Command Center
"""


class CodexBase(Base):
    def setUp(self):
        super().setUp()
        self.script = self.copy("spawn-child.sh")
        self.hc = os.path.join(self.tmp, "hc"); os.makedirs(self.hc)
        executable(os.path.join(self.bin, "hc"), f"""#!/bin/sh
# Builtins only (no cat or cp): every process counts in Git Bash.
out() {{ while IFS= read -r l || [ -n "$l" ]; do printf '%s\\n' "$l"; done < "$1"; }}
printf 'hc' >> {shlex.quote(self.log)}; for a in "$@"; do printf ' [%s]' "$a" >> {shlex.quote(self.log)}; done; echo >> {shlex.quote(self.log)}
case "$1" in
  run) [ -f "{self.hc}/run-fails" ] && {{ echo "no such program"; exit 1; }}
       [ -f "{self.hc}/after-run.json" ] && out "{self.hc}/after-run.json" > "{self.hc}/get-child.json"; echo '{{"address":"t7"}}' ;;
  get) [ -f "{self.hc}/get-$2.json" ] || exit 1; out "{self.hc}/get-$2.json" ;;
  ls) out "{self.hc}/ls.json" ;;
  rm) [ -f "{self.hc}/ls-after-rm.json" ] && out "{self.hc}/ls-after-rm.json" > "{self.hc}/ls.json"; exit 0 ;;
  kill|wait) exit 0 ;;
  send) out "{self.hc}/send.json" 2>/dev/null || echo '{{"started":false}}'; [ -f "{self.hc}/after-send.json" ] && out "{self.hc}/after-send.json" > "{self.hc}/get-$3.json"; exit 0 ;;
  keys) [ -f "{self.hc}/after-keys.json" ] && out "{self.hc}/after-keys.json" > "{self.hc}/get-$2.json"; exit 0 ;;
  read) out "{self.hc}/screen.txt" 2>/dev/null ;;
  *) exit 1 ;;
esac
""")
        self.probe = os.path.join(self.tmp, "fake_probe.py")
        write(self.probe, FAKE_PROBE.format(log=self.log))
        self.agents = os.path.join(self.home, ".cache", "my-herdr", "agents")
        self.clone = os.path.join(self.agents, "child")
        # The repository to review: one commit on main, plus files that are not committed.
        self.work = os.path.join(self.tmp, "work"); os.makedirs(os.path.join(self.work, "sub"))
        self.git("init", "-q", "-b", "main")
        write(os.path.join(self.work, "a.txt"), "committed\n")
        write(os.path.join(self.work, ".gitignore"), "ignored.txt\n")
        self.commit("first")
        write(os.path.join(self.work, "ignored.txt"), "not versioned\n")
        self.sha = self.git("rev-parse", "HEAD")
        self.brief = os.path.join(self.tmp, "brief.md")
        write(self.brief, "# Brief\n\n## Goal\nReview a.txt.\n\n## Report\nhc send {{PARENT}} done\n")
        self.get("t7", {"state": "live", "status": {"app": "codex", "state": "working"}})

    def codex_clone(self, name):
        """The clean clone of a Codex child, as spawn-child leaves it: a git checkout at self.sha and its record."""
        os.makedirs(self.agents, exist_ok=True)
        self.git("clone", "-q", self.work, os.path.join(self.agents, name))
        write(os.path.join(self.agents, name + ".owner"), "clone\n-\n%s\n" % self.sha)

    def git(self, *args, cwd=None):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                           cwd=cwd or self.work, env=self.env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, message):
        self.git("add", "-A"); self.git("commit", "-q", "-m", message)

    def get(self, name, data):
        write(os.path.join(self.hc, f"get-{name}.json"), json.dumps(data))

    def dialog(self, screen, closes=True):
        self.get("t7", {"state": "live", "status": None,
                        "records": {"startup/trust": {"app": "codex", "kind": "permission", "state": "blocked"}}})
        write(os.path.join(self.hc, "screen.txt"), screen)
        if closes:
            write(os.path.join(self.hc, "after-keys.json"),
                  json.dumps({"state": "live", "status": {"app": "codex", "state": "working"}}))

    def spawn(self, *extra, folder=None, brief=True, **env):
        args = [self.script, "child", folder or self.work] + ([self.brief] if brief else []) + list(extra)
        return self.run_sh(args, cwd=self.tmp, MY_HERDR_AGENT_PROBE=self.probe, **env)

    def lines(self, prefix):
        return [l for l in self.read_log().splitlines() if l.startswith(prefix)]

    def run_line(self):
        # The child's run line (not the one of its notice-<name> terminal).
        runs = [i for i, l in enumerate(self.read_log().split("\n")) if l.startswith("hc [run]") and "[notice-" not in l]
        self.assertEqual(len(runs), 1, self.read_log())
        # The brief has line breaks: the run line goes on until the next hc call.
        rest = self.read_log().split("\n")[runs[0]:]
        end = next((i for i, l in enumerate(rest) if i and (l.startswith("hc [") or l.startswith("window "))), len(rest))
        return "\n".join(rest[:end])


@slow
class TestOptions(CodexBase):
    def test_without_agent_it_is_claude_as_before(self):
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("account: work", r.stdout)
        plain = self.run_line()
        path_in(self, "[--cwd] [%s] [--label] [my.owner=t1] [--] [claude] [--permission-mode] [auto] [--] [Your brief" % self.work, plain)
        self.assertIn("fric -t annoying", plain)
        self.assertNotIn("REPORT-BEGIN", plain)
        self.assertEqual(self.lines("probe"), [])
        self.assertEqual(self.lines("hc [keys]") + self.lines("hc [kill]"), [])
        self.assertFalse(os.path.exists(self.agents))
        os.remove(self.log)
        r = self.spawn("--no-wait", "--agent=claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_line(), plain)
        self.assertFalse(os.path.exists(self.agents))

    def test_unknown_agent(self):
        for args in (["--agent=gemini"], ["--agent", "agy"], ["--agent="]):
            r = self.spawn("--no-wait", *args)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("--agent must be claude or codex", r.stderr)
        self.assertEqual(self.lines("hc [run]"), [])

    def test_search_is_only_for_codex(self):
        r = self.spawn("--no-wait", "--search")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--search is only for --agent=codex", r.stderr)

    def test_account_with_codex_is_an_error(self):
        for args in (["--account=work"], ["--account", "personal"]):
            r = self.spawn("--no-wait", "--agent=codex", *args)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("--account is for Claude", r.stderr)
        self.assertEqual(self.lines("hc [run]") + self.lines("probe"), [])
        self.assertFalse(os.path.exists(self.clone))


@slow
class TestCodexLaunch(CodexBase):
    def test_dry_run(self):
        write(os.path.join(self.work, "untracked.txt"), "new\n")
        r = self.spawn("--agent=codex", "--dry-run", folder=os.path.join(self.work, "sub"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("dry run, nothing is spawned", r.stdout)
        path_in(self, f"--cwd {self.clone} ", r.stdout)
        self.assertRegex(r.stdout, r"(?m)^ +/opt/codex/bin/codex -p my-herdr --no-daemon --no-alt-screen .*<the brief>$")
        self.assertIn("    [/opt/codex/bin/codex]\n    [-p]\n    [my-herdr]\n    [--no-daemon]\n    [--no-alt-screen]\n", r.stdout)
        self.assertIn("agent: codex 0.174.0 (quota ok: 5h 10 % · 7d 2 %)", r.stdout)
        self.assertEqual(self.lines("hc [run]"), [])
        # No Claude account or limit checks.
        self.assertNotIn("account:", r.stdout + r.stderr)
        # The clone was made and probed for real, and is gone again: a dry run leaves nothing behind.
        path_in(self, f"clone: {self.clone} at commit {self.sha}", r.stdout)
        self.assertFalse(os.path.exists(self.clone))
        self.assertIn("uncommitted changes are not in the clone", r.stderr)
        self.assertEqual(self.lines("probe"), ["probe [codex] [--json]"])

    def test_launch_line_and_message(self):
        r = self.spawn("--agent=codex", "--no-wait", "--model=gpt-6.2-sol", "--effort=high")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.run_line()
        path_in(self, f"hc [run] [--bg] [--json] [--name] [child] [--cwd] [{self.clone}] [--label] [my.owner=t1] [--] "
                      # The codex the probe checked, and the settings that matter said again on the line.
                      '[/opt/codex/bin/codex] [-p] [my-herdr] [--no-daemon] [--no-alt-screen] '
                      '[-c] [default_permissions="my-herdr-read"] [-c] [approval_policy="never"] [-c] [notify=[]] ' + MXC + '[-m] [gpt-6.2-sol] '
                      '[-c] [model_reasoning_effort="high"] [-c] [web_search="disabled"] [Your brief', line)
        self.assertNotIn("[claude]", line); self.assertNotIn("--permission-mode", line)
        # The brief, then the fixed reporting section instead of the Claude one (no hc send to learn, no fric).
        self.assertIn("=====\n# Brief\n\n## Goal\nReview a.txt.", line)
        self.assertNotIn("fric", line); self.assertNotIn("report to it with hc send", line)
        self.assertIn("You cannot use hc, the network (except web search if enabled) or write files. Put your final "
                      "answer between a line REPORT-BEGIN and a line REPORT-END. The clone is at commit "
                      f"{self.sha}; the base branch is available locally as origin/main.", line)
        self.assertTrue(line.rstrip().endswith("origin/main.]"), line[-200:])
        self.assertNotIn("uncommitted", r.stderr)
        self.assertIn("spawned: child (t7), child of t1", r.stdout)
        self.assertEqual(self.lines("hc [keys]") + self.lines("hc [kill]"), [])
        # A clean clone of the commit: only committed files (no ignored or untracked ones), HEAD detached at it.
        self.assertEqual(sorted(os.listdir(self.clone)), [".git", ".gitignore", "a.txt"])
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), self.sha)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.clone), "HEAD")

    def test_a_launch_that_fails_leaves_no_clone(self):
        write(os.path.join(self.hc, "run-fails"), "")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("hc run failed", r.stderr)
        self.assertFalse(os.path.exists(self.clone))

    def test_no_claude_checks(self):
        # A full Claude plan and an unprotected Claude profile do not matter to a Codex child.
        cc = os.path.join(self.home, ".cache", "my-herdr", "cc")
        write(os.path.join(cc, "t1.json"), json.dumps({"v": 4, "lim_5h_pct": 97, "lim_5h_reset": None}))
        r = self.spawn("--agent=codex", "--no-wait", MY_HERDR_CLAUDE_CONFIG=os.path.join(self.tmp, "no-such-profile"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("account:", r.stdout); self.assertNotIn("limit", r.stdout + r.stderr)
        self.assertNotIn("CLAUDE_CONFIG_DIR", self.run_line())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "no-such-profile")))

    def test_search_and_max_effort(self):
        r = self.spawn("--agent=codex", "--no-wait", "--search", "--effort=max")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("probe"), ["probe [codex] [--json] [--search]"])
        line = self.run_line()
        self.assertIn('[approval_policy="never"] [-c] [notify=[]] ' + MXC + '[-c] [model_reasoning_effort="xhigh"] [--search] [Your brief', line)
        self.assertNotIn("web_search", line)
        self.assertIn("using xhigh", r.stderr)

    def test_native_windows_branch(self):
        # Git Bash on native Windows, faked from any platform: uname says MINGW and cygpath -w marks the paths it
        # converts. The clone goes under %USERPROFILE% (where the native Python probe marks it untrusted), the
        # cwd is given as a Windows path and the launch line asks for the MXC sandbox.
        executable(os.path.join(self.bin, "uname"), "#!/bin/sh\necho MINGW64_NT-10.0-26300\n")
        executable(os.path.join(self.bin, "cygpath"), '#!/bin/sh\nmode=$1; shift; [ "$1" = -- ] && shift\n'
                                                      'case "$mode" in -w) printf "W:%s\\n" "$1" ;; *) printf "%s\\n" "$1" ;; esac\n')
        profile = os.path.join(self.tmp, "userprofile")
        clone = os.path.join(profile, ".cache", "my-herdr", "agents", "child")
        r = self.spawn("--agent=codex", "--no-wait", USERPROFILE=profile)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.run_line()
        self.assertIn(f"[--cwd] [W:{profile}/.cache/my-herdr/agents/child] [--label]", line)   # the script joins with /
        self.assertIn('[-c] [notify=[]] [-c] [windows.sandbox="mxc"] [-c] [web_search="disabled"]', line)
        self.assertTrue(os.path.isdir(os.path.join(clone, ".git")))
        self.assertFalse(os.path.exists(self.clone))
        # --close finds and removes that clone too.
        write(os.path.join(self.hc, "ls.json"), json.dumps({"terminals": [
            {"address": "t7", "name": "child", "agent": "codex", "cwd": clone, "state": "live", "status": {"state": "done"}}]}))
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp, USERPROFILE=profile)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(clone))

    def test_codex_home_goes_in_the_command(self):
        # hc run does not pass the environment: the child must read the profile file the probe wrote.
        other = os.path.join(self.tmp, "codex-other")
        r = self.spawn("--agent=codex", "--no-wait", CODEX_HOME=other)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, f"{ENV_ARGV}[CODEX_HOME={other}] [/opt/codex/bin/codex] [-p] [my-herdr]", self.run_line())

    def test_durable(self):
        r = self.spawn("--agent=codex", "--no-wait", "--durable")
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, "[--keep] [--outlive-parent] [--name] [child] [--cwd] [%s]" % self.clone, self.run_line())

    def test_text_brief_has_no_hc_send(self):
        r = self.spawn("--agent=codex", "--no-wait", "--text", "Review a.txt", brief=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.run_line()
        self.assertIn("## Goal\n\nReview a.txt\n", line)
        self.assertNotIn("hc send", line.replace("You cannot use hc", ""))
        self.assertNotIn("PARENT", r.stderr)

    def test_base_branch(self):
        # An issue branch: its base comes from branch.<b>.my-base; the clone gets the checkout's origin/<base>
        # (as last fetched), not its local branch of that name.
        self.git("checkout", "-q", "-b", "release")
        self.git("checkout", "-q", "-b", "issue-7")
        write(os.path.join(self.work, "b.txt"), "more\n"); self.commit("second")
        self.git("config", "branch.issue-7.my-base", "release")
        self.git("update-ref", "refs/remotes/origin/release", self.sha)
        self.git("branch", "-f", "release", "HEAD")
        head = self.git("rev-parse", "HEAD")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"The clone is at commit {head}; the base branch is available locally as origin/release.", self.run_line())
        self.assertEqual(self.git("rev-parse", "origin/release", cwd=self.clone), self.sha)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), head)

    def test_only_the_commit_and_its_base_are_in_the_clone(self):
        # Another branch and a tag of the checkout: their content must not travel (the child can read
        # everything in .git).
        self.git("checkout", "-q", "-b", "private-work")
        write(os.path.join(self.work, "other.txt"), "not asked for\n"); self.commit("other")
        other = self.git("rev-parse", "HEAD"); self.git("tag", "v1")
        self.git("checkout", "-q", "-b", "feature", "main")
        write(os.path.join(self.work, "b.txt"), "asked for\n"); self.commit("feature")
        head = self.git("rev-parse", "HEAD")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), head)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=self.clone),
                         f"refs/remotes/origin/main {self.sha}")
        self.assertEqual(self.git("tag", cwd=self.clone), "")
        self.assertEqual(self.git("remote", cwd=self.clone), "")
        self.assertEqual(self.git("rev-list", "--all", "--count", cwd=self.clone), "2")   # first and feature
        gone = subprocess.run(["git", "cat-file", "-e", other], cwd=self.clone, env=self.env(), capture_output=True, timeout=60)
        self.assertNotEqual(gone.returncode, 0)
        self.assertEqual(sorted(os.listdir(self.clone)), [".git", ".gitignore", "a.txt", "b.txt"])

    def test_a_local_base_branch_without_a_remote(self):
        self.git("checkout", "-q", "-b", "feature")
        write(os.path.join(self.work, "b.txt"), "x\n"); self.commit("feature")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "origin/main", cwd=self.clone), self.sha)
        self.assertIn("the base branch is available locally as origin/main.", self.run_line())

    def test_git_runs_no_program_of_the_checkout_and_no_lfs(self):
        # The checkout names an fsmonitor program: plain git status runs it, spawn-child must not.
        marker = os.path.join(self.tmp, "fsmonitor-ran")
        hook = os.path.join(self.tmp, "fsmonitor.sh")
        executable(hook, f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        self.git("config", "core.fsmonitor", hook)
        self.git("status", "--porcelain")
        if not os.path.exists(marker) and os.name == "nt":
            self.skipTest("Git for Windows does not run a sh fsmonitor program: nothing to prove here")
        self.assertTrue(os.path.exists(marker), "this git does not run core.fsmonitor programs: the test proves nothing")
        os.remove(marker)
        # And every git that builds the clone skips the LFS download.
        real = subprocess.run([*SH, "-c", "command -v git"], env=self.env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout.strip()
        gitlog = os.path.join(self.tmp, "git.log")
        executable(os.path.join(self.bin, "git"), f"""#!/bin/sh
printf 'lfs=%s' "${{GIT_LFS_SKIP_SMUDGE:-unset}}" >> {gitlog}; for a in "$@"; do printf ' %s' "$a" >> {gitlog}; done; echo >> {gitlog}
exec {real} "$@"
""")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(marker))
        calls = read(gitlog).splitlines()
        writing = [c for c in calls if any(f" {w} " in c + " " for w in ("init", "fetch", "checkout", "status"))]
        self.assertGreaterEqual(len(writing), 4, calls)
        for c in writing:
            self.assertTrue(c.startswith("lfs=1 -c core.fsmonitor=false "), c)
        self.assertEqual([c for c in calls if " clone " in c], [])

    def test_no_base_branch_is_not_promised(self):
        self.git("branch", "-m", "main", "trunk")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.run_line()
        self.assertIn(f"The clone is at commit {self.sha}.]", line)
        self.assertNotIn("base branch", line)

    def test_a_stale_clone_is_replaced(self):
        self.codex_clone("child")   # the clean clone of an earlier Codex child
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(self.clone)), [".git", ".gitignore", "a.txt"])

    def test_a_live_child_with_that_name_keeps_its_clone(self):
        write(os.path.join(self.clone, "in-use.txt"), "x\n")
        self.get("child", {"state": "live"})
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("already a live terminal named 'child'", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "in-use.txt")))
        self.assertEqual(self.lines("probe"), [])

    def test_not_a_git_checkout(self):
        plain = os.path.join(self.tmp, "plain"); os.makedirs(plain)
        r = self.spawn("--agent=codex", "--no-wait", folder=plain)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("needs a folder inside a git checkout", r.stderr)
        self.assertFalse(os.path.exists(self.clone))

    def test_a_detached_commit_on_no_branch(self):
        # The clone copies what the checkout has checked out, on a branch or not.
        self.git("checkout", "-q", "--detach")
        write(os.path.join(self.work, "c.txt"), "loose\n"); self.commit("loose")
        head = self.git("rev-parse", "HEAD")
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), head)
        self.assertNotIn("detached HEAD", r.stderr)   # no git advice in the output
        self.assertIn(f"The clone is at commit {head}; the base branch is available locally as origin/main.", self.run_line())


@slow
class TestProbeGate(CodexBase):
    def test_not_available_is_exit_3_with_the_reason(self):
        for extra in (["--no-wait"], ["--dry-run"], ["--no-wait", "--force"]):
            r = self.spawn("--agent=codex", *extra, FAKE_PROBE="unavailable")
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn("spawn-child: codex is not available: sandbox self-check failed: write (it was not refused)", r.stderr)
        self.assertEqual(self.lines("hc [run]"), [])
        self.assertFalse(os.path.exists(self.clone))

    def test_a_probe_that_breaks_is_not_a_go(self):
        r = self.spawn("--agent=codex", "--no-wait", FAKE_PROBE="crash")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("agent_probe failed", r.stderr)
        self.assertEqual(self.lines("hc [run]"), [])
        self.assertFalse(os.path.exists(self.clone))

    def test_a_probe_that_does_not_name_the_binary_is_not_a_go(self):
        for mode in ("nobinary", "notalist"):
            r = self.spawn("--agent=codex", "--no-wait", FAKE_PROBE=mode)
            self.assertEqual(r.returncode, 2, (mode, r.stderr))
            self.assertIn("did not say which codex", r.stderr)
            self.assertEqual(self.lines("hc [run]"), [])
            self.assertFalse(os.path.exists(self.clone))

    def test_the_probes_command_is_launched_as_it_is(self):
        # On native Windows the probe says node + codex.js (npm's codex.cmd would cut the brief at its
        # first line break): each element is one argument, spaces included.
        r = self.spawn("--agent=codex", "--no-wait", FAKE_PROBE="node")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[--] [/opt/node js/node] [/opt/codex/bin/codex.js] [-p] [my-herdr] [--no-daemon]", self.run_line())

    def test_the_real_probe_is_the_default(self):
        # Without the test override it runs scripts/agent_probe.py of its own repo (missing in this copy).
        r = self.run_sh([self.script, "child", self.work, self.brief, "--agent=codex", "--no-wait"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("agent_probe failed", r.stderr)
        self.assertEqual(self.lines("hc [run]"), [])


@slow
class TestFolderDialog(CodexBase):
    def test_open_restricted_is_pressed(self):
        self.dialog(RESTRICTED)
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("hc [keys]"), ["hc [keys] [t7] [enter]"])
        self.assertEqual(self.lines("hc [kill]"), [])
        self.assertIn("Open restricted", r.stdout)
        self.assertNotIn("no folder dialog", r.stderr)

    def killed(self, screen, closes=True, keys=0):
        if os.path.exists(self.log):
            os.remove(self.log)
        self.dialog(screen, closes)
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(self.lines("hc [kill]"), ["hc [kill] [t7]"])
        self.assertEqual(len(self.lines("hc [keys]")), keys)
        return r

    def test_trust_and_continue_is_never_pressed(self):
        r = self.killed(TRUST)
        self.assertIn("unexpected folder dialog (would grant trust)", r.stderr)

    def test_a_screen_with_both_options_is_not_pressed(self):
        self.killed(RESTRICTED + TRUST)

    # One spawn per test: each costs tens of seconds on native Windows (Git Bash forks).
    def test_an_unknown_dialog_is_not_pressed(self):
        self.killed("  Update available\n› 1. Update now\n  2. Skip\n")

    def test_an_empty_screen_is_not_pressed(self):
        self.killed("")

    # Open restricted must be the selected option: the words alone are not enough, Enter acts on the line
    # with the › marker.
    def test_open_restricted_not_selected_is_not_pressed(self):
        self.killed(RESTRICTED.replace("› 1. Open restricted", "  1. Open restricted").replace("  2. Back", "› 2. Back"))

    def test_no_option_selected_is_not_pressed(self):
        self.killed(RESTRICTED.replace("› 1. Open restricted", "  1. Open restricted"))

    def test_another_marker_is_not_pressed(self):
        self.killed(RESTRICTED.replace("› 1. Open restricted", "> 1. Open restricted"))

    def test_open_restricted_only_mentioned_is_not_pressed(self):
        self.killed("  Some other question mentioning Open restricted\n› 1. Yes, allow everything\n  2. No\n")

    def test_open_restricted_with_more_words_is_not_pressed(self):
        self.killed(RESTRICTED.replace("› 1. Open restricted", "› 1. Open restricted and trust it"))

    def test_no_dialog_at_all_is_a_warning(self):
        # Working without having asked about the folder: not expected with an untrusted clone.
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: Codex showed no folder dialog", r.stderr)
        self.assertEqual(self.lines("hc [keys]") + self.lines("hc [kill]"), [])

    def test_no_dialog_after_the_whole_wait_is_a_warning(self):
        # The child sits idle for the whole wait (about 20 polls).
        self.get("t7", {"state": "live", "status": {"app": "codex", "state": "idle"}})
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: Codex showed no folder dialog", r.stderr)
        self.assertEqual(self.lines("hc [keys]") + self.lines("hc [kill]"), [])

    def test_a_dialog_that_does_not_close_is_pressed_only_once(self):
        r = self.killed(RESTRICTED, closes=False, keys=1)
        self.assertIn("did not close", r.stderr)

    def test_the_dialog_is_handled_before_the_20_s_check(self):
        self.dialog(RESTRICTED)
        write(os.path.join(self.hc, "after-run.json"), json.dumps({"state": "live", "status": {"state": "working"}}))
        r = self.spawn("--agent=codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("hc [keys]"), ["hc [keys] [t7] [enter]"])
        self.assertIn("✔ child still working after 20 s.", r.stdout)


@slow
class TestCloseAndClean(CodexBase):
    def ls(self, *terminals):
        write(os.path.join(self.hc, "ls.json"), json.dumps({"terminals": list(terminals)}))

    def codex(self, address, name, state="live", status="done"):
        """A Codex child: its launch folder is its clone (with spawn-child's record)."""
        self.codex_clone(name)
        return {"address": address, "name": name, "agent": "codex", "cwd": os.path.join(self.agents, name),
                "state": state, "status": {"state": status} if status else None}

    def test_close_removes_the_clone(self):
        self.ls(self.codex("t7", "child"), self.codex("t8", "other", status="working"))
        r = self.run_sh([self.script, "--close", "child", "other"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1, r.stderr)   # other is still working: left alone, with its clone
        self.assertIn("closed: child (t7)", r.stdout)
        self.assertFalse(os.path.exists(self.clone))
        self.assertTrue(os.path.exists(os.path.join(self.agents, "other")))

    def test_close_by_address_and_without_status(self):
        self.ls(self.codex("t7", "child", state="finished", status=None))
        r = self.run_sh([self.script, "--close", "t7"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone))

    def test_close_of_a_claude_child_touches_no_clone(self):
        # Not even a leftover clone with its very name: only a child launched in its clone owns one.
        write(os.path.join(self.clone, "a.txt"), "x\n"); write(os.path.join(self.agents, "other", "a.txt"), "x\n")
        self.ls({"address": "t7", "name": "child", "agent": "claude", "cwd": self.work, "state": "live", "status": {"state": "done"}})
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "closed: child (t7)")
        self.assertEqual(sorted(os.listdir(self.agents)), ["child", "other"])

    def test_a_stranger_or_an_odd_name_removes_nothing(self):
        write(os.path.join(self.clone, "a.txt"), "x\n")
        self.ls({"address": "t9", "name": "../child", "cwd": os.path.join(self.agents, "..", "child"), "state": "finished", "status": None},
                {"address": "t10", "name": "x", "cwd": self.agents, "state": "finished", "status": None},
                {"address": "t11", "name": "nocwd", "state": "finished", "status": None})
        for name in ("child", "t9", "../child", "t10", "t11"):
            self.run_sh([self.script, "--close", name], cwd=self.tmp)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "a.txt")))
        self.assertTrue(os.path.isdir(self.agents))

    def test_clean_removes_the_clones_of_the_codex_children_it_removes(self):
        write(os.path.join(self.agents, "claude-child", "a.txt"), "x\n")
        self.ls(self.codex("t7", "child", state="finished", status=None),
                self.codex("t8", "open", state="live", status="done"),
                {"address": "t9", "name": "claude-child", "agent": "claude", "cwd": self.work, "state": "finished", "status": None})
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("removed: child (t7)", r.stdout); self.assertIn("removed: claude-child (t9)", r.stdout)
        path_in(self, f"removed its clone: {self.clone}", r.stdout)
        # The live one keeps its clone; the finished Claude child had none of its own.
        self.assertEqual(sorted(os.listdir(self.agents)), ["claude-child", "open", "open.owner"])
        self.assertEqual(self.lines("hc [rm]"), ["hc [rm] [t7]", "hc [rm] [t9]"])



@slow
class TestRefSendAndNotices(CodexBase):
    def ls(self, *terminals):
        write(os.path.join(self.hc, "ls.json"), json.dumps({"terminals": list(terminals)}))

    def test_ref_clones_that_commit(self):
        write(os.path.join(self.work, "b.txt"), "second\n"); self.commit("second")
        write(os.path.join(self.work, "a.txt"), "uncommitted change\n")
        r = self.spawn("--agent=codex", "--no-wait", "--ref=" + self.sha)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), self.sha)
        self.assertEqual(sorted(os.listdir(self.clone)), [".git", ".gitignore", "a.txt"])
        self.assertIn("clone from --ref %s (commit %s)" % (self.sha, self.sha), r.stdout)
        self.assertNotIn("uncommitted", r.stderr)   # the checkout's state does not matter with --ref
        self.assertIn("The clone is at commit " + self.sha, self.run_line())

    def test_ref_by_branch_name(self):
        self.git("branch", "pr-branch")
        write(os.path.join(self.work, "b.txt"), "on main\n"); self.commit("main moves on")
        r = self.spawn("--agent=codex", "--no-wait", "--ref", "pr-branch")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), self.sha)

    def test_bad_refs(self):
        r = self.spawn("--agent=codex", "--no-wait", "--ref=no-such-branch")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--ref: no commit 'no-such-branch'", r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        r = self.spawn("--agent=codex", "--no-wait", "--ref=--output=x")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("invalid --ref", r.stderr)
        r = self.spawn("--no-wait", "--ref=no-such-branch")   # a Claude child: the same check
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--ref: no commit 'no-such-branch'", r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        self.assertEqual(self.lines("hc [run]"), [])

    def worktrees(self):
        return self.git("worktree", "list", "--porcelain")

    def test_ref_gives_a_claude_child_its_own_worktree_at_that_commit(self):
        write(os.path.join(self.work, "b.txt"), "second\n"); self.commit("second")
        write(os.path.join(self.work, "a.txt"), "uncommitted change\n")
        r = self.spawn("--no-wait", "--ref=" + self.sha, folder=os.path.join(self.work, "sub"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), self.sha)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.clone), "HEAD")   # detached
        self.assertEqual(read(os.path.join(self.clone, "a.txt")), "committed\n")
        self.assertFalse(os.path.exists(os.path.join(self.clone, "b.txt")))
        path_in(self, self.clone, self.worktrees())
        path_in(self, "worktree from --ref %s (commit %s): %s" % (self.sha, self.sha, self.clone), r.stdout)
        line = self.run_line()
        path_in(self, "[--cwd] [%s] [--label] [my.owner=t1] [--] [claude] [--permission-mode] [auto]" % self.clone, line)
        self.assertIn("detached at commit %s (%s)" % (self.sha, self.sha), line)
        self.assertEqual(self.lines("probe"), [])
        # Closing it removes the worktree, and its repository forgets it.
        self.ls({"address": "t7", "name": "child", "agent": "claude", "cwd": self.clone, "state": "live", "status": {"state": "done"}})
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, "removed its worktree: " + self.clone, r.stdout)
        self.assertFalse(os.path.exists(self.clone))
        self.assertNotIn("agents", self.worktrees())
        self.assertEqual(read(os.path.join(self.work, "a.txt")), "uncommitted change\n")   # the author's tree untouched

    def test_ref_for_claude_replaces_a_stale_worktree_and_a_dry_run_leaves_none(self):
        self.assertEqual(self.spawn("--no-wait", "--ref=main").returncode, 0)
        write(os.path.join(self.work, "b.txt"), "second\n"); self.commit("second")
        second = self.git("rev-parse", "HEAD")
        r = self.spawn("--no-wait", "--ref=main")   # same name again (the old child finished): the new head
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), second)
        self.assertEqual(self.worktrees().count("agents"), 1)
        # A dry run makes nothing and deletes nothing: the old worktree is still there afterwards.
        os.remove(self.log)
        r = self.spawn("--dry-run", "--ref", self.sha)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("a dry run makes and deletes nothing", r.stdout)
        self.assertIn("is already there: a launch replaces it only if it is a clean worktree", r.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.clone), second)
        self.assertEqual(self.worktrees().count("agents"), 1)
        self.assertEqual(self.lines("hc [run]"), [])
        # Without an old one, it makes none either.
        self.git("worktree", "remove", "--force", self.clone); os.remove(self.clone + ".owner")
        r = self.spawn("--dry-run", "--ref", self.sha)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        self.assertNotIn("agents", self.worktrees())

    def test_ref_links_the_checkouts_ignored_dependencies_and_close_keeps_them(self):
        # node_modules and .venv of the checkout, ignored by git, are linked into the worktree,
        # the brief says so, and closing (also --force, with work in the worktree) removes only the links.
        write(os.path.join(self.work, ".gitignore"), "ignored.txt\nnode_modules/\n.venv/\n"); self.commit("ignore deps")
        for d in ("node_modules", ".venv"):
            write(os.path.join(self.work, d, "dep.txt"), d + "\n")
        write(os.path.join(self.work, "vendor", "dep.txt"), "not ignored\n")   # not a dependency folder
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        for d in ("node_modules", ".venv"):
            self.assertEqual(read(os.path.join(self.clone, d, "dep.txt")), d + "\n")
            path_in(self, "linked %s from %s" % (d, self.work), r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.clone, "vendor")))
        line = self.run_line()
        self.assertIn("Its .venv node_modules are links to the ones in", line)
        self.assertIn("never install into, update or change them", line)
        self.ls({"address": "t7", "name": "child", "agent": "claude", "cwd": self.clone, "state": "live", "status": {"state": "done"}})
        write(os.path.join(self.clone, "scratch.txt"), "work in the worktree\n")   # busy: a plain close keeps it
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertTrue(os.path.exists(self.clone))
        self.assertEqual(read(os.path.join(self.clone, "node_modules", "dep.txt")), "node_modules\n")
        r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        # Launched again and closed with nothing in it: a plain close removes it, links and all.
        self.assertEqual(self.spawn("--no-wait", "--ref=main").returncode, 0)
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, "removed its worktree: " + self.clone, r.stdout)
        self.assertFalse(os.path.exists(self.clone))
        for d in ("node_modules", ".venv"):
            self.assertEqual(read(os.path.join(self.work, d, "dep.txt")), d + "\n")   # the checkout's own, intact

    def test_ref_from_a_worktree_links_nested_ones_of_the_main_checkout(self):
        # A package in a subfolder, and --ref from a worktree that has no dependencies itself.
        write(os.path.join(self.work, ".gitignore"), "node_modules/\n.venv/\n")
        for f in ("server/package.json", "lib/pyproject.toml"):
            write(os.path.join(self.work, *f.split("/")), "\n")
        self.commit("packages")
        dep = os.path.join(self.work, "server", "node_modules", "dep.txt"); write(dep, "real\n")
        mine = os.path.join(self.tmp, "mine"); self.git("worktree", "add", "-q", "--detach", mine)
        r = self.spawn("--no-wait", "--ref=main", folder=mine)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, "linked server/node_modules from " + self.work, r.stdout)
        self.assertIn("so not linked: lib/.venv", r.stdout)
        self.assertEqual(read(os.path.join(self.clone, "server", "node_modules", "dep.txt")), "real\n")
        self.assertIn("Not linked, so not here: lib/.venv.", self.run_line())
        self.ls({"address": "t7", "name": "child", "agent": "claude", "cwd": self.clone, "state": "live", "status": {"state": "done"}})
        helper = os.path.join(os.path.dirname(self.script), "worktree_deps.py")
        os.rename(helper, helper + ".off")          # only the work check fails: never "no work in it"
        write(helper, "import sys\nsys.exit(sys.argv[1] == 'work')\n")
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("uncommitted", r.stderr)
        self.assertTrue(os.path.isdir(self.clone))
        os.replace(helper + ".off", helper)
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        self.assertEqual(read(dep), "real\n")
        write(os.path.join(self.hc, "run-fails"), "")       # a launch that fails takes its links away too
        self.assertEqual(self.spawn("--no-wait", "--ref=main", folder=mine).returncode, 2)
        self.assertFalse(os.path.exists(self.clone))
        self.assertEqual(read(dep), "real\n")

    def test_the_message_names_a_few_and_counts_the_rest(self):
        for i in range(11):
            write(os.path.join(self.work, "p%02d" % i, "package.json"), "{}")
        self.commit("packages")
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("p07/node_modules and 3 more", self.run_line())
        self.assertNotIn("p08/", self.run_line())
        self.assertIn("p10/node_modules", r.stdout)

    def test_a_linked_folder_with_an_odd_name_is_still_warned_about(self):
        write(os.path.join(self.work, "My App", "package.json"), "{}")
        write(os.path.join(self.work, ".gitignore"), "node_modules/\n")
        self.commit("app")
        write(os.path.join(self.work, "My App", "node_modules", "dep.txt"), "real\n")
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "My App", "node_modules", "dep.txt")))
        self.assertIn("1 more dependency folders, under names not shown here, may be links", self.run_line())
        self.assertNotIn("My App", self.run_line())

    def test_without_ref_a_worktree_is_told_where_they_are(self):
        write(os.path.join(self.work, ".gitignore"), ".venv/\n"); write(os.path.join(self.work, "pyproject.toml"), "\n"); self.commit("py")
        write(os.path.join(self.work, ".venv", "x"), "\n")
        mine = os.path.join(self.tmp, "mine"); self.git("worktree", "add", "-q", "--detach", mine)
        r = self.spawn("--no-wait", folder=mine)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = self.run_line()
        path_in(self, "the main checkout (%s) has: .venv." % self.work, line)
        self.assertIn("first in PYTHONPATH", line)
        self.assertFalse(os.path.lexists(os.path.join(mine, ".venv")))

    @posix_only("os.symlink and a read-only folder: the Windows junction path is covered by the test above")
    def test_close_unlinks_any_dependency_link_and_stops_when_one_stays(self):
        # Whoever made a link at a dependency name, only the link goes, never what it
        # points to; one that cannot be removed stops every removal, also --force.
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores folder permissions")
        write(os.path.join(self.work, ".gitignore"), "ignored.txt\nnode_modules/\n.venv/\n"); self.commit("ignore deps")
        write(os.path.join(self.work, "node_modules", "dep.txt"), "real\n")
        self.assertEqual(self.spawn("--no-wait", "--ref=main").returncode, 0)
        own = os.path.join(self.tmp, "own-venv"); write(os.path.join(own, "x.txt"), "mine\n")
        os.symlink(own, os.path.join(self.clone, ".venv"))   # made by the child
        os.rename(os.path.join(self.clone, "node_modules"), os.path.join(self.clone, "node_modules.bak"))   # renamed
        self.ls({"address": "t7", "name": "child", "agent": "claude", "cwd": self.clone, "state": "live", "status": {"state": "done"}})
        os.chmod(self.clone, 0o555)   # the links cannot be removed
        try:
            r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        finally:
            os.chmod(self.clone, 0o755)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not remove the dependency link", r.stderr)
        self.assertTrue(os.path.isdir(self.clone))
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        self.assertEqual(read(os.path.join(self.work, "node_modules", "dep.txt")), "real\n")
        self.assertEqual(read(os.path.join(own, "x.txt")), "mine\n")

    def test_ref_does_not_link_a_folder_with_tracked_files(self):
        write(os.path.join(self.work, ".gitignore"), "ignored.txt\nnode_modules/\n"); self.commit("ignore deps")
        write(os.path.join(self.work, "node_modules", "patched.js"), "x\n")
        self.git("add", "-f", "node_modules/patched.js"); self.commit("vendored patch")
        out = self.spawn("--dry-run", "--ref=main").stdout
        self.assertNotIn("not linked", out)         # the commit brings it: it is there
        self.assertNotIn("dependency links into it", out)
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("linked node_modules", r.stdout)
        self.assertFalse(os.path.islink(os.path.join(self.clone, "node_modules")))

    def test_ref_does_not_link_dependencies_git_does_not_ignore(self):
        write(os.path.join(self.work, "node_modules", "dep.txt"), "x\n")   # present but not ignored
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.clone, "node_modules")))
        self.assertNotIn("are links to the ones in", self.run_line())

    def test_a_claude_launch_that_fails_leaves_no_worktree(self):
        write(os.path.join(self.hc, "run-fails"), "")
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(self.clone))
        self.assertNotIn("agents", self.worktrees())

    def test_the_notice_terminal_is_a_child_of_the_codex_child(self):
        r = self.spawn("--agent=codex", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        notice = [l for l in self.lines("hc [run]") if "[notice-" in l]
        self.assertEqual(len(notice), 1, self.read_log())
        self.assertTrue(notice[0].startswith("hc [run] [--bg] [--json] [--rm] [--no-notify] [--parent] [t7] "
                                             "[--name] [notice-child] [--] ["), notice[0])
        self.assertTrue(notice[0].endswith("codex_notice.py] [t7] [t1] [child]"), notice[0])
        self.assertIn("end-of-turn notices: notice-child (t7)", r.stdout)

    def test_no_notice_for_a_claude_child(self):
        r = self.spawn("--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse([l for l in self.lines("hc [run]") if "[notice-" in l])

    def test_send_that_starts_a_turn_presses_nothing_more(self):
        self.ls({"address": "t7", "name": "child", "state": "live", "status": {"state": "done"}})
        self.get("t7", {"state": "live", "status": {"state": "done"}, "turn": 1})
        write(os.path.join(self.hc, "send.json"), '{"started":true,"status":"working","turn":2}')
        r = self.run_sh([self.script, "--send", "child", "and now?"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("hc [send]"), ["hc [send] [--json] [t7] [and now?]"])
        self.assertEqual(self.lines("hc [keys]"), [])

    def test_send_whose_text_stays_in_the_prompt_gets_one_more_enter(self):
        self.ls({"address": "t7", "name": "child", "state": "live", "status": {"state": "done"}})
        self.get("t7", {"state": "live", "status": {"state": "done"}, "turn": 1})
        r = self.run_sh([self.script, "--send", "child", "and now?"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("hc [keys]"), ["hc [keys] [t7] [enter]"])
        self.assertIn("Enter pressed again", r.stdout)

    def test_send_sees_the_turn_start_late(self):
        self.ls({"address": "t7", "name": "child", "state": "live", "status": {"state": "done"}})
        self.get("t7", {"state": "live", "status": {"state": "done"}, "turn": 1})
        write(os.path.join(self.hc, "after-send.json"), json.dumps({"state": "live", "status": {"state": "working"}, "turn": 2}))
        r = self.run_sh([self.script, "--send", "child", "and now?"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines("hc [keys]"), [])

    def test_send_only_to_your_live_children(self):
        self.ls({"address": "t7", "name": "child", "state": "finished", "status": None})
        r = self.run_sh([self.script, "--send", "child", "hi"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("is not live", r.stderr)
        r = self.run_sh([self.script, "--send", "stranger", "hi"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("is not your child", r.stderr)
        r = self.run_sh([self.script, "--send", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("usage", r.stderr)
        r = self.run_sh([self.script, "--send", "child", "  "], cwd=self.tmp)
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("the text is empty", r.stderr)
        self.assertEqual(self.lines("hc [send]"), [])


@slow
class TestRefWorktreeSafety(CodexBase):
    """A --ref worktree runs no checkout hook of the repository, a dry run deletes nothing, and
    only spawn-child's own clean worktree is ever removed (through its repository, nothing else pruned)."""
    def ls(self, *terminals):
        write(os.path.join(self.hc, "ls.json"), json.dumps({"terminals": list(terminals)}))
        write(os.path.join(self.hc, "ls-after-rm.json"), json.dumps({"terminals": []}))   # hc rm drops it

    def worktrees(self):
        return self.git("worktree", "list", "--porcelain")

    def child(self, state="finished", status=None, cwd=None):
        return {"address": "t7", "name": "child", "agent": "claude", "cwd": cwd or self.clone,
                "state": state, "status": {"state": status} if status else None}

    def spawned(self):
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(self.clone + ".owner"))

    def test_no_checkout_hooks_of_the_repository(self):
        # A relative core.hooksPath naming tracked files: the commit under review must run nothing.
        marker = os.path.join(self.tmp, "hook-ran")
        os.makedirs(os.path.join(self.work, "hooks"))
        executable(os.path.join(self.work, "hooks", "post-checkout"), "#!/bin/sh\necho ran > '%s'\n" % marker)
        self.commit("hooks"); self.git("config", "core.hooksPath", "hooks")
        self.spawned()
        self.assertTrue(os.path.isfile(os.path.join(self.clone, "hooks", "post-checkout")))
        self.assertFalse(os.path.exists(marker))
        # The same hook does run for a plain git worktree add: the check above is not vacuous.
        self.git("worktree", "add", "-q", "--detach", os.path.join(self.tmp, "plain-wt"), "main")
        self.assertTrue(os.path.exists(marker))

    def test_clean_removes_only_its_own_worktree(self):
        self.spawned()
        # Another worktree of the repository whose folder is gone: not the child's, so it is not pruned.
        gone = os.path.join(self.tmp, "gone-wt")
        self.git("worktree", "add", "-q", "--detach", gone, "main"); shutil.rmtree(gone)
        self.ls(self.child())
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_in(self, "removed its worktree: " + self.clone, r.stdout)
        self.assertFalse(os.path.exists(self.clone)); self.assertFalse(os.path.exists(self.clone + ".owner"))
        listed = self.worktrees()
        self.assertNotIn("agents", listed); path_in(self, gone, listed)

    def test_close_keeps_a_worktree_with_work_in_it_unless_force(self):
        self.spawned()
        write(os.path.join(self.clone, "notes.txt"), "the reviewer's notes\n")
        self.ls(self.child(state="live", status="done"))
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("closed: child (t7)", r.stdout)
        self.assertIn("uncommitted or untracked files", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "notes.txt")))
        r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone)); self.assertFalse(os.path.exists(self.clone + ".owner"))
        self.assertNotIn("agents", self.worktrees())

    def test_clean_keeps_a_worktree_with_a_commit_of_its_own(self):
        self.spawned()
        self.git("commit", "-q", "--allow-empty", "-m", "the child's own commit", cwd=self.clone)
        self.ls(self.child())
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("removed: child (t7)", r.stdout)
        self.assertIn("kept", r.stderr)
        self.assertTrue(os.path.isdir(self.clone)); self.assertIn("agents", self.worktrees())
        # A new launch with that name does not take it either.
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("is in use or was kept", r.stderr)
        self.assertEqual(self.lines("hc [run]")[1:], [])

    def test_a_moved_worktree_or_a_folder_it_did_not_make_is_kept(self):
        self.spawned()
        moved = os.path.join(self.tmp, "moved")
        self.git("worktree", "move", self.clone, moved)
        write(os.path.join(self.clone, "someone-elses.txt"), "x\n")   # a new folder in the old place
        self.ls(self.child())
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no longer has it as a worktree (moved?)", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "someone-elses.txt")))
        self.assertTrue(os.path.isdir(moved))
        # Without the record, a folder of that name is not spawn-child's: a launch refuses it.
        os.remove(self.clone + ".owner")
        r = self.spawn("--no-wait", "--ref=main")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("spawn-child has no record of it", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "someone-elses.txt")))
        self.assertEqual(self.lines("hc [run]")[1:], [])

    def test_a_symbolic_link_at_the_name_is_never_followed(self):
        target = os.path.join(self.tmp, "precious")
        write(os.path.join(target, "keep.txt"), "x\n")
        os.makedirs(self.agents, exist_ok=True)
        try:
            os.symlink(target, self.clone, target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"cannot make a symbolic link here: {e}")
        # A child working in the link's target does not own it (so --clean removes nothing there).
        self.ls(self.child(cwd=target))
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "removed: child (t7)")
        self.assertTrue(os.path.islink(self.clone)); self.assertTrue(os.path.exists(os.path.join(target, "keep.txt")))
        for args in (("--no-wait", "--ref=main"), ("--no-wait", "--agent=codex")):
            r = self.spawn(*args)
            self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("symbolic link", r.stderr)
            self.assertTrue(os.path.exists(os.path.join(target, "keep.txt")))

    def test_a_ref_child_loads_only_the_users_settings(self):
        # The revision's own .claude/settings.json (a SessionStart hook in it would run as you) is not loaded.
        write(os.path.join(self.work, ".claude", "settings.json"),
              json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "touch hook-ran"}]}]}}))
        self.commit("project settings")
        self.spawned()
        self.assertIn("[claude] [--permission-mode] [auto] [--setting-sources] [user] [--] [Your brief", self.run_line())
        os.remove(self.log)
        r = self.spawn("--no-wait", "--agent=claude")   # without --ref: as before
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--setting-sources", self.run_line())

    def test_hidden_untracked_files_count_as_work_and_ignored_ones_do_not(self):
        self.spawned()
        # The child's own status settings cannot hide its files.
        self.git("config", "status.showUntrackedFiles", "no")
        for f in (os.path.join("new", "deep.txt"),):
            write(os.path.join(self.clone, f), "work\n")
            self.ls(self.child())
            r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
            self.assertIn("kept", r.stderr, f)
            self.assertTrue(os.path.exists(os.path.join(self.clone, f)), f)
            os.remove(os.path.join(self.clone, f))
        # Ignored files (a test run's caches) are not work. Once its terminal is gone, it is still closed by name.
        write(os.path.join(self.clone, "ignored.txt"), "cache\n")
        r = self.run_sh([self.script, "--close", "child"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone)); self.assertNotIn("agents", self.worktrees())

    def test_force_never_overrides_ownership(self):
        self.spawned()
        self.git("worktree", "move", self.clone, os.path.join(self.tmp, "moved"))
        write(os.path.join(self.clone, "someone-elses.txt"), "x\n")
        r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("(moved?)", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "someone-elses.txt")))

    def test_a_relative_gitdir_registration(self):
        self.spawned()
        entry = os.path.join(self.work, ".git", "worktrees", "child")
        # Git >= 2.48 can write it relative to its own folder (worktree.useRelativePaths); written by hand here,
        # so the git of the test (maybe older) cannot remove it and the --force fallback runs: it must still
        # find that registration (not take the worktree for moved) and remove only it.
        write(os.path.join(entry, "gitdir"), os.path.relpath(os.path.join(self.clone, ".git"), entry) + "\n")
        r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("moved", r.stderr)
        self.assertFalse(os.path.exists(self.clone)); self.assertFalse(os.path.exists(entry))

    def test_a_codex_clone_with_work_in_it_is_kept(self):
        self.codex_clone("child")
        write(os.path.join(self.clone, "notes.txt"), "x\n")
        self.ls({"address": "t7", "name": "child", "agent": "codex", "cwd": self.clone, "state": "finished", "status": None})
        r = self.run_sh([self.script, "--clean"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kept", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "notes.txt")))
        r = self.run_sh([self.script, "--close", "child", "--force"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.clone)); self.assertFalse(os.path.exists(self.clone + ".owner"))

    def test_a_codex_dry_run_deletes_nothing(self):
        self.codex_clone("child")
        r = self.spawn("--agent=codex", "--dry-run")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("a dry run deletes nothing", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.clone, "a.txt")))
        self.assertEqual(self.lines("probe"), [])


if __name__ == "__main__":
    unittest.main()
