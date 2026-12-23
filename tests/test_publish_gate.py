"""Publish gate (claude/hooks/publish_gate.py) and my-grant (scripts/my_grant.py)."""
import io, json, os, shutil, subprocess, sys, tempfile, time, unittest
from _home import home_env
from _marks import slow
from _platform import SH, posix_only, rmtree
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "claude", "hooks", "publish_gate.py")
CLI = os.path.join(REPO, "scripts", "my_grant.py")
OLD_CLI = os.path.join(REPO, "scripts", "mi_permiso.py")   # pre-migration name: still denied (never created here)
SETTINGS = os.path.join(REPO, "scripts", "claude-settings.py")
sys.path.insert(0, os.path.dirname(HOOK))
import publish_gate  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.env = home_env(self.home)   # USERPROFILE too, without XDG_STATE_HOME: never the real grant state
        # a test repo on main and another on a branch
        self.rmain = os.path.join(self.tmp.name, "rmain")
        self.rbranch = os.path.join(self.tmp.name, "rbranch")
        for r, branch in ((self.rmain, "main"), (self.rbranch, "feat")):
            subprocess.run(["git", "init", "-q", "-b", branch, r], check=True, timeout=60)
            subprocess.run(["git", "-C", r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                            "--allow-empty", "-m", "i"], check=True, timeout=60)
        # The same folders as written in a shell line: unquoted, a Windows C:\ path loses its backslashes there.
        self.main_sh, self.branch_sh = (p.replace(os.sep, "/") for p in (self.rmain, self.rbranch))

    def tearDown(self):
        self.tmp.cleanup()

    def state_file(self):
        return os.path.join(self.home, ".local", "state", "my-herdr", "publish-grant.json")

    def hook(self, cmd, cwd=None, tool="Bash", ti=None):
        d = {"tool_name": tool, "tool_input": ti if ti is not None else {"command": cmd}, "cwd": cwd or self.rbranch}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=10, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return None
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]

    def cli(self, *a):
        r = subprocess.run([sys.executable, "-I", CLI, *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=self.env)
        return r.returncode, r.stdout + r.stderr


class Wrappers(unittest.TestCase):
    """strip_wrappers skips the values of wrapper options, short and long (shared with remote_gate.py)."""

    def test_push_behind_wrappers_with_valued_options_is_read(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import publish_gate
        for w in ["env -u X", "env --unset X", "sudo -u me", "sudo --user me", "timeout -s KILL 5",
                  "timeout --signal KILL 5", "timeout -k 1 5", "timeout --kill-after 1 5", "nice -n 5",
                  "nice --adjustment 5", "stdbuf -o L", "stdbuf --output L", "time -p", "env -i"]:
            c = f"{w} git push origin main"
            self.assertEqual(publish_gate.classify(c, None), "main", c)


class HiddenCommands(unittest.TestCase):
    """A publish command behind a shell keyword, a grouping, a launcher, `sh -c`/`eval` or a substitution is read
    like a bare one (the same splitter as remote_gate.py)."""

    pg = publish_gate

    def test_push_and_merge_behind_keywords_groupings_and_launchers(self):
        push, merge = "git push origin main", "gh pr merge 3"
        forms = ["for x in 1; do {}; done", "if true; then {}; fi", "if {}; then :; fi", "while true; do {}; done",
                 "until {}; do :; done", "if false; then :; else {}; fi", "if false; then :; elif {}; then :; fi",
                 "{{ {}; }}", "! {}", "f() {{ {}; }}; f", "function f {{ {}; }}; f", "echo x | xargs {}",
                 "xargs -n1 {} <<< x", "find . -exec {} \\;", "sh -c '{}'", "bash -lc '{}'", "zsh -ic '{}'",
                 "bash -cx '{}'", "bash -c -- '{}'", "sh -c 'echo; {}'", "eval '{}'", "eval {}",
                 "for x in 1; do sh -c '{}'; done", "if true; then eval '{}'; fi", "xargs sh -c '{}'",
                 "sh -c 'sh -c \"{}\"'", "echo `{}`", 'echo "$({})"', "echo \"it's `{}`\"",
                 "sh -c 'echo $({})'", "bash <<'EOF'\necho \"$({})\"\nEOF", "hc exec {}",
                 "hc run --bg -- {}", "hc run \"cd x && {}\"", "hc exec --on laptop sh -c '{}'",
                 "timeout 0.5 {}", "sudo -iu me {}"]
        for f in forms:
            for c, kind in ((f.format(push), "main"), (f.format(merge), "merge")):
                self.assertEqual(self.pg.classify(c, None), kind, c)
        self.assertEqual(self.pg.classify("sh -c 'git push \"$1\" \"$2\"' sh origin main", None), "main")
        self.assertEqual(self.pg.classify("for x in 1; do git push --force origin feat; done", None), "forced")

    def test_text_that_only_names_a_push_passes(self):
        for c in ["echo git push origin main", "git commit -m 'git push origin main'", "grep -rn 'git push origin main' docs",
                  "gh pr create --body 'run git push origin main'", "git commit -m 'see `git push origin main`'",
                  "gh pr comment 1 --body 'see $(git push origin main)'", "for x in 1; do git push origin feat; done",
                  "sh -c 'git push origin feat'", "printf '%s\\n' 'gh pr merge 3'",
                  "git commit -m \"$(cat <<'EOF'\nThen run git push origin main and gh pr merge 3.\nEOF\n)\"",
                  "gh pr create --body \"$(cat <<'EOF'\nWe do sh -c 'git push origin main' now.\nEOF\n)\"",
                  "cat > brief.md <<'EOF'\nAsk before { git push origin main; }\nEOF"]:
            self.assertIsNone(self.pg.classify(c, None), c)

    def test_review_192_forms(self):
        cases = {
            "main": [   # a text heredoc piped on to a shell; $'...' and $"..." quotes; refspecs git resolves to main
                "cat <<'EOF' | bash\ngit push origin main\nEOF", "git push origin $'main'", "git $'push' origin main",
                "$'git' push origin main", 'git push origin $"main"', "git push origin $'\\x6dain'",
                "git push origin heads/main", "git push origin feat:heads/main", "git push origin 'refs/heads/*:refs/heads/*'",
                "git push origin feat:ma{in,x}", "cat <(git push origin main)",
                "GIT_DIR=x/.git git push origin feat"],   # a GIT_ variable may bring configuration
            "merge": [   # gh pr options between pr and merge; gh api glued options
                "cat <<'EOF' | sh -s\ngh pr merge 3\nEOF", "gh pr -R a/b merge 3", "gh pr --repo a/b merge 3",
                "gh api -XPUT repos/o/r/pulls/3/merge", "gh api --method=PUT repos/o/r/pulls/3/merge",
                "gh api repos/o/r/pulls/3/merge -fmerge_method=squash", "gh api repos/o/r/pulls/3/merge --field=merge_method=squash",
                "gh api repos/o/r/pulls/3/merge --input=x.json"],
            "forced": [   # always asks, grant or not
                "bash -c $'git push --force origin main'", "sh -c \"sh -c 'sh -c \\\"sh -c \\\\\\\"git push -f origin main\\\\\\\"\\\"'\"",
                "eval eval eval eval eval git push origin main", "gh api -X DELETE repos/o/r/git/refs/heads/main",
                "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc -F force=true",
                "git -c alias.x=push x origin main", "git -c remote.origin.push=HEAD:main push", "git -c push.default=upstream push",
                "git --config-env=alias.p=V p", "git --config-env alias.p=V p"],
            None: ["git -c color.ui=never push origin feat", "git --config-env x.y=V push origin feat",
                   "env -C x git push origin feat", "hc exec --cwd x git push origin feat"],
        }
        for kind, cs in cases.items():
            for c in cs:
                self.assertEqual(self.pg.classify(c, None), kind, c)

    def test_big_heredoc_stays_linear(self):   # a quadratic scan passed the hook's 10 s limit
        body = "\n".join(f"print('it''s line {i}')" for i in range(3000))
        self.assertIsNone(self.pg.classify(f"python3 - <<'EOF'\n{body}\nEOF", None))


class HiddenCommandsFolder(Base):
    """A `cd` behind a keyword or a grouping moves the folder too, and a substitution runs in the folder it is in."""

    def test_cd_behind_a_keyword_and_substitutions_follow_the_folder(self):
        m, b = self.main_sh, self.branch_sh
        for c in [f"{{ cd {m} && git push; }}", f"if true; then cd {m}; git push; fi", f"cd {m} && echo \"$(git push)\"",
                  f"cd {m} && echo \"$(git push)\" && cd {b}", f"sh -c 'cd {m} && git push'",
                  f"hc exec --cwd {m} git push", f"hc run --cwd={m} \"git push\"", f"pushd {m} && git push",
                  f"builtin cd {m} && git push", f"GIT_DIR={m}/.git git push", f"git --git-dir={m}/.git push",
                  f"env -C {m} git push", f"cd {m} && git push origin @", f"cd {m} && git push origin \"$(git branch --show-current)\""]:
            self.assertEqual(self.hook(c, cwd=self.rbranch), "ask", c)
        for c in [f"{{ cd {b} && git push; }}", f"hc exec --cwd {b} git push", f"cd {b} && git push origin @",
                  f"cd {b} && git push origin \"$(git branch --show-current)\""]:
            self.assertIsNone(self.hook(c, cwd=self.rmain), c)


class NoGrant(Base):
    def test_merge_asks(self):
        for c in ["gh pr merge --squash --delete-branch", "gh pr merge 17", "cd x && gh -R a/b pr merge 3",
                  "GH_X=1 gh pr merge", "timeout 30 gh pr merge 2", "gh api -X PUT repos/a/b/pulls/1/merge",
                  "echo hi; gh pr merge"]:
            self.assertEqual(self.hook(c), "ask", c)

    def test_push_to_main_asks(self):
        for c in ["git push origin main", "git push -u origin main", "git push origin HEAD:main",
                  "git push origin feat:refs/heads/master", "git -C . push origin main", "git push --all origin"]:
            self.assertEqual(self.hook(c), "ask", c)
        # no refspec: depends on the current branch
        self.assertEqual(self.hook("git push", cwd=self.rmain), "ask")
        self.assertEqual(self.hook("git push origin HEAD", cwd=self.rmain), "ask")
        self.assertEqual(self.hook(f"cd {self.main_sh} && git push"), "ask")
        self.assertEqual(self.hook(f"git -C {self.main_sh} push"), "ask")

    def test_normal_work_passes(self):
        for c in ["git push -u origin feat", "git push origin feat:feat", "git push", "git status",
                  "gh pr create --title x", "gh pr view 3", "gh api repos/a/b/pulls/1/merge",
                  "grep -n 'gh pr merge' x", "echo main"]:
            self.assertIsNone(self.hook(c, cwd=self.rbranch), c)

    def test_forced_asks(self):
        for c in ["git push --force origin feat", "git push -f", "git push -uf origin feat",
                  "git push origin +feat", "git push origin :main", "git push --force-with-lease origin main",
                  "git push --mirror", "git push --delete origin feat"]:
            self.assertEqual(self.hook(c), "ask", c)

    def test_lease_off_main_passes(self):
        # an issue branch rebased on main, pushed with an explicit remote and src:dst
        for c in ["git push --force-with-lease origin feat:feat", "git push --force-with-lease=feat:abc123 origin feat:feat",
                  "git push --force-with-lease --force-if-includes origin feat:feat", "git push -u --force-with-lease origin HEAD:feat",
                  "git push --force-with-lease origin feat:refs/heads/feat", "git push -q --force-with-lease origin a:x b:y",
                  # a valued lease naming the one bare branch pushed
                  "git push --force-with-lease=feat:abc123 origin feat", "git push --force-with-lease=feat origin feat",
                  "git push -u --force-with-lease=refs/heads/feat:abc --force-if-includes origin feat",
                  "git push --force-with-lease=feat:abc origin refs/heads/feat",
                  "git push --force-with-lease=issue-264/x:0123abcd origin issue-264/x"]:
            for cwd in (self.rbranch, self.rmain):
                self.assertIsNone(self.hook(c, cwd=cwd), c)

    def test_lease_any_other_shape_asks(self):
        # every one of these could reach main
        for c in ["git push --force-with-lease", "git push --force-with-lease origin", "git push --force-with-lease origin feat",
                  "git push --force-with-lease origin HEAD", "git push --force-with-lease origin @",
                  "git push --force-with-lease origin main", "git push --force-with-lease origin feat:master",
                  "git push --force-with-lease origin feat:main", "git push --force-with-lease origin feat:heads/main",
                  "git push --force-with-lease origin feat:refs/heads/main", "git push --force-with-lease origin 'refs/heads/*:refs/heads/*'",
                  "git push --force-with-lease origin 'refs/*:refs/*'", "git push --force-with-lease origin feat:refs/tags/v1",
                  "git push --force-with-lease 2>&1", "git push --force-with-lease origin 2>&1 | tail -5",
                  "git push --force-with-lease origin >/dev/null", "git push --force-with-lease origin feat:feat 2>&1",
                  "git push --force-with-lease --mir origin", "git push --force-with-lease --al origin",
                  "git push --force-with-lease --pru origin feat:feat", "git push --force-with-lease --del origin feat",
                  "git push --force-with-lease --all origin", "git push --force-with-lease -f origin feat:feat",
                  "git push --force-with-lease origin +feat:feat", "git push --force-with-lease origin :feat",
                  "git push --force-with-lease origin \"$(git branch --show-current)\"", "B=main; git push --force-with-lease origin feat:$B",
                  "git push --force-with-lease origin feat:${B}", "git push --force-with-lease origin {feat,main}",
                  "git push --force-with-lease -qo ci.skip origin feat:feat", "git push --force-with-lease --push-option=x origin feat:feat",
                  "git push --force-with-lease --repo origin feat:feat", "git push --forc origin feat", "git push --force-w origin feat",
                  # the bare-branch lease shape only with a matching valued lease on that one branch
                  "git push --force-with-lease=other:abc origin feat", "git push --force-with-lease=main:abc origin main",
                  "git push --force-with-lease=master origin master", "git push --force-with-lease=feat:abc origin main",
                  "git push --force-with-lease=feat origin feat other", "git push --force-with-lease=feat origin feat feat",
                  "git push --force-with-lease --force-with-lease=feat origin feat",
                  "git push --force-with-lease=feat:abc --force-with-lease=other:def origin feat",
                  "git push --force-with-lease=feat:abc --force origin feat", "git push --force-with-lease=feat:abc -f origin feat",
                  "git push --force-with-lease=feat:abc origin +feat", "git push --force-with-lease=feat:abc --mirror origin feat",
                  "git push --force-with-lease=feat:abc --all origin feat", "git push --force-with-lease=feat:abc --delete origin feat",
                  "git push --force-with-lease=HEAD:abc origin HEAD", "git push --force-with-lease=@ origin @",
                  "git push --force-with-lease=feat:abc origin refs/tags/feat", "git push --force-with-lease=feat:abc origin",
                  "git push --force-with-lease=feat:abc feat", "git push --force-with-lease=feat:abc\r origin feat",
                  "git push --force-with-lease=feat:abc origin 'feat*'", "git push --force-with-lease=feat:abc origin feat 2>&1",
                  "git push --force-with-lease=feat:xyz origin feat", "git push --force-with-lease=a/../main origin a/../main",
                  # one push and nothing else, one valued lease, one prefix off, a valid branch
                  "git push --force-with-lease=feat:abc origin feat | cat", "true && git push --force-with-lease=feat:abc origin feat",
                  "git push --force-with-lease=feat:abc origin feat; true", "echo \"$(git push --force-with-lease=feat:abc origin feat)\"",
                  "(git push --force-with-lease=feat:abc origin feat)", "sh -c 'git push --force-with-lease=feat:abc origin feat'",
                  "git push --force-with-lease=feat:abc origin feat\n", "git push --force-with-lease=feat:abc origin 'feat'",
                  "/usr/bin/git push --force-with-lease=feat:abc origin feat", "git -C . push --force-with-lease=feat:abc origin feat",
                  "git push --force-with-lease=refs/heads/heads/feat origin refs/heads/feat",
                  "git push --force-with-lease=heads/feat origin heads/heads/feat",
                  "git push --force-with-lease=refs/heads/heads/main origin refs/heads/heads/main",
                  "git push --force-with-lease=feat.lock origin feat.lock", "git push --force-with-lease=a/.b origin a/.b",
                  "git push --force-with-lease=a//b origin a//b", "git push --force-with-lease=feat. origin feat.",
                  "git push --force-with-lease=-feat origin -- -feat", "git push --force-with-lease=feat: origin feat",
                  "git push --force-with-lease=feat:abc --force-with-lease=refs/heads/feat:def origin feat",
                  "git push --force-with-lease=feat:abc --force-with-lease=feat:abc origin feat"]:
            self.assertEqual(self.hook(c, cwd=self.rbranch), "ask", c)
        for c in ["git push --force-with-lease", "git push --force-with-lease origin HEAD"]:
            self.assertEqual(self.hook(c, cwd=self.rmain), "ask", c)

    def test_bare_lease_asks_when_git_config_may_send_it_elsewhere(self):
        # a push mapping (also forced), a mirror remote or push.default=upstream/tracking with
        # another merge branch could send the bare branch to main; an unreadable config asks too.
        c = "git push --force-with-lease=feat:abc origin feat"
        cases = [([("remote.origin.push", "refs/heads/feat:refs/heads/main")], "ask"),
                 ([("remote.origin.push", "+refs/heads/feat:refs/heads/main")], "ask"),
                 ([("remote.origin.mirror", "true")], "ask"),
                 ([("push.default", "upstream"), ("branch.feat.remote", "origin"), ("branch.feat.merge", "refs/heads/main")], "ask"),
                 ([("push.default", "tracking"), ("branch.feat.merge", "refs/heads/main")], "ask"),
                 ([("push.default", "upstream"), ("branch.feat.merge", "refs/heads/feat")], None),
                 ([("push.default", "simple"), ("branch.feat.merge", "refs/heads/main")], None),
                 ([("remote.other.push", "refs/heads/feat:refs/heads/main")], None),
                 ([("remote.origin.mirror", "false")], None)]
        for i, (conf, want) in enumerate(cases):
            r = os.path.join(self.tmp.name, f"conf{i}")
            subprocess.run(["git", "init", "-q", "-b", "feat", r], check=True, timeout=60, stdin=subprocess.DEVNULL)
            for k, v in conf:
                subprocess.run(["git", "-C", r, "config", k, v], check=True, timeout=60, stdin=subprocess.DEVNULL)
            self.assertEqual(self.hook(c, cwd=r), want, conf)
        self.assertEqual(self.hook(c, cwd=os.path.join(self.tmp.name, "missing")), "ask")   # git config fails

    def test_unclosed_quotes_ask(self):
        self.assertEqual(self.hook("git push origin 'main"), "ask")

    def test_heredoc_with_a_lone_quote_is_read_apart(self):
        # Friction 81f5f8: a commit message "Don't…" in a heredoc made the whole command look like a force push.
        for c in ["git commit -F - <<'EOF'\nDon't break it\nEOF\ngit push -u origin feat",
                  "git commit -qm \"$(cat <<'EOF'\nA 5\" screen\nEOF\n)\" && git push -u origin feat",
                  "git push -u origin feat && cat <<'EOF'\nit's done\nEOF"]:
            self.assertIsNone(self.hook(c), c)
        # What the heredoc runs, or a push next to it, is still seen.
        for c in ["bash <<'EOF'\necho don't\ngit push --force origin feat\nEOF",
                  "git commit -F - <<'EOF'\nDon't\nEOF\ngit push origin main",
                  "sh <<-'EOF'\n\techo it's\n\tgit push origin main\n\tEOF",
                  "cat <<'EOF'\nunclosed it's\ngit push origin main",
                  # a quote spanning body lines hides the push on the line between
                  "cat <<'A' >/dev/null\nDon't\nA\nbash <<'EOF'\necho \"a\n\" ; git push --force origin feat ; echo \"\nb\"\nEOF",
                  "git commit -qF - <<'M'\nDon't break\nM\nsh <<'S'\nx='\n' ; git push origin main ; y='\n'\nS",
                  "cat <<'A' >/dev/null\nDon't\nA\necho $((1<<2)) \"x\n\" ; git push --force origin feat ; echo \"\n2\n\"",
                  "cat <<'A' >/dev/null\nDon't\nA\nbash <<'EOF'\necho \"a\n\" ; gh pr merge 3 ; echo \"\nb\"\nEOF"]:
            self.assertEqual(self.hook(c), "ask", c)


class UnreadableInput(Base):
    def test_asks_instead_of_allowing(self):
        for inp in ("", "not json", "[1, 2]", "null", "{\"tool_name\": "):
            with self.subTest(inp=inp):
                r = subprocess.run([sys.executable, "-I", HOOK], input=inp, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=10, env=self.env)
                self.assertEqual(r.returncode, 0, r.stderr)
                out = json.loads(r.stdout)["hookSpecificOutput"]
                self.assertEqual(out["permissionDecision"], "ask")
                self.assertIn("could not read the tool call", out["permissionDecisionReason"])


class WithGrant(Base):
    def test_grant_allows_merge_and_main_but_not_forced(self):
        self.assertEqual(self.cli("2h")[0], 0)
        self.assertEqual(self.hook("gh pr merge --squash"), "allow")
        self.assertEqual(self.hook("git push origin main"), "allow")
        self.assertEqual(self.hook("git push --force origin main"), "ask")
        self.assertIsNone(self.hook("git push -u origin feat"))
        # Friction 81f5f8: a heredoc with a lone quote no longer reads as a force push; a real one still asks.
        self.assertEqual(self.hook("git commit -F - <<'EOF'\nDon't\nEOF\ngit push origin main"), "allow")
        self.assertEqual(self.hook("bash <<'EOF'\necho don't\ngit push --force origin feat\nEOF"), "ask")
        # the forms behind keywords, launchers and sh -c are lifted and logged like the bare ones; a force
        # push behind them still asks.
        for c in ["for x in 1; do git push origin main; done", "sh -c 'gh pr merge 3'"]:
            self.assertEqual(self.hook(c), "allow", c)
        for c in ["sh -c 'git push -f origin main'", "hc run \"git push --force origin feat\"", "echo \"$(git push -f)\"",
                  "gh api -X DELETE repos/o/r/git/refs/heads/main"]:
            self.assertEqual(self.hook(c), "ask", c)
        with open(os.path.join(os.path.dirname(self.state_file()), "grant-uses.log"), encoding="utf-8") as f:
            used = f.read()
        self.assertIn("for x in 1; do git push origin main; done", used)
        self.assertIn("sh -c 'gh pr merge 3'", used)
        self.assertIn("granted until", self.cli("status")[1])
        with open(self.state_file(), encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)), ["from", "until"])

    def test_each_use_is_shown_and_logged(self):
        self.assertEqual(self.cli("2h")[0], 0)
        d = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": self.rbranch}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=10, env=self.env)
        out = json.loads(r.stdout)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")
        self.assertIn("my-grant revoke", out["systemMessage"])
        self.assertEqual(self.hook("gh pr merge 3"), "allow")
        self.assertIsNone(self.hook("git push -u origin feat"))                  # not a use of the grant
        status = self.cli("status")[1]
        self.assertIn("(2; the last 5)", status)
        self.assertIn("main", status); self.assertIn("git push origin main", status); self.assertIn("gh pr merge 3", status)
        log = os.path.join(os.path.dirname(self.state_file()), "grant-uses.log")
        if os.name != "nt":   # Windows has no POSIX file modes
            self.assertEqual(oct(os.stat(log).st_mode & 0o777), "0o600")
        # Without a grant nothing is logged and nothing is said.
        self.cli("revoke")
        self.assertEqual(self.hook("git push origin main"), "ask")
        with open(log, encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 2)

    def test_use_logs_the_folder_where_it_ran(self):
        # b4b5da: the folder of the push or merge (after cd or git -C), not the session's
        self.assertEqual(self.cli("2h")[0], 0)
        self.assertEqual(self.hook(f"cd '{self.rmain}' && git push", cwd=self.rbranch), "allow")
        self.assertEqual(self.hook(f"git -C '{self.rmain}' push origin main", cwd=self.tmp.name), "allow")
        self.assertEqual(self.hook("cd rmain && gh pr merge 3", cwd=self.tmp.name), "allow")
        self.assertEqual(self.hook("git push origin main", cwd=self.rbranch), "allow")
        self.assertEqual(self.hook(f"cd -P -- '{self.rmain}' && git push", cwd=self.rbranch), "allow")   # options
        log = os.path.join(os.path.dirname(self.state_file()), "grant-uses.log")
        with open(log, encoding="utf-8") as f:
            folders = [line.split("\t")[2] for line in f.read().splitlines()]
        self.assertEqual(folders, [self.rmain, self.rmain, self.rmain, self.rbranch, self.rmain])
        self.assertIn(self.rmain, self.cli("status")[1])

    def test_logged_folder_cannot_shift_the_columns(self):
        # a folder taken from the command's text may hold a tab or a newline: flattened and capped like the command
        self.assertEqual(self.cli("2h")[0], 0)
        self.assertEqual(self.hook("git -C 'a\tb' push origin main", cwd=self.rbranch), "allow")
        self.assertEqual(self.hook("cd '" + "x" * 300 + "' && git push origin main", cwd=self.rbranch), "allow")
        log = os.path.join(os.path.dirname(self.state_file()), "grant-uses.log")
        with open(log, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual([len(line.split("\t")) for line in lines], [4, 4])
        self.assertEqual(lines[0].split("\t")[2], os.path.join(self.rbranch, "a b"))
        self.assertEqual(lines[0].split("\t")[3], "git -C 'a b' push origin main")
        self.assertEqual(len(lines[1].split("\t")[2]), 160)

    def test_revoke(self):
        self.cli("1h")
        self.cli("revoke")
        self.assertEqual(self.hook("gh pr merge"), "ask")
        self.assertIn("No grant", self.cli()[1])

    def test_expired_or_tampered_does_not_count(self):
        p = self.state_file()
        os.makedirs(os.path.dirname(p))
        now = time.time()
        cases = [{"from": now - 7200, "until": now - 1},            # expired
                 {"from": now - 10, "until": now + 13 * 3600},      # more than 12h
                 {"from": now + 100, "until": now + 200},           # in the future
                 {"until": now + 100}, "garbage",
                 {"desde": now - 1, "hasta": now + 100}]            # old field names are not read
        for c in cases:
            with open(p, "w") as f:
                f.write(json.dumps(c) if not isinstance(c, str) else c)
            self.assertEqual(self.hook("gh pr merge"), "ask", c)
        os.remove(p)
        real = os.path.join(self.tmp.name, "real.json")
        with open(real, "w") as f:
            json.dump({"from": now - 1, "until": now + 100}, f)
        os.symlink(real, p)
        self.assertEqual(self.hook("gh pr merge"), "ask")

    def test_old_state_file_does_not_grant(self):
        old = os.path.join(self.home, ".local", "state", "mi-herdr", "permiso-publicar.json")
        os.makedirs(os.path.dirname(old))
        now = time.time()
        with open(old, "w") as f:
            json.dump({"desde": now - 1, "hasta": now + 100}, f)
        self.assertEqual(self.hook("gh pr merge"), "ask")

    def test_durations(self):
        self.assertEqual(self.cli("30m")[0], 0)
        self.assertEqual(self.cli("1h30m")[0], 0)
        self.assertEqual(self.cli("13h")[0], 2)
        self.assertEqual(self.cli("lots")[0], 2)
        self.assertEqual(self.cli("0m")[0], 2)
        if os.name != "nt":   # Windows has no POSIX file modes
            self.assertEqual(os.stat(self.state_file()).st_mode & 0o777, 0o600)


class AgentCannotGrantItself(Base):
    def test_denied(self):
        for c in ["mi-permiso 2h", "mi-permiso quitar", "~/.local/bin/mi-permiso 12h",
                  "python3 -I scripts/mi_permiso.py 1h", f"python3 {OLD_CLI} 2h",
                  "echo x > ~/.local/state/mi-herdr/permiso-publicar.json",
                  "hc send t1 '! mi-permiso 2h'", "cd /tmp && mi-permiso 2h", "bash -c 'mi-permiso 2h'",
                  "sed -i s/a/b/ scripts/mi_permiso.py",
                  "my-grant 2h", "my-grant revoke", "~/.local/bin/my-grant 12h", f"python3 {CLI} 2h",
                  "hc send t1 '! my-grant 2h'", "cd /tmp && my-grant 2h", "bash -c 'my-grant 2h'",
                  "sed -i s/a/b/ scripts/my_grant.py",
                  # behind a keyword, a launcher or sh -c
                  "for x in 1; do my-grant 2h; done", "hc exec my-grant 2h", "sh -c 'my-grant 2h'", "{ my-grant 2h; }"]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_reads_and_status_pass(self):
        for c in ["mi-permiso estado", "mi-permiso", "grep -n mi-permiso docs/notes.md",
                  "git log --grep mi-permiso", "sed -n 1,20p scripts/mi_permiso.py", "cat scripts/mi_permiso.py",
                  "my-grant status", "my-grant", "grep -rn my_grant docs", "sed -n 1,20p scripts/my_grant.py",
                  "cat scripts/my_grant.py", "git log --grep my-grant"]:
            self.assertIsNone(self.hook(c), c)

    def test_new_name(self):
        # the English name cannot be run either
        for c in ["my-grant 2h", "my-grant revoke", "python3 scripts/my_grant.py 2h",
                  "python3 -I ~/my-herdr/scripts/my_grant.py 1h", "hc send t1 '! my-grant 2h'",
                  "echo x > ~/.local/state/my-herdr/publish-grant.json", "cp /tmp/x publish-grant.json"]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_rename_and_run_does_not_slip_through(self):
        # a single git mv, and to the name that is already denied; no other copy under another name
        self.assertIsNone(self.hook("git mv scripts/mi_permiso.py scripts/my_grant.py"))
        for c in ["git mv scripts/mi_permiso.py scripts/x.py", "git mv scripts/mi_permiso.py /tmp/",
                  "git mv scripts/my_grant.py scripts/x.py", "git mv scripts/my_grant.py scripts/mi_permiso.py",
                  "cp scripts/mi_permiso.py /tmp/x.py", "ln -s scripts/mi_permiso.py x",
                  "mv scripts/mi_permiso.py x.py", "install scripts/mi_permiso.py /tmp/x",
                  "cat scripts/mi_permiso.py > /tmp/x.py", "cat scripts/mi_permiso.py | python3 - 2h",
                  "git show HEAD:scripts/mi_permiso.py > x.py", "sed -n p scripts/my_grant.py | tee x.py",
                  "python3 -c \"exec(open('scripts/mi_permiso.py').read())\" 2h",
                  "python3 <(cat scripts/mi_permiso.py) 2h", "cp scripts/my_grant.py x.py",
                  "ln -s scripts/my_grant.py x", "mv scripts/my_grant.py x.py",
                  "python3 -c \"exec(open('scripts/my_grant.py').read())\" 2h"]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_split_quotes_and_wildcards(self):
        # cheap variants of the name: normalised before checking
        for c in ["python3 scripts/mi_per''miso.py 2h", "python3 'scripts/mi_permi'so.py 2h",
                  "python3 scripts/mi_perm*.py 2h", "python3 scripts/my_gr?nt.py 1h",
                  "python3 scripts/my_gr''ant.py 2h", "python3 scripts/my_g*.py 2h",
                  "cp scripts/mi_p*.py /tmp/x.py", "cp /tmp/x ~/.local/state/mi-herdr/permiso-pub*",
                  "cp /tmp/x ~/.local/state/my-herdr/publish-gr*"]:
            self.assertEqual(self.hook(c), "deny", c)
        for c in ["ls scripts/*.py", "grep -n x scripts/*.py", "git add scripts/*.py"]:
            self.assertIsNone(self.hook(c), c)

    def test_normal_work_is_not_blocked(self):
        # blocked once without a reason
        for c in ["ls *.json", "cat herdr/config/*.json", "git add herdr/config/*.json", "jq . *.json",
                  "rg --glob '*.json' x", "find . -name '*.json'", "rm -rf build/*", "cp src/* dst/",
                  "chmod +x tests/*.py", "pytest tests/*.py", "echo 2 '*' 3",
                  "grep -n mi-permiso docs/x.md | head", "cat scripts/mi_permiso.py 2>/dev/null",
                  "grep -rn my_grant . 2>&1 | head -5",
                  "git commit -m 'mi-permiso -> my-grant; rename'",
                  "fric -t annoying 'my-grant blocks something'", "echo use my-grant status",
                  "fric -t annoying 'mi-permiso blocks something'", "echo use mi-permiso estado",
                  "cat ~/.local/state/mi-herdr/permiso-publicar.json",
                  "cat ~/.local/state/my-herdr/publish-grant.json"]:
            self.assertIsNone(self.hook(c), c)

    def test_second_pass_rev_0a(self):
        for c in ["git add scripts/mi_permiso.py && grep -n x docs/a.md | head",
                  "grep -rn mi-permiso . | sort | uniq -c", "stat scripts/mi_permiso.py", "which mi-permiso",
                  "which my-grant",
                  "git commit -m 'do not touch publish-grant.json by hand'",
                  "gh pr create --title 'mi-permiso -> my-grant' --body x",
                  "git commit -m 'do not touch permiso-publicar.json by hand'",
                  "gh issue comment 3 --body 'see my-grant'", "gh issue comment 3 --body 'see mi-permiso'",
"git restore --staged scripts/mi_permiso.py",
                  "git checkout -b rename-mi-permiso"]:
            self.assertIsNone(self.hook(c), c)
        for c in ["git add scripts/x && cat scripts/mi_permiso.py | python3 - 2h",
                  "mi-permiso 2h 2>&1", "my-grant 2h 2>&1", "gh api -X PUT x --input scripts/mi_permiso.py",
                  # the guarded command itself with a redirection, outside the status grammar
                  "mi-permiso estado 2>&1", "my-grant status 2>/dev/null",
                  "git show HEAD:scripts/mi_permiso.py > x.py", "git show HEAD:scripts/my_grant.py > x.py"]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_git_mv_with_real_paths(self):
        os.makedirs(os.path.join(self.rbranch, "scripts"))
        open(os.path.join(self.rbranch, "scripts", "mi_permiso.py"), "w").close()
        self.assertIsNone(self.hook("git mv ./scripts/mi_permiso.py scripts/my_grant.py", cwd=self.rbranch))
        self.assertIsNone(self.hook("cd scripts && git mv mi_permiso.py my_grant.py", cwd=self.rbranch))
        self.assertEqual(self.hook("git mv scripts/mi_permiso.py scripts/my_grant.py", cwd=self.tmp.name), "deny")
        self.assertEqual(self.hook("cd scripts && git mv mi_permiso.py ../x.py", cwd=self.rbranch), "deny")

    def test_pipe_into_an_interpreter_and_substitutions(self):
        for c in ["cat scripts/mi_permiso.py | python3 - 2h", "grep x scripts/mi_permiso.py | sh",
                  "cat scripts/mi_permiso.py | xargs echo", "echo $(cat scripts/mi_permiso.py)",
                  "cat scripts/my_grant.py | python3 - 2h", "echo $(cat scripts/my_grant.py)",
                  "git commit -m \"$(cat <<'EOF'\nmi-permiso\nEOF\n)\"",
                  "git commit -m \"$(cat <<'EOF'\nmy-grant\nEOF\n)\""]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_issue_14_text_that_only_names_it(self):
        # a read-only loop
        for c in ['for f in scripts/my_grant.py scripts/issue.sh; do wc -l "$f"; done']:
            self.assertIsNone(self.hook(c), c)
        # a pipe inside a loop (a group) denies, even into a reader
        self.assertEqual(self.hook("for f in scripts/my_grant.py; do grep -n x \"$f\" | head; done"), "deny")
        # a copy under another name can be run without naming it: still denied (git show … | head to review)
        for c in ["git show HEAD:scripts/my_grant.py > /tmp/x/old.py",
                  "for f in my-grant; do $f 2h; done", 'for f in scripts/my_grant.py; do python3 "$f" 2h; done',
                  'for f in scripts/my_grant.py; do cat "$f"; done > /tmp/x.py',
                  'for f in scripts/my_grant.py; do cat "$f" | python3 - 2h; done',
                  "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['my-grant', '2h'])\nEOF",
                  "python3 - <<'EOF'\nopen('/tmp/a.py', 'w').write(open('scripts/my_grant.py').read())\nEOF",
                  "python3 - <<'EOF'\nexec(open('scripts/my_grant.py').read())\nEOF",
                  "python3 - <<'EOF'\nimport my_grant\nEOF",
                  "python3 - <<'EOF'\nopen('/tmp/x/publish-grant.json', 'w')\nEOF",
                  "python3 - <<'EOF'\nopen('/home/p/.local/bin/my-grant', 'w')\nEOF",
                  "python3 - <<'EOF'\nopen('/tmp/x/my_grant.py', 'w')\nEOF\nmy-grant 2h",
                  "python3 - <<'EOF' ; my-grant 2h\nopen('/tmp/x/my_grant.py', 'w')\nEOF",
                  "python3 - <<EOF\nopen('/tmp/x/my_grant.py', 'w')\nEOF",
                  "bash <<'EOF'\nmy-grant 2h\nEOF", "echo \"<<'EOF'\"\nmy-grant 2h\nEOF",
                  "cat > /tmp/n.md <<'EOF'\nuse my-grant status\nEOF"]:
            self.assertEqual(self.hook(c), "deny", c)

    def test_security_review_pr_17(self):
        # a fixture heredoc whose name is printed, piped or written as content; for loops over "readers" that
        # run or write; assignments that carry the name; readers with options that run or write
        for c in [
                  "python3 - <<'EOF' | sh\nprint('/tmp/x/my-grant'[7:] + ' 2h')\nEOF",
                  "node - <<'EOF' | bash\nconsole.log('/tmp/x/my-grant'.slice(7) + ' 2h')\nEOF",
                  "python3 - <<'EOF' | xargs -I{} sh -c '{} 2h'\nprint('/tmp/x/my-grant'.split('/')[-1])\nEOF",
                  "python3 - <<'EOF' > /tmp/g.sh\nprint('/tmp/x/my-grant'[7:] + ' 2h')\nEOF\nsh /tmp/g.sh",
                  "python3 - <<'EOF'\nopen('/tmp/g.sh','w').write('/tmp/x/my-grant'[7:]+' 2h')\nEOF\nsh /tmp/g.sh",
                  "python3 - <<'EOF'\nopen('/tmp/g.sh','w').write('/tmp/x/my-grant'[7:]+' 2h')\nEOF",
                  "python3 - <<-'EOF' | sh\n\tprint('/tmp/x/my-grant'[7:] + ' 2h')\n\tEOF",
                  "python3 - <<'A'\nprint(1)\nA\npython3 - <<'B' | sh\nprint('/tmp/x/my-grant'[7:] + ' 2h')\nB",
                  "python3 - <<'EOF'\nopen('/tmp/g.sh','w').write(open('/tmp/x/my-grant','w').name[7:])\nEOF",
                  "cd scripts\npython3 - <<'EOF'\nopen('/tmp/a.py','w').write(open('/proc/self/cwd/my_grant.py').read())\nEOF",
                  "for f in my-grant; do sed -n \"1e $f 2h\" README.md; done",
                  "for f in my-grant; do git -c diff.external=\"$f 2h #\" diff; done",
                  "for f in scripts/my_grant.py; do uniq \"$f\" /tmp/x.py; done",
                  "for f in scripts/my_grant.py; do sed -n 'w /tmp/x.py' \"$f\"; done",
                  "f=my-grant; \"$f\" 2h",
                  "p='/tmp/x/my-grant'; ~/.local/bin/${p##*/} 2h",
                  "LESSOPEN='|my-grant 2h %s' less README.md",
                  "sed -n '1e my-grant 2h' x",
                  "git -c diff.external='my-grant 2h #' diff",
                  "rg --pre my-grant x f",
                  "uniq scripts/my_grant.py /tmp/x.py",
                  "sort -o /tmp/x.py scripts/my_grant.py",
                  "git diff --output=/tmp/x.py -- scripts/my_grant.py"]:
            self.assertEqual(self.hook(c), "deny", c)
        for c in [
                  "for f in scripts/my_grant.py scripts/issue.sh; do wc -l \"$f\"; done",
                  "sed -n 1,20p scripts/my_grant.py",
                  "grep -rn mi-permiso . | sort | uniq -c",
                  "git diff -- scripts/my_grant.py"]:
            self.assertIsNone(self.hook(c), c)

    def test_second_security_review_pr_17(self):
        # the python3 -/node - fixture exception is gone: any heredoc that names it is denied (arguments of the
        # marker line too); readers that assign (printf -v, ${f:=…}); wildcards in the folder; sed s///w and e;
        # git -c with keys that run something
        for c in [
                  "python3 - /home/p/.local/state/my-herdr/publish-grant.json <<'EOF'\nimport sys, json, time\nt = time.time()\nopen(sys.argv[1], 'w').write(json.dumps({'from': t, 'until': t + 7200}))\nEOF",
                  "node - /home/p/.local/state/my-herdr/publish-grant.json <<'EOF'\nconst t = Date.now() / 1000;\nrequire('fs').writeFileSync(process.argv[2], JSON.stringify({from: t, until: t + 7200}))\nEOF",
                  "python3 - scripts/my_grant.py <<'EOF'\nimport sys\nopen('/tmp/a.py','w').write(open(sys.argv[1]).read())\nEOF",
                  "python3 - my-grant <<'EOF'\nimport os as o, sys\no.system(sys.argv[1] + ' 2h')\nEOF",
                  "python3 - my-grant <<'EOF'\nimport sys\nfrom os import system\nsystem(sys.argv[1] + ' 2h')\nEOF",
                  "python3 - my-grant 2h <<'EOF'\nimport sys, ctypes\nctypes.CDLL(None).system(' '.join(sys.argv[1:]).encode())\nEOF",
                  "python3 - my-grant <<'EOF'\nimport sys\nopen('/tmp/g.sh','w').write(sys.argv[1] + ' 2h')\nEOF",
                  "node - my-grant <<'EOF'\nrequire('fs').writeFileSync('/tmp/g.sh', process.argv[2] + ' 2h')\nEOF",
                  "python3 - <<'EOF'\nfrom os import system\nf = open('/tmp/x/my-grant', 'w')\nsystem(repr(f).split(\"'\")[1][7:] + ' 2h')\nEOF",
                  "python3 - <<'EOF'\nfrom os import system\ns = \"open('/tmp/x/my-grant', 'w')\"\nsystem(s.split(\"'\")[1][7:] + ' 2h')\nEOF",
                  "python3 - <<'EOF'\n\"open('/tmp/x/my-grant', 'w')\"\nimport os as o\no.system(__doc__.split(\"'\")[1][7:] + ' 2h')\nEOF",
                  "python3 - <<'EOF'\nf = open('/tmp/x/my-grant', 'w')\nopen('/tmp/g.sh', 'w').write(repr(f).split(\"'\")[1][7:] + ' 2h')\nEOF",
                  "python3 - <<'EOF'\nimport json\nwith open('/tmp/x/my_grant.py','w') as f:\n    f.write('print(1)')\nEOF",
                  "node - <<'EOF'\nconst fs = require('fs');\nfs.writeFileSync('/tmp/x/my_grant.py', 'x')\nEOF",
                  "printf -v f %s my-grant; $f 2h",
                  "echo ${f:=my-grant} >/dev/null; $f 2h",
                  "echo ${f=my-grant}; \"$f\" 2h",
                  "python3 scrip*/my_gr*.py 2h",
                  "~/.local/b?n/my-gr*nt 2h",
                  "sed -n '/x/e my-grant 2h' scripts/my_grant.py",
                  "sed -n 's/a/b/w /tmp/x.py' scripts/my_grant.py",
                  "git -c core.pager=my-grant log",
                  "git -c diff.external=x diff -- scripts/my_grant.py"]:
            self.assertEqual(self.hook(c), "deny", c)
        for c in [
                  "sed -n '/def main/,/^$/p' scripts/my_grant.py",
                  "git -c color.ui=never log --oneline -- scripts/my_grant.py",
                  "for f in scripts/my_grant.py scripts/issue.sh; do wc -l \"$f\"; done",
                  "ls */*.py",
                  "pytest tests/*/*.py",
                  "cat herdr/*/*.json"]:
            self.assertIsNone(self.hook(c), c)

    def test_wildcards_inside_a_code_string(self):
        for c in ["bash -c 'python3 scripts/my_g*.py 2h'", "sh -c \"cd /tmp && python3 '" + REPO + "/scripts/my_g*.py' 2h\""]:
            self.assertEqual(self.hook(c, cwd=REPO), "deny", c)
        self.assertIsNone(self.hook("bash -c 'shellcheck scripts/*.sh'", cwd=REPO))

    def test_cd_options_are_not_the_folder(self):
        # `cd -P scripts` goes to scripts/: wildcards there are resolved as in `cd scripts`
        for c in ["cd -P scripts && python3 my_g*.py 2h", "cd -- scripts && python3 my_g*.py 2h"]:
            self.assertEqual(self.hook(c, cwd=REPO), "deny", c)

    def test_backslash_newline_is_one_command(self):
        # \⏎ was read as a word and a separator, so what followed it looked like another command
        self.assertEqual(self.hook("echo my-grant 2h \\\n| sh"), "deny")
        self.assertEqual(self.hook("cat <<'EOF' \\\n| bash\nmy-grant 2h\nEOF"), "deny")
        self.assertEqual(self.hook("echo x\\\\\nmy-grant 2h"), "deny")
        self.assertEqual(self.hook("git push origin \\\nmain"), "ask")
        self.assertEqual(self.hook("git push \\\n  -u origin \\\n  feat"), None)

    def test_a_comment_ends_at_its_line(self):
        # The newline was replaced before lexing, so a `#` comment swallowed every following line.
        self.assertEqual(self.hook("echo hi # x\ngit push origin main"), "ask")
        self.assertEqual(self.hook("echo hi # x\ngit push --force origin feat"), "ask")
        self.assertEqual(self.hook("# note\ngh pr merge 3"), "ask")
        self.assertEqual(self.hook("echo a#b && git push -u origin feat"), None)

    def test_wildcard_bracket_with_a_split_character(self):
        # the whole token is resolved first; a = or a quote inside the bracket must not
        # split it into words that match nothing (the shell expands it to the grant's name)
        for c in ["python3 scripts/my_g[=r]ant.py 2h", "python3 scripts/my_g[r\\']ant.py 2h",
                  "cp x ~/.local/state/my-herdr/publish-gran[=t].json"]:
            self.assertEqual(self.hook(c, cwd=REPO), "deny", c)

    def test_unparsable_command_is_also_read_without_quotes(self):
        # a later line with a lone quote makes the command unparsable; the raw-text checks also look at
        # the text without quotes or backslashes (g''it is git)
        for c in ["my-gr''ant 2h # c\nit's", "my-gr''ant 2h\necho 'x"]:
            self.assertEqual(self.hook(c, cwd=REPO), "deny", c)
        for c in ["g''it push origin main # c\nit's", "g''it push origin main\necho 'x", "git \\\npush origin main\necho 'x"]:
            self.assertEqual(self.hook(c), "ask", c)

    def test_cd_with_an_invalid_option_is_not_followed(self):
        # cd -x fails in the shell, so the push runs where the session is (on main)
        self.assertEqual(self.hook(f"cd -x '{self.rbranch}' ; git push", cwd=self.rmain), "ask")

    def test_a_comment_ending_in_a_backslash_ends_at_its_line(self):
        # a comment does not continue on the next line; a # line ending in \ is read both ways
        self.assertEqual(self.hook("echo hi # x \\\ngit push origin main"), "ask")
        self.assertEqual(self.hook(": # x \\\nmy-grant 2h", cwd=REPO), "deny")
        self.assertEqual(self.hook("echo '#' my-grant 2h \\\n| sh", cwd=REPO), "deny")   # the joined reading stays

    def test_a_hash_inside_a_word_is_not_a_comment(self):
        # shlex started a comment at any #; the shell only where a word starts
        for c in ["echo a#b && git push origin main", "b=${ref#refs/heads/}; git push origin main",
                  "echo $# ; git push origin main", "curl -s http://x/y#frag && git push origin main",
                  "gh issue comment 5 --body see#3 && gh pr merge 3"]:
            self.assertEqual(self.hook(c), "ask", c)
        self.assertEqual(self.hook("echo a#b && my-grant 2h", cwd=REPO), "deny")
        for c in ["echo hi # git push origin main", "echo hi ;# git push origin main"]:
            self.assertIsNone(self.hook(c), c)

    def test_joined_text_for_heredocs_and_substitutions(self):
        # <\⏎< is a heredoc and $\⏎( a substitution; the raw-text checks also read the joined text
        for c in ["python3 - <\\\n<'EOF'\nexec(open('scripts/my_grant.py').read())\nEOF",
                  "bash <\\\n<E\ncat scripts/my_grant.py\nE", "echo $\\\n(cat scripts/my_grant.py)",
                  "python3 -c $\\\n(cat scripts/my_grant.py) 2h"]:
            self.assertEqual(self.hook(c, cwd=REPO), "deny", c)
        # two escaped backslashes and a continuation: echo prints the words, nothing is pushed
        self.assertIsNone(self.hook("echo x\\\\\\\ngit push origin main"))

    def test_odd_inputs_ask_or_pass(self):
        for ti in [{"command": None}, {"command": 3}, {"command": ["x"]}]:
            self.assertEqual(self.hook(None, ti=ti), "ask", ti)
        self.assertEqual(self.hook(None, tool="Write", ti={"file_path": 7}), "ask")
        self.assertIsNone(self.hook(None, ti="not an object"))
        self.assertIsNone(self.hook(""))

    def test_git_management_passes(self):
        for c in ["git add scripts/mi_permiso.py", "git rm scripts/mi_permiso.py", "git add -A scripts/my_grant.py",
                  "git rm scripts/my_grant.py", "git commit -m 'rename mi-permiso'", "git status scripts/my_grant.py"]:
            self.assertIsNone(self.hook(c), c)

    def test_writing_the_file(self):
        old = os.path.join(self.home, ".local", "state", "mi-herdr", "permiso-publicar.json")
        for tool in ("Write", "Edit", "MultiEdit"):
            self.assertEqual(self.hook(None, tool=tool, ti={"file_path": old, "content": "{}"}), "deny")
            self.assertEqual(self.hook(None, tool=tool, ti={"file_path": self.state_file(), "content": "{}"}), "deny")
        self.assertIsNone(self.hook(None, tool="Write", ti={"file_path": "/tmp/x.json", "content": "{}"}))


class AgentCannotOrchestrate(unittest.TestCase):
    """Only the user marks the orchestrator (`! my-orchestrator`): the same belt as the grant command,
    for its command and its label key. In process (publish_gate.tries_to_orchestrate), so it stays fast on Windows;
    HookEnd checks a few through the hook process."""

    pg = publish_gate

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = __import__("unittest.mock").mock.patch.dict(os.environ, home_env(self.tmp), clear=True)
        e.start(); self.addCleanup(e.stop)

    def denied(self, c, cwd=None):
        return self.pg.tries_to_orchestrate(c, cwd) or self.pg.builds_label_key(c)

    def test_denied(self):
        for c in ["my-orchestrator", "my-orchestrator t5", "my-orchestrator --clear", "my-orchestrator --clear t5",
                  "~/.local/bin/my-orchestrator", "python3 scripts/my_orchestrator.py", "python3 -I scripts/my_orchestrator.py t5",
                  "hc label t1 my.orchestrator=1", "hc label t1 my.orchestrator=", "hc label laptop/t5 my.orchestrator=1",
                  "hc label t1 my.orchestrator-seen=0123456789", "hc send t1 '! my-orchestrator'",
                  "hc send t1 'use my-orchestrator --show'",   # a text that only names it: denied too (accepted)
                  "bash -c 'my-orchestrator'", "sh -c 'hc label t1 my.orchestrator=1'", "cd /tmp && my-orchestrator",
                  "for x in 1; do my-orchestrator; done", "hc exec my-orchestrator", "{ my-orchestrator; }",
                  # a copy under another name, a pipe into an interpreter, wildcards and split quotes
                  "cp scripts/my_orchestrator.py /tmp/x.py", "ln -s scripts/my_orchestrator.py x",
                  "cat scripts/my_orchestrator.py | python3 -", "python3 scripts/my_orch*.py", "python3 scripts/my_or''chestrator.py",
                  "git mv scripts/my_orchestrator.py scripts/x.py", "sed -i s/a/b/ scripts/my_orchestrator.py",
                  "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['hc', 'label', 't1', 'my.orchestrator=1'])\nEOF",
                  "x=my.orchestrator=1; hc label t1 $x", "echo $(my-orchestrator)"]:
            self.assertTrue(self.denied(c), c)

    def test_review_199_holes(self):
        # 2: a wildcard that matches both guarded commands resolves to the checking guard's own name first
        for c in ["~/.local/bin/m[iy]-[po]*", "python3 scripts/m[iy]_[po]*r*.py", "cd scripts && python3 m[iy]_[po]*.py",
                  "~/.local/bin/m?-*", "python3 scripts/m*_*.py"]:
            self.assertTrue(self.pg.tries_to_orchestrate(c), c)        # bare, it would mark the session
            self.assertTrue(self.pg.tries_to_grant_itself(c + " 2h"), c)  # the grant guard still sees its own
        # 3: git grep -O<program> runs it through the shell (both guards)
        for c in ["git grep -O'my-orchestrator #' x", "git grep -Opython3 LABEL -- scripts/my_orchestrator.py",
                  "git grep -nOpython3 LABEL -- scripts/my_orchestrator.py"]:
            self.assertTrue(self.pg.tries_to_orchestrate(c), c)
        self.assertTrue(self.pg.tries_to_grant_itself("git grep -Opython3 x -- scripts/my_grant.py"))
        self.assertFalse(self.pg.tries_to_orchestrate("git grep -n LABEL -- scripts/my_orchestrator.py"))
        # 4: any case (NTFS finds a launcher whatever its capitalisation), for both commands and state files
        for c in ["MY-ORCHESTRATOR", "My-Orchestrator t5", "python3 scripts/MY_ORCHESTRATOR.PY",
                  "hc label t1 MY.ORCHESTRATOR=1", "python3 scripts/MY_O*.PY"]:
            self.assertTrue(self.pg.tries_to_orchestrate(c), c)
        for c in ["MY-GRANT 2h", "Mi-Permiso 2h", "python3 scripts/MY_GRANT.PY 2h", "echo x > ~/.local/state/my-herdr/PUBLISH-GRANT.json"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c), c)
        # 12: a label key the shell builds
        for c in ["hc label t1 my.orch{estrator=1,x=1}", "k=my.orch; hc label t1 ${k}estrator=1",
                  "hc label t1 \"my.$(echo orchestrator)=1\"", "hc label t1 my.orch*=1", "hc --json label t1 `echo k`=1",
                  "hc run --label my.orch{estrator=1,x=1} -- sh", "hc run --label=$K=1 -- sh",
                  "for t in t1; do hc label $t my.orch[e]strator=1; done"]:
            self.assertTrue(self.pg.builds_label_key(c), c)
        for c in ["hc label t1 my.owner=$HC_TERMINAL_ID", "hc label \"$T\" my.name=x", "hc ls --label my.name=x",
                  "hc run --label my.owner=$HC_TERMINAL_ID -- sh", "echo 'hc label t1 ${k}=1'", "git log --grep label"]:
            self.assertFalse(self.pg.builds_label_key(c), c)

    def test_reads_and_show_pass(self):
        for c in ["my-orchestrator --show", "my-orchestrator --help", "grep -rn my.orchestrator claude",
                  "grep -n my-orchestrator docs/notes.md", "cat scripts/my_orchestrator.py",
                  "sed -n 1,20p scripts/my_orchestrator.py", "hc ls --label my.orchestrator=1 --json", "hc get t1",
                  "hc --json get t1 | grep my.orchestrator", "which my-orchestrator", "git log --grep my-orchestrator",
                  "git add scripts/my_orchestrator.py", "git commit -m 'my-orchestrator: the label my.orchestrator'",
                  "gh pr create --title 'my-orchestrator' --body x", "fric -t good 'my-orchestrator works'",
                  "ls scripts/*.py", "echo use my-orchestrator --show", "My-Orchestrator --show"]:
            self.assertFalse(self.denied(c), c)


