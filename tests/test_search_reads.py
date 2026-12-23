"""The secrets guard denies a recursive search that would print a secret file it does not name
(claude/hooks/search_reads.py). Real folders and git, fake values; in-process but for one run of the hook."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _home import home_env
from _platform import posix_only, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "claude", "hooks", "secrets_guard.py")
sys.path.insert(0, os.path.dirname(HOOK))
import search_reads, secrets_guard  # noqa: E402

BIG = search_reads.TOO_BIG


def link_to(src, dst):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(src, dst)
    else:
        os.symlink(src, dst)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.tmp)
        self.env = home_env(os.path.join(self.tmp, "home"))
        os.mkdir(self.env["HOME"])
        p = mock.patch.dict(os.environ, self.env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.p = os.path.join(self.tmp, "p")
        os.mkdir(self.p)

    def put(self, *paths, root=None):
        for path in paths:
            f = os.path.join(root or self.p, *path.split("/"))
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w", encoding="utf-8") as h:
                h.write("FAKE=x\n")

    def git(self, ignore):
        subprocess.run(["git", "init", "-q", self.p], check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        with open(os.path.join(self.p, ".gitignore"), "w", encoding="utf-8") as h:
            h.write(ignore)

    def reads(self, cmd, cwd=None):
        return search_reads.found(cmd, cwd or self.p, secrets_guard.secret_in)

    def stopped(self, *cmds):
        for c in cmds:
            self.assertTrue(isinstance(self.reads(c), str), c)

    def passes(self, *cmds):
        for c in cmds:
            self.assertIsNone(self.reads(c), c)


class Tools(Base):
    """A project with an ignored hidden secret, an ignored plain one and code."""

    def setUp(self):
        super().setUp()
        self.put(".env", "config/app.env", "src/a.py", "src/b.json", ".env.example", "web/node_modules/x/cacert.pem", ".venv/lib/cacert.pem")
        self.git(".env\n*.env\nnode_modules/\n.venv/\n")

    def test_grep(self):
        self.stopped("grep -rn x .", "grep -rn x", "grep -R x config", "grep -nri x .", "egrep --recursive x .", "grep -d recurse x .", "grep -rne x .",
                     "grep -rn x *", "grep -rn x c*", "grep -rn x ./con*/", "grep -rn -A 3 x .", "command grep -rn x .", "grep -rn x . 2>/dev/null",
                     "grep -rn x . | head", "git log | grep -rn x", "grep -rn --include='*.env*' x .", "grep -rn --include='*.py' --include='*' x .",
                     "grep -rn --include='*.{env,py}' x .", "grep -rn -- x .")
        self.passes("grep -rn x src", "grep -n x src/a.py", "grep x *", "grep -rln x .", "grep -rc x .", "grep -rq x .", "grep -rL x .",
                    "grep -rn --include='*.py' x .", "grep -rn x . --include=*.py", "grep -rn --include='*.{ts,tsx}' x .", "grep -rn --include '*.md' x .",
                    "grep -rn --include='*.json' x .", "grep -rn x web", 'grep -rn x "$DIR"', "grep -rn x missing")

    def test_rg(self):
        self.stopped("rg --hidden --no-ignore x", "rg -uu x", "rg -u x", "rg -u x config", "rg -uu x < /dev/null", "rg --no-ignore-vcs x config", "rg x config/*", "rg -g '*' x",
                     "rg -g '*.py' -g '*' x", "rg --iglob '*.ENV*' x", "rg -uu -n x .", "rg -uuL x")
        self.passes("rg -uu x < src/a.py", 'rg -uu x <<< "$v"', "rg x", "rg x .", "rg --hidden x", "rg -L x", "rg x config", "rg -uul x", "rg -uuc x", "rg -uu --files", "rg -uu -g '*.py' x",
                    "rg -uu -t py x", "rg -t json x", "rg -uu x src", "echo a | rg -uu x", "rg -uu x -")

    def test_git_grep(self):
        self.stopped("git grep --no-index x", "git grep --untracked --no-exclude-standard x", "git -C config grep --no-index x",
                     "git grep --no-index x -- config")
        self.passes("git grep x", "git grep -n x -- .", "git grep --untracked x", "git grep --no-index x -- '*.py'", "git grep -l --no-index x")

    def test_findstr(self):
        self.stopped("findstr /s x *", "findstr //s //i x '*.*'", "findstr /spin x *", 'cmd //c "findstr /s x *"', "findstr /s /c:x *.env*", 'cmd //c "findstr /s /c:x config\\*"',
                     "cd src && findstr /s x '..\\*'")
        self.passes("findstr /s x *.py", "findstr /m /s x *", "findstr x *", "findstr /s x *.json")

    def test_what_the_search_is_told_to_leave_out(self):
        self.passes("grep -rn --exclude-dir=config --exclude=.env x .", "grep -rn --exclude-dir con* --exclude '*.env' x .", "grep -rn --exclude='*env*' x .", "grep -rn --exclude-dir={config,y} --exclude={.env,z} x .",
                    "rg -uu -g '!*.env' x", "rg -uu -g '!config/' -g '!.env' x", "rg -uu --glob='!config' --glob='!*env' x", "rg -uu -g '!**/config/**' -g '!.env' x")
        self.passes("grep -rn --exclude='*.env' --exclude='.env' --include='*.py' x .", "grep -rn --include='*.env' --exclude='*env' x .")
        self.stopped("grep -rn --exclude-dir='{config,y}' --exclude=.env x .", "grep -rn '--exclude={.env,app.env}' x .", "grep -rn --exclude='*.log' --include='*.py' x .",      # an --exclude first: what matches neither is read
                     "grep -rn --exclude-dir=config x .", "grep -rn --exclude='*.env' --include='*env' x .", "grep -rn --exclude=.ENV x config .",
                     "rg -uu -g '!config' x", "rg -uu -g '!app.env/' -g '!.env' x", "rg -uu --iglob '!*.env' x", "rg -uu -g '!*.env' -g '*' x", "rg -uu -g '!src/*.env' x")

    def test_redirections_alone(self):      # found on past commands: the tail was empty
        self.passes("{ ls; } 2>/dev/null; grep -n x src/a.py", "for f in a; do echo $f; done 2>/dev/null | grep x", "(ls) > /dev/null; rg x src")
        self.stopped("{ ls; } 2>/dev/null; grep -rn x .")

    def test_where_the_command_runs(self):
        self.stopped("cd config && grep -rn x .", "cd src && grep -rn x ..", "(cd src && ls); grep -rn x .", "x=$(cd src && pwd); grep -rn x .",
                     '(cd "$D" && make) && grep -rn x .', "cd src; cd - && grep -rn x .", "pushd src; popd; grep -rn x .", 'grep -rn x "$PWD"',
                     "grep -rn x ${PWD}/config", "cd src && hc run --cwd .. 'grep -rn x .'", "ls nothing || grep -rn x .", "bash -c 'grep -rn x .'", "echo $(grep -rn x .)", "if true; then grep -rn x .; fi",
                     f"cd / && grep -rn x '{self.p.replace(os.sep, '/')}'", "hc run 'grep -rn x .'")
        self.passes("cd src && grep -rn x .", 'cd "$D" && grep -rn x .', "grep -rn x src < config/z", "false | rg -uu x", "hc exec --on m grep -rn x .", "ssh box grep -rn x .", "docker exec c grep -rn x .",
                    "wsl grep -rn x .", "find . -name '*.py' | xargs grep -rn x")

    def test_a_cd_counts_where_it_holds(self):
        self.passes('cd src && grep -rn "main(" .', "cd src && grep -rnE '(a|b)' .", "cd src && y=$(date) && grep -rn x .", '(cd "$D" && grep -rn x .)',
                    'cd src && n="$(grep -rn x . | wc -l)"', "(cd src && grep -rn x .)", "(cd src; grep -rn x .)", "ls; (cd src && grep -rn x . | head) 2>/dev/null", "x=$(cd src && grep -rn x .)",
                    "cd src && x=$(grep -rn x .)", 'cd src && echo "$(grep -rn x .)"', "(cd src; grep -n ')' a.py; grep -rn x .)", "(cd src && (ls); grep -rn x .)",
                    "cd src && (cd ../config) ; grep -rn x .", "cd config; cd ../src; pushd ../config; popd; grep -rn x .", "cd src; cd ..; cd - && grep -rn x .")
        self.stopped("(cd src; ls) | cat; grep -rn x .", 'cd config; y="$(grep -rn x .)"', "(cd src); grep -rn x .", "(cd src && grep -rn x .); grep -rn x .", "cd src && (cd ../config && grep -rn x .)", "(cd src && (cd ..; grep -rn x .))",
                     'echo "$(grep -rn x .)"; cd src', "ls | (grep -rn x .)", "cmd //cgrep.exe -rn x .", "cd src && pwsh -wd ../config -c 'grep -rn x .'",
                     "cd src && pwsh -WorkingDirectory ../config -Command 'grep -rn x .'", "cd -P config && grep -rn x .")
        self.passes("ls | (rg -uu x)")

    def test_texts_are_not_searches(self):
        self.passes("git commit -m 'grep -rn x . reads it'", "hc send t1 'review: grep -rn x . reads it'", "fric -t note 'grep -rn x .'", "echo grep -rn x .",
                    "gh pr comment 1 --body 'grep -rn x .'", "cat > f.md <<'EOF'\ngrep -rn x .\nEOF")

    def test_what_the_message_offers_passes_and_the_hook_says_it(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "grep -rn x ."}, "cwd": self.p}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(ev), capture_output=True, text=True, encoding="utf-8", timeout=60, env=self.env)
        o = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertNotIn("\n", o["permissionDecisionReason"])
        for offer in ("git grep -n PATTERN -- FOLDER", "grep -rn --include='*.py' PATTERN FOLDER", "rg -g '*.py' PATTERN FOLDER"):
            self.assertIn(offer, o["permissionDecisionReason"])
            c = offer.replace("FOLDER", ".")
            self.passes(c)
            self.assertFalse(any(map(secrets_guard.secret_in, secrets_guard.paths("Bash", {"command": c}))), c)


class Rules(Base):
    def test_ignored_counts_only_under_the_folder_asked_for(self):
        self.put("private/app.env", "a.py")
        self.git("private/\n")
        self.passes("rg x", "rg x .", "git grep --untracked x")
        self.stopped("rg x private", "rg x ../p/private", "cd private && rg x")
        self.assertIsNone(self.reads("rg x p", self.tmp))               # rg obeys the repository it enters
        self.assertIsInstance(self.reads("rg x", self.tmp), str)        # from outside it git cannot tell: readable

    def test_without_a_repository_nothing_is_ignored(self):
        self.put("app.env")
        with open(os.path.join(self.p, ".gitignore"), "w", encoding="utf-8") as h:
            h.write("*.env\n")
        self.stopped("rg x")

    def test_rg_globs(self):
        self.put("config/secrets.yml", "a.py", "w/x/y/secrets.yml")
        self.stopped("rg x -g 'w/**/y/**/*.yml'", "rg x -g 'config/*.yml'", "rg x -g 'config/**/*.yml'", "rg x -g '{config,src}/**/*.{yml,json}'", "rg x -g '**/*.yml'")
        self.passes("rg x -g 'src/*.yml'", "rg x -g 'src/**/*.yml'", "rg x -g '*.{ts,js}'")

    def test_a_glob_saves_files_not_the_folders_above_them(self):
        self.put(".hid/credentials.json", "dist/credentials.json")
        self.git("dist/\n")
        self.passes("rg -g '*.json' x", "rg -t json x")
        self.stopped("rg -g '*' x", "rg -uu -g '*.json' x")
        self.put("src/credentials.json")
        self.git("dist/\ncredentials.json\n")
        self.passes("rg x", "rg -t json x")
        self.stopped("rg -g '*.json' x")

    def test_slow_git_is_not_a_big_folder(self):
        self.put("app.env")
        self.git("*.env\n")
        real = subprocess.run

        def slow(*a, **k):
            time.sleep(0.15)
            return real(*a, **k)
        with mock.patch.object(search_reads.subprocess, "run", slow), mock.patch.object(search_reads, "MAX_SECONDS", 0.1):
            self.passes("rg x")

    def test_a_private_folder(self):
        self.put(".ssh/config", ".ssh/known")
        self.stopped("grep -rn x .ssh", "grep -rn x .", "cd .ssh && grep -rn x .")

    def test_hidden(self):
        self.put(".env", ".config/app.env")
        self.passes("rg x", "rg x *")
        self.stopped("rg --hidden x", "rg -. x", "rg x .config")

    def test_names(self):
        for name in ("credentials.json", "secrets.yml", "server.pem", "x.tfvars", ".ssh/config", ".kube/cache/x", ".docker/config.json"):
            self.put("d/" + name)
            self.stopped("grep -rn x .")
            rmtree(os.path.join(self.p, "d"))
        self.put("app.env.example", ".env.sample", "environment.ts", "keys.py", "monkey")
        self.passes("grep -rn x .")

    def test_rg_types(self):
        self.put(".env", ".yarn.yml")
        self.passes("rg -t json x", "rg -t json -t py x")
        self.put(".credentials.json")
        self.stopped("rg -t json x", "rg -t json -t py x", "rg -t unheard-of x")
        self.passes("rg -t yaml x", "rg x")

    def test_rg_reads_the_files_it_is_given_whatever_its_filters(self):
        self.put("config/app.env", "config/a.py")
        self.stopped("rg -g '*.py' x config/*", "rg -t py x config/*")
        self.passes("rg -g '*.py' x config", "grep -rn --include='*.py' x config/*")

    def test_git_exclusions_take_nothing_in(self):
        self.put("app.env", "src/a.py")
        self.stopped("git grep --no-index x -- ':!*.min.js'", "git grep --no-index x -- ':(exclude)*.py'", "git grep --no-index x -- ':^src'")
        self.passes("git grep --no-index x -- src ':!*.min.js'", "git grep --no-index x -- ':(glob)**/*.py'")

    def test_names_of_the_tools_are_not_searches(self):
        self.put("app.env")
        self.passes("find . -name rg", "which rg grep", "command -v rg", "rg", "rg -h", "npm ls rg", "type rg grep", "man rg",
                    "if ! command -v rg >/dev/null; then echo no; fi")

    def test_a_linked_file_counts_by_its_target(self):
        self.put("real/app.env", "src/a.py")
        try:
            os.symlink(os.path.join(self.p, "real", "app.env"), os.path.join(self.p, "src", "current"))
        except OSError as e:
            self.skipTest(f"no right to make a file link here: {e}")
        self.passes("grep -rn x src")
        self.stopped("rg x src/current", "grep -Rn x src", "rg -L x src", "grep -rn x src/*")

    def test_git_dash_c(self):
        self.put("a/app.env", "b/x.py")
        self.stopped("git -C a grep --no-index x", "cd b && git -C ../a grep --no-index x")
        self.passes("git -C b grep --no-index x", "cd a && git -C ../b grep --no-index x")

    def test_a_folder_that_fails_is_not_an_empty_one(self):
        self.put("app.env")
        with mock.patch.object(search_reads.os, "scandir", side_effect=OSError(5, "I/O error")):
            self.assertRaises(OSError, self.reads, "grep -rn x .")
        with mock.patch.object(search_reads.os, "scandir", side_effect=PermissionError(13, "closed")):
            self.passes("grep -rn x .")         # closed to the search too
        self.passes("grep -rn x 'no: \"such|name\"/*'")      # impossible on Windows: missing

    def test_many_ignored_names_do_not_hide_another(self):
        self.put(*(f"i/{n}.env" for n in range(6)))
        self.git("i/\n")
        self.passes("rg x")
        with mock.patch.object(search_reads, "MAX_CANDIDATES", 5):
            self.assertIs(self.reads("rg x"), BIG)

    def test_git_has_one_budget_and_then_the_name_counts(self):
        self.put("i/app.env")
        self.git("i/\n")
        slow = mock.Mock(side_effect=subprocess.TimeoutExpired("git", 3))
        with mock.patch.object(search_reads.subprocess, "run", slow), mock.patch.object(search_reads.time, "monotonic", side_effect=iter(
                [0.0] * 8 + [5.0] * 500)), mock.patch.object(search_reads, "MAX_SECONDS", 99):
            self.stopped("rg x . i")
        ok = subprocess.CompletedProcess([], 0, stdout=b"app.env\0")
        with mock.patch.object(search_reads.subprocess, "run", mock.Mock(side_effect=[ok, subprocess.TimeoutExpired("git", 3)])):
            self.stopped("rg x i")          # ignored, but not known whether i is too
        self.assertLessEqual(slow.call_count, 1)

    def test_links(self):
        other = os.path.join(self.tmp, "other")
        self.put("app.env", root=other)
        self.put("a.py")
        link_to(other, os.path.join(self.p, "link"))
        link_to(self.p, os.path.join(self.p, "loop"))
        self.passes("grep -rn x .", "rg x")
        self.stopped("grep -Rn x .", "rg -L x", "grep -rn x link", "rg x link", "grep -rn x *", "findstr /s x *")

    def test_skipped_folders_are_read_when_asked_for(self):
        self.put("node_modules/x/cacert.pem", ".venv/cacert.pem")
        self.passes("grep -rn x .")
        self.stopped("grep -rn x node_modules", "grep -rn x .venv", "grep -rn x *")

    def test_the_limit(self):
        self.put(*(f"d{i}/{j}.txt" for i in range(3) for j in range(10)))
        self.passes("grep -rn x .")
        with mock.patch.object(search_reads, "MAX_ENTRIES", 20):
            self.assertIs(self.reads("grep -rn x ."), BIG)
            self.passes("grep -rn --include='*.py' x .", "grep -rn x d1")
        with mock.patch.object(search_reads, "MAX_SECONDS", -1):
            self.assertIs(self.reads("rg x"), BIG)
            out = io.StringIO()
            ev = {"tool_name": "Bash", "tool_input": {"command": "rg x"}, "cwd": self.p}
            with mock.patch("sys.stdin", io.StringIO(json.dumps(ev))), mock.patch("sys.argv", ["hook"]), contextlib.redirect_stdout(out), \
                    mock.patch.object(sys, "my_herdr_supervised", True, create=True):
                secrets_guard.main()
            o = json.loads(out.getvalue())
            self.assertEqual((o["hookSpecificOutput"]["permissionDecision"], o["myRule"]), ("deny", "search-too-big"))

    def test_a_failure_asks(self):
        out = io.StringIO()
        ev = {"tool_name": "Bash", "tool_input": {"command": "rg x"}, "cwd": self.p}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(ev))), mock.patch("sys.argv", ["hook"]), contextlib.redirect_stdout(out), \
                mock.patch.object(search_reads, "found", side_effect=RuntimeError):
            secrets_guard.main()
        self.assertEqual(json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"], "ask")

    @posix_only("a name with a wildcard character cannot exist on Windows")
    def test_odd_names(self):
        self.put("a*b/app.env")
        self.stopped("grep -rn x 'a*b'")


if __name__ == "__main__":
    unittest.main()
