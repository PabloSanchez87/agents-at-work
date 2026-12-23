"""Tests of spawn-child.sh --text and issue.sh (--help, --dry-run without a remote, --status,
--close --merged, --no-space). hc, gh, sleep and herdr-window are fakes: nothing is really launched.
"""
import os, subprocess, unittest
from _platform import path_eq, path_in
from _home import home_env

from test_spawn_b2 import FakeHc
from test_scripts_a3 import executable, read
from _marks import slow


@slow
class TestTexto(FakeHc):
    def setUp(self):
        super().setUp()
        self.script = self.copy("spawn-child.sh")
        self.work = os.path.join(self.tmp, "work"); os.makedirs(self.work)
        self.cache = os.path.join(self.home, ".cache", "my-herdr", "briefs")

    def spawn(self, *args):
        return self.run_sh([self.script, "one", self.work, *args], cwd=self.tmp)

    def test_text_writes_minimal_template_and_resolves_parent(self):
        r = self.spawn("--text", "Review the README and tell me what is missing", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        source = read(os.path.join(self.cache, "one.text.md"))
        self.assertIn("## Goal\n\nReview the README and tell me what is missing\n", source)
        self.assertIn("hc send {{PARENT}}", source)
        resolved = read(os.path.join(self.cache, "one.text.resolved.md"))
        self.assertIn('hc send t1 "one: DONE', resolved)
        self.assertNotIn("{{PARENT}}", resolved)
        path_in(self, os.path.join(self.cache, "one.text.resolved.md"), r.stdout)
        self.assertEqual(self.hc_lines("run"), [])
        self.assertNotIn("warning: the brief does not use", r.stderr)

    def test_text_really_spawns_with_the_same_options(self):
        r = self.spawn("--text", "Do something", "--model", "sonnet", "--durable", "--no-wait")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.hc_lines("run")[0]
        self.assertIn("[--keep]", run); self.assertIn("[sonnet]", run)

    def test_effort_is_passed_to_claude(self):
        for form in (("--effort", "high"), ("--effort=high",)):
            r = self.spawn("--text", "Do something", *form, "--no-wait")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("[--effort] [high]", self.hc_lines("run")[-1])
        r = self.spawn("--text", "Do something", "--no-wait")
        self.assertNotIn("--effort", self.hc_lines("run")[-1])         # without it, none is passed

    def test_bad_effort_is_rejected(self):
        r = self.spawn("--text", "Do something", "--effort=huge", "--dry-run")
        self.assertEqual(r.returncode, 2); self.assertIn("--effort must be", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])

    def test_text_template_offers_done_with_concerns(self):
        self.spawn("--text", "Do something", "--dry-run")
        self.assertIn("DONE_WITH_CONCERNS", read(os.path.join(self.cache, "one.text.md")))

    def test_text_with_unfilled_placeholders_is_rejected(self):
        r = self.spawn("--text", "TODO: think about what to do", "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unfilled placeholders", r.stderr)
        r = self.spawn("--text", "Look at {{THIS}}", "--dry-run")
        self.assertEqual(r.returncode, 2)
        for note in ("The file list comes below", "Los archivos: viene abajo"):
            r = self.spawn("--text", note, "--dry-run")
            self.assertEqual(r.returncode, 2, note); self.assertIn("unfilled placeholders", r.stderr)
        # Lowercase Spanish "todo" (= "all") is not a TODO marker.
        self.assertEqual(self.spawn("--text", "Revisa todo el README", "--dry-run").returncode, 0)
        # Ordinary English: "see below" is no placeholder.
        self.assertEqual(self.spawn("--text", "Fix the README; see below for the contract", "--dry-run").returncode, 0)

    def test_text_empty_or_without_value(self):
        self.assertEqual(self.spawn("--text", "  ").returncode, 2)
        r = self.run_sh([self.script, "one", self.work, "--text"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2); self.assertIn("--text needs", r.stderr)

    def test_text_checks_name_and_folder(self):
        r = self.run_sh([self.script, "bad name", self.work, "--text", "x"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2); self.assertIn("invalid name", r.stderr)
        r = self.run_sh([self.script, "one", "/does/not/exist", "--text", "x"], cwd=self.tmp)
        self.assertEqual(r.returncode, 2); self.assertIn("folder does not exist", r.stderr)

    def test_text_equals_form(self):
        r = self.spawn("--text=One line", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("One line", read(os.path.join(self.cache, "one.text.md")))


@slow
class TestIssueC2(FakeHc):
    def setUp(self):
        super().setUp()
        self.script = self.copy("issue.sh")
        g = self.g = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd or self.clone, check=True, capture_output=True,
                                                         env={**home_env(self.home), "GIT_CONFIG_NOSYSTEM": "1"}, timeout=60)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.clone = os.path.join(self.tmp, "project")
        g("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        g("clone", "-q", self.origin, self.clone, cwd=self.tmp)
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        g("push", "-q", "origin", "HEAD:main")
        g("remote", "set-head", "origin", "main")
        # Fake gh: issue view → JSON; pr view → by branch (issue-7 merged, issue-8 open and draft).
        executable(os.path.join(self.bin, "gh"), """#!/bin/sh
echo "gh $*" >> %s
case "$1 $2" in
  "issue view") echo '{"title":"Fix thing","state":"OPEN","url":"u"}' ;;
  "pr view") case "$*" in
      *issue-9*) echo 'no pull requests found for branch "issue-9-none"' >&2; exit 1 ;;
      *issue-6*) echo 'HTTP 502: Bad Gateway' >&2; exit 1 ;;
      *number*) case "$3" in issue-7*) echo "#5 MERGED" ;; issue-8*) echo "#6 OPEN (draft)" ;; esac ;;
      *) case "$3" in issue-7*) echo MERGED ;; issue-8*) echo OPEN ;; esac ;;
    esac ;;
esac
exit 0
""" % self.log)

    def worktree(self, n, branch):
        wt = os.path.join(self.tmp, "wt", branch)
        self.g("worktree", "add", "-q", "--no-track", "-b", branch, wt, "origin/main")
        self.g("config", f"branch.{branch}.my-base", "main")
        return wt

    def test_help_outside_a_repo(self):
        r = self.run_sh([self.script, "--help"], cwd=self.tmp, PATH=self.bin + os.pathsep + "/usr/bin:/bin")
        self.assertEqual(r.returncode, 0, r.stderr)
        for option in ("--status", "--close --merged", "--no-space", "--dry-run", "MY_HERDR_CLAUDE_CONFIG"):
            self.assertIn(option, r.stdout)
        self.assertEqual(self.run_sh([self.script, "-h"], cwd=self.tmp).returncode, 0)

    def test_dry_run_does_not_touch_the_remote(self):
        # No reachable remote: a git fetch would fail.
        self.g("remote", "set-url", "origin", os.path.join(self.tmp, "does-not-exist.git"))
        r = self.run_sh([self.script, "7", "--dry-run"], cwd=self.clone, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("#7 → branch issue-7-fix-thing", r.stdout)
        self.assertEqual(self.hc_lines("run"), [])
        # Without --dry-run it does fetch, and fails.
        r = self.run_sh([self.script, "7"], cwd=self.clone, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(r.returncode, 2); self.assertIn("git fetch origin failed", r.stderr)

    def test_status(self):
        self.worktree(7, "issue-7-one"); wt8 = self.worktree(8, "issue-8-two")
        open(os.path.join(wt8, "dirty.txt"), "w").close()
        self.get("issue-8", {"state": "live", "status": {"app": "claude-code", "state": "working"}})
        r = self.run_sh([self.script, "--status"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stderr)
        l7, l8 = [l for l in r.stdout.splitlines() if l.startswith("#")]
        self.assertEqual(l7, "#7 · agent: no-agent · branch: issue-7-one · PR: #5 MERGED")
        self.assertEqual(l8, "#8 · agent: live/working · branch: issue-8-two · PR: #6 OPEN (draft) · uncommitted changes")

    def test_status_without_issues(self):
        r = self.run_sh([self.script, "--status"], cwd=self.clone)
        self.assertEqual(r.returncode, 0); self.assertIn("no issues in progress", r.stdout)

    def test_close_merged_only_the_merged_ones(self):
        wt7 = self.worktree(7, "issue-7-one"); wt8 = self.worktree(8, "issue-8-two")
        r = self.run_sh([self.script, "--close", "--merged"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(wt7)); self.assertTrue(os.path.exists(wt8))
        self.assertIn("branch issue-7-one deleted (PR merged)", r.stdout)
        self.assertIn("merged closed: 1 · could not close: 0", r.stdout)
        branches = subprocess.run(["git", "branch", "--list", "issue-*"], cwd=self.clone, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout
        self.assertNotIn("issue-7", branches); self.assertIn("issue-8", branches)

    def test_close_merged_respects_uncommitted_changes_and_goes_on(self):
        wt7 = self.worktree(7, "issue-7-one")
        open(os.path.join(wt7, "dirty.txt"), "w").close()
        r = self.run_sh([self.script, "--close", "--merged"], cwd=self.clone)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(os.path.exists(wt7))
        self.assertIn("has uncommitted changes", r.stderr)
        self.assertIn("merged closed: 0 · could not close: 1", r.stdout)

    def test_close_number_still_works(self):
        wt7 = self.worktree(7, "issue-7-one")
        r = self.run_sh([self.script, "--close", "7"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(wt7))
        self.assertEqual(self.run_sh([self.script, "--close", "9"], cwd=self.clone).returncode, 2)
        self.assertEqual(self.run_sh([self.script, "--close"], cwd=self.clone).returncode, 2)

    def test_close_refuses_an_open_pr_and_keeps_worktree_and_agent(self):
        wt8 = self.worktree(8, "issue-8-two")
        self.get("issue-8", {"state": "live", "status": {"app": "claude-code", "state": "idle"}})
        r = self.run_sh([self.script, "--close", "8"], cwd=self.clone)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("PR #6 is open: merge it first (or --force to abandon it)", r.stderr)
        self.assertTrue(os.path.exists(wt8))
        self.assertEqual(self.hc_lines("kill"), [])

    def test_close_force_abandons_an_open_pr(self):
        wt8 = self.worktree(8, "issue-8-two")
        self.get("issue-8", {"state": "live", "status": {"app": "claude-code", "state": "idle"}})
        r = self.run_sh([self.script, "--close", "8", "--force"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(wt8))
        self.assertTrue(self.hc_lines("kill"))
        self.assertIn("branch issue-8-two kept (PR: OPEN)", r.stdout)

    def test_close_without_a_pr_still_works(self):
        wt9 = self.worktree(9, "issue-9-none")
        r = self.run_sh([self.script, "--close", "9"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(wt9))
        self.assertIn("branch issue-9-none deleted (no commits of its own)", r.stdout)

    def test_close_refuses_when_the_pr_cannot_be_read(self):
        wt6 = self.worktree(6, "issue-6-flaky")
        r = self.run_sh([self.script, "--close", "6"], cwd=self.clone)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("cannot read the PR of issue-6-flaky", r.stderr)
        self.assertTrue(os.path.exists(wt6))
        r = self.run_sh([self.script, "--close", "6", "--force"], cwd=self.clone)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("branch issue-6-flaky kept (PR: UNKNOWN)", r.stdout)

    def test_bad_effort_is_rejected(self):
        r = self.run_sh([self.script, "7", "--effort", "huge", "--dry-run"], cwd=self.clone, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(r.returncode, 2); self.assertIn("--effort must be", r.stderr)

    def test_no_space_creates_no_space_even_with_a_window(self):
        executable(os.path.join(self.scripts, "herdr-window"), f"""#!/bin/sh
echo "window $*" >> {self.log}
case "$1" in status) exit 0 ;; do) echo '{{"space":"sp1","tab":"tb1","terminal":"t9"}}' ;; esac
""")
        self.get("issue-7", {"state": "live", "status": {"state": "working"}})
        os.remove(os.path.join(self.hc, "get-issue-7.json"))  # so that 'hc get' fails before launching
        launched = os.path.join(self.tmp, "launched")
        executable(os.path.join(self.bin, "hc"), f"""#!/bin/sh
printf 'hc' >> {self.log}; for a in "$@"; do printf ' [%s]' "$a" >> {self.log}; done; echo >> {self.log}
case "$1" in
  run) touch {launched} ;;
  get) [ -e {launched} ] || exit 1; echo '{{"state":"live","status":{{"state":"working"}}}}' ;;
esac
""")
        r = self.run_sh([self.script, "7", "--no-space", "--model=sonnet", "--effort=low"], cwd=self.clone, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[--model] [sonnet]", self.hc_lines("run")[0])
        self.assertIn("[--effort] [low]", self.hc_lines("run")[0])
        self.assertIn("DONE_WITH_CONCERNS", self.hc_lines("run")[0])
        self.assertNotIn("space.new", self.read_log()); self.assertNotIn("agent.focus", self.read_log())
        self.assertNotIn("herdr.space", self.hc_lines("run")[0])
        self.assertIn("the background (no window)", r.stdout)
        # Without the option, with a window, it does create the space.
        os.remove(launched); self.g("worktree", "remove", "--force", os.path.join(self.home, ".herdr/worktrees/project/issue-7-fix-thing"))
        self.g("branch", "-D", "issue-7-fix-thing")
        r = self.run_sh([self.script, "7"], cwd=self.clone, GIT_CONFIG_NOSYSTEM="1")
        self.assertIn("space.new", self.read_log())


if __name__ == "__main__":
    unittest.main()