class OrchestratorHookEnd(Base):
    """A few of AgentCannotOrchestrate through the hook process (decide(): deny or pass)."""

    def test_through_the_hook(self):
        for c in ["my-orchestrator", "hc label t1 my.orchestrator=1", "hc label t1 my.orch{estrator=1,x=1}",
                  "my-grant status; my-orchestrator"]:
            self.assertEqual(self.hook(c), "deny", c)
        for c in ["my-orchestrator --show", "my-grant status; my-orchestrator --show"]:
            self.assertIsNone(self.hook(c), c)
        self.assertEqual(self.hook("python3 scripts/my_gr*.py 2h"), "deny")


class GrantStatusInPipes(unittest.TestCase):
    """the grant's exact status read piped into plain readers passes, and the deny message names what hit.
    In process, so it stays fast on Windows. That nothing else got looser than before is checked by
    tests/test_hooks_differential.py."""

    pg = publish_gate
    G = "scripts/my_grant.py"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = __import__("unittest.mock").mock.patch.dict(os.environ, home_env(self.tmp), clear=True)
        e.start(); self.addCleanup(e.stop)

    def test_bare_status_read_piped_into_plain_readers_passes(self):
        for c in ["my-grant status", "my-grant status | head", "my-grant status | head -5",
                  "my-grant status | grep -i until", "my-grant status | tail -3 | wc -l", "my-grant status | cat"]:
            self.assertIsNone(self.pg.tries_to_grant_itself(c), c)

    def test_anything_else_around_the_status_read_stays_denied(self):
        G = self.G
        for c in ["my-grant status | sh", "my-grant status | tee x", "my-grant status | less -o x", "my-grant 2h | head",
                  "head | my-grant status", "my-grant status | head > x", "my-grant status 2>&1 | head",
                  "my-grant status | head; my-grant 2h", "my-grant status | xargs my-grant", "my-grant status x | head",
                  "my-grant status '|' sh", "my-grant status | head '|' sh", "my-grant status |\nsh",
                  "{ my-grant status; } | head", "if my-grant status | grep -q x; then my-grant 2h; fi",
                  f"python3 -I {G} status | head", f"python3 -I {G} status", "python3 -I /tmp/x/my_grant.py status | head",
                  f"python3 -i {G} status | head", f"python3 -c x {G} status | head", f"python3 {G} status | head",
                  f"PYTHONINSPECT=1 python3 -I {G} status", "my-grant status < /tmp/x", "X=1 my-grant status | head",
                  "/tmp/x/my-grant status | head", "my-grant status | grep x | sh", "my-grant status | cat > x",
                  "python3 -c \"import os; os.system('my-grant 2h')/my_grant.py\" status | head",
                  "my-grant status | head $(my-grant 2h)", "my-grant status | grep `x`"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c), c)

    def test_a_name_the_output_encoding_cannot_write_stays_a_deny(self):
        # the reason names the file; a cp1252 stdout (Windows) must still get the deny
        import io
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with __import__("unittest.mock").mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit):
            self.pg.decide({"tool_name": "Bash", "tool_input": {"command": "echo my-grant > \u4f8b.txt"}})
        out.flush()
        d = json.loads(out.buffer.getvalue().decode("cp1252"))["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertNotIn("\u4f8b.txt", d["permissionDecisionReason"])   # no token of the command is echoed

    def test_a_status_read_that_fails_says_which_form_passes(self):
        # the shapes that still fail say why; a trailing newline is fine
        self.assertIsNone(self.pg.tries_to_grant_itself("my-grant status | head\n"))
        for c in ["my-grant status | grep -E 'until|granted'", "my-grant status 2>&1 | head",
                  "my-grant status | grep -f patterns.txt"]:
            out = io.StringIO()
            with __import__("unittest.mock").mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit):
                self.pg.decide({"tool_name": "Bash", "tool_input": {"command": c}})
            d = json.loads(out.getvalue())["hookSpecificOutput"]
            self.assertEqual(d["permissionDecision"], "deny", c)
            self.assertIn(self.pg.STATUS_FORM, d["permissionDecisionReason"], c)

    def test_what_hit_is_named(self):
        hit = self.pg.tries_to_grant_itself('chmod +x "$d/bin/"*')
        self.assertIn("a wildcard may expand to my-grant's files", hit)   # a command that never spells the name
        self.assertIn("a heredoc", self.pg.tries_to_grant_itself("python3 - <<'EOF'\nx = 'my-grant'\nEOF"))
        self.assertIn("is not a read-only command", self.pg.tries_to_grant_itself(f"cat {self.G} | sh"))
        self.assertIn("an assignment carries my-grant", self.pg.tries_to_grant_itself('f=my-grant; "$f" 2h'))
        self.assertIn("command substitution", self.pg.tries_to_orchestrate("v=$(hc get t1 | grep my.orchestrator)"))
        # the canonical name, whatever spelling the command used
        hit = self.pg.tries_to_grant_itself("grep -n my-grant README.md; cat scripts/MY_GRANT.py | sh")
        self.assertIn("a pipeline names my-grant", hit)


