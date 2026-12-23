"""Commands that Bash hands to another console (cmd, PowerShell, WSL) are read by the two gates and the secrets guard.
In-process; the hooks' own entry points, with hc and the grant faked."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _home import home_env
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import publish_gate, remote_gate, search_reads, secrets_guard  # noqa: E402

MACHINES = {"machines": [{"name": "laptop", "target": "laptop", "host": "lapt-x", "via": False, "state": "connected"}]}
TERMINALS = {"terminals": [{"address": "t2", "agent": "claude-code", "state": "live"}, {"address": "t4", "agent": "zsh", "state": "live"}]}
PUSH = "git push origin main"
# Each way to hand a line to another console, as an agent writes it in Bash ({} is the line).
LINES = ["powershell -Command '{}'", 'powershell "{}"', "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command {}", "powershell -COMM {}",
         'powershell //c "{}"', 'pwsh -c "{}"', "pwsh -NoProfile -i -c '{}'", "pwsh -ep Bypass -c '{}'", 'pwsh -cwa "{}"', 'pwsh -CommandWithArgs "{}"', "env X=1 timeout 5 pwsh -Command '{}'",
         'cmd /c "{}"', "cmd.exe //c {}", 'CMD //C "{}"', 'cmd //d //s //c "{}"', 'cmd //c"{}"', "cmd //cC:/Git/cmd/{}", 'cmd //r "{}"', 'cmd /k "{}"',
         'cmd /v:on /c "{}"', 'cmd /c "powershell -Command {}"', "wsl {}", "wsl -e {}", "wsl -- {}", "wsl.exe -d Ubuntu -u me {}", 'wsl bash -lc "{}"',
         '/c/Windows/System32/cmd.exe //c "{}"', "bash -c 'cmd /c \"{}\"'"]
# Not plain text: judged by its words, and the grant does not lift the question.
ODD = ['powershell -Command "& {git push origin main}"', "powershell -Command \"iex 'git push origin main'\"",
       "powershell -Command \"Start-Process git -ArgumentList 'push origin main'\"", "cmd //c git pu^sh origin main",
       "powershell -Command \"& 'C:\\Program Files\\Git\\cmd\\git.exe' push origin main\"", 'cmd /c "cd x && git push origin main"',
       "pwsh -Command 'gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=1 | Out-Null'", "powershell -enc AAAA", "pwsh -e AAAA", "pwsh -ec AAAA",
       "powershell -NoProfile -EncodedCommand AAAA"]
FREE = ["powershell -ExecutionPolicy Bypass -File scripts/link.ps1", "powershell -ep Bypass -f x.ps1", 'powershell -Command "Get-Date"', "pwsh x.ps1", "pwsh x.ps1 'git push origin main'", "powershell -File x.ps1 -Command 'git push origin main'",
        "powershell -Command -", "cmd /c dir", "cmd", "cmd x.bat", "bash -ec 'make test'", "bash -e build.sh", "wsl -e ls", "wsl --list --verbose",
        "wsl --shutdown", 'cmd /c "git push origin topic"', "powershell -Command git status", "which powershell cmd wsl",
        "git commit -m \"docs: powershell -Command 'git push origin main' asks\"", "echo \"cmd /c 'git push origin main'\"",
        "gh issue comment 1 --body \"cmd /c 'git push origin main' passes\"", "fric -t annoying \"powershell -Command git push origin main\"",
        "grep -n 'cmd /c git push origin main' f"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        for p in (mock.patch.dict(os.environ, home_env(self.tmp), clear=True),
                  mock.patch.object(remote_gate, "hc_json", side_effect=lambda *a: {"machine": MACHINES, "ls": TERMINALS}.get(a[0])),
                  mock.patch.object(secrets_guard, "hc_terminals", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, hook, cmd, grant=False):
        """(decision or None, rule, was the grant used?)."""
        out = io.StringIO()
        ev = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.tmp}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(ev))), mock.patch("sys.argv", ["hook"]), contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "my_herdr_supervised", True, create=True), \
                mock.patch.object(publish_gate, "active_grant", return_value=time.time() + 3600 if grant else None), \
                mock.patch.object(remote_gate, "active_grant", return_value=time.time() + 3600 if grant else None), \
                mock.patch.object(publish_gate, "record_use") as a, mock.patch.object(remote_gate, "record_use") as b:
            with contextlib.suppress(SystemExit):
                hook.main()
        o = json.loads(out.getvalue()) if out.getvalue().strip() else {}
        return o.get("hookSpecificOutput", {}).get("permissionDecision"), o.get("myRule"), a.called or b.called


class Gates(Base):
    def test_every_way_to_hand_over_a_push_asks_and_the_grant_lifts_it(self):
        for way in LINES:
            c = way.format(PUSH)
            self.assertEqual(self.ask(publish_gate, c), ("ask", "push", False), c)
            self.assertEqual(self.ask(publish_gate, c, grant=True)[::2], ("allow", True), c)

    def test_a_remote_command_too(self):
        for way in LINES:
            c = way.format("hc exec --on laptop whoami")
            self.assertEqual(self.ask(remote_gate, c), ("ask", "remote", False), c)
        self.assertEqual(self.ask(remote_gate, "cmd /c ssh laptop ls")[0], "ask")
        self.assertEqual(self.ask(remote_gate, "cmd /c hc send lapt-x/t2 hi")[0], "deny")       # the wrong address, as outside

    def test_what_is_not_plain_asks_grant_or_not(self):
        for c in ODD:
            for grant in (False, True):
                self.assertEqual(self.ask(publish_gate, c, grant), ("ask", "wrapped", False), c)
        for c in ("powershell -Command \"& {hc exec --on laptop ls}\"", "cmd //c h^c exec --on laptop ls", 'cmd //c "hc send t4 whoami & echo done"',
                  "powershell -Command \"ssh laptop 'ls -la'\""):
            for grant in (False, True):
                self.assertEqual(self.ask(remote_gate, c, grant), ("ask", "wrapped", False), c)
        for c in ("powershell -enc AAAA && git push origin main", "git push origin main; powershell -enc AAAA"):
            self.assertEqual(self.ask(publish_gate, c, True), ("ask", "wrapped", False), c)     # the worst of the line

    def test_an_ssh_agent_is_not_an_ssh(self):
        self.assertIsNone(self.ask(remote_gate, "powershell -Command \"Get-Service ssh-agent | % { $_.Name + 'laptop' }\"")[0])

    def test_what_the_grant_never_lifts_stays_so(self):
        self.assertEqual(self.ask(publish_gate, 'cmd /c "git push --force origin main"', True)[:2], ("ask", "forced"))
        self.assertEqual(self.ask(remote_gate, "pwsh -Command 'my-web share 5173'", True)[:2], ("ask", "publish-port"))
        self.assertEqual(self.ask(remote_gate, "powershell -Command \"& {my-web share 5173}\"", True)[:2], ("ask", "publish-port"))
        for c in ('cmd /c "my-grant 2h"', "cmd //c m^y-grant 2h", "powershell -Command 'git push origin main; my-grant 2h'"):
            self.assertEqual(self.ask(publish_gate, c, True)[:2], ("deny", "grant-self"), c)
        self.assertEqual(self.ask(publish_gate, "cmd //c my-orch^estrator", True)[:2], ("deny", "orchestrate"))

    def test_a_quoted_share_asks_whatever_the_console_does_with_it(self):       # as before the consoles were read
        for c in ("cmd 'my-web share 5173'", "cmd /x 'my-web share 5173'", 'cmd //c"echo my-web share 5173"', "powershell - 'my-web share 5173'",
                  "powershell -File x.ps1 'my-web share 5173'", "pwsh x.ps1 'a; my-web share 5173'", "pwsh -Foo 'my-web share 5173'"):
            for grant in (False, True):
                self.assertEqual(self.ask(remote_gate, c, grant), ("ask", "publish-port", False), c)

    def test_a_substitution_glued_to_a_word_is_still_read(self):     # its backtick is not an escape
        self.assertEqual(self.ask(remote_gate, 'echo "x`hc exec --on laptop ls`"')[0], "ask")
        self.assertEqual(self.ask(remote_gate, 'echo "x`ssh laptop ls`"')[0], "ask")

    def test_a_push_in_a_folder_that_is_not_known_asks(self):
        subprocess.run(["git", "init", "-q", "-b", "topic", self.tmp], check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        subprocess.run(["git", "-C", self.tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x"],
                       check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertIsNone(self.ask(publish_gate, "wsl git push")[0])        # this folder is on a topic branch
        for c in ("pwsh -WorkingDirectory C:/repo -Command git push", "pwsh -wd C:/repo -c 'git push'"):
            self.assertEqual(self.ask(publish_gate, c)[0], "ask", c)
        self.assertEqual(self.ask(publish_gate, "wsl --cd /home/me/repo git push")[0], "ask")

    def test_too_deep_is_judged_by_its_words(self):
        deep = "cmd /c cmd /c cmd /c cmd /c cmd /c "
        self.assertEqual(self.ask(publish_gate, deep + PUSH)[0], "ask")
        self.assertIsNone(self.ask(publish_gate, deep + "dir")[0])

    def test_files_other_uses_and_texts_are_free(self):
        for c in FREE:
            for hook in (publish_gate, remote_gate, secrets_guard):
                self.assertIsNone(self.ask(hook, c)[0], (hook.__name__, c))


class Credentials(Base):
    def test_credentials_through_another_console_are_denied(self):
        for way in LINES:
            for line in ("gh auth token", "gh.exe auth token"):
                c = way.format(line)
                self.assertEqual(self.ask(secrets_guard, c)[:2], ("deny", "secret"), c)
        for c in ("cmd //c call gh auth token", "cmd //c start //b gh auth token", "cmd //c g^h auth token", "powershell -c GH auth token",
                  "powershell -Command \"& {git credential fill}\"", "gh.exe auth token", '"/c/Program Files/GitHub CLI/gh.exe" auth token',
                  "git.exe credential fill", '"/c/Program Files/Git/cmd/git.exe" credential fill', '"/c/Program Files/GitHub CLI/gh" auth token',
                  "/c/Program\\ Files/GitHub\\ CLI/gh.exe auth token"):
            self.assertEqual(self.ask(secrets_guard, c)[:2], ("deny", "secret"), c)

    def test_texts_and_other_gh_commands_pass(self):
        for c in ("cmd /c gh auth status", "powershell -Command gh pr list", "git commit -m 'cmd //c gh auth status'", "gh.exe auth status"):
            self.assertIsNone(self.ask(secrets_guard, c)[0], c)


if __name__ == "__main__":
    unittest.main()
