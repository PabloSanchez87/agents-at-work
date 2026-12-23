"""Tests of scripts/fric.sh (privacy) and of the same rule in agent_log.py and
herdr_context.py. Everything in temporary repos with a bare remote: never in the real repo."""
import os, shutil, subprocess, sys, tempfile, time, unittest
from _platform import path_eq, path_in, SH, executable, rmtree
try:
    import pty
except ImportError:  # native Windows: no pseudo-terminals
    pty = None
from _home import home_env

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import agent_log, preferences  # noqa: E402
from unittest import mock  # noqa: E402
from _marks import slow

EMAIL = "me@personal.example"


class Base(unittest.TestCase):
    TRACKED = True

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        t = self.tmp
        stubs = os.path.join(t, "bin")
        os.makedirs(stubs)
        for n in ("hc", "herdr-app", "herdr-window"):  # no real herdr
            executable(os.path.join(stubs, n), "#!/bin/sh\nexit 1\n")
        gconf = os.path.join(t, "gitconfig")
        with open(gconf, "w", encoding="utf-8") as f:  # no global email: the only email is the repo's local one
            f.write("[user]\n\tname = Test\n[init]\n\tdefaultBranch = main\n")
        self.env = home_env(t, {
            "PATH": stubs + os.pathsep + os.environ["PATH"], "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": os.path.join(t, "conf"), "XDG_CACHE_HOME": os.path.join(t, "cache"),
            "GIT_CONFIG_GLOBAL": gconf, "GIT_CONFIG_NOSYSTEM": "1",
        })
        self.origin = os.path.join(t, "origin.git")
        self.work = os.path.join(t, "work")
        os.makedirs(os.path.join(self.work, "scripts"))
        for s in ("fric.sh", "retro.py", "preferences.py"):
            shutil.copy(os.path.join(REPO, "scripts", s), os.path.join(self.work, "scripts", s))
        if self.TRACKED:    # a computer from before preferences: its checkout tracks feedback/
            os.makedirs(os.path.join(self.work, "feedback"))
            with open(os.path.join(self.work, "feedback", "README"), "w", encoding="utf-8") as f:
                f.write("notes\n")
        with open(os.path.join(self.work, ".gitignore"), "w", encoding="utf-8") as f:
            f.write("__pycache__/\n")
        self.git("init", "-q", cwd=self.work)
        self.git("config", "--local", "user.email", EMAIL)
        self.git("add", ".")
        self.git("commit", "-qm", "start")
        self.git("init", "-q", "--bare", self.origin, cwd=t)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-qu", "origin", "main")

    def tearDown(self):
        rmtree(self.tmp)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env, check=True,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout

    def fric(self, *args, tty=False, stdin=""):
        cmd = [*SH, os.path.join(self.work, "scripts", "fric.sh"), *args]
        if not tty:
            r = subprocess.run(cmd, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=180)
            return r.returncode, r.stdout + r.stderr
        if pty is None:
            self.skipTest("POSIX only: needs a pseudo-terminal (pty)")
        master, slave = pty.openpty()
        p = subprocess.Popen(cmd, env=self.env, stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        os.close(slave)
        if stdin:
            os.write(master, stdin.encode())
        out, _ = p.communicate(timeout=30)
        os.close(master)
        return p.returncode, out

    def machine(self, name):
        return self.fric("--machine", name)

    def pending(self):
        return self.git("log", "--format=%s", "@{u}..HEAD").split("\n")[:-1]

    def remote(self):
        return self.git("rev-parse", "main", cwd=self.origin).strip()

    def wait_remote(self, before, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            if self.remote() != before:
                return True
            time.sleep(0.1)
        return False


@slow
class TestPrivate(Base):
    def test_machine_message_matches_what_it_does(self):
        # personal and server push on their own: the message must say so (it used to say "private")
        for name in ("personal", "server"):
            rc, out = self.machine(name)
            self.assertIn("Public machine", out, name)
        rc, out = self.machine("work")
        self.assertIn("Private machine", out)

    def test_prints_the_full_path_it_writes_to(self):
        self.machine("work")
        rc, out = self.fric("note with a path")
        expected = os.path.join(os.path.realpath(self.work), "feedback", "work", "frictions.md")
        path_in(self, "Recorded in " + expected, out)
        self.assertTrue(os.path.isabs(expected) and os.path.exists(expected))

    def test_format_of_a_new_file(self):
        self.machine("work")
        self.fric("-t", "slow", "something")
        with open(os.path.join(self.work, "feedback", "work", "frictions.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("# Frictions · work\n\nFormat: `date · [type] · note · (context)`."))
        self.assertIn(" · [slow] · something · (src=user; layout=no-window; agents=0; ", text)   # no agent here

    @unittest.skipIf(os.name == "nt", "POSIX only: Python on Windows cannot run the sh stub named hc")
    def test_src_of_a_child_session(self):
        # The real helper with a fake hc: a child named review-… is child:review-, never its name.
        self.src_files()
        executable(os.path.join(self.tmp, "bin", "hc"),
                   '#!/bin/sh\n[ "$1" = get ] && echo \'{"address": "t7", "parent": "t1", "name": "review-acme"}\'\nexit 0\n')
        self.machine("work")
        self.env.update(CLAUDECODE="1", HC_TERMINAL_ID="t7")
        try:
            self.fric("-t", "slow", "from a child")
        finally:
            del self.env["CLAUDECODE"], self.env["HC_TERMINAL_ID"]
        with open(os.path.join(self.work, "feedback", "work", "frictions.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(" · [slow] · from a child · (src=child:review-; ", text)
        self.assertNotIn("acme", text)

    def src_files(self):
        shutil.copy(os.path.join(REPO, "scripts", "agent_log.py"), os.path.join(self.work, "scripts", "agent_log.py"))
        os.makedirs(os.path.join(self.work, "claude", "hooks"), exist_ok=True)
        shutil.copy(os.path.join(REPO, "claude", "hooks", "peers.py"), os.path.join(self.work, "claude", "hooks", "peers.py"))

    def test_src_of_an_agent_session(self):
        # The real helper, not its fallback: an agent with no herdr terminal is a main session.
        self.src_files()
        self.machine("work")
        self.env["CLAUDECODE"] = "1"
        try:
            self.fric("-t", "slow", "from an agent")
        finally:
            del self.env["CLAUDECODE"]
        with open(os.path.join(self.work, "feedback", "work", "frictions.md"), encoding="utf-8") as f:
            self.assertIn(" · [slow] · from an agent · (src=main; ", f.read())

    def test_work_is_private_and_does_not_push(self):
        _, out = self.machine("work")
        self.assertIn("Private", out)
        before = self.remote()
        rc, out = self.fric("-t", "annoying", "something slow")
        self.assertEqual(rc, 0, out)
        self.assertIn("stays local", out)
        self.assertIn("server", out)
        self.assertEqual(len(self.pending()), 1)
        time.sleep(0.5)
        self.assertEqual(self.remote(), before)

    def test_any_name_or_work_is_private(self):
        for n in ("Work", "office-pc", "other"):
            self.machine(n)
            rc, out = self.fric("note from " + n)
            self.assertIn("stays local", out, n)

    def test_old_types_are_rejected(self):
        self.machine("work")
        rc, out = self.fric("-t", "molesta", "x")
        self.assertEqual(rc, 2)
        self.assertIn("invalid type", out)

    def test_unknown_option_is_not_a_note(self):
        # `fric --count` recorded and pushed the note "--count"
        self.machine("work")
        for args in (("--count",), ("-x", "note"), ("-t", "note", "--bogus")):
            rc, out = self.fric(*args)
            self.assertEqual(rc, 2, args)
            self.assertIn("unknown option", out, args)
        rc, out = self.fric("--", "-starts with a dash")
        self.assertEqual(rc, 0, out)
        self.assertIn("stays local", out)

    def test_private_forced_on_server(self):
        self.machine("server")
        self.env["MY_HERDR_PRIVATE"] = "1"
        _, out = self.fric("note")
        self.assertIn("stays local", out)

    def test_without_local_email_no_commit(self):
        self.git("config", "--local", "--unset", "user.email")
        _, out = self.machine("work")
        self.assertIn("config user.email", out)
        rc, out = self.fric("a note")
        self.assertEqual(rc, 0, out)
        self.assertIn("without a commit", out)
        self.assertEqual(self.pending(), [])
        # the note is written in the file, without a commit
        with open(os.path.join(self.work, "feedback", "work", "frictions.md"), encoding="utf-8") as f:
            self.assertIn("a note", f.read())

    # A fric commit on a feature branch went out with
    # its pull request. fric commits on the default branch itself, without touching the work tree.
    def log1(self, ref):
        return self.git("log", "-1", "--format=%s", ref).strip()

    def show(self, ref, path="feedback/work/frictions.md"):
        return self.git("show", f"{ref}:{path}")

    def test_private_on_a_feature_branch_commits_on_main(self):
        self.machine("work")
        self.git("switch", "-qc", "feat", "origin/main")
        self.git("push", "-qu", "origin", "feat")
        before = self.remote()
        rc, out = self.fric("-t", "annoying", "first note")
        self.assertEqual(rc, 0, out)
        self.assertIn("Committed on main, not on feat", out)
        self.assertIn("stays local", out)
        self.assertEqual(self.log1("feat"), "start")
        self.assertEqual(self.log1("main"), "fric(work): first note")
        self.assertIn("first note", self.show("main"))
        self.assertEqual(self.git("status", "--porcelain"), "")       # the work tree is untouched
        self.assertEqual(self.git("diff", "main~1", "main", "--name-only"), "feedback/work/frictions.md\n")
        time.sleep(0.5)
        self.assertEqual(self.remote(), before)                       # private: nothing pushed
        # Local main already has an unpushed fric commit: the next one goes on top, keeping both notes;
        # switching to main still works (nothing left in the work tree).
        rc, out = self.fric("second note")
        self.assertEqual(rc, 0, out)
        text = self.show("main")
        self.assertIn("first note", text); self.assertIn("second note", text)
        self.assertEqual(text.count("# Frictions · work"), 1)
        self.assertEqual(self.git("log", "--format=%s", "origin/main..main").split("\n")[:-1],
                         ["fric(work): second note", "fric(work): first note"])
        self.git("switch", "-q", "main")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_feature_branch_with_its_own_version_of_the_file(self):
        # The branch has an older copy of the file and main a newer one: main keeps its lines and gets only
        # the new note; the branch's file is put back as it was.
        self.machine("work")
        self.fric("on main")                                          # committed on main
        self.git("switch", "-qc", "feat", "main~1")
        path = os.path.join(self.work, "feedback", "work", "frictions.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Frictions · work\n\nFormat: `date · [type] · note · (context)`. Written by `fric`.\n\n"
                    "2026-01-01 10:00 · [note] · old branch note · (x)\n")
        self.git("add", "-A"); self.git("commit", "-qm", "branch copy")
        rc, out = self.fric("from the branch")
        self.assertEqual(rc, 0, out)
        text = self.show("main")
        self.assertIn("on main", text); self.assertIn("from the branch", text)
        self.assertNotIn("old branch note", text)                     # only the note's own line
        with open(path, encoding="utf-8") as f:
            self.assertEqual(self.show("feat"), f.read())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_default_branch_is_origin_head_and_detached_commits_there_too(self):
        self.machine("work")
        self.git("remote", "set-head", "origin", "main")
        self.git("switch", "-qc", "master")       # main is the default here, so master is a feature branch
        rc, out = self.fric("on master")
        self.assertIn("Committed on main, not on master", out)
        self.assertEqual(self.log1("master"), "start")
        self.assertEqual(self.log1("main"), "fric(work): on master")
        self.git("switch", "-q", "--detach", "origin/main")
        rc, out = self.fric("detached")
        self.assertIn("not on this detached HEAD", out)
        self.assertEqual(self.log1("main"), "fric(work): detached")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_resolve_on_a_feature_branch_commits_on_main(self):
        self.machine("work")
        self.fric("a friction")
        line = [l for l in self.show("main").splitlines() if "a friction" in l][0]
        fid = __import__("hashlib").sha1(line.strip().encode()).hexdigest()[:6]
        self.git("switch", "-qc", "feat")
        rc, out = self.fric("--resolve", fid, "fixed")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.log1("feat"), "fric(work): a friction")
        self.assertEqual(self.log1("main"), f"fric(work): resolved {fid}", out)
        self.assertIn(f"{fid} · ", self.show("main", "feedback/work/resolved.md"))
        self.assertFalse(os.path.exists(os.path.join(self.work, "feedback", "work", "resolved.md")))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def ids(self, *notes):
        tree = self.git("ls-tree", "-r", "--name-only", "main")
        lines = [l for p in ("feedback/work/frictions.md", "feedback/other/frictions.md") if p in tree
                 for l in self.show("main", p).splitlines()]
        return [__import__("hashlib").sha1(l.strip().encode()).hexdigest()[:6] for n in notes for l in lines if f"· {n} ·" in l]

    def test_resolve_and_cause_take_several_ids_in_one_commit(self):
        # Several ids (of two machines) in one commit on main, from a feature branch too.
        self.machine("other")
        self.fric("first one")
        self.machine("work")
        self.fric("second one")
        self.fric("third one")
        a, b, c = self.ids("first one", "second one", "third one")
        self.git("switch", "-qc", "feat")
        main = self.git("rev-parse", "main").strip()
        rc, out = self.fric("--resolve", a, b, "fixed in PR #1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.log1("main"), f"fric(other): resolved {a} {b}", out)
        self.assertEqual(self.git("rev-parse", "main~1").strip(), main)          # one commit
        self.assertIn(f"{a} · ", self.show("main", "feedback/other/resolved.md"))
        self.assertIn(f"{b} · ", self.show("main", "feedback/work/resolved.md"))
        self.assertIn(" · fixed in PR #1\n", self.show("main", "feedback/work/resolved.md"))
        rc, out = self.fric("--cause", "node-path-wsl", b, c)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.log1("main"), f"fric(work): cause node-path-wsl for {b} {c}", out)
        causes = self.show("main", "feedback/work/causes.md")
        self.assertIn(f"{b} · node-path-wsl · ", causes)
        self.assertIn(f"{c} · node-path-wsl · ", causes)
        self.assertEqual(self.git("status", "--porcelain"), "")
        main = self.git("rev-parse", "main").strip()
        rc, out = self.fric("--cause", "Bad_Slug", b)                             # nothing written, no commit
        self.assertNotEqual(rc, 0)
        self.assertIn("invalid cause", out)
        rc, out = self.fric("--resolve", c, "abcdef", "x")                         # all or nothing: abcdef is no note
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.git("rev-parse", "main").strip(), main)

    def test_resolve_path_with_brackets_is_not_globbed(self):
        # The printed path went through glob expansion; feedback/[w]ork matched feedback/work.
        self.machine("[w]ork")
        self.fric("bracket note")
        line = [l for l in self.show("main", "feedback/[w]ork/frictions.md").splitlines() if "bracket note" in l][0]
        fid = __import__("hashlib").sha1(line.strip().encode()).hexdigest()[:6]
        decoy = os.path.join(self.work, "feedback", "work", "resolved.md")
        os.makedirs(os.path.dirname(decoy))
        with open(decoy, "w", encoding="utf-8") as f:
            f.write("# tracked\n")
        self.git("add", decoy); self.git("commit", "-qm", "fric(work): decoy")
        with open(decoy, "a", encoding="utf-8") as f:
            f.write("a pending edit that must not be committed\n")
        rc, out = self.fric("--resolve", fid, "fixed")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{fid} · ", self.show("main", "feedback/[w]ork/resolved.md"))
        self.assertNotIn("pending edit", self.show("main", "feedback/work/resolved.md"))
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")         # not even staged by the glob

    def test_malformed_id_and_failed_commit_fail(self):
        self.machine("work")
        self.fric("one note")
        (a,) = self.ids("one note")
        rc, out = self.fric("--resolve", a, "456defg", "fixed in PR #1")         # a mistyped second id
        self.assertEqual(rc, 2, out)
        self.assertIn("invalid id: 456defg", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "feedback", "work", "resolved.md")))
        executable(os.path.join(self.work, ".git", "hooks", "pre-commit"), "#!/bin/sh\nexit 1\n")
        rc, out = self.fric("--resolve", a, "fixed")                              # the commit is rejected
        self.assertNotEqual(rc, 0, out)
        self.assertIn("the commit failed", out)

    def test_off_branch_cause_keeps_feature_drafts_and_reassignments(self):
        self.machine("work")
        self.fric("some note")
        (a,) = self.ids("some note")
        self.git("switch", "-qc", "feat")
        draft = os.path.join(self.work, "feedback", "work", "causes.md")
        with open(draft, "w", encoding="utf-8") as f:
            f.write("abcdef · draft-cause · 2026-01-01 00:00:00\n")
        self.git("add", draft); self.git("commit", "-qm", "draft on the branch")
        for c in ("zsh-words", "node-path-wsl", "zsh-words"):                   # given back within a second or two
            rc, out = self.fric("--cause", c, a)
            self.assertEqual(rc, 0, out)
        causes = self.show("main", "feedback/work/causes.md")
        self.assertNotIn("draft-cause", causes)                                   # the branch's own version stays there
        mine = [l for l in causes.splitlines() if l.startswith(a)]
        self.assertEqual(len(mine), 3, causes)
        self.assertIn(" · zsh-words · ", mine[-1])

    def test_off_branch_takes_only_the_requested_rows(self):
        # An uncommitted row (my-retro cause run by hand on the branch) must not ride along.
        self.machine("work")
        self.fric("note one"); self.fric("note two")
        a, b = self.ids("note one", "note two")
        self.git("switch", "-qc", "feat")
        r = subprocess.run([sys.executable, "-I", os.path.join(self.work, "scripts", "retro.py"), "cause", "zsh-words", a],
                           env=self.env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        rc, out = self.fric("--cause", "node-path-wsl", b)
        self.assertEqual(rc, 0, out)
        causes = self.show("main", "feedback/work/causes.md")
        self.assertIn(f"{b} · node-path-wsl · ", causes)
        self.assertNotIn(a, causes)                                               # the draft row stays out of main
        with open(os.path.join(self.work, "feedback", "work", "causes.md"), encoding="utf-8") as f:
            left = f.read()
        self.assertIn(f"{a} · zsh-words · ", left)                               # ... and stays in the file
        self.assertNotIn(b, left)

    def test_failed_off_branch_commit_exits_non_zero(self):
        self.machine("work")
        self.fric("a note")
        (a,) = self.ids("a note")
        self.git("switch", "-qc", "feat")
        self.git("worktree", "add", "-q", os.path.join(self.tmp, "main-wt"), "main")   # main is checked out elsewhere
        rc, out = self.fric("--resolve", a, "fixed")
        self.assertNotEqual(rc, 0, out)
        self.assertIn("saved without a commit", out)

    def test_mark_retro_commits_retros_md_on_main(self):
        # my-retro mark only wrote retros.md: it was left uncommitted on both machines.
        self.machine("work")
        self.git("switch", "-qc", "feat")
        rc, out = self.fric("--mark-retro")
        self.assertEqual(rc, 0, out)
        self.assertIn("Retro recorded in feedback/work/retros.md", out)
        self.assertTrue(self.log1("main").startswith("fric(work): retro mark "), self.log1("main"))
        self.assertIn("Written by `my-retro mark`", self.show("main", "feedback/work/retros.md"))
        self.assertEqual(self.log1("feat"), "start")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_main_checked_out_elsewhere_or_missing_saves_without_commit(self):
        self.machine("work")
        self.git("switch", "-qc", "feat")
        other = os.path.join(self.tmp, "other-wt")
        self.git("worktree", "add", "-q", other, "main")
        rc, out = self.fric("blocked note")
        self.assertEqual(rc, 0, out)
        self.assertIn("main is checked out in another worktree: saved without a commit", out)
        self.assertEqual(self.log1("main"), "start")
        self.git("worktree", "remove", "--force", other)
        self.git("branch", "-qm", "main", "trunk")                    # no main, master nor origin/HEAD
        self.git("switch", "-q", "feat")
        rc, out = self.fric("no default")
        self.assertIn("there is no local default branch: saved without a commit", out)
        with open(os.path.join(self.work, "feedback", "work", "frictions.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("blocked note", text); self.assertIn("no default", text)

    def test_startup_context_counts_notes_on_main_from_a_branch(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ctx", os.path.join(REPO, "claude", "hooks", "herdr_context.py"))
        c = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(c)
        self.machine("work")
        self.git("switch", "-qc", "feat")
        self.git("commit", "-q", "--allow-empty", "-m", "fric(work): not a note on main")
        self.assertEqual(c.unpushed_fric_notes(self.work), 0)
        self.fric("one"); self.fric("two")
        self.assertEqual(c.unpushed_fric_notes(self.work), 2)       # on main, seen from feat
        self.git("remote", "set-head", "origin", "main")
        self.assertEqual(c.unpushed_fric_notes(self.work), 2)
        self.assertEqual(c.unpushed_fric_notes(self.tmp), 0)        # not a repo: no error

    def test_rebase_or_bisect_in_progress_saves_without_commit(self):
        self.machine("work")
        # A git pull --rebase stopped on a conflict in another worktree: main is detached there.
        other = os.path.join(self.tmp, "other-wt")
        self.git("switch", "-qc", "feat")
        self.git("worktree", "add", "-q", other, "main")
        for branch, text in (("up", "theirs"), ("main", "ours")):
            if branch == "up":
                self.git("switch", "-qc", "up", "main", cwd=other)
            else:
                self.git("switch", "-q", "main", cwd=other)
            with open(os.path.join(other, "x.txt"), "w", encoding="utf-8") as f:
                f.write(text + "\n")
            self.git("add", "x.txt", cwd=other); self.git("commit", "-qm", text, cwd=other)
        r = subprocess.run(["git", "rebase", "up"], cwd=other, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertNotEqual(r.returncode, 0, "the rebase should stop on the conflict")
        main_before = self.git("rev-parse", "main").strip()
        rc, out = self.fric("during the rebase")
        self.assertEqual(rc, 0, out)
        self.assertIn("a rebase or bisect is in progress: saved without a commit", out)
        self.assertEqual(self.git("rev-parse", "main").strip(), main_before)
        self.git("rebase", "--abort", cwd=other)
        self.git("worktree", "remove", "--force", other)
        # A bisect in this very worktree.
        os.remove(os.path.join(self.work, "feedback", "work", "frictions.md"))
        self.git("bisect", "start")
        rc, out = self.fric("during a bisect")
        self.assertIn("a rebase or bisect is in progress", out)
        self.assertEqual(self.git("rev-parse", "main").strip(), main_before)

    def test_uncommitted_edits_of_the_file_are_never_thrown_away(self):
        self.machine("work")
        self.fric("one"); self.fric("two")                             # committed on main
        self.git("switch", "-qc", "feat")
        path = os.path.join(self.work, "feedback", "work", "frictions.md")
        with open(path, encoding="utf-8") as f:
            kept = [l for l in f if " · one · " not in l]              # a line removed by hand
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(kept)
        main_before = self.git("rev-parse", "main").strip()
        rc, out = self.fric("three")
        self.assertEqual(rc, 0, out)
        self.assertIn("has uncommitted changes besides new lines: saved without a commit", out)
        self.assertEqual(self.git("rev-parse", "main").strip(), main_before)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(" · one · ", text); self.assertIn("three", text)   # the edit and the note, both kept

    def test_crlf_file_adds_only_the_note(self):
        self.machine("work")
        with open(os.path.join(self.work, ".gitattributes"), "w", encoding="utf-8") as f:
            f.write("* text=auto eol=lf\n")                         # as this repo's .gitattributes
        self.git("add", ".gitattributes"); self.git("commit", "-qm", "attributes")
        self.fric("one")
        self.git("switch", "-qc", "feat")
        path = os.path.join(self.work, "feedback", "work", "frictions.md")
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:                                    # saved by a Windows editor
            f.write(data.replace(b"\n", b"\r\n"))
        rc, out = self.fric("two")
        self.assertEqual(rc, 0, out)
        self.assertIn("Committed on main", out)
        text = self.show("main")
        self.assertNotIn("\r", text)
        self.assertEqual(text.count("# Frictions · work"), 1)
        self.assertEqual(text.count(" · one · "), 1)
        self.assertIn(" · two · ", text)

    def test_review_pushes_main_from_a_feature_branch(self):
        self.machine("work")
        self.git("switch", "-qc", "feat")
        self.git("commit", "-q", "--allow-empty", "-m", "work in progress")
        self.fric("a note")
        before = self.remote()
        rc, out = self.fric("--push", tty=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("Pushed.", out)
        self.assertNotEqual(self.remote(), before)
        self.assertEqual(self.git("log", "-1", "--format=%s", "origin/main").strip(), "fric(work): a note")
        self.assertNotIn("feat", self.git("branch", "-r"))           # the feature branch is not pushed

    def test_push_and_review_need_a_terminal(self):
        self.machine("work")
        self.fric("a note")
        before = self.remote()
        for arg in ("--push", "--review"):
            rc, out = self.fric(arg)
            self.assertNotEqual(rc, 0, arg)
            self.assertIn("terminal", out)
        self.assertEqual(self.remote(), before)

    def test_push_with_a_terminal(self):
        self.machine("work")
        self.fric("a note")
        before = self.remote()
        rc, out = self.fric("--push", tty=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("Pushed", out)
        self.assertNotEqual(self.remote(), before)

    def test_review_asks_and_respects_no(self):
        self.machine("work")
        self.fric("a note")
        before = self.remote()
        rc, out = self.fric("--review", tty=True, stdin="n\n")
        self.assertIn("Nothing pushed", out)
        self.assertEqual(self.remote(), before)
        rc, out = self.fric("--review", tty=True, stdin="y\n")
        self.assertIn("Pushed", out)
        self.assertNotEqual(self.remote(), before)

    def test_review_refuses_another_author(self):
        self.machine("work")
        self.git("config", "--local", "user.email", "me@company.example")
        self.fric("note with the company email")
        self.git("config", "--local", "user.email", EMAIL)
        before = self.remote()
        rc, out = self.fric("--push", tty=True)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("another author", out)
        self.assertEqual(self.remote(), before)

    def test_review_refuses_without_local_email(self):
        self.machine("work")
        self.fric("note")
        self.git("config", "--local", "--unset", "user.email")
        rc, out = self.fric("--push", tty=True)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("no email of its own", out)

    def test_review_refuses_if_it_touches_outside_feedback(self):
        self.machine("work")
        with open(os.path.join(self.work, "other.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        self.git("add", "other.txt")
        self.git("commit", "-qm", "fric(work): disguised")  # fric subject, file outside
        rc, out = self.fric("--push", tty=True)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("outside feedback", out)

    def test_private_from_the_terminal_asks_when_recording(self):
        self.machine("work")
        before = self.remote()
        rc, out = self.fric("a note", tty=True, stdin="y\n")
        self.assertIn("Push this to GitHub?", out)
        self.assertIn("Pushed", out)
        self.assertNotEqual(self.remote(), before)

    def test_personal_pushes_on_its_own(self):
        self.machine("personal")
        before = self.remote()
        rc, out = self.fric("note from personal")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.wait_remote(before), "personal did not push the note")


@slow
class TestPublicOnABranch(Base):
    def test_personal_on_a_feature_branch_pushes_main_only(self):
        self.machine("personal")
        self.git("switch", "-qc", "feat")
        self.git("commit", "-q", "--allow-empty", "-m", "work in progress")
        before = self.remote()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assertIn("Committed on main, not on feat", out)
        self.assertTrue(self.wait_remote(before), out)
        self.assertEqual(self.git("log", "-1", "--format=%s", "main", cwd=self.origin).strip(), "fric(personal): public note")
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "work in progress")
        self.assertEqual(self.git("status", "--porcelain"), "")


@slow
class TestPublicStaleMain(Base):
    def test_note_goes_on_top_of_the_upstream_when_main_is_behind(self):
        # A branch made from origin/main with local main never pulled; the
        # note went on the old main and the push was rejected (only fric.log knew).
        self.machine("personal")
        clone = os.path.join(self.tmp, "clone")
        self.git("clone", "-q", self.origin, clone, cwd=self.tmp)
        self.git("config", "user.email", EMAIL, cwd=clone)
        self.git("commit", "-q", "--allow-empty", "-m", "from the other PC", cwd=clone)
        self.git("push", "-q", "origin", "main", cwd=clone)
        self.git("fetch", "-q")
        self.git("switch", "-qc", "feat", "origin/main")
        before = self.remote()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.wait_remote(before), out)
        self.assertEqual(self.git("log", "--format=%s", "-2", "main", cwd=self.origin).split("\n")[:2],
                         ["fric(personal): public note", "from the other PC"])
        self.assertEqual(self.git("rev-parse", "main").strip(), self.remote())

    def other_pc_pushes(self):
        clone = os.path.join(self.tmp, "clone")
        self.git("clone", "-q", self.origin, clone, cwd=self.tmp)
        self.git("config", "user.email", EMAIL, cwd=clone)
        self.git("commit", "-q", "--allow-empty", "-m", "from the other PC", cwd=clone)
        self.git("push", "-q", "origin", "main", cwd=clone)

    def assert_pushed_without_touching_main(self, out, notes):
        # The notes reach origin on top of the other PC's commit; local main and any stash stay as
        # they were, and one line says how to update main.
        self.assertEqual(self.git("log", "--format=%s", "-%d" % (len(notes) + 1), "main", cwd=self.origin).split("\n")[:-1],
                         [f"fric(personal): {n}" for n in reversed(notes)] + ["from the other PC"])
        self.assertEqual(self.git("log", "-1", "--format=%s", "main").strip(), f"fric(personal): {notes[-1]}")
        self.assertEqual(self.git("stash", "list"), "")
        self.assertIn("local main was left as it is", out)
        self.assertNotIn("push failed", out)

    def assert_note_only_on_main(self, before):
        # HEAD moved by fric's own note commit and nothing else (not to the rebuilt commit); index == HEAD.
        self.assertEqual(self.git("rev-parse", "HEAD^").strip(), before)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def unpushed_count(self):
        # The start-up hook's own count, in a child with the fixture env (no bytecode in the checkout).
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('ctx', sys.argv[1]); "
                "c = importlib.util.module_from_spec(s); s.loader.exec_module(c); print(c.unpushed_fric_notes(sys.argv[2]))")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, os.path.join(REPO, "claude", "hooks", "herdr_context.py"), self.work],
                           env={**self.env, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return int(r.stdout.strip())

    def test_push_rejected_on_main_rebuilds_the_notes_without_touching_the_tree(self):
        # Never a pull --rebase: with rebase.autoStash (link.sh sets it) and a dirty tree.
        self.machine("personal")
        self.git("config", "rebase.autoStash", "true")
        self.other_pc_pushes()
        with open(os.path.join(self.work, "scripts", "retro.py"), "a", encoding="utf-8") as f:
            f.write("# half done\n")
        head0 = self.git("rev-parse", "HEAD").strip()
        rc, out = self.fric("public note")       # waits for the background push: it holds the output pipe
        self.assertEqual(rc, 0, out)
        self.assert_pushed_without_touching_main(out, ["public note"])
        self.assert_note_only_on_main(head0)
        self.assertIn("# half done", self.git("diff"))                 # the user's change is untouched
        # Main stays behind origin with that note: the next one pushes only itself, no duplicate line.
        head1 = self.git("rev-parse", "HEAD").strip()
        rc, out = self.fric("second note")
        self.assertEqual(rc, 0, out)
        self.assert_pushed_without_touching_main(out, ["public note", "second note"])
        self.assert_note_only_on_main(head1)
        lines = self.git("show", "main:feedback/personal/frictions.md", cwd=self.origin)
        self.assertEqual(lines.count("public note"), 1, lines)
        self.assertEqual(lines.count("second note"), 1, lines)
        # Those notes are upstream already: the start-up context does not count them as unpushed.
        self.assertEqual(self.unpushed_count(), 0)

    def test_push_retry_keeps_a_resolution_in_a_bracket_folder(self):
        # The retry listed feedback/[w]ork/resolved.md unquoted, the shell globbed it to
        # feedback/work/resolved.md, and the resolution was dropped as "already upstream".
        self.machine("[w]ork")
        self.fric("bracket note")
        line = [l for l in self.git("show", "main:feedback/[w]ork/frictions.md").splitlines() if "bracket note" in l][0]
        fid = __import__("hashlib").sha1(line.strip().encode()).hexdigest()[:6]
        os.makedirs(os.path.join(self.work, "feedback", "work"))
        with open(os.path.join(self.work, "feedback", "work", "resolved.md"), "w", encoding="utf-8") as f:
            f.write("# Resolved frictions\n")
        self.git("add", "feedback/work/resolved.md"); self.git("commit", "-qm", "fric(work): decoy")
        self.machine("personal")
        self.other_pc_pushes()
        rc, out = self.fric("--resolve", fid, "fixed")
        self.assertEqual(rc, 0, out)
        self.assertIn("local main was left as it is", out)
        self.assertIn(f"{fid} · ", self.git("show", "main:feedback/[w]ork/resolved.md", cwd=self.origin))

    def test_same_file_changed_on_both_sides_keeps_both_lines(self):
        # The conflict path: the other PC appended to the same notes file (fric --resolve on the other machine).
        self.machine("personal")
        clone = os.path.join(self.tmp, "clone")
        self.git("clone", "-q", self.origin, clone, cwd=self.tmp)
        self.git("config", "user.email", EMAIL, cwd=clone)
        os.makedirs(os.path.join(clone, "feedback", "personal"))
        with open(os.path.join(clone, "feedback", "personal", "frictions.md"), "w", encoding="utf-8") as f:
            f.write("# Frictions · personal\n\nline from the other PC\n")
        self.git("add", ".", cwd=clone)
        self.git("commit", "-qm", "from the other PC", cwd=clone)
        self.git("push", "-q", "origin", "main", cwd=clone)
        head0 = self.git("rev-parse", "HEAD").strip()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assert_pushed_without_touching_main(out, ["public note"])
        self.assert_note_only_on_main(head0)
        lines = self.git("show", "main:feedback/personal/frictions.md", cwd=self.origin).splitlines()
        self.assertEqual(lines[:3], ["# Frictions · personal", "", "line from the other PC"])
        self.assertIn("public note", lines[-1])
        self.assertEqual(sum("public note" in x for x in lines), 1, lines)

    def test_rebase_elsewhere_and_a_stale_lock_are_handled(self):
        # A rebase stopped in another worktree is left alone; a lock left by a killed fric is taken over.
        self.machine("personal")
        other = os.path.join(self.tmp, "other")
        self.git("worktree", "add", "-q", "-b", "side", other)
        self.git("commit", "-q", "--allow-empty", "-m", "side work", cwd=other)
        with open(os.path.join(other, "x.txt"), "w", encoding="utf-8") as f:
            f.write("side\n")
        self.git("add", "x.txt", cwd=other)
        self.git("commit", "-qm", "side x", cwd=other)
        self.git("switch", "-qc", "up", "main", cwd=other)
        with open(os.path.join(other, "x.txt"), "w", encoding="utf-8") as f:
            f.write("up\n")
        self.git("add", "x.txt", cwd=other)
        self.git("commit", "-qm", "up x", cwd=other)
        self.git("switch", "-q", "side", cwd=other)
        r = subprocess.run(["git", "rebase", "up"], cwd=other, env=self.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=60)
        self.assertNotEqual(r.returncode, 0, "the rebase should stop on the conflict")
        other_head = self.git("rev-parse", "HEAD", cwd=other).strip()
        lock = os.path.join(self.work, ".git", "fric-push.lock")
        os.mkdir(lock)
        old = time.time() - 600
        os.utime(lock, (old, old))
        self.other_pc_pushes()
        head0 = self.git("rev-parse", "HEAD").strip()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assert_pushed_without_touching_main(out, ["public note"])
        self.assert_note_only_on_main(head0)
        self.assertTrue(os.path.isdir(os.path.join(self.work, ".git", "worktrees", "other", "rebase-merge")))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=other).strip(), other_head)
        self.assertFalse(os.path.exists(lock))

    def test_main_not_checked_out_is_not_moved_either(self):
        # From a feature branch: HEAD, index and tree exactly as before; local main keeps only its note.
        self.machine("personal")
        self.git("switch", "-qc", "feat")
        self.other_pc_pushes()                     # fric does not know yet: the note goes on the old main
        with open(os.path.join(self.work, "scripts", "retro.py"), "a", encoding="utf-8") as f:
            f.write("# half done\n")
        state = lambda: [self.git("rev-parse", "HEAD"), self.git("ls-files", "-s"), self.git("diff"), self.git("status", "--porcelain")]
        before, main0 = state(), self.git("rev-parse", "main").strip()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assert_pushed_without_touching_main(out, ["public note"])
        self.assertEqual(state(), before)
        self.assertEqual(self.git("rev-parse", "main^").strip(), main0)

    def test_a_non_note_change_hidden_by_a_later_restore_is_refused(self):
        # The net diff of these two commits is empty outside feedback/.
        self.machine("personal")
        path = os.path.join(self.work, "scripts", "retro.py")
        with open(path, encoding="utf-8") as f:
            orig = f.read()
        with open(path, "a", encoding="utf-8") as f:
            f.write("# secret\n")
        self.git("commit", "-qam", "fric(personal): sneaky")
        with open(path, "w", encoding="utf-8") as f:
            f.write(orig)
        self.git("commit", "-qam", "fric(personal): restore")
        before = self.remote()
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.remote(), before)
        with open(os.path.join(self.tmp, "cache", "my-herdr", "fric.log"), encoding="utf-8") as f:
            self.assertIn("not pushed: there are commits touching files outside feedback/", f.read())

    def test_push_failing_for_another_reason_says_so(self):
        self.machine("personal")
        self.git("remote", "set-url", "origin", os.path.join(self.tmp, "missing.git"))
        rc, out = self.fric("public note")
        self.assertEqual(rc, 0, out)
        self.assertIn("push failed: the notes are committed locally on main", out)
        self.assertIn("git pull --rebase && git push", out)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "fric(personal): public note")

    def test_startup_line_for_public_and_private(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ctx", os.path.join(REPO, "claude", "hooks", "herdr_context.py"))
        c = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(c)
        self.assertEqual(c.fric_notes_line(True, 0), "")
        self.assertEqual(c.fric_notes_line(False, 0), "")
        self.assertIn("fric --review", c.fric_notes_line(True, 2))
        self.assertIn("did not push on their own", c.fric_notes_line(False, 2))


@slow
class TestServer(Base):
    def test_server_pushes_on_its_own(self):
        _, out = self.machine("server")
        self.assertIn("Public", out)
        before = self.remote()
        rc, out = self.fric("note from the server")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("stays local", out)
        self.assertTrue(self.wait_remote(before), "the server did not push the note")

    def test_server_does_not_push_if_something_is_outside_feedback(self):
        self.machine("server")
        with open(os.path.join(self.work, "other.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        self.git("add", "other.txt")
        self.git("commit", "-qm", "fric(server): disguised")
        before = self.remote()
        self.fric("note")
        log = os.path.join(self.env["XDG_CACHE_HOME"], "my-herdr", "fric.log")
        end = time.time() + 10
        while time.time() < end and not os.path.exists(log):
            time.sleep(0.1)
        time.sleep(0.2)
        self.assertEqual(self.remote(), before)
        with open(log, encoding="utf-8") as f:
            self.assertIn("outside feedback", f.read())

    def test_server_does_not_push_other_commits(self):
        self.machine("server")
        with open(os.path.join(self.work, "feedback.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        self.git("add", ".")
        self.git("commit", "-qm", "something else")
        before = self.remote()
        self.fric("note")
        time.sleep(1)
        self.assertEqual(self.remote(), before)


class Modes(Base):
    """A clone of the public edition (nothing tracked in feedback/): the notes go where the person says."""
    TRACKED = False
    URL_HINT = "does not push to the URL"

    def setUp(self):
        super().setUp()
        self.notes, self.far = os.path.join(self.tmp, "mis notas"), os.path.join(self.tmp, "notes.git")
        self.git("init", "-q", self.notes, cwd=self.tmp)
        self.git("init", "-q", "--bare", self.far, cwd=self.tmp)
        self.git("config", "--local", "user.email", EMAIL, cwd=self.notes)
        self.git("remote", "add", "origin", self.far, cwd=self.notes)
        self.checkout = self.git("rev-parse", "HEAD")

    def far_log(self):
        r = subprocess.run(["git", "log", "--format=%s", "main"], cwd=self.far, env=self.env, capture_output=True, text=True,
                           encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
        return r.stdout.split("\n")[:-1] if r.returncode == 0 else []

    def assertCheckoutUntouched(self):
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")), (self.checkout, ""))
        self.assertFalse(os.path.exists(os.path.join(self.work, "feedback")))
        self.assertEqual(self.remote(), self.checkout.strip())

    def push_auto(self):
        with open(os.path.join(self.env["XDG_CONFIG_HOME"], "my-herdr", "preferences"), "a", encoding="utf-8") as f:
            f.write("feedback.push=auto\n")

    def test_naming_a_new_clone_personal_records_and_pushes_nothing(self):
        rc, out = self.machine("personal")
        self.assertIn("fric is off", out)
        for args in (("a note",), ("--resolve", "abcdef", "x"), ("--mark-retro",), ("--review",)):
            rc, out = self.fric(*args)
            self.assertEqual(rc, 1, args)
            self.assertIn("fric is off", out, args)
        self.assertCheckoutUntouched()

    def test_machine_alone_prints_the_name_and_records_nothing(self):
        self.assertEqual(self.fric("machine")[0], 1)       # no name yet
        self.machine("personal")
        self.assertEqual(self.fric("machine"), (0, "personal\n"))
        self.assertCheckoutUntouched()
        self.assertEqual(self.fric("--mode")[0], 0)        # alone: says where the notes go and changes nothing
        self.assertIn("fric is off", self.fric("--mode")[1])     # my-fric's dialog reads these words
        self.assertFalse(os.path.exists(os.path.join(self.env["XDG_CONFIG_HOME"], "my-herdr", "preferences")))
        self.fric("--mode", "local")
        self.assertIn("fric notes stay in", self.fric("--mode")[1])
        self.assertIn("Recorded in", self.fric("machine", "is slow")[1])     # more words: a note

    def test_local_folder_without_git(self):
        self.machine("personal")
        folder = os.path.join(self.tmp, "ñ notas")
        rc, out = self.fric("--mode", "local", folder)
        self.assertEqual(rc, 0, out)
        rc, out = self.fric("a local note")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(folder, "personal", "frictions.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(" · a local note · ", text)
        id_ = __import__("hashlib").sha1(text.splitlines()[-1].encode()).hexdigest()[:6]
        rc, out = self.fric("--resolve", id_, "done")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.fric("--mark-retro")[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(folder, "personal"))), ["frictions.md", "resolved.md", "retros.md"])
        self.assertCheckoutUntouched()

    def test_own_repo_asks_unless_the_person_wrote_auto(self):
        self.machine("personal")        # the name no longer decides
        rc, out = self.fric("--mode", "repo", self.notes, self.far)
        self.assertEqual(rc, 0, out)
        rc, out = self.fric("first")    # a repo with no commit yet
        self.assertEqual(rc, 0, out)
        self.assertIn("stays local", out)
        self.assertEqual(self.git("log", "--format=%s", "main", cwd=self.notes), "fric(personal): first\n")
        self.assertEqual(self.far_log(), [])
        self.push_auto()
        self.assertIn("git push -u origin main", self.fric("second")[1])     # no upstream: said, not silent
        self.git("push", "-qu", "origin", "main", cwd=self.notes)
        before = self.far_log()
        rc, out = self.fric("third")
        self.assertEqual(rc, 0, out)
        end = time.time() + 10
        while self.far_log() == before and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(self.far_log()[0], "fric(personal): third")
        self.assertCheckoutUntouched()

    def test_another_remote_is_never_pushed_to(self):
        self.machine("personal")
        self.fric("--mode", "repo", self.notes, self.far)
        self.fric("first")
        self.git("push", "-qu", "origin", "main", cwd=self.notes)
        self.push_auto()
        other = os.path.join(self.tmp, "other.git")
        self.git("init", "-q", "--bare", other, cwd=self.tmp)
        for change, undo in (
                (("remote", "set-url", "--push", "origin", other), ("config", "--unset", "remote.origin.pushurl")),
                (("remote", "set-url", "--add", "--push", "origin", other), ("config", "--unset-all", "remote.origin.pushurl")),
                (("config", f"url.{other}.pushInsteadOf", self.far), ("config", "--unset", f"url.{other}.pushInsteadOf"))):
            self.git(*change, cwd=self.notes)
            rc, out = self.fric("kept here")
            self.assertEqual(rc, 0, out)
            self.assertIn(self.URL_HINT, out, change)
            self.assertNotIn(other, out)                # it may carry a token
            self.assertNotIn("git push", out)
            self.git(*undo, cwd=self.notes)
        time.sleep(0.5)
        self.assertEqual(self.git("for-each-ref", cwd=other), "")
        self.assertEqual(len(self.far_log()), 1)
        self.assertEqual(len(self.git("log", "--format=%s", "main", cwd=self.notes).splitlines()), 4)   # all kept

    def test_a_computer_without_a_name_is_told_how_to_give_it_one(self):
        self.fric("--mode", "local")
        rc, out = self.fric("a note")
        self.assertEqual(rc, 2)
        self.assertIn("fric --machine laptop", out)
        self.assertNotIn("personal", out + self.fric("--machine")[1] + self.fric("--help")[1])

    def test_a_repo_of_ones_own_step_by_step(self):
        """Each step is said when it is missing, and what is said works as it is typed."""
        self.machine("laptop")
        for folder in ((), (os.path.join(self.tmp, "nothing there"), self.far)):
            rc, out = self.fric("--mode", "repo", *folder)
            self.assertEqual(rc, 1)
            self.assertIn("git clone <its address> <folder>", out)
            self.assertIn("fric --mode repo <folder> <its address>", out)
        self.git("config", "--local", "--unset", "user.email", cwd=self.notes)
        rc, out = self.fric("--mode", "repo", self.notes, self.far)
        self.assertEqual(rc, 0, out)
        steps = [line.partition("once: ")[2] for line in out.splitlines() if "once: " in line]
        self.assertEqual(len(steps), 2, out)
        self.assertIn("user.email <your personal email>", steps[0])
        self.run_typed(steps[0].replace("<your personal email>", EMAIL))
        self.run_typed(steps[1])
        self.assertEqual(len(self.far_log()), 1)
        self.assertNotIn("once: ", self.fric("--mode")[1])
        self.assertIn("stays local", self.fric("first")[1])
        self.assertEqual(len(self.far_log()), 1)
        if pty:
            self.assertIn("Pushed", self.fric("--review", tty=True, stdin="y\n")[1])
            self.assertEqual(self.far_log()[0], "fric(laptop): first")

    def run_typed(self, line):
        r = subprocess.run([*SH, "-c", line], cwd=self.tmp, env=self.env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, (line, r.stderr))

    def test_without_a_url_it_commits_and_never_pushes(self):
        self.machine("personal")
        self.assertIn("never pushed", self.fric("--mode", "repo", self.notes)[1])
        rc, out = self.fric("mine")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.git("log", "--format=%s", "main", cwd=self.notes), "fric(personal): mine\n")
        rc, out = self.fric("--push")
        self.assertEqual(rc, 1)
        self.assertIn("never pushed", out)

    def test_a_wrong_choice_changes_nothing(self):
        self.machine("personal")
        prefs = os.path.join(self.env["XDG_CONFIG_HOME"], "my-herdr", "preferences")
        for args in (("on",), ("repo",), ("repo", self.work, self.far), ("local", os.path.join(self.work, "feedback")),
                     ("off", self.notes), ("local", self.notes, self.far),
                     ("repo", self.notes, "https://me:secret@example.invalid/n.git")):
            rc, out = self.fric("--mode", *args)
            self.assertEqual(rc, 1, args)
            self.assertNotIn("secret", out)
            self.assertFalse(os.path.exists(prefs), args)
        with open(prefs, "w", encoding="utf-8") as f:
            f.write("feedback.mode=on\n")
        rc, out = self.fric("a note")
        self.assertEqual(rc, 1)
        self.assertIn("feedback.mode is 'on'", out)
        self.assertCheckoutUntouched()

    def test_changing_the_repo_asks_again(self):
        self.machine("personal")
        self.fric("--mode", "repo", self.notes, self.far)
        self.push_auto()
        self.fric("--mode", "repo", self.notes, self.far)
        self.assertIn("stays local", self.fric("asks")[1])


class TestPython(Base):
    def test_resolve_uses_my_herdr_python(self):
        self.machine("personal")
        fake = os.path.join(self.tmp, "bin", "fakepy")
        mark = os.path.join(self.tmp, "used")
        executable(fake, "#!/bin/sh\ntouch %s\nexit 1\n" % mark.replace(os.sep, "/"))
        self.env["MY_HERDR_PYTHON"] = fake
        self.fric("--resolve", "abc", "fixed")
        self.assertTrue(os.path.exists(mark))


class TestFeedbackMerge(unittest.TestCase):
    """.gitattributes: both PCs append to the same feedback file (a resolution lands in the friction's
    machine folder): merges and rebases keep both sides' lines instead of a conflict."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t"}
        self.repo = os.path.join(self.tmp, "repo")
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        shutil.copy(os.path.join(REPO, ".gitattributes"), self.repo)
        self.files = ("feedback/personal/resolved.md", "feedback/personal/agent-log.csv")
        for p in self.files:
            self.append(p, "header\n")
        self.git("add", "-A"); self.git("commit", "-qm", "base")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def append(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(text)

    def diverge(self):
        self.git("switch", "-qc", "other")
        for p in self.files:
            self.append(p, "from work\n")
        self.git("commit", "-qam", "work")
        self.git("switch", "-q", "main")
        for p in self.files:
            self.append(p, "from personal\n")
        self.git("commit", "-qam", "personal")

    def check_both(self):
        for p in self.files:
            with open(os.path.join(self.repo, p), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("from work\n", text, p)
            self.assertIn("from personal\n", text, p)
            self.assertNotIn("<<<<<<<", text, p)

    def test_merge_keeps_both_sides(self):
        self.diverge()
        r = self.git("merge", "-q", "--no-edit", "other")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.check_both()

    def test_rebase_keeps_both_sides(self):   # what git pull does (pull.rebase true on both PCs)
        self.diverge()
        r = self.git("rebase", "-q", "other")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.check_both()

    def test_attribute_in_this_repo(self):
        for p in ("feedback/personal/resolved.md", "feedback/work/frictions.md", "feedback/work/retros.md",
                  "feedback/personal/agent-log.csv"):
            r = subprocess.run(["git", "-C", REPO, "check-attr", "merge", "--", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(r.stdout.strip(), p + ": merge: union")


class TestRuleInPython(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.conf = os.path.join(self.tmp, "my-herdr", "machine")
        os.makedirs(os.path.dirname(self.conf))
        self.addCleanup(rmtree, self.tmp)
        # Its own preferences (none) and a checkout from before them, also in a copy without feedback/.
        for p in (mock.patch.object(agent_log, "CONF", self.conf), mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.tmp),
                  mock.patch.object(preferences, "from_before", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("MY_HERDR_PRIVATE", None)

    def set_machine(self, name):
        with open(self.conf, "w", encoding="utf-8") as f:
            f.write(name + "\n")

    def test_agent_log_private_except_server_and_personal(self):
        for n, expected in (("server", False), ("personal", False), ("work", True), ("other", True), ("servidor", True)):
            self.set_machine(n)
            self.assertEqual(agent_log.is_private(), expected, n)
        os.remove(self.conf)
        self.assertTrue(agent_log.is_private())
        self.assertEqual(agent_log.machine(), "unnamed")
        self.set_machine("server")
        os.environ["MY_HERDR_PRIVATE"] = "1"
        self.assertTrue(agent_log.is_private())

    def test_agent_log_does_not_start_with_the_notes_off(self):
        self.set_machine("personal")
        with mock.patch.object(preferences, "from_before", return_value=False), \
                mock.patch.object(agent_log, "write") as write, mock.patch.object(agent_log, "open_events") as events:
            self.assertEqual(agent_log.main(), 0)
        write.assert_not_called()
        events.assert_not_called()

    def context(self, name, push):
        """The start-up line of a computer whose notes go to a repo of its own."""
        self.set_machine(name)
        notes = os.path.join(self.tmp, "notes")
        if not os.path.isdir(notes):
            subprocess.run(["git", "init", "-q", notes], check=True, timeout=60, stdin=subprocess.DEVNULL)
        with open(os.path.join(self.tmp, "my-herdr", "preferences"), "w", encoding="utf-8") as f:
            f.write(f"feedback.mode={'repo' if push else 'off'}\n" + (f"feedback.path={notes}\nfeedback.remote=x\nfeedback.push={push}\n" if push else ""))
        # Only git's folder on native Windows: with a real hc in reach the hook would start the agent log.
        path = os.path.dirname(shutil.which("git")) if os.name == "nt" else "/usr/bin:/bin"
        env = home_env(self.tmp, {"PATH": path, "HC_TERMINAL_ID": "tX", "XDG_CONFIG_HOME": self.tmp})
        r = subprocess.run([sys.executable, "-I", os.path.join(REPO, "claude", "hooks", "herdr_context.py")],
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return "".join(l for l in r.stdout.splitlines() if "fric" in l)

    def test_context_says_what_fric_does_with_the_notes(self):
        self.assertIn("fric machine: `box` (pushes on its own)", self.context("box", "auto"))
        self.assertIn("fric machine: `personal` (private", self.context("personal", "ask"))
        self.assertEqual(self.context("personal", ""), "")      # off: not mentioned
        self.assertIn("fric records nothing: feedback.push is 'yes'", self.context("personal", "yes"))


class TestGitignore(unittest.TestCase):
    def test_agent_log_ignored_except_personal_and_server(self):
        def ignored(path):
            return subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=REPO, timeout=60).returncode == 0
        self.assertTrue(ignored(".briefs/x.md"))
        if not subprocess.run(["git", "ls-files", "feedback"], cwd=REPO, capture_output=True, timeout=60).stdout:
            self.assertTrue(ignored("feedback/any/frictions.md"))      # the public edition: no note goes into it
            return
        for name in ("agent-log.csv", "agentes-v2.csv"):   # the old name too, until no old data is left
            self.assertTrue(ignored(f"feedback/work/{name}"), name)
            self.assertTrue(ignored(f"feedback/other/{name}"), name)
            self.assertFalse(ignored(f"feedback/personal/{name}"), name)
        self.assertFalse(ignored("feedback/server/agent-log.csv"))
        self.assertFalse(ignored("feedback/servidor/agentes-v2.csv"))
        self.assertFalse(ignored("feedback/work/frictions.md"))
        self.assertTrue(ignored(".encargos/x.md"))


if __name__ == "__main__":
    unittest.main()