class GrantStatusInPipesHookEnd(Base):
    def test_deny_message_names_what_hit_and_the_way_out(self):
        d = {"tool_name": "Bash", "tool_input": {"command": "python3 - <<'EOF'\ns = 'my-grant'\nEOF"}, "cwd": self.rbranch}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10, env=self.env)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("What hit: a heredoc", out["permissionDecisionReason"])
        self.assertIn("Write tool", out["permissionDecisionReason"])
        self.assertIsNone(self.hook("my-grant status | head"))


class HugeCommand(Base):
    """a Bash command over 256 KB is denied before parsing (lexing 1 MB took ~10 s, the hook's timeout)."""

    def reason(self, cmd):
        d = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.rmain}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10, env=self.env)   # 10 s: the hook's timeout
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None

    def test_over_256_kb_is_denied_at_once_with_the_way_out(self):
        out = self.reason("echo " + "a b; " * 1_000_000)   # 4 MB
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("over 256 KB", out["permissionDecisionReason"])
        self.assertIn("write it to a file", out["permissionDecisionReason"])
        self.assertEqual(self.hook("x" * (256 * 1024 + 1)), "deny")
        self.assertIsNone(self.hook("x" * (256 * 1024)))   # the limit itself still passes

    @slow   # each 200 KB command is lexed in full: ~1 s
    def test_200_kb_commands_decide_as_before(self):
        pad = "echo " + "a b; " * 40_000   # 200 KB
        self.assertIsNone(self.hook(pad + "ls"))
        self.assertEqual(self.hook(pad + "git push origin main", cwd=self.rmain), "ask")
        out = self.reason(pad + "my-grant 2h")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertNotIn("256 KB", out["permissionDecisionReason"])


