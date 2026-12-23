"""claude/hooks/shared_checkout.py: which commands move HEAD, in which folder, who else is there, and the hook.

Logic is tested in-process with hc and git mocked (a sh fake of hc is not found by Windows Python's subprocess);
only git itself runs for real, in a temp dir."""
import io, json, os, shutil, subprocess, sys, tempfile, unittest
from _platform import rmtree
from unittest import mock
from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import shared_checkout as sc  # noqa: E402

COMMITS = {"main", "feature", "v1.0", "abc1234", "origin/x"}
PATHS = {"README.md", "src", "."}


def mh(cmd):
    w = cmd.split()[1:]
    return sc.moves_head(w[0], w[1:], "/r", is_commit=lambda f, x: x in COMMITS,
                         exists=lambda f, x: x in PATHS, current=lambda f: "feature")


# git in these tests never reads the user's config (commit.gpgsign, core.hooksPath, templates) nor prompts.
GIT_ISOLATION = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}


class GitTmp(unittest.TestCase):
    """A temp dir with a repo; os.environ (read by git() and by the git calls of the code under test) points
    HOME/USERPROFILE into it and isolates git from the user's config."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        p = mock.patch.dict(os.environ, {**home_env(self.tmp), **GIT_ISOLATION}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.repo = make_repo(self.tmp)


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL)


def make_repo(root):
    """A repo on `feat` with README.md and a `main` branch."""
    r = os.path.join(root, "repo")
    git("init", "-q", "-b", "main", r)
    with open(os.path.join(r, "README.md"), "w", encoding="utf-8") as f:
        f.write("x\n")
    os.makedirs(os.path.join(r, "sub"))
    git("-C", r, "add", "README.md")
    git("-C", r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "i")
    git("-C", r, "switch", "-q", "-c", "feat")
    return r


class MovesHead(unittest.TestCase):
    def test_moves(self):
        for c in ["git switch main", "git switch -c new", "git switch -", "git switch --detach abc1234",
                  "git checkout main", "git checkout -b new", "git checkout -B new", "git checkout --orphan o",
                  "git checkout --detach", "git checkout abc1234", "git checkout v1.0", "git checkout -",
                  "git checkout -t origin/x", "git checkout --track=direct origin/x", "git checkout --orphan=o",
                  "git checkout remote-only-branch", "git checkout -q main", "git checkout -f main",
                  "git checkout main --", "git checkout -b n --"]:   # `--` with no paths after it (git reads a branch)
            self.assertTrue(mh(c), c)

    def test_does_not_move(self):
        for c in ["git checkout -- README.md", "git checkout main -- README.md", "git checkout README.md",
                  "git checkout .", "git checkout -p", "git checkout --patch main", "git checkout main src",
                  "git checkout feature", "git checkout", "git status", "git worktree add ../w",
                  "git checkout --", "git checkout feature --"]:
            self.assertFalse(mh(c), c)


class OtherBranchChanges(unittest.TestCase):
    """Commands that also change branch, beyond switch/checkout."""

    def test_moves(self):
        for c in ["git rebase main feature", "git rebase --onto main x feature", "git rebase -s ours main feature",
                  "git rebase --exec 'make' main feature", "git rebase -X theirs main feature",
                  "git bisect start", "git bisect start HEAD v1.0", "git bisect reset", "git bisect good",
                  "git bisect bad abc1234", "git bisect new", "git bisect old", "git bisect skip", "git bisect run make",
                  "git stash branch fix", "git stash branch fix stash@{1}"]:
            self.assertTrue(mh(c), c)

    def test_does_not_move(self):
        for c in ["git rebase main", "git rebase --continue", "git rebase --abort", "git rebase -i HEAD~3",
                  "git rebase --onto main x", "git bisect", "git bisect log", "git bisect visualize",
                  "git bisect terms", "git stash", "git stash pop", "git stash list", "git stash push -m branch"]:
            self.assertFalse(mh(c), c)


class MovesHeadRealGit(GitTmp):
    """The default probes (git rev-parse, the file system) on a real repo."""


    def test_real_probes(self):
        m = lambda *a: sc.moves_head(a[0], list(a[1:]), self.repo)
        self.assertTrue(m("checkout", "main"))
        self.assertFalse(m("checkout", "feat"))         # the branch already checked out
        self.assertFalse(m("checkout", "README.md"))    # an existing path, not a commit
        self.assertTrue(m("checkout", "nothing-like-it"))   # unknown: maybe a remote branch, git decides
        self.assertTrue(m("switch", "main"))

    def test_rebase_bisect_stash_are_judged(self):
        r = [os.path.normpath(self.repo)]
        for c in ["git rebase main feat", "git bisect start 2>&1", "git stash branch fix"]:
            self.assertEqual(sc.head_moves(c, self.repo), r, c)

    def test_redirections_do_not_hide_the_branch(self):
        # segments() keeps redirections as words; they are not positional arguments
        for c in ["git checkout main", "git checkout main 2>&1", "git checkout main 2>&1 | tail -3",
                  "git checkout main 2>/dev/null", "git checkout main > /tmp/x.log 2>&1 && git pull",
                  "git checkout -q main 2>&1", "git checkout main >>x", "git checkout main &>x",
                  "git checkout main </dev/null"]:
            self.assertEqual(sc.head_moves(c, self.repo), [os.path.normpath(self.repo)], c)
        for c in ["git checkout README.md 2>&1", "git checkout feat 2>/dev/null", "git checkout -- x 2>&1"]:
            self.assertEqual(sc.head_moves(c, self.repo), [], c)


class Commands(unittest.TestCase):
    # Fake folders have names of several letters: on native Windows /r would be Git Bash's drive R:.
    def setUp(self):
        p = mock.patch.object(sc, "moves_head", side_effect=lambda sub, args, folder, **k:
                              sub == "switch" or (sub == "checkout" and "--" not in args))
        p.start()
        self.addCleanup(p.stop)

    def test_folders(self):
        n = os.path.normpath
        self.assertEqual(sc.head_moves("git switch x", "/repo"), [n("/repo")])
        self.assertEqual(sc.head_moves("cd /other && git switch x", "/repo"), [n("/other")])
        self.assertEqual(sc.head_moves("cd sub; git switch x", "/repo"), [n("/repo/sub")])
        self.assertEqual(sc.head_moves("git -C /other checkout y", "/repo"), [n("/other")])
        self.assertEqual(sc.head_moves("git -C ../other checkout y", "/repo/a"), [n("/repo/other")])
        self.assertEqual(sc.head_moves("gh pr checkout 12", "/repo"), [n("/repo")])
        self.assertEqual(sc.head_moves("sudo git switch x", "/repo"), [n("/repo")])
        self.assertEqual(sc.head_moves("git switch x && git -C /other switch y", "/repo"),
                         sorted([n("/repo"), n("/other")]))
        self.assertEqual(sc.head_moves("cat <<EOF\ngit switch x\nEOF\ngit status", "/repo"), [])

    def test_shell_keywords_and_groups(self):
        # the command after if/then/else/elif/do/while/until/!/{ is still the command
        r = [os.path.normpath("/repo")]
        for c in ["if git checkout main; then echo ok; fi", "for b in x y; do git checkout $b; done",
                  "{ git checkout main; }", "! git checkout main", "while true; do git switch x; break; done",
                  "until git switch x; do sleep 1; done", "if true; then :; elif git switch x; then :; fi",
                  "if false; then :; else git switch x; fi", "if ! git switch x; then :; fi"]:
            self.assertEqual(sc.head_moves(c, "/repo"), r, c)
        self.assertEqual(sc.head_moves("if git status; then echo switch; fi", "/repo"), [])

    def test_variables_and_cd_minus(self):
        # $VAR in cd / git -C is expanded from the hook's environment; `cd -` or a variable it does
        # not know leaves the folder unknown, and a command there is not judged (no ask)
        n = os.path.normpath
        with mock.patch.dict(os.environ, {**home_env("/home/u"), "MY_SC_REPO": "/srv/repo"}):
            os.environ.pop("MY_SC_UNSET", None)
            self.assertEqual(sc.head_moves("cd $HOME/repo && git checkout main", "/repo"), [n("/home/u/repo")])
            self.assertEqual(sc.head_moves('git -C "${MY_SC_REPO}" switch x', "/repo"), [n("/srv/repo")])
            for c in ["cd - && git switch x", "cd $MY_SC_UNSET && git switch x", 'git -C "$MY_SC_UNSET" switch x',
                      "cd $MY_SC_UNSET && cd sub && git switch x", "cd -; gh pr checkout 1",
                      "cd $MY_SC_UNSET; git -C rel switch x"]:
                self.assertEqual(sc.head_moves(c, "/repo"), [], c)
            self.assertEqual(sc.head_moves("cd - && cd /other && git switch x", "/repo"), [n("/other")])
            self.assertEqual(sc.head_moves("cd $MY_SC_UNSET; git -C /other switch x", "/repo"), [n("/other")])

    def test_gh_spellings(self):
        # gh's built-in alias `co` and the global -R/--repo before the subcommand
        r = [os.path.normpath("/repo")]
        for c in ["gh co 12", "gh -R o/r pr checkout 12", "gh --repo o/r pr checkout 12", "gh --repo=o/r co 3",
                  "gh pr checkout -R o/r 12"]:
            self.assertEqual(sc.head_moves(c, "/repo"), r, c)
        for c in ["gh pr view 12", "gh -R o/r pr view 1", "gh repo clone o/r co", "gh -R"]:
            self.assertEqual(sc.head_moves(c, "/repo"), [], c)

    def test_text_only(self):
        for c in ['git commit -m "then git switch main"', "grep 'git checkout' x", "echo git switch",
                  "git checkout -- a", "git worktree add -b n ../w origin/main", "gh pr view 12 # checkout",
                  "git log 'unclosed"]:
            self.assertEqual(sc.head_moves(c, "/repo"), [], c)

    @unittest.skipUnless(os.name == "nt", "Git Bash drive paths (/d/x) only mean D:/x on native Windows")
    def test_git_bash_drive_paths(self):
        n = os.path.normpath
        self.assertEqual(sc.head_moves("cd /d/Dev/x && git switch y", "C:\\r"), [n("D:/Dev/x")])
        self.assertEqual(sc.head_moves("git -C /c/w checkout y", "D:\\r"), [n("C:/w")])
        self.assertEqual(sc.head_moves("cd sub && git switch y", "/d/r"), [n("D:/r/sub")])
        self.assertEqual(sc.head_moves("git switch y", "D:/r"), [n("D:\\r")])


class Peers(unittest.TestCase):
    LS = {"terminals": [
        {"address": "t1", "agent": "claude-code", "state": "live", "status": "working"},
        {"address": "t2", "agent": "claude-code", "state": "live", "status": "idle"},
        {"address": "t3", "agent": "bun", "state": "live"},
        {"address": "t4", "agent": "codex", "state": "live", "status": "done"},
        {"address": "laptop/t5", "agent": "claude-code", "state": "live", "status": "idle"},
        {"address": "t6", "agent": "claude-code", "state": "finished"},
        {"address": "t7", "agent": "zsh", "state": "live"},
        {"address": "t8", "agent": "codex.exe", "state": "live"},
        {"address": "t9", "agent": "claude-code", "state": "live", "status": "idle"},
        # An agent status with a shell as foreground STILL COUNTS. On native Windows a live claude reports the tab's
        # shell as foreground (tf: seen on the laptop, status working, foreground pwsh.exe), and a tab whose claude
        # quit looks the same, because "Windows and Unix PowerShell do not clear [status] on shell return yet"
        # (reference/herdr-core/skill.md, Status). Foreground cannot tell them apart: fail safe, a stale tab costs
        # one extra question, a hidden live peer is the bug.
        {"address": "ta", "agent": "claude-code", "state": "live", "status": "idle"},
        {"address": "tb", "agent": "claude-code", "state": "live", "status": "working"},
        {"address": "tc", "agent": "claude-code", "state": "live", "status": "done"},
        {"address": "td", "agent": "claude-code", "state": "live", "status": "done"},
        {"address": "te", "agent": "claude-code", "state": "live", "status": "done"},
        {"address": "tf", "agent": "claude-code", "state": "live", "status": "working"}]}
    GET = {"t1": {"address": "t1", "labels": {}, "foreground": {"cwd": "/r"}},
           "t2": {"address": "t2", "name": "reviewer", "parent": "t1", "labels": {}, "foreground": {"cwd": "/r/sub"}},
           "t3": {"address": "t3", "labels": {}, "foreground": {"cwd": "/r"}},
           "t4": {"address": "t4", "labels": {}, "foreground": {"cwd": "/cache/agents/x"}},
           "t7": {"address": "t7", "labels": {}, "foreground": {"cwd": "/r"}},
           "t8": {"address": "t8", "labels": {"my.name": "helper"}, "cwd": "/r"},
           "t9": {"address": "t9", "labels": {}, "foreground": {"cwd": "/elsewhere"}},
           "ta": {"address": "ta", "labels": {}, "foreground": {"name": "pwsh.exe", "cwd": "/r"}},
           "tb": {"address": "tb", "labels": {}, "foreground": {"name": "zsh", "cwd": "/r/sub"}},
           "tc": {"address": "tc", "labels": {}, "status": {"app": "claude-code", "state": "done"},
                  "foreground": {"name": "powershell.EXE", "cwd": "/r"}},
           "td": {"address": "td", "labels": {}, "status": {"app": "claude-code", "state": "done"},
                  "foreground": {"name": "C:\\Program Files\\PowerShell\\7\\pwsh.EXE", "cwd": "/r"}},
           "te": {"address": "te", "labels": {}, "status": {"app": "claude-code", "state": "done"},
                  "foreground": {"argv": ["C:\\Windows\\System32\\cmd.exe"], "cwd": "/r"}},
           "tf": {"address": "tf", "labels": {}, "status": {"app": "claude-code", "state": "working"},
                  "foreground": {"name": "pwsh.exe", "argv": ["pwsh.exe"], "cwd": "/r"}}}
    IDS = {"/r": "/r/.git", "/r/sub": "/r/.git", "/cache/agents/x": "/cache/agents/x/.git", "/elsewhere": None}

    def fake(self, *a):
        return self.LS if a[0] == "ls" else self.GET.get(a[1]) if a[0] == "get" else None

    def run_peers(self, hc, me="t1"):
        with mock.patch.object(sc, "hc_json", side_effect=hc), \
             mock.patch.object(sc, "checkout_id", side_effect=lambda f: self.IDS.get(f)):
            return sc.peers("/r", me)

    def test_peers(self):
        # the child t2 counts (relatives count), t8 is an agent by program name, ta-tf have an agent status and a
        # shell foreground (see the fixture); not: me, a server, codex in its own clone, the other machine,
        # finished, a plain shell, an agent in another folder
        self.assertEqual(self.run_peers(self.fake), [{"address": a, "name": n} for a, n in (
            ("t2", "reviewer"), ("t8", "helper"), ("ta", "ta"), ("tb", "tb"), ("tc", "tc"), ("td", "td"),
            ("te", "te"), ("tf", "tf"))])

    def test_parent_counts(self):
        self.assertIn({"address": "t1", "name": "t1"}, self.run_peers(self.fake, me="t2"))

    def test_hc_down(self):
        self.assertIsNone(self.run_peers(lambda *a: None))
        self.assertIsNone(self.run_peers(lambda *a: {"terminals": "junk"}))

    def test_bad_entries_are_skipped(self):
        ls = {"terminals": [None, "t2", {"address": 5}, {"address": "t2", "agent": "claude-code", "state": "live",
                                                          "status": "idle"}]}
        got = self.run_peers(lambda *a: ls if a[0] == "ls" else {"foreground": "junk", "cwd": ["x"]})
        self.assertEqual(got, [])

    def test_not_a_checkout(self):
        with mock.patch.object(sc, "hc_json", side_effect=self.fake), \
             mock.patch.object(sc, "checkout_id", return_value=None):
            self.assertEqual(sc.peers("/nowhere", "t1"), [])

    def test_time_budget(self):
        # past the run's deadline it stops asking hc: what it found so far, or None (unknown: allow)
        clock = iter([0])
        with mock.patch.object(sc.time, "monotonic", side_effect=lambda: next(clock, 100)), sc.clock(6):
            self.assertIsNone(self.run_peers(self.fake))

    def test_native_path(self):
        self.assertEqual(sc.native_path("/d/Dev-Folder/x", nt=True), "D:/Dev-Folder/x")
        self.assertEqual(sc.native_path("/c", nt=True), "C:/")
        self.assertEqual(sc.native_path("D:\\Dev-Folder\\x", nt=True), "D:\\Dev-Folder\\x")
        self.assertEqual(sc.native_path("/home/x", nt=True), "/home/x")
        self.assertEqual(sc.native_path("/d/x", nt=False), "/d/x")
        self.assertEqual(sc.native_path(None, nt=True), None)


class CheckoutId(GitTmp):
    """Real git: one id per checkout (worktree), the same from any folder inside it."""


    def test_same_and_other_checkout(self):
        wt = os.path.join(self.tmp, "wt")
        git("-C", self.repo, "worktree", "add", "-q", "-b", "other", wt)
        here = sc.checkout_id(self.repo)
        self.assertTrue(here)
        self.assertEqual(sc.checkout_id(os.path.join(self.repo, "sub")), here)
        self.assertEqual(sc.checkout_id(self.repo + os.sep), here)
        self.assertNotEqual(sc.checkout_id(wt), here)
        self.assertIsNone(sc.checkout_id(self.tmp))                      # not a checkout
        self.assertIsNone(sc.checkout_id(os.path.join(self.tmp, "gone")))   # a folder that no longer exists


class Hook(unittest.TestCase):
    def call(self, cmd, found, tool="Bash", env=None, cwd="/r"):
        d = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd}
        with mock.patch.object(sc, "peers", return_value=found), \
             mock.patch.object(sc, "head_moves", side_effect=lambda c, cwd: ["/r"] if "switch" in c else []), \
             mock.patch.object(sc, "worktree_hint", return_value="git worktree add …"), \
             mock.patch.object(sc, "machine", return_value="desktop"), \
             mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"} if env is None else env), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            if env == {}:
                os.environ.pop("HC_TERMINAL_ID", None)
            try:
                sc.decide(d)
            except SystemExit:
                pass
            return out.getvalue()

    def test_asks_naming_the_peer(self):
        h = json.loads(self.call("git switch x", [{"address": "t2", "name": "reviewer"},
                                                  {"address": "t3", "name": "t3"}]))["hookSpecificOutput"]
        self.assertEqual(h["permissionDecision"], "ask")
        self.assertIn("desktop · reviewer (t2), desktop · t3 (t3)", h["permissionDecisionReason"])
        self.assertIn("git worktree add", h["permissionDecisionReason"])
        self.assertIn("/r", h["permissionDecisionReason"])

    def test_silent(self):
        self.assertEqual(self.call("git switch x", []), "")
        self.assertEqual(self.call("git switch x", None), "")      # hc down: allow
        self.assertEqual(self.call("git status", [{"address": "t2", "name": "r"}]), "")
        self.assertEqual(self.call("git switch x", [{"address": "t2", "name": "r"}], tool="Write"), "")
        self.assertEqual(self.call("git switch x", [{"address": "t2", "name": "r"}], env={}), "")   # outside herdr

    def test_no_hc_without_checkout_or_switch(self):
        with mock.patch.object(sc, "hc_json", side_effect=AssertionError("hc called")), \
             mock.patch.object(sc, "head_moves", side_effect=AssertionError("parsed")), \
             mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            sc.decide({"tool_name": "Bash", "tool_input": {"command": "git status && ls"}, "cwd": "/r"})
            sc.decide({"tool_name": "Bash", "tool_input": {"command": 5}, "cwd": "/r"})
            sc.decide({"tool_name": "Bash", "tool_input": "junk"})

    def test_prefilter_lets_gh_co_through(self):
        seen = []
        cmds = ["gh co 12", "git rebase main feat", "git bisect good", "git stash branch x"]
        with mock.patch.object(sc, "head_moves", side_effect=lambda c, cwd: seen.append(c) or []), \
             mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            for c in cmds:
                sc.decide({"tool_name": "Bash", "tool_input": {"command": c}, "cwd": "/r"})
        self.assertEqual(seen, cmds)

    def test_shared_line(self):
        with mock.patch.object(sc, "machine", return_value="desktop"):
            with mock.patch.object(sc, "peers", return_value=[{"address": "t2", "name": "reviewer"}]):
                s = sc.shared_line("/r", "t1")
            self.assertIn("desktop · reviewer (t2)", s)
            self.assertIn("worktree", s)
            for none in ([], None):
                with mock.patch.object(sc, "peers", return_value=none):
                    self.assertEqual(sc.shared_line("/r", "t1"), "")


class WorktreeHint(GitTmp):
    def setUp(self):
        super().setUp()
        self.app = os.path.join(self.tmp, "app")
        os.makedirs(self.app)

    def hint(self, folder=None):
        with mock.patch.dict(os.environ, {"HERDR_APP_HOME": self.app}):
            return sc.worktree_hint(folder or self.repo)

    def test_default_folder_and_repo_name(self):
        h = self.hint(os.path.join(self.repo, "sub"))
        self.assertIn("git worktree add --no-track -b <branch> ~/.herdr/worktrees/repo/<branch> origin/main", h)
        self.assertIn("git -C <that path>", h)

    def test_herdr_setting_and_from_a_worktree(self):
        with open(os.path.join(self.app, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"worktrees": {"directory": "D:\\wt"}}, f)
        wt = os.path.join(self.tmp, "repo-other")
        git("-C", self.repo, "worktree", "add", "-q", "-b", "other", wt)
        git("-C", self.repo, "update-ref", "refs/remotes/origin/dev", "HEAD")
        git("-C", self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/dev")
        # the main repo's name, not the worktree folder's; backslashes would be eaten by Git Bash
        self.assertIn("D:/wt/repo/<branch> origin/dev,", self.hint(wt))


class HookScript(unittest.TestCase):
    """End to end: the real script with the real interpreter. Without HC_TERMINAL_ID it never calls hc."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.env = {**home_env(self.tmp), **GIT_ISOLATION}
        self.env.pop("HC_TERMINAL_ID", None)

    def run_hook(self, data):
        return subprocess.run([sys.executable, "-I", os.path.join(REPO, "claude", "hooks", "shared_checkout.py")],
                              input=data, capture_output=True, text=True, encoding="utf-8", timeout=30,
                              env=self.env)

    def test_fails_open(self):
        for data in ["", "not json", "[1]", json.dumps({"tool_name": "Bash", "tool_input": {"command": "git switch x"},
                                                         "cwd": self.tmp})]:
            r = self.run_hook(data)
            self.assertEqual((r.returncode, r.stdout), (0, ""), (data, r.stderr))