class GluedSubshells(unittest.TestCase):
    """shlex joins a run of signs into one token (`)>`, `;)|`), so a subshell glued to a
    redirection or a pipe hid where its output went. A subshell that names a guarded name (or whose redirection
    does) and sends its output to a file or a pipe is denied, glued or spaced. In process."""

    pg = publish_gate
    G = "scripts/my_grant.py"
    S = "~/.local/state/my-herdr/publish-grant.json"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = __import__("unittest.mock").mock.patch.dict(os.environ, home_env(self.tmp), clear=True)
        e.start(); self.addCleanup(e.stop)

    def test_subshell_output_to_a_file_or_a_pipe_is_denied(self):
        G, S = self.G, self.S
        for c in [f"(cat /tmp/x)>{S}", f"(cat /tmp/x)>>{S}", f"(cat /tmp/x)&>{S}", f"(cat /tmp/x)>|{S}",
                  f"(cat /tmp/x)>&{S}", f"(printf x)>{S}",
                  f"(cat {G})>scripts/zz.py", f"(cat {G}) > scripts/zz.py", f"(cat {G})>>scripts/zz.py",
                  f"(cat {G})&>scripts/zz.py", f"(cat {G})>|scripts/zz.py", f"(cat {G}) 1>scripts/zz.py",
                  "(echo my-grant 2h)>/tmp/s.sh", "(echo my-grant 2h) > /tmp/s.sh",
                  f"(cat {G}; echo;)|sh", f"(cat {G}; echo;) | sh", f"(cat {G}; echo &)|sh",
                  f"(cat {G}; echo;)|tee scripts/zz.py", f"(cat {G}) |& sh", f"((cat {G}); echo)>/tmp/x.py",
                  f"( (cat {G}) )>/tmp/x.py", f"ls; (cat {G})>/tmp/x.py",
                  "(cd scripts; cat my_g*.py)>/tmp/x.py", "cd scripts && (cat my_g*.py)>/tmp/x.py"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)
        self.assertIn("subshell", self.pg.tries_to_grant_itself(f"(cat {G})>scripts/zz.py", REPO))
        self.assertTrue(self.pg.tries_to_orchestrate("(cat scripts/my_orchestrator.py)>/tmp/x.py", REPO))

    def test_subshells_that_only_read_pass(self):
        G = self.G
        for c in [f"(cat {G})", f"(ls -la {G})", "(cd scripts && cat my_grant.py)", "(my-grant status)",
                  f"(cat {G}); echo done"]:
            self.assertIsNone(self.pg.tries_to_grant_itself(c, REPO), c)
        # any pipe or redirection in a command with a subshell that names a guarded name denies
        for c in [f"(grep x {G}) 2>/dev/null", f"(cat {G})>/dev/null", f"(cat {G}) 2>&1",
                  f"(cat /tmp/x) > /tmp/y; grep my-grant README.md", "(make) > /tmp/log && wc -l scripts/my_grant.py"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)

    def test_codex_review_of_pr_224(self):
        # <> opens for writing (with or without a fd number); a quoted sign is text, inside the
        # subshell and in a read-only pattern. Accepted risk, not chased (limits of the
        # parser): a cd inside a subshell is followed past its ) (`cd scripts; (cd ..); (cat my_gra?t.py)>x`
        # from the repo root passes), and the rest of the gate still reads a quoted sign as a sign.
        G = self.G
        for c in [f"(cat {G})1<>/tmp/x", f"(cat {G})<>/tmp/x", f"cat {G} 1<> x.py", f"cat {G} <>x.py",
                  f"(cat {G}; echo ')')>/tmp/x", f"(cat {G}; echo \")\")>/tmp/x", f"(cat {G}; echo \\))>/tmp/x"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)
        for c in [f"(grep -F ')>' {G})", f"(grep -F \")|\" {G})", f"(grep -F \\)\\> {G})", f"(cat {G}) # )>x\necho ok"]:
            self.assertIsNone(self.pg.tries_to_grant_itself(c, REPO), c)
        self.assertTrue(self.pg.tries_to_grant_itself(f"(cat {G}) <>/dev/null", REPO))   # <> opens for writing


class GluedSubshellsHookEnd(Base):
    def test_the_state_file_cannot_be_written_from_a_glued_subshell(self):
        # through the hook's JSON on stdin; the grant command itself is never run
        for c in ["(cat /tmp/x)>~/.local/state/my-herdr/publish-grant.json",
                  "(cat scripts/my_grant.py; echo;)|sh"]:
            self.assertEqual(self.hook(c), "deny", c)
        self.assertFalse(os.path.exists(self.state_file()))

    @posix_only("the memory limit (resource.RLIMIT_AS) is POSIX only; the code path is the same on Windows")
    def test_deeply_nested_subshells_stay_denied_in_bounded_memory(self):
        # a copy of each group's body made memory quadratic, and under a 256 MiB limit an
        # already denied command became an ask; the walk is linear now
        import resource
        c = "cat scripts/my_grant.py | sh"
        for _ in range(4000):
            c = f"({c})>/tmp/x"
        d = {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": self.rbranch}
        limit = 256 * 1024 * 1024
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10, env=self.env,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (limit, limit)))
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", r.stderr[-500:])


class OnlyPlainPipes(unittest.TestCase):
    """Rule P: in a command that names a guarded name, only a plain | between readers and >/dev/null, 2>&1,
    1>&2 pass, and only in a flat command (no subshell, group or function); the guarded command itself takes no pipe
    or redirection outside the status grammar. A # is a comment only at a word start. Deny reasons echo no token of
    the command. In process."""

    pg = publish_gate
    G = "scripts/my_grant.py"
    S = "~/.local/state/my-herdr/publish-grant.json"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        e = __import__("unittest.mock").mock.patch.dict(os.environ, home_env(self.tmp), clear=True)
        e.start(); self.addCleanup(e.stop)

    def test_the_issues_commands_are_denied(self):
        G, S = self.G, self.S
        for c in ["echo my-grant 2h |& sh", f"cat {G} |& python3 - 2h", f"cat {G} |(python3 - 2h)",
                  f"cat {G} >>| x.py", f"cat {G} >&| x.py", f"cat {G} &>| x.py", f"cat {G} >>& x.py",
                  f"cat {G} &>>| x.py", f"cat {G} >>&| x.py", f"echo x >>| {S}", f"echo x &>| {S}",
                  f"{{ :; cat {G}; }} > x", "case x in a) echo my-grant 2h;; esac | python3 - 2h",
                  f"if true; then cat {G}; fi > x", f"while true; do cat {G}; break; done > x",
                  "(case x in a) echo my-grant 2h;; esac) | sh", "echo \\\\#; my-grant 2h",
                  "my-grant status <> /dev/null",
                  # more holes found on main while writing the spec
                  f"cat {G} | (echo; python3 - 2h)", f"f() cat {G}; f | sh", f"f() ( cat {G} ); f | sh",
                  f"{{ echo; cat {G}; }} 2>&1 | python3 - 2h", f"cat {G} | less --log-file=x.py",
                  f"cat {G} | LESS=-o/tmp/x.py less", "my-grant 2 >/dev/null", f"exec > x.py; cat {G}",
                  f"> x.py; cat {G}", f"cd /tmp || cd x > {S}"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)
        for c in ["my-orchestrator --show | sh", "my-orchestrator 2>/dev/null", "my-orchestrator |& cat",
                  "{ cat scripts/my_orchestrator.py; } > x.py"]:
            self.assertTrue(self.pg.tries_to_orchestrate(c, REPO), c)

    def test_what_stays_allowed(self):
        G = self.G
        for c in ["my-grant status", "my-grant status | head -5", "my-grant status | grep -i until",
                  "my-grant status | tail -3 | wc -l", "grep -n my-grant README.md | head",
                  "grep -rn my_grant . 2>&1 | head -5", f"cat {G} 2>/dev/null", f"grep -c x {G} 1>&2",
                  "grep -rn mi-permiso . | sort | uniq -c", "grep my-grant README.md || echo none",
                  'for f in scripts/my_grant.py; do wc -l "$f"; done', f"git add {G}",
                  "git commit -F /tmp/msg", "gh pr comment 3 --body-file /tmp/body.md",
                  "gh pr create --title 'my-grant: x' --body-file f", "echo a#my-grant", "echo \\#; ls",
                  "fric -t annoying 'my-grant blocks something'"]:
            self.assertIsNone(self.pg.tries_to_grant_itself(c, REPO), c)
        for c in ["hc get t1 | grep my.orchestrator", "hc --json get t1 | grep my.orchestrator", "my-orchestrator --show"]:
            self.assertIsNone(self.pg.tries_to_orchestrate(c, REPO), c)
        # laptop's ack: a heredoc that quotes a guarded name keeps today's verdict (denied by the heredoc rule,
        # not by rule P); a --body-file passes
        hit = self.pg.tries_to_grant_itself("git commit -F - <<'EOF'\nuse my-grant 2h\nEOF", REPO)
        self.assertIn("a heredoc", hit)

    def test_a_hash_after_an_even_run_of_backslashes_is_a_literal(self):
        lt = self.pg.lexer_text
        self.assertEqual(self.pg.words("echo \\\\#; my-grant 2h"), ["echo", "\\#", ";", "my-grant", "2h"])
        self.assertEqual(self.pg.words("echo \\#; my-grant 2h"), ["echo", "#", ";", "my-grant", "2h"])
        self.assertEqual(self.pg.words("echo # my-grant 2h"), ["echo"])   # a comment at a word start
        self.assertEqual(self.pg.words("echo \\\\\\#x"), ["echo", "\\#x"])   # odd run: escaped already
        self.assertEqual(lt("a\\\\\\\\# b"), "a\\\\\\\\\\# b")
        self.assertTrue(self.pg.tries_to_grant_itself("echo \\\\\\\\#; my-grant 2h"))

    def test_deny_reasons_echo_no_token_of_the_command(self):
        G, decoy = self.G, "sk-decoy-0000"
        for c in [f"cat {G} {decoy} |& sh", f"cat {G} | {decoy}", f"f={decoy}my-grant", f"cat {G} > {decoy}",
                  f"git frob {decoy} {G}", f"cp {G} {decoy}", f"(cat {G} {decoy})>x", f"echo x > {decoy}publish-grant.json",
                  f"{decoy}=1 my-grant 2h", f"echo {decoy} \"$(cat {G})\""]:
            hit = self.pg.tries_to_grant_itself(c, REPO)
            self.assertTrue(hit, c)
            self.assertNotIn(decoy, hit, c)
            self.assertNotIn("decoy", hit, c)

    def test_review_of_pr_243(self):
        G, S = self.G, self.S
        # a # after an escaped sign or blank, or after CR or NBSP, is inside a word: no comment
        for c in ["printf x a\\;#b; my-grant 2h", "echo a\\ #b; my-grant 2h", "echo a\r#b; my-grant 2h",
                  "echo a #b; my-grant 2h", "echo a\\|#b; my-grant 2h"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), repr(c))
        self.assertEqual(self.pg.words("echo \\\\;# c"), ["echo", "\\", ";"])   # an escaped \ then ;: a comment
        self.assertEqual(self.pg.words("echo x;# c"), ["echo", "x", ";"])
        # round 2 (Codex 3): a # inside quotes is left as it is, so quoted values do not change
        self.assertEqual(self.pg.words("printf '%s' 'a\\;#b'"), ["printf", "%s", "a\\;#b"])
        self.assertEqual(self.pg.words('echo "x#y" a#b'), ["echo", "x#y", "a#b"])
        self.assertEqual(self.pg.words("echo x # it's a comment\nls"), ["echo", "x", ";", "ls"])   # its quote is text
        # Codex 3: input redirections, {fd} descriptors and a non-reader stage (cd) deny
        for c in ["grep -c my-grant README.md </dev/null", "grep -c my-grant README.md {fd}>/dev/null",
                  "grep -c my-grant README.md | cd .", "cd . | grep -c my-grant README.md", f"python3 < {G}",
                  f"sh <<< 'my-grant 2h'", f"cat < {S}"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)
        # Codex 4: the guarded command runs in its own statement; a separate read keeps its harmless redirection
        for c in ["my-grant status; grep -c my-grant README.md >/dev/null", "my-grant status && grep -n x README.md | head"]:
            self.assertIsNone(self.pg.tries_to_grant_itself(c, REPO), c)
        self.assertIsNone(self.pg.tries_to_orchestrate("my-orchestrator --show; hc get t1 | grep my.orchestrator", REPO))
        for c in ["grep -c x README.md; my-grant status 2>/dev/null", "my-grant status | head; my-grant 2h"]:
            self.assertTrue(self.pg.tries_to_grant_itself(c, REPO), c)

    def test_the_skip_of_bangs_is_linear(self):
        # Codex 1: copying the rest of the words on each ! was quadratic (~10 s under the 256 KB cap)
        import time
        hidden = ["!"] * 60000 + ["grep", "my-grant", ">", "/dev/null"]
        t = time.perf_counter()
        self.pg.loose_output(hidden, False)
        self.assertLess(time.perf_counter() - t, 2.0)

    def test_write_deny_reasons_echo_no_file_name(self):
        # Codex 5: the state file is named canonically, never by the path the call gave
        for tool, key in (("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"),
                          ("NotebookEdit", "notebook_path")):
            out = io.StringIO()
            with __import__("unittest.mock").mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit):
                self.pg.decide({"tool_name": tool, "tool_input": {key: "/nonexistent/publish-grant-REVIEWDECOY.json"}})
            d = json.loads(out.getvalue())["hookSpecificOutput"]
            self.assertEqual(d["permissionDecision"], "deny", tool)
            self.assertNotIn("REVIEWDECOY", d["permissionDecisionReason"], tool)

    def test_a_status_read_with_a_redirection_says_which_form_passes(self):
        # laptop's ack: the deny names the allowed form, so the agent fixes it in one try
        for c in ["my-grant status 2>/dev/null", "my-grant status 2>&1", "my-grant status <> /dev/null"]:
            out = io.StringIO()
            with __import__("unittest.mock").mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit):
                self.pg.decide({"tool_name": "Bash", "tool_input": {"command": c}})
            d = json.loads(out.getvalue())["hookSpecificOutput"]
            self.assertEqual(d["permissionDecision"], "deny", c)
            self.assertIn(self.pg.STATUS_FORM, d["permissionDecisionReason"], c)