class StartupLine(unittest.TestCase):
    """herdr_context.py puts the shared-checkout line right after the identity line; a failure there costs nothing."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)

    def context(self, shared):
        import herdr_context
        gets = {"t9": {"address": "t9", "parent": "t1", "name": "worker"}, "t1": {"address": "t1", "name": "boss"}}
        run = lambda *c: json.dumps(gets.get(c[2], {})) if c[:2] == ("hc", "get") else ""
        env = home_env(self.tmp)
        env.update(HC_TERMINAL_ID="t9", MY_HERDR_NO_AGENT_LOG="1")
        with mock.patch.object(herdr_context, "run", side_effect=run), \
             mock.patch.object(sc, "shared_line", side_effect=shared), \
             mock.patch.dict(os.environ, env, clear=True), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(herdr_context.main(), 0)
        return out.getvalue().splitlines()

    def test_line_after_identity(self):
        lines = self.context(lambda folder, me: f"Also working in this checkout: x ({me}).")
        self.assertIn("worker", lines[1])
        self.assertEqual(lines[2], "Also working in this checkout: x (t9).")

    def test_failure_or_nothing(self):
        def boom(folder, me):
            raise RuntimeError("hc broke")
        for shared in (boom, lambda folder, me: ""):
            lines = self.context(shared)
            self.assertFalse(any("checkout" in x for x in lines), lines)
            self.assertIn("CHILD agent of t1", "\n".join(lines))


class Deadline(unittest.TestCase):
    """One hard deadline per run, shared by every folder and call; each subprocess gets
    min(its own timeout, the time left), and none starts once the time is up."""

    def timeouts(self, left, fn, *args):
        seen = []
        def run(*a, **k):
            seen.append(k.get("timeout"))
            return subprocess.CompletedProcess(a, 1, "", "")
        now = [1000.0]
        with mock.patch.object(sc.time, "monotonic", side_effect=lambda: now[0]), \
             mock.patch.object(sc.subprocess, "run", side_effect=run):
            with sc.clock(left):
                fn(*args)
        return seen

    def test_calls_are_cut_to_the_time_left(self):
        self.assertEqual(self.timeouts(2, sc._git, "/r", "status"), [2])
        self.assertEqual(self.timeouts(2, sc.hc_json, "ls"), [2])
        self.assertEqual(self.timeouts(30, sc._git, "/r", "status"), [5])   # never more than its own

    def test_nothing_starts_when_the_time_is_up(self):
        self.assertEqual(self.timeouts(0, sc._git, "/r", "status"), [])
        self.assertEqual(self.timeouts(0, sc.hc_json, "ls"), [])
        with sc.clock(0):
            self.assertIsNone(sc._git("/r", "status"))
            self.assertIsNone(sc.hc_json("ls"))

    def test_no_deadline_outside_a_run(self):
        self.assertIsNone(sc._deadline)
        with sc.clock(3):
            self.assertIsNotNone(sc._deadline)
        self.assertIsNone(sc._deadline)

    def test_one_deadline_for_every_folder_of_a_hook_run(self):
        seen = []
        with mock.patch.object(sc, "head_moves", return_value=["/a", "/b"]), \
             mock.patch.object(sc, "peers", side_effect=lambda f, me: seen.append(sc._deadline) or []), \
             mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            sc.decide({"tool_name": "Bash", "tool_input": {"command": "git switch x"}, "cwd": "/r"})
        self.assertEqual(len(seen), 2)
        self.assertIsNotNone(seen[0])
        self.assertEqual(seen[0], seen[1])
        self.assertIsNone(sc._deadline)

    def test_start_up_line_has_its_own_short_deadline(self):
        seen = []
        with mock.patch.object(sc, "peers", side_effect=lambda f, me: seen.append(sc._deadline - sc.time.monotonic())):
            sc.shared_line("/r", "t1")
        self.assertTrue(0 < seen[0] <= sc.STARTUP_BUDGET, seen)
        self.assertLess(sc.STARTUP_BUDGET, sc.BUDGET)
        with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
            hooks = [h for g in json.load(f)["hooks"]["PreToolUse"] for h in g["hooks"]]
        timeout = next(h["timeout"] for h in hooks if "shared_checkout.py" in h["command"])
        self.assertLessEqual(sc.BUDGET + 2, timeout)   # room for Python's start-up (slow on native Windows)