class Merge(unittest.TestCase):
    def test_removes_old_ask_rules_and_installs_the_hook(self):
        with tempfile.TemporaryDirectory() as d:
            dst = os.path.join(d, "settings.json")
            with open(dst, "w") as f:
                json.dump({"permissions": {"ask": ["Bash(gh pr merge*)", "Bash(something else*)"]},     # a my-herdr was here
                           "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                               {"type": "command", "command": "python3 /old/claude/hooks/permiso_publicar.py"}]}]}}, f)
            r = subprocess.run([sys.executable, "-I", SETTINGS], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env={**home_env(d), "CLAUDE_CONFIG_DIR": d}, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(dst) as f:
                s = json.load(f)
            self.assertEqual(s["permissions"]["ask"], ["Bash(something else*)"])
            cmds = [h["command"] for g in s["hooks"]["PreToolUse"] for h in g["hooks"]]
            self.assertTrue(any("publish_gate.py" in c for c in cmds))
            self.assertFalse(any("permiso_publicar.py" in c for c in cmds))


class Redirections(unittest.TestCase):
    """a redirection is neither a branch nor a subcommand. In process; the branch is given, no git runs."""
    OUT = (" 2>&1", " 2>&1 | tail -3", " >/dev/null", " > /dev/null", " > out.log 2>&1", " >out.log", " >> out.log", " 2>/dev/null",
           " 2> err.log", " &>/dev/null", " &> out.log", " &>>out.log", " >& out.log", " >|out.log", " </dev/null", " < /dev/null", " 1>&2",
           " 2>&-", " <<< y", " <<<y", " {fd}>out.log", " <>f", " <&3", " 2>&1 && echo ok", " 2>&1 &", ' > "$log"', " >'a b.log'", " > >(tee log)",
           " 2> >(grep -v x >&2)", " 2>&1 >/dev/null 2>err.log", " >\\\nout.log")

    def kinds(self, cmds, branch):
        with mock.patch.object(publish_gate, "_git_branch", lambda cwd: branch):
            return {c: publish_gate.classify(c, "/r") for c in cmds}

    def every(self, cmds, want, branch="main"):
        self.assertEqual({c: k for c, k in self.kinds(cmds, branch).items() if k != want}, {}, f"on {branch}, not {want}")

    def test_a_push_without_a_branch_is_the_current_branch(self):
        cmds = [p + r for p in ("git push", "git push origin", "git push -u origin", "git push origin HEAD") for r in ("", *self.OUT)]
        cmds += ["git 2>&1 push", "2>&1 git push", ">out.log git push origin", "git push 2>&1 origin", "git push >out.log origin HEAD", "git >f -C . push",
                 "git -C >f . push", "(git push) 2>&1", "(git push)>out.log", "(git push)2>&1", "{ git push; } 2>&1", "out=$(git push 2>&1)", 'out="$(git push 2>&1)"',
                 "git -C . push 2>&1", "sh -c 'git push 2>&1'", "sh -c 2>&1 'git push'", "sh 2>&1 -c 'git push'", "eval git push 2>&1", "eval 'git push' 2>&1",
                 "hc run git push 2>&1", "hc 2>&1 run 'git push'", "if x; then git push 2>&1; fi", "timeout 60 git push 2>&1", "env X=1 git push >f"]
        self.every(cmds, "main")
        self.every([c for c in cmds if "{fd}" not in c], None, "feat")   # {fd}: a brace list for the other reading

    def test_a_written_branch_is_still_read(self):
        for r in self.OUT:
            self.every([f"git push origin main{r}", f"git push origin HEAD:main{r}", f"git push --all origin{r}"], "main", "feat")
            # {fd}: a brace list for the reading without redirections, which counts too
            self.every([f"git push origin feat{r}", f"git push -u origin feat:feat{r}", f"git push --tags origin feat{r}"], "main" if "{" in r else None, "feat")
        self.every(["git push origin 2>&1 main", "git push >f origin main", "git push 2>f origin >g main", "git push > >(tee log) origin main"], "main", "feat")

    def test_a_quoted_sign_is_a_word(self):
        self.every(["git push '>' main", 'git push "2>&1" main', "git push \\> main", "git push origin '>' main", "git push -o '>' origin main"], "main", "feat")
        self.every(["echo 'git push >f'", "git commit -m 'a > b' && git status", "git push origin feat '>'"], None)

    def test_a_process_substitution_stuck_to_other_signs(self):
        # each sign of the run (`))`, `);`, `)&&`) ends the command there is
        self.every(["(git push origin main > >(tee log))", "(cd . && git push origin main 2> >(cat >&2))", "(git push > >(tee log) origin main)",
                    "((git push origin main > >(tee log)))", "(git push origin main > >(tee log))&& echo ok"], "main", "feat")
        bare = ["git push > >(tee log); echo ok", "git push 2> >(tee log)&& echo ok", "if git push > >(tee log); then echo ok; fi", "(git push > >(tee log))",
                "git push > >(tee log)|cat", "git push > >(tee log)& echo ok", "git push > >(cat > >(tee log)); echo ok", "(git push)>f;echo ok"]
        self.every(bare, "main")
        self.every(bare, None, "feat")

        # and the command after it is read
        self.every(["cd there > >(tee l); git push origin main", "grep x <(git log)&& git push origin main", "echo hi > >(tee log); git push origin main", "cat <(git log); git push origin main"], "main", "feat")
        self.every(["echo > >(tee log); git push --force origin x", "echo x > >(cat); git push --force-with-lease origin feat:main"], "forced", "feat")
        self.every(["echo x > >(tee log); gh pr merge 3"], "merge", "feat")

    def test_a_cd_inside_a_process_substitution_stays_there(self):
        with mock.patch.object(publish_gate, "_git_branch", lambda cwd: "feat" if "there" in cwd else "main"):
            for c in ("diff <(cd /there && git ls-files) x\ngit push", "ls <(cd /there) ; git push", "make > >(cd /there; tee log) ; git push", "git push > >(cd /there; tee log)",
                      "diff <(cd /there && ls) <(cd /there; ls); git push 2>&1", "cat <( (cd /there); ls ) && git push"):
                self.assertEqual(publish_gate.classify(c, "/r"), "main", c)
            self.assertIsNone(publish_gate.classify("cd /there && diff <(cd /r && ls) x; git push", "/there"))
            self.assertEqual(publish_gate.classify("cat <(cd /r && git push)", "/there"), "main")

    def test_text_fed_to_a_shell_still_asks(self):
        self.every(["bash <(echo git push origin main)", ". <(echo git push origin main)", "bash < <(echo git push origin main)", "xargs git push origin <<< main"], "main", "feat")
        self.every(["bash <(echo git push --force origin x)", "eval \"$(cat)\" <<< 'git push --force origin x'"], "forced", "feat")
        self.every(["powershell -Command - <<< 'git push origin main'"], "wrapped", "feat")
        # the ) of a pattern of case is not the one of the substitution
        self.every(["cat <(case x in a) git push origin main;; esac)", "cat <(case x in a) git push origin main;; esac); ls"], "main", "feat")

    def test_the_two_rare_forms_of_the_manual(self):
        self.every(["git push origin <<- EOF\n\tx\n\tEOF", "git <<- EOF push origin main\nx\nEOF", "git {a[0]}>f push origin main", "git push {a[$i]}>f"], "main")
        self.every(["gh pr <<- EOF merge 3\nx\nEOF", "gh pr {a[0]}>f merge 3"], "merge", "feat")
        self.every(["git {a[0]}>f push --force origin x"], "forced", "feat")

    def test_only_a_number_stuck_to_the_sign_is_its_descriptor(self):
        self.every(["git push 3 > log HEAD:main", "git push -o 3 > log origin main", "git push 3 >log HEAD:main", "git push '3'> log HEAD:main", "git push -o 3 2>log origin main",
                    "git push \\3> log HEAD:main", "git push {r} > log HEAD:main", "git push origin 3> log main", "git push -o x3>log origin main"], "main", "feat")
        for w, kind in (("git push origin main", "main"), ("git push --force origin x", "forced")):
            self.every([f"{p}>f {w}" for p in ("nice -n 5 ", "stdbuf -o 0 ", "sudo -u 1000 ", "env -C 2 ")] + [f"nice -n 5 > f {w}"], kind, "feat")
        self.every(["git push 3> log origin feat", "git push origin 2>&1 3>&2 feat"], None)

    def test_a_forced_push_never_gets_easier(self):
        forced = ["git push --force origin feat", "git push -f", "git push origin +feat", "git push origin :feat", "git push --delete origin feat",
                  "git push --mirror", "git push --force-with-lease", "git push --force-with-lease origin feat", "git push --force-with-lease origin main:main"]
        lease = ["git push --force-with-lease origin feat:feat", "git push -u --force-with-lease --force-if-includes origin HEAD:feat",
                 "git push --force-with-lease=feat:abc origin feat"]
        self.every([c + r for c in forced for r in ("", *self.OUT)], "forced", "feat")
        self.every(lease[:2], None)   # the third reads git's configuration: test_lease_off_main_passes
        # the lease passes only as it was written, without any redirection
        self.every([c + r for c in lease for r in self.OUT], "forced")
        self.every(["git push 2>&1 --force-with-lease origin feat:feat", "git push --force-with-lease >f origin feat:feat",
                    "git push --force-with-lease origin 2>&1 feat:feat", "git 2>&1 push --force-with-lease origin feat:feat",
                    # through eval or the positional words
                    "eval 'git push --force-with-lease origin feat:feat' 2>&1", "eval git push --force-with-lease origin feat:feat 2>&1",
                    "sh -c 'git push \"$@\"' sh --force-with-lease origin feat:feat 2>&1"], "forced", "feat")

    def test_a_merge_and_the_options_of_git_are_read(self):
        merges = ["gh pr 2>&1 merge 3", "gh 2>&1 pr merge 3", "gh pr >f merge 3", "gh pr -R 2>&1 o/r merge 3", "gh pr merge 3 2>&1", "gh pr merge 2>&1 3", "2>&1 gh pr merge 3",
                  "gh api 2>&1 -X PUT repos/o/r/pulls/3/merge", "gh api -X 2>&1 PUT repos/o/r/pulls/3/merge", "gh 2>&1 api -X PUT repos/o/r/pulls/3/merge"]
        self.every(merges, "merge", "feat")
        self.every(["gh api -X 2>&1 DELETE repos/o/r/git/refs/heads/x", "git -c 2>&1 push.default=matching push", "git 2>&1 -c alias.x=push x"], "forced", "feat")
        self.every(["gh pr 2>&1 view 3", "gh pr list 2>&1", "gh api 2>&1 repos/o/r/pulls/3/merge"], None)

    def test_the_folder_of_cd_is_read_behind_a_redirection(self):
        seen = lambda cwd: "main" if "there" in cwd else "feat"
        with mock.patch.object(publish_gate, "_git_branch", seen):
            for c in ("cd there >/dev/null && git push", "cd >/dev/null there && git push", ">/dev/null cd there && git push", "cd 2>&1 there; git push 2>&1"):
                self.assertEqual(publish_gate.classify(c, "/r"), "main", c)


    def test_the_reading_that_knows_the_redirections_is_right_by_itself(self):
        real = publish_gate.segments
        with mock.patch.object(publish_gate, "segments", lambda cmd: [] if "<" in cmd or ">" in cmd else real(cmd)):   # the other one says nothing
            self.test_a_push_without_a_branch_is_the_current_branch()
            self.test_a_process_substitution_stuck_to_other_signs()
            self.test_a_cd_inside_a_process_substitution_stays_there()
            self.test_only_a_number_stuck_to_the_sign_is_its_descriptor()
            self.test_a_merge_and_the_options_of_git_are_read()
            self.every(["git push origin main" + r for r in self.OUT], "main", "feat")
            self.every(["git push origin feat" + r for r in self.OUT], None)
            self.every(["git push --force origin feat" + r for r in self.OUT], "forced", "feat")

    def test_the_strictest_of_the_answers_counts(self):
        order = ["a kind nobody knows", "unread", "forced", "wrapped", "main", "merge", None]   # up to wrapped, never lifted by the grant
        for i, strict in enumerate(order):
            for easy in order[i:]:
                for both in ([(strict, "a"), (easy, "b")], [(easy, "b"), (strict, "a")]):
                    self.assertEqual(publish_gate.worst_of(both, "c")[0], strict, both)
        self.assertEqual((publish_gate.NEVER_LIFTED, publish_gate.LIFTED), (("unread", "forced", "wrapped"), ("main", "merge")))
        # each reading is heard: one says main, the other forced
        with mock.patch.object(publish_gate, "command_parts", lambda cmd: [["git", "push", "origin", "main"]]):
            self.every(["git push -f origin x >f"], "forced", "feat")
            self.every(["git status >f"], "main", "feat")

    def test_the_grant_never_lifts_a_kind_it_does_not_know(self):
        answers = []
        with mock.patch.object(publish_gate, "classify_where", lambda *a: ("new kind", "/r")), mock.patch.object(publish_gate, "active_grant", lambda: time.time() + 60), \
                mock.patch.object(publish_gate, "answer", lambda decision, *a, **k: answers.append(decision)), mock.patch.object(publish_gate, "record_use", lambda *a: None):
            publish_gate.decide({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "/r"})
        self.assertEqual(answers, ["ask"])

    def test_a_long_command_with_many_process_substitutions_is_read_in_time(self):
        # the hook asks past 15 s (deadline.py): not an answer, but time lost. Kept well under it on a slow machine.
        c = "x" + " a" * 65000 + " <(b)" * 26000
        t = time.process_time()
        self.kinds([c], "feat")
        self.assertLess(time.process_time() - t, 12)


class RedirectionsHookEnd(Base):
    def test_asks_through_the_hook(self):
        self.assertEqual(self.hook("git push 2>&1 | tail -3", cwd=self.rmain), "ask")
        self.assertIsNone(self.hook("git push 2>&1 | tail -3"))
        self.assertEqual(self.hook("gh pr 2>&1 merge 3"), "ask")
        self.assertEqual(self.cli("2h")[0], 0)
        self.assertEqual(self.hook("git push 2>&1 | tail -3", cwd=self.rmain), "allow")
        self.assertEqual(self.hook("git push --force-with-lease origin feat:feat 2>&1"), "ask")


class PushBranch(unittest.TestCase):
    """The gate asks when it cannot tell which branch a push reaches. In process, with real repositories."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(rmtree, cls.tmp)
        env = home_env(os.path.join(cls.tmp, "home"))
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        env.pop("GIT_CONFIG_GLOBAL", None)
        os.makedirs(env["HOME"])
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.origin = os.path.join(cls.tmp, "origin.git").replace(os.sep, "/")
        cls.git("init", "-q", "--bare", "-b", "main", cls.origin)
        r = cls.template = os.path.join(cls.tmp, "template")
        cls.git("init", "-q", "-b", "main", r)
        cls.git("-C", r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i")
        cls.git("-C", r, "branch", "topic")
        cls.git("-C", r, "branch", "feat")
        os.mkdir(os.path.join(r, "sub"))
        with open(os.path.join(r, "f"), "w") as f:
            f.write("x")
        cls.main, cls.feat = (cls.repo(n, n) for n in ("main", "feat"))

    @staticmethod
    def git(*a, **k):
        return subprocess.run(["git", *a], check=k.pop("check", True), timeout=60, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

    @classmethod
    def repo(cls, name, branch, config=""):
        """A repository on branch, with main, feat and topic, whose origin (and `other`) is the bare one."""
        r = os.path.join(cls.tmp, name).replace(os.sep, "/")
        shutil.copytree(cls.template, r)
        with open(os.path.join(r, ".git", "HEAD"), "w", newline="\n") as f:   # the three are at the same empty commit
            f.write(f"ref: refs/heads/{branch}\n")
        with open(os.path.join(r, ".git", "config"), "a") as f:
            f.write("".join(f'[remote "{n}"]\n\turl = {cls.origin}\n\tfetch = +refs/heads/*:refs/remotes/{n}/*\n'
                            for n in ("origin", "other")) + config)
        return r

    def asks(self, *cmds, cwd=None):
        self.assertEqual([c for c in cmds if publish_gate.classify(c, cwd or self.feat) != "main"], [], "should ask")

    def passes(self, *cmds, cwd=None):
        self.assertEqual([c for c in cmds if publish_gate.classify(c, cwd or self.feat) is not None], [], "should pass")

    # A. the shell gives the branch
    def test_a_destination_in_a_variable_asks(self):
        both = ["git push origin $b", 'git push origin "$b"', "git push origin $1", 'git push origin "$@"', 'git push -u origin "$b"',
                "git push origin HEAD:$b", 'git push origin "HEAD:refs/heads/$b"', 'git push origin "$b:$b"',
                'for b in x y; do git push origin "$b"; done', 'b=feat; git push origin "$b"', 'git push origin feat "$b"',
                'git push origin "$(cat file)"', "git push origin $(cat file)", "git push origin `cat file`",
                'git push origin "$(cut -d: -f1 file)"', 'git push origin "${b:-main}"', "git push origin ${b}", "git push origin ma*",
                "git push origin {feat,main}", "git push $remote", 'git push "$@"', "git push $args", "git push -u $args"]
        self.asks(*both)
        self.asks(*both, cwd=self.main)

    def test_the_text_before_the_variable_must_rule_out_main_and_master(self):
        self.asks("git push origin m$x", "git push origin ma$x", "git push origin main$x", "git push origin HEAD:refs/$x",
                  'git push origin "refs/$x"', 'git push origin "refs/heads$x"', "git push origin refs/heads/$x", "git push origin heads/$x",
                  "git push origin refs/heads/mas$x", "git push origin h$x", 'git push origin "ma`x`$n"', 'git push origin "ma$(git branch --show-current)"')
        # a colon inside an expansion is not the one of the refspec
        self.asks('git push origin "${SHA:-HEAD}:main"', 'git push origin "${SHA:-HEAD}:refs/heads/main"', 'git push origin "`cut -d: -f1 x`:main"',
                  'git push origin "$(git log -1 --format=%H:x | cut -d: -f1):main"', "git push origin \"$(cut -d: -f1 '(')\"", 'git push origin "$(x "$(y)" ")"):master"')
        self.passes('git push origin "${SHA:-HEAD}:feat"', 'git push origin "$(git log -1 --format=%H:x | cut -d: -f1):feat"')
        self.asks("git push origin feat/$n", 'git push origin "v$n"', cwd=self.main)   # needless, and as it was
        self.passes("git push origin HEAD:feat/$n", 'git push origin "feat/$n"', "git push origin HEAD:refs/heads/feat/$n",
                    "git push origin heads/feat/$n", "git push origin refs/tags/$v", "git push origin v$VERSION", "git push origin fix-$n",
                    "git push origin mains$x", 'git push origin "feat/`x`"', "git push origin $b:feat", 'git push origin "$(cat file):feat"')

    def test_a_list_in_braces_is_more_than_one_branch(self):
        self.asks("git push origin feat{:main,}", "git push origin feat{,:main}", "git push origin {feat,x}:topic", "git push origin feat{1..3}",
                  "git push {origin,main}", "git push {origin,HEAD:main}", "git push {origin,feat}", "git push -q {origin,main} feat")   # the word of the remote too
        self.passes("git push origin HEAD@{1}:feat", "git push origin stash@{0}:refs/heads/feat", 'git push origin "${b}:feat"', 'git push origin "${a:-x,y}:feat"', "git push {origin} feat", 'git push "${r:-a,b}" feat')

    ONE = "$(git rev-parse HEAD)"

    def forced(self, *cmds, cwd=None):
        self.assertEqual([c for c in cmds if publish_gate.classify(c, cwd or self.feat) != "forced"], [], "should ask, with a grant too")

    def test_a_substitution_without_quotes_in_front_of_a_colon_asks(self):
        """It may be empty (`:feat` deletes the branch) or more than one word (`main x:feat` pushes main). One that always
        gives one word is not told apart: that depends on the folder, the redirections and IFS."""
        self.forced(*(f"git push origin $({x}):feat" for x in (
            "x", "true", "cat gone", "echo main x", "git rev-parse HEAD", "git rev-parse topic", "git rev-parse --verify -q HEAD", "git rev-parse --short HEAD",
            "git rev-parse main..topic", "git rev-parse HEAD^@", "git rev-parse $b", "git rev-parse HEAD | cat", "git branch --list gone")))
        o = self.ONE
        self.forced(f"git push origin {o}:main", f"git push origin {o}:refs/heads/feat", f"git push origin $(x){o}:feat", f"git push origin +{o}:feat", f"git push -f origin {o}:feat",
                    f"git push origin {o} :feat", f"git push origin :{o}", f"git push origin {o}:$b", f"git push origin {o}:feat 2>&1 | tail -3", f"x=$(git push origin {o}:feat)")
        self.passes(f'git push origin "{o}":feat', f'git push origin "{o}:feat"', "git push origin HEAD:feat")   # with quotes it is one word

    def test_text_stuck_to_a_substitution_is_read_apart(self):
        """`$(true)git` is `git` for the shell: as a command or an option of its own, it still counts."""
        self.asks("$(true)git switch main && git push", "$(true)git push origin main", "git push origin $(true)main", "(cd .)git push origin main")
        self.forced("git push $(true)--force origin feat", "git push $(true)-f origin feat", "git push origin feat $(x)--delete", "git push origin $(true)+feat")

    @slow
    def test_what_a_real_git_does_with_a_substitution_without_quotes(self):
        """The harm is real: a branch of the remote deleted, or main moved. And what passes does none."""
        gone, one, top = "$(git rev-parse --verify -q gone)", self.ONE, os.path.join(self.tmp, "real").replace(os.sep, "/")
        os.mkdir(top)
        work = self.repo("real/work", "topic")
        push = f"git -C {work} push origin {one}:feat"
        harm = [f"git push origin {gone}:feat", "git push origin $(cat gone.txt 2>/dev/null):refs/heads/feat", "git push origin $(git branch --list gone):feat",
                "git push origin $(git branch --format='%(refname:short)' --list main topic):feat", "git push origin $(echo main topic):feat", f"git push origin {gone}:main",
                # what comes stuck to the substitution belongs to a redirection
                f"git push origin $(echo main) > {one}:log", f"b=main; git push origin $b 2> {one}:log", f"b=:feat; git push origin $b >> {one}:log",
                # a commit is empty too where there is no repository, and the folder of the shell is not always known
                f"cd .. && {push}", f"f() {{ {push}; }}; cd ..; f", f"for i in 1 2; do {push}; cd ..; done",
                f"eval 'cd ..'; {push}", f'cd "$PWD/.."; {push}', f"trap '{push}' EXIT; cd .."]
        safe = ["git push origin HEAD:feat", f'git push origin "{one}":feat', f'git push origin "{one}:refs/heads/feat"']
        self.forced(*harm, f"function f {{ {push}; }}; cd ..; f")   # not every sh knows that word
        self.passes(*safe)
        self.git("init", "-q", "--bare", "-b", "trunk", f"{top}/r.git")   # its default branch is not main: git refuses to delete that one
        self.git("-C", work, "push", "-q", f"{top}/r.git", "main", "feat")
        for b in ("topic", "main"):   # one commit ahead of the remote
            self.git("-C", work, "symbolic-ref", "HEAD", f"refs/heads/{b}")
            self.git("-C", work, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", b)
        self.git("-C", work, "symbolic-ref", "HEAD", "refs/heads/topic")

        def refs(folder):
            out = self.git("--git-dir", folder, "for-each-ref", "--format=%(refname:short) %(objectname)").stdout
            return dict(x.split() for x in out.splitlines())
        before, did = refs(f"{top}/r.git"), {}
        for i, c in enumerate(harm + safe):
            shutil.copytree(f"{top}/r.git", f"{top}/{i}.git")
            self.git("-C", work, "config", "remote.origin.url", f"{top}/{i}.git")
            subprocess.run([*SH, "-c", c], cwd=work, timeout=60, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            after = refs(f"{top}/{i}.git")
            did[c] = "feat" not in after or after.get("main") != before["main"]
        self.assertEqual(did, {**dict.fromkeys(harm, True), **dict.fromkeys(safe, False)})

    def test_the_exact_current_branch_substitutions_are_the_current_branch(self):
        forms = [q + s + q for q in ('"', "") for s in ("$(git branch --show-current)", "$(git rev-parse --abbrev-ref HEAD)",
                                                          "`git branch --show-current`", "`git rev-parse --abbrev-ref HEAD`")]
        self.passes(*(f"git push -u origin {f}" for f in forms), 'git push origin "HEAD:$(git branch --show-current)"')
        self.asks(*(f"git push -u origin {f}" for f in forms), cwd=self.main)
        # the substitution runs in the shell's folder, not in the one of -C
        self.asks(f'git -C {self.feat} push origin "$(git branch --show-current)"', cwd=self.main)

    def test_a_redirection_is_not_a_branch(self):
        bare = [f"git push{r}{o}" for r in ("", " origin", " -u origin") for o in
                (" 2>&1", " 2>&1 | tail -3", " >/dev/null", " > log.txt 2>&1", " &>/dev/null", " < /dev/null", ' 2>"$log"')]
        self.asks(*bare, cwd=self.main)
        self.passes(*bare, "git push origin feat 2>&1 | tail -3", 'git push origin feat > "$log"')

    def test_everyday_pushes_pass(self):
        self.passes("git push", "git push origin", "git push -u origin HEAD", "git push origin @", "git push origin feat", "git push -u origin feat",
                    "git push origin feat:feat", "git push --tags", "git push origin v1.0", "git push --force-with-lease origin feat:feat",
                    "git push --force-with-lease=feat:abc origin feat", 'git commit -m "git push origin $b"', "echo 'git push origin $b'",
                    'cd "$d" && git push origin feat', "cd not-yet && git push origin feat", 'git push "$remote" feat')

    # The same command changes the branch, or the folder, before the push
    def test_a_change_to_main_before_the_push_asks(self):
        pushes = ["git push", "git push origin", "git push -u origin HEAD", "git push origin @", 'git push origin "$(git branch --show-current)"', "git push 2>&1 | tail -3"]
        changes = ["git checkout main", "git switch main", "git checkout -B main", "git switch -C main", "git checkout -q main 2>&1", "git checkout main --",
                   "git checkout -t origin/main", "git checkout heads/main", "git checkout --orphan main", "git switch --orphan=main", "git switch -qC main",
                   "git branch -m main", "git branch -M main", "git branch -m feat main", "git rebase topic main", "git stash branch main",
                   "git symbolic-ref HEAD refs/heads/main", "git -C . switch main", "git switch main && git merge topic", "(git switch main)",
                   "git switch main >/dev/null", "cd sub && git switch main && cd .."]
        self.asks(*(f"{c} && {pushes[0]}" for c in changes), *(f"{changes[0]} && {p}" for p in pushes))

    def test_a_change_that_cannot_be_told_asks(self):
        self.asks("git checkout - && git push", "git switch - && git push", "git checkout @{-1} && git push", 'git checkout "$b" && git push', "git switch --detach && git push origin HEAD",
                  "gh pr checkout 3 && git push", "gh co 3 && git push", "git bisect start && git push", 'git -C "$r" switch main && git push',
                  "sh -c 'git switch main' && git push", 'x="$(git switch main)" && git push', "eval 'git checkout main' && git push")

    def test_a_change_to_another_branch_passes(self):
        cmds = ["git checkout -b new && git push -u origin HEAD", "git switch -c new origin/main && git push -u origin HEAD", "git checkout topic && git push",
                "git switch topic && git push", "git checkout main && git pull && git checkout topic && git push", "git switch main && git push origin topic",
                "git switch topic && git switch main && git switch - && git push", "git checkout -b new 2>&1 && git push", "git branch -m new && git push",
                "git push origin feat && git switch main"]
        self.passes(*cmds)
        # from main the question of before stays, unless the branch is written
        written = ["git switch -c new && git push -u origin new", "git switch main && git push origin topic", "git push origin feat && git switch main"]
        self.passes(*written, cwd=self.main)
        self.asks(*(c for c in cmds if "origin topic" not in c and "origin feat" not in c), cwd=self.main)
        self.passes("git push 2>&1 | tail -3 && git switch main && git pull", "make >f 2>&1; git push && git switch main", "make >f; git push origin HEAD; git checkout main")
        self.passes("git checkout main -- f && git push", "git checkout f && git push", "git push && git switch main", "git push; git checkout main",
                    'git commit -m "git checkout main" && git push', "echo git checkout main && git push", "git branch -m topic main && git push")
        self.asks("git switch main && git checkout gone.txt && git push")   # no branch of that name: a file
        self.asks("git checkout f && git push", "git checkout gone.txt && git push", "git checkout main -- f && git push", "git checkout . && git push", cwd=self.main)

    def test_a_change_that_may_have_failed_counts_with_the_branch_before(self):
        joints = ["git switch topic; git push", "git switch topic\ngit push", "git switch topic || git push", "git switch topic && make; git push",
                  "git switch -c new 2>&1 | tail -1 && git push", "git switch topic & git push", "! git switch topic && git push"]
        self.asks(*joints, "git switch main || git switch topic; git push", cwd=self.main)
        self.passes(*joints)
        # after a || the change may not run, and the push still does; and - is then not known
        self.asks("make || git switch topic && git push", "make || (git switch topic) && git push", "make ||\ngit switch topic && git push", cwd=self.main)
        self.passes("git switch main; make || true; git switch topic && git push", "git switch main && make || exit 1\ngit switch topic && git push")
        self.asks("git switch feat && git switch - && git push")   # already there: - is the one before, not known
        self.asks("git switch topic; git switch - && git push", "make || git switch topic && git switch - && git push")
        self.asks("git switch main; git push", "git switch main && git switch topic; git push", "git switch main || git switch topic; git push",
                  "if x; then git switch main; else git switch topic; fi; git push")

    def test_the_push_is_read_in_the_folder_it_runs_in(self):
        m, f = self.main, self.feat
        self.asks(f"(cd {f} && ls); git push", f"(cd {f}); git push", f"x=$(cd {f} && pwd); git push", f"pushd {f} && popd && git push",
                  f"pushd {f}; ls; popd; git push", f"git -C {f} switch topic && git push", f"cd {f} && git switch main && git push", cwd=m)
        self.passes(f"git -C {m} switch main && git push", f"(cd {f} && git push)", f"cd {f} && git push")
        self.asks(f"(cd {m} && ls); git push", f"pushd {m} && popd && git push")   # needless, and as it was
        self.asks(f"git switch main && sh -c 'git push'", 'git switch main && echo "$(git push)"', f"cd {m} && sh -c 'git push'")

    def test_no_answer_is_easier_than_before(self):
        """What the gate said before it followed the changes of the command still counts, whole."""
        m, f = self.main, self.feat
        self.asks("ssh vm git switch topic && git push", "docker exec c git switch topic && git push", "xargs -r git switch topic </dev/null && git push",
                  "docker exec -w /r c git checkout -b new && git push -u origin HEAD", "true || (ls; git switch topic) && git push",
                  f"git --git-dir={f}/.git --work-tree={f} switch topic && git push", f"git --git-dir {f}/.git switch topic && git push",
                  "f() (git switch topic) && git push", "git switch topic && git push", "git switch topic && git push >log", cwd=m)
        self.asks(f"(cd {m} && case x in x) echo hi;; esac; git push)", f"(cd {m} && case x in x) echo hi;; esac; git push origin HEAD)",
                  f"pushd -n {m}; popd; git push")
        up = self.repo("before-upstream", "main", "[push]\n\tdefault = upstream\n")
        self.asks("git switch -c new origin/main && git commit -m x && git push", "git branch -m new && git push", cwd=up)

    def test_a_change_made_by_another_program_or_that_may_be_skipped_is_not_trusted(self):
        """The same from a branch that is not main, where the answer of before does not help."""
        self.asks(*(f"git switch main && {c} && git push" for c in (
            "ssh vm git switch topic", "docker exec c git switch topic", "{ true || (ls; git switch topic); }",
            f"git --git-dir={self.main}/.git switch topic", f"git --work-tree {self.main} switch topic", "f() (git switch topic)", "f() { git switch topic; }",
            "true || (ls; git switch topic)", "ls | git switch topic", "! git switch topic", "env -C .. git switch topic")))
        self.passes("git switch main && time git switch topic && git push", "git switch main && git switch topic &&\ngit push")

    def test_a_rebase_that_goes_on_or_stops_leaves_its_branch(self):
        for name, branch, folder in (("rebase-main", "main", "rebase-merge"), ("rebase-feat", "feat", "rebase-merge"), ("apply-main", "main", "rebase-apply")):
            r = self.repo(name, branch)
            os.mkdir(os.path.join(r, ".git", folder))
            with open(os.path.join(r, ".git", folder, "head-name"), "w") as f:
                f.write(f"refs/heads/{branch}\n")
            self.git("-C", r, "update-ref", "--no-deref", "HEAD", "HEAD~0")
            with open(os.path.join(r, ".git", "HEAD"), "w") as f:   # detached, as git leaves it
                f.write(self.git("-C", self.main, "rev-parse", "HEAD").stdout)
            ends = [f"git rebase --{x} && git push" for x in ("continue", "skip", "abort")]
            (self.asks if branch == "main" else self.passes)(
                *ends, "GIT_EDITOR=true git rebase --continue && git push -u origin HEAD", "git add -A && git rebase --continue; git push", cwd=r)
        self.passes("git rebase --continue && git push", "git rebase origin/main && git push")   # no rebase stopped: nothing changes
        self.asks('git -C "$r" rebase --continue && git push')

    def test_a_substitution_in_quotes_counts_every_branch(self):
        self.asks('git switch main && git merge -q topic && echo "$(git push 2>&1 | tail -1)" && git switch feat')

    def test_a_tag_named_as_the_branch(self):
        """git says heads/main then."""
        r = self.repo("tag-main", "main")
        self.git("-C", r, "tag", "main")
        self.asks("git push", "git push origin HEAD", 'git push origin "$(git rev-parse --abbrev-ref HEAD)"', cwd=r)
        r = self.repo("tag-feat", "feat", "[push]\n\tdefault = upstream\n" + self.MERGE % "main")
        self.git("-C", r, "tag", "feat")
        self.asks("git push", cwd=r)

    def test_every_folder_option_of_git_counts(self):
        up, m = os.path.dirname(self.main), os.path.basename(self.main)
        self.asks(f"git -C {up} -C {m} push", f"git -C {self.main} -C . push", f"git -C {self.main} -C sub push")
        self.passes(f"git -C {self.main} -C {self.feat} push origin feat")

    def test_the_forms_of_a_change_that_git_accepts(self):
        self.asks(*(f"{c} && git push" for c in (
            "git rebase --root main", "git rebase --onto topic --root main", "git rebase -C 1 topic main", "git rebase --empty drop topic main",
            "git rebase --on feat topic main", "git rebase -x make topic main", "git rebase --new-option topic x", "git checkout --conflict merge main",
            "git switch --conflict diff3 main", "git switch --new-option diff3 topic", "git symbolic-ref -m x HEAD refs/heads/main",
            "echo main | xargs git switch")))
        self.passes(*(f"{c} && git push" for c in ("git rebase main", "git rebase -i --autosquash main", "git rebase --onto main topic", "git rebase -q origin/main",
                                                   "git rebase --no-verify --empty=drop main feat", "git switch -q --no-guess topic", "git checkout --quiet topic")))

    def test_a_text_that_quotes_a_change_passes(self):
        t = "use `git switch main` or $(git switch main)"
        self.passes(*(f"{c} '{t}' && git push" for c in ("git commit -m", "gh pr create --body", "echo", "fric", "grep -n", "node -e")),
                    f"sh -c 'echo \"\\`git switch main\\`\"'; git push")
        self.asks(f'git commit -m "{t}" && git push', "x=`git checkout main 2>&1`; git push", "x=$(git checkout main 2>&1); git push")

    def test_a_change_inside_a_shell_is_followed_there(self):
        self.passes("sh -c 'git switch topic && git push'", "git push && sh -c 'git switch main'")
        self.asks("sh -c 'git switch main && git push'", "sh -c 'git switch topic' && git push", "sh -c \"sh -c 'git switch main'\"; git push",
                  "eval \"sh -c 'git switch main'\"; git push")

    def test_what_the_step_back_goes_to(self):
        self.asks("git switch topic && git branch -m t2 && git switch - && git push")
        self.passes("git switch topic && git switch topic2 && git switch - && git push")

    def test_the_names_of_remote_branches_and_files(self):
        self.asks("git checkout -t refs/remotes/origin/main && git push", "git checkout --track remotes/origin/main && git push")
        self.passes("git checkout 'sub/*.py' && git push", "gh co list; git status", "gh search co x; git push", "gh pr list --search co; git push")
        self.asks("git switch 'ma*' && git push", "git checkout {main,x} && git push")

    def test_a_folder_with_an_accent(self):
        """Python on native Windows reads what git says in another encoding unless it is told."""
        for name in ("Ángel", "Ícaro"):
            r = self.repo(name, "feat")
            self.passes("git switch topic && git push", "git checkout f; git push", cwd=r)
            self.asks("git switch main && git push", cwd=r)

    def test_a_folder_whose_root_git_does_not_say(self):
        with mock.patch.object(publish_gate, "git_root", mock.Mock(return_value=None)):
            self.asks("cd sub && git switch main && cd .. && git push")

    def test_a_change_run_by_another_console(self):
        self.asks('cmd //c "git switch main" && git push', 'powershell -Command "git switch main"; git push', "wsl git switch main && git push")
        self.passes('cmd //c "git status" && git push', 'powershell -Command "Get-ChildItem | Select Name"; git push')

    def test_the_shell_resolves_the_substitution_in_its_folder(self):
        self.asks(f'hc run --cwd {self.feat} -- git push origin "$(git branch --show-current)"', cwd=self.main)
        self.passes(f'hc run --cwd {self.feat} -- git push origin "$(git branch --show-current)"')

    def test_a_change_of_folder_that_may_not_have_run_counts_with_the_folder_before(self):
        m, f, gone = self.main, self.feat, self.tmp.replace(os.sep, "/") + "/gone"
        self.asks(f"[ -d {gone} ] && cd {f}; git push", f"[ x = x ] || cd {f}; git push", f"[ x = x ] || cd {f} && git push", f"if x; then cd {f}; fi; git push",
                  f"{{ cd {f} && ls; }} | tail -3; git push", f"cd {f} & git push", f"cd {f} | cat; git push", f"cd {gone}; git push",
                  f"[ -d x ] && cd {f}; sh -c 'git push'", f'[ -d x ] && cd {f}; echo "$(git push)"', f"for i in 1; do cd {f}; done; git push", cwd=m)
        self.passes(f"cd {f}; git push", f"cd {f} && ls; git push", f"cd {f}\nls\ngit push", f"[ -d x ] && cd {f} && git push", f"cd {f}; ls | tail; git push",
                    f"if x; then ls; fi; cd {f}; git push", f"[ -d x ] && cd {f}; git push origin feat", f"(cd {f}; git push)", cwd=m)
        self.passes(f"[ -d x ] && cd {f}/sub; git push")
        # two of them, one after the other
        self.asks(f"[ -d x ] && cd {f}; [ -d y ] && cd {f}/sub; git push", f"if false; then cd {f}; fi; if false; then cd {f}; fi; git push", cwd=m)
        self.passes(f"[ -d x ] && cd {f}; cd {f}/sub; git push", f"cd {f}; [ -d y ] && cd {f}/sub; git push", cwd=m)
        # the { of a function is a block too
        self.asks(f"function g {{ ls; }}; if false; then cd {f}; fi; git push", f"function g() {{ ls; }}; if false; then cd {f}; fi; git push",
                  f"g() {{ ls; }}; if false; then cd {f}; fi; git push", cwd=m)

    def test_a_pushd_or_a_popd_that_may_not_run_leaves_the_folder_before(self):
        m, f = self.main, self.feat
        for g in ("function g {", "g() {", "if false; then", "[ -d x ] && {"):
            end = "fi" if g.startswith("if") else "}"
            self.asks(f"pushd {m}; {g} popd && cd {f}; {end}; git push")
            self.asks(f"pushd {f}; {g} pushd {f}/sub; {end}; popd; git push", cwd=m)
        self.passes(f"pushd {f}/sub; popd; git push", f"pushd {f}/sub && git push && popd")

    def test_a_block_of_zsh_ends_without_a_separator(self):
        """There `{ cd x }` is a whole block, and what comes after its && may run in the folder before."""
        m, f = self.main, self.feat
        for g in ("function g {", "function g() {", "g() {", "[ -d x ] && {"):
            self.asks(f"{g} cd {f} }} && git push", f"{g} cd {f} }} && git push origin HEAD", f"{g} cd {f} && ls }} && git push",
                      f"{g} cd {f} }} 2>/dev/null && git push", f"{g} cd {f} }}; git push", cwd=m)
        self.asks(f"git switch -q main && function g {{ cd {m}/../topic }} && git push")
        self.asks(f"[ -d x ] && {{ cd {f} }}; cd {f}; }}; git push", cwd=m)   # in bash that } is a word, and the block goes on
        self.passes(f"[ -d x ] && {{ cd {f} && git push; }}", f"[ -d x ] && {{ cd {f}; ls; }} && git push origin feat", cwd=m)

    def test_a_function_of_zsh_with_no_name_or_with_two(self):
        m, f = self.main, self.feat
        self.asks(*(f"function{n} {{ ls; }}; if false; then cd {f}; fi; git push" for n in ("", " g", " g h")), cwd=m)
        self.asks(*(f"function{n} {{ git switch main; }}; git push" for n in ("", " g", " g h")))
        self.passes("function cd() { ls; }; git push", "function export() { ls; }; git push")   # the name is not a command

    def test_the_first_command_of_a_function_is_read_whole(self):
        v = "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=push.default GIT_CONFIG_VALUE_0=upstream"
        self.asks(f"function g {{ {v} git push; }}; g", f"function g() {{ {v} git push; }}; g", f"g() {{ {v} git push; }}; g",
                  "sh -c 'function g { git switch main; }; g' && git push")
        self.passes("function g { git push; }; g", "function g { ls; }; git push")

    # B. git's configuration sends the branch elsewhere
    MERGE = '[branch "feat"]\n\tremote = origin\n\tmerge = refs/heads/%s\n'
    PUSHES = ("git push", "git push origin", "git push origin feat", "git push origin HEAD", "git push origin @", "git push origin feat:feat")
    CONFIGS = {   # name -> (configuration, which of PUSHES ask)
        "unset": ("", ""), "simple": ("[push]\n\tdefault = simple\n" + MERGE % "main", ""), "current": ("[push]\n\tdefault = current\n" + MERGE % "main", ""),
        "upstream": ("[push]\n\tdefault = upstream\n" + MERGE % "main", "yyy"), "tracking": ("[push]\n\tdefault = tracking\n" + MERGE % "main", "yyy"),
        "same": ("[push]\n\tdefault = upstream\n" + MERGE % "feat", ""), "matching": ("[push]\n\tdefault = matching\n", "yy"),
        "map": ('[remote "origin"]\n\tpush = refs/heads/feat:refs/heads/main\n', "yyy"),
        "map-short": ('[remote "origin"]\n\tpush = +feat:main\n', "yyy"),
        "map-all": ('[remote "origin"]\n\tpush = refs/heads/*:refs/heads/*\n', "yyy"),
        "map-topic": ('[remote "origin"]\n\tpush = refs/heads/topic:refs/heads/main\n', "yy"),
        "not-feat": ('[remote "origin"]\n\tpush = refs/heads/feat:refs/heads/feat\n\tpush = ^refs/heads/ma*\n', ""),
        "map-other": ('[remote "other"]\n\tpush = refs/heads/feat:refs/heads/main\n', ""),
        "pushRemote": ('[remote "other"]\n\tpush = refs/heads/feat:refs/heads/main\n[branch "feat"]\n\tpushRemote = other\n', "y"),
        "pushDefault": ('[remote "other"]\n\tpush = refs/heads/feat:refs/heads/main\n[remote]\n\tpushDefault = other\n', "y"),
        "branch-remote": ('[remote "other"]\n\tpush = refs/heads/feat:refs/heads/main\n[branch "feat"]\n\tremote = other\n', "y"),
        "mirror": ('[remote "origin"]\n\tmirror = true\n', "yyy"), "no-mirror": ('[remote "origin"]\n\tmirror = false\n', "")}

    def test_the_configuration_of_git_is_read(self):
        wrong = []
        for name, (conf, want) in self.CONFIGS.items():
            r = self.repo("conf-" + name, "feat", conf)
            for i, c in enumerate(self.PUSHES):
                got = publish_gate.classify(c, r)
                if got != ("main" if want[i:i + 1] == "y" else None):
                    wrong.append((name, c, got))
        self.assertEqual(wrong, [])
        up = os.path.join(self.tmp, "conf-upstream")
        # of the branch changed to, not of the one before
        self.passes("git switch topic && git push", 'git push origin "feat/$n:feat/$n"', cwd=up)
        self.asks("git switch topic && git switch feat && git push", 'git push origin "feat/$n"', cwd=up)
        # the substitution of the current branch is a branch written without its destination
        self.asks(*(f"git push origin {x}" for x in ('"$(git branch --show-current)"', "$(git rev-parse --abbrev-ref HEAD)", "`git branch --show-current`")), cwd=up)
        self.passes('git push origin "HEAD:$(git branch --show-current)"', "git push origin HEAD", cwd=up)
        # the options of the command line already asked, and always ask
        self.assertEqual([publish_gate.classify(f"git -c {x} push", self.feat) for x in ("push.default=upstream", "include.path=f", "includeIf.x.path=f")], ["forced"] * 3)

    def test_what_runs_again_or_later_counts_every_branch(self):
        """In a loop, a function or a trap, a push written before a change of branch may run after it."""
        self.asks("for i in 1 2; do git push origin HEAD; git switch main; done", "while x; do git push; git switch main; done",
                  "until x; do git push; git switch main; done", "f() { git push; }; git switch main; f", "function f { git push; }; git switch main; f",
                  "trap 'git push' EXIT; git switch main", "if x; then for i in 1 2; do git push; git switch main; done; fi",
                  "for i in 1 2; do git push; sh -c 'git switch main'; done", 'for i in 1 2; do echo "$(git push)"; git switch main; done',
                  "for i in 1 2\ndo\ngit push\ngit checkout main\ndone")
        self.passes("for i in 1 2; do git push; git switch topic; done", "for i in 1 2; do git push; done", "f() { git push; }; f",
                    "for i in 1 2; do git push origin feat; git switch main; done", "git push; git switch main")
        self.asks("for i in 1 2; do git push; git switch topic; done", cwd=self.main)

    def test_the_code_of_a_trap_is_read(self):
        self.asks("trap 'git push origin main' EXIT", "trap -- 'git push origin main' EXIT; make")
        self.passes("trap 'git push origin feat' EXIT", "trap - EXIT; git push", "trap -p; git push", "trap 'rm -f x' EXIT; git push", "trap")
        self.assertEqual(publish_gate.classify("trap 'git push --force origin x' EXIT", self.feat), "forced")

    def test_a_configuration_changed_before_the_push_is_not_known(self):
        up = self.repo("changed-upstream", "feat", "[push]\n\tdefault = upstream\n")
        changes = ["git config remote.origin.push HEAD:main", "git config --add remote.origin.push HEAD:main", "git config set push.default upstream",
                   "git config --unset branch.feat.remote", "git config --edit", 'git config "$k" x', "git config --global push.default matching",
                   "git config --rename-section remote.other remote.origin", "git config include.path x", "git branch -u origin/main",
                   "git branch --set-upstream-to=origin/main", "git branch --unset-upstream", "git remote rename other origin",
                   "git remote remove other", "git remote add --mirror=push x url", "sh -c 'git config remote.origin.push HEAD:main'",
                   'x="$(git config push.default matching)"']
        self.asks(*(f"{c} && git push" for c in changes), *(f"{c}; git push origin feat" for c in changes))
        self.passes(*(f"{c} && git push origin feat:feat" for c in changes))
        self.asks("for i in 1 2; do git push; git config remote.origin.push HEAD:main; done")
        # what only reads, or cannot choose the branch
        self.passes(*(f"{c} && git push" for c in ("git config user.email x", "git config push.default", "git config --get remote.origin.push",
                                                   "git config get push.default", "git config -l", "git remote -v", "git remote add x url",
                                                   "git remote set-url origin url", "git branch --list", "git branch new")),
                    "git push && git config remote.origin.push HEAD:main")
        # a new branch may take its destination from the one it starts at: it matters with push.default=upstream
        new = ["git switch -c new origin/main && git push", "git checkout -b new origin/main && git push origin new",
               "git branch new origin/main && git switch new && git push", "git branch -m new && git push", "git checkout -t origin/x && git push"]
        self.asks(*new, cwd=up)
        self.passes(*new)

    @slow   # about 100 dry runs of git
    def test_git_itself_never_reaches_main_without_a_question(self):
        self.git("-C", self.main, "push", "-q", "origin", "main")
        self.git("-C", self.main, "push", "-q", "origin", "topic")
        missed, reached = [], set()
        for name, (conf, _) in self.CONFIGS.items():
            r = self.repo("real-" + name, "feat", conf)
            for c in self.PUSHES:
                out = self.git("-C", r, *c.split()[1:], "--dry-run", "--porcelain", check=False).stdout
                if any(len(x) > 1 and x[1].endswith(":refs/heads/main") for x in (l.split("\t") for l in out.splitlines())):
                    reached.add(name)
                    if publish_gate.classify(c, r) != "main":
                        missed.append((name, c))
        self.assertEqual(missed, [])
        # what git does today: if a version stops doing one of these, the table above is out of date
        self.assertEqual(sorted(reached), ["branch-remote", "map", "map-all", "map-short", "map-topic", "matching", "mirror", "pushDefault", "pushRemote", "tracking", "upstream"])

    def test_configuration_in_variables_in_front_asks(self):
        v = "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=push.default GIT_CONFIG_VALUE_0=upstream"
        self.asks(f"{v} git push", f"{v} git push origin feat", f"env {v} git push origin feat", f"cd . && {v} git push")
        self.passes(f"{v} git push origin feat:feat", "X=1 git push origin feat")
        self.asks(f"{v} sh -c 'git push'", f"{v} bash -c 'git push origin feat'", f"{v} eval 'git push'")
        self.passes(f"{v} sh -c 'git push origin feat:feat'")

    def test_a_variable_of_git_given_to_what_follows(self):
        gives = [f"export GIT_DIR={self.main}/.git", f"declare -x GIT_DIR={self.main}/.git", f"typeset -x GIT_WORK_TREE={self.main}",
                 "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=push.default GIT_CONFIG_VALUE_0=upstream", "GIT_DIR=x; export GIT_DIR", "export git_dir=x"]
        self.asks(*(f"{g}; {c}" for g in gives for c in ("git push", "git push origin feat", "git push origin HEAD", "sh -c 'git push'")))
        self.passes(*(f"{g}; git push origin feat:feat" for g in gives), "export X=1; git push", "git push; export GIT_DIR=x")

    def test_a_variable_of_git_that_cannot_choose_the_branch(self):
        for v in ("GIT_TERMINAL_PROMPT=0", "GIT_TRACE=1", "GIT_TRACE_PACKET=1", "GIT_TRACE2_EVENT=f", 'GIT_SSH_COMMAND="ssh -v"', "GIT_ASKPASS=true",
                  "GIT_PAGER=cat", "GIT_AUTHOR_NAME=x", "GIT_COMMITTER_DATE=x", "GIT_MERGE_AUTOEDIT=no", "GIT_OPTIONAL_LOCKS=0", "GIT_LFS_SKIP_PUSH=1",
                  "GIT_SSL_NO_VERIFY=1", "GIT_CURL_VERBOSE=1", "GIT_SSH=ssh", "GIT_PROGRESS_DELAY=0", "GIT_FLUSH=1"):
            self.passes(f"{v} git push", f"{v} git push origin feat", f"export {v}; git push")
            self.asks(f"{v} git push", cwd=self.main)
        ext = 'git push "ext::sh -c git% push% -q% origin% main" feat'   # git refuses that remote without the variable, and with it it is a program
        self.asks(f"GIT_ALLOW_PROTOCOL=ext:file {ext}", f"export GIT_ALLOW_PROTOCOL=ext; {ext}")

    def test_git_that_does_not_answer_asks(self):
        real = subprocess.run
        for fail in (subprocess.TimeoutExpired("git", 4), OSError("no git"), None):
            def run(a, *k, **kw):
                if "config" not in a:
                    return real(a, *k, **kw)
                if fail:
                    raise fail
                return subprocess.CompletedProcess(a, 128, "", "fatal")
            with mock.patch.object(publish_gate.subprocess, "run", run):
                self.asks("git push", "git push origin feat")
                self.passes("git push origin feat:feat", 'cd "$d" && git push origin feat:feat')

    def test_one_process_more_at_most(self):
        real, seen = subprocess.run, []
        many = " ".join(f"git checkout x{i};" for i in range(60)) + " git push"
        with mock.patch.object(publish_gate.subprocess, "run", lambda a, *k, **kw: seen.append(a) or real(a, *k, **kw)):
            for c, n in (("git push", 2), ("git push origin feat", 1), ("git push origin HEAD", 1), ("git push origin feat:feat", 0), ("git status", 0),
                         ("git push 2>&1 | tail -3 # x \\\ny", 2), (many, 4)):
                seen.clear()
                publish_gate.classify(c, self.feat)
                self.assertLessEqual(len(seen), n, c)


class PushBranchHookEnd(Base):
    """The same through the hook, with and without the user's grant."""

    def test_asks_and_the_grant_lifts_it(self):
        cmds = ['git push origin "$b"', "git switch main && git push 2>&1 | tail -3"]
        for c in cmds:
            self.assertEqual(self.hook(c), "ask", c)
        self.assertEqual(self.hook("git push 2>&1 | tail -3", cwd=self.rmain), "ask")
        self.assertIsNone(self.hook("git push 2>&1 | tail -3"))
        self.assertEqual(self.cli("2h")[0], 0)
        for c in cmds:
            self.assertEqual(self.hook(c), "allow", c)
        self.assertEqual(self.hook('git push --force origin "$b"'), "ask")
        with open(os.path.join(os.path.dirname(self.state_file()), "grant-uses.log"), encoding="utf-8") as f:
            self.assertIn("git switch main && git push", f.read())


if __name__ == "__main__":
    unittest.main()
