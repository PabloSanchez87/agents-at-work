"""Remote gate (claude/hooks/remote_gate.py), lifted by the publish grant (scripts/my_grant.py)."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "claude", "hooks")
HOOK = os.path.join(HOOKS, "remote_gate.py")
CLI = os.path.join(REPO, "scripts", "my_grant.py")
sys.path.insert(0, HOOKS)
import publish_gate, remote_gate  # noqa: E402

MACHINES = {"machines": [
    {"name": "laptop", "target": "laptop", "host": "lapt-x", "via": False, "state": "connected"},
    {"name": "box", "target": "fly ssh console -a x", "host": "flybox", "via": True, "state": "connected"}]}
TERMINALS = {"terminals": [dict(x, state=x.get("state", "live")) for x in [
    {"address": "t1", "agent": "zsh"},
    {"address": "t2", "agent": "claude-code", "name": "lead"},
    {"address": "laptop/t35", "agent": "claude-code", "name": "peer"},
    {"address": "laptop/t36", "agent": "codex"},
    {"address": "laptop/t37", "agent": "C:\\Users\\u\\AppData\\Local\\Microsoft\\WindowsApps\\pwsh.exe"},
    {"address": "laptop/t38", "agent": "/usr/bin/zsh", "name": "rshell"},
    # native Windows gives the foreground program as a full path; a finished agent; a remote agent that exited
    {"address": "t3", "agent": "C:\\Users\\u\\.local\\bin\\claude.exe", "name": "wlead"},
    {"address": "t4", "agent": "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe", "name": "wshell"},
    {"address": "t5", "agent": "claude-code", "state": "finished", "name": "gone"},
    {"address": "t6", "name": "noprog"},
    {"address": "laptop/t39", "agent": "C:\\Program Files\\Git\\usr\\bin\\bash.exe", "name": "exited"},
    {"address": "laptop/t40", "agent": "C:\\Users\\u\\.local\\bin\\claude.exe"}]]}


def fake_hc(*args):
    return {"machine": MACHINES, "ls": TERMINALS}.get(args[0])


class Reason(unittest.TestCase):
    """Which commands run things on another machine (hc answers faked)."""

    def setUp(self):
        p = mock.patch.object(remote_gate, "hc_json", side_effect=fake_hc)
        p.start()
        self.addCleanup(p.stop)

    def gated(self, cmd):
        return remote_gate.reason(cmd) is not None

    def test_hc_remote_forms_are_gated(self):
        for c in ["hc exec --on laptop whoami", "hc exec --on=laptop -- ls", "hc --json exec --on laptop ls",
                  "hc run --on laptop 'cd x && npm test'", "hc run --bg --on laptop claude",
                  "hc file write --on laptop C:/x.ps1 < f", "hc file edit --on laptop a --old x --new y",
                  "hc put laptop/t35 notes.md", "hc interrupt laptop/t35", "hc kill laptop/t35",
                  "hc attach laptop/t37", "hc.exe exec --on laptop ls", "/usr/local/bin/hc exec --on laptop ls",
                  "timeout 30 hc exec --on laptop ls", "FOO=1 hc exec --on laptop ls",
                  "echo hi && hc exec --on laptop ls", "echo $(hc exec --on laptop ls)",
                  "echo `hc exec --on laptop ls`", 'echo "$(hc exec --on laptop ls)"', "echo \"it's `hc kill laptop/t35`\"",
                  "echo 'a' `hc exec --on laptop ls`", "echo $(echo $(hc exec --on laptop ls))", "bash -c 'hc exec --on laptop ls'",
                  "sh -c \"echo x; hc run --on laptop pwsh\"", "eval hc exec --on laptop ls",
                  "h''c exec --on laptop ls", "hc exec --on laptop \\\nwhoami"]:
            self.assertTrue(self.gated(c), c)

    def test_labels_on_another_machine_are_gated(self):   # each machine writes only its own labels
        for c in ["hc label laptop/t35 my.name=x", "hc label laptop/t35 my.peer.11111111.t2=",
                  "hc --json label laptop/t37 k=v", "sh -c 'hc label laptop/t35 k=v'"]:
            self.assertTrue(self.gated(c), c)
        for c in ["hc label t1 my.name=x", "hc label t35 k=", "hc ls --label my.name=x"]:
            self.assertFalse(self.gated(c), c)
        self.assertIsInstance(remote_gate.reason("hc label lapt-x/t35 k=v"), remote_gate.Misaddressed)

    def test_send_and_keys_to_a_remote_shell_are_gated(self):
        for c in ["hc send laptop/t37 'Remove-Item x'", "hc keys laptop/t37 enter", "hc send rshell 'rm -rf x'",
                  "hc send laptop/t38 ls", "hc send laptop/t99 ls",   # unknown terminal: asks
                  "hc send --force laptop/t37 x", "hc send --if idle laptop/t37 x",
                  "hc send lapt-x/t37 x", "hc send LAPT-X/t38 ls", "hc send lapt-x/t99 ls", "hc send flybox/t1 ls"]:
            self.assertTrue(self.gated(c), c)

    def test_free_forms(self):
        for c in ["hc send laptop/t35 'my-herdr PR #5: please review'", "hc send peer hi",
                  "hc send laptop/t36 hi", "hc keys laptop/t35 enter",
                  "hc send --wait laptop/t35 hi",   # host forms to agents: HostAddress
                  "hc ls", "hc ls --json", "hc read laptop/t35", "hc wait laptop/t35", "hc get laptop/t37",
                  "hc machine ls --json", "hc file read --on laptop C:/x.txt", "hc exec whoami",
                  "hc run --bg claude", "hc kill t1", "hc put t1 f",
                  "echo 'hc exec --on laptop ls'", "gh pr create --body 'run hc exec --on laptop whoami'",
                  "git commit -m 'gate hc exec --on'",
                  "gh issue create --body 'it sent `hc send ps/t8n hi` and `hc exec --on laptop ls`'",
                  "gh pr comment 1 --body 'see $(hc exec --on laptop ls)'", "echo \"it's\" '`hc kill laptop/t35`'", "grep -rn 'hc exec --on' docs", "ls", "git push origin x"]:
            self.assertFalse(self.gated(c), c)

    def test_ssh_family_to_linked_hosts_is_gated(self):
        for c in ["ssh laptop", "ssh laptop whoami", "ssh -p 22 user@laptop ls", "ssh -i k -v laptop",
                  "ssh LAPTOP", "ssh lapt-x", "ssh -J laptop other", "ssh -Jlaptop other",
                  "ssh -o ProxyJump=laptop other", "ssh -oHostName=laptop x", "ssh ssh://me@laptop:22",
                  "scp f laptop:C:/x", "scp -P 22 user@laptop:/a .", "sftp laptop", "sftp me@laptop",
                  "rsync -av dir/ laptop:dir/", "scp -p laptop:x .", "ssh -vp 22 laptop", "ssh -vJ laptop o", "ssh.exe laptop", "bash -c 'ssh laptop ls'"]:
            self.assertTrue(self.gated(c), c)

    def test_ssh_family_elsewhere_is_free(self):
        for c in ["ssh github.com", "ssh -T git@github.com", "scp f vps:/tmp", "scp laptop other:/x",
                  "rsync -av laptop/ backup/", "ssh -p laptop vps", "ssh box", "ssh fly",
                  "ssh -o HostName=vps x"]:
            self.assertFalse(self.gated(c), c)

    def test_send_and_keys_to_a_terminal_that_is_not_a_live_agent_ask_every_time(self):
        for c in ["hc send t1 ls", "hc keys t1 C-c", "hc send t1 '!ls'", "hc keys t1 '!'", "hc send t4 'Remove-Item x'",
                  "hc send wshell x", "hc keys t4 enter", "hc send t5 hi", "hc send gone hi", "hc send t6 hi",
                  "hc send t9 hi", "hc keys t9 enter", "hc send laptop/t37 '!x'", "hc send laptop/t37 hi",
                  "hc keys laptop/t38 enter", "hc send exited 'Remove-Item x; rm y'", "hc send laptop/t39 '$(rm x)'",
                  "hc send laptop/t99 hi", "hc send t2 hi; hc send t1 ls", "bash -c 'hc send t1 ls'"]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.NotLiveAgent, c)
            self.assertIn("not a live agent", r, c)
        for c in ["hc send t3 hi", "hc send wlead hi", "hc keys t3 enter", "hc send laptop/t40 hi",
                  "hc send t2 hi", "hc send laptop/t35 hi", "hc keys laptop/t36 enter"]:
            self.assertIsNone(remote_gate.reason(c), c)
        self.assertIsInstance(remote_gate.reason("hc send t3 '!x'"), remote_gate.TypedCommand)
        self.assertNotIsInstance(remote_gate.reason("hc send t3 '!x'"), remote_gate.NotLiveAgent)
        self.assertIsInstance(remote_gate.reason("hc send lapt-x/t37 hi"), remote_gate.Misaddressed)   # still wins
        r = remote_gate.reason("hc keys t1 C-c")
        for way_out in ("my-name --list", "hc run", "hc interrupt t1"):
            self.assertIn(way_out, r)
        self.assertIn("powershell", remote_gate.reason("hc send t4 x"))
        self.assertIn("'finished'", remote_gate.reason("hc send t5 x"))
        self.assertIn("does not list", remote_gate.reason("hc send t9 x"))

    def test_redirections_and_help_are_not_targets(self):
        for c in ["hc send --help 2>&1 | head -40", "hc keys -h", "hc send --help >/dev/null", "hc send -h t9zz hi",
                  "hc send t9zz --help", "hc send t3 hi 2>&1", "hc send t3 hi 2>/dev/null", "hc send t3 hi >>log",
                  "hc --help"]:
            self.assertIsNone(remote_gate.reason(c), c)
        for c, t in [("hc send 2>&1 t9zz hi", "t9zz"), ("hc send t9zz hi 2>/dev/null", "t9zz"),
                     ("hc send 2>/dev/null t9zz hi", "t9zz"), ("hc send t9zz -- --help", "t9zz"),
                     ("hc keys >/dev/null t9zz enter", "t9zz")]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.NotLiveAgent, c)
            self.assertIn(f"hc {c.split()[1]} {t}:", r, c)
        self.assertIsInstance(remote_gate.reason("hc send t3 -- '!x'"), remote_gate.TypedCommand)
        self.assertTrue(self.gated("hc exec --on laptop --help 2>&1"))   # exec's argv may hold a -h of its own

    def test_hc_failing_asks(self):   # fail closed
        with mock.patch.object(remote_gate, "hc_json", return_value=None):
            for c in ["hc send t2 hi", "hc keys t2 enter", "hc send laptop/t35 hi"]:
                self.assertIsInstance(remote_gate.reason(c), remote_gate.NotLiveAgent, c)
        with mock.patch.object(remote_gate, "hc_json", side_effect=lambda *a: MACHINES if a[0] == "machine" else {}):
            self.assertIsInstance(remote_gate.reason("hc send t2 hi"), remote_gate.NotLiveAgent)

    def test_not_a_live_agent_asks_even_with_a_grant(self):
        for c in ["hc send laptop/t39 'Remove-Item x'", "hc send t1 ls", "hc keys laptop/t37 enter"]:
            out = io.StringIO()
            with mock.patch.object(remote_gate, "active_grant", return_value=time.time() + 3600), \
                    mock.patch.object(remote_gate, "record_use") as used, \
                    contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                remote_gate.decide({"tool_name": "Bash", "tool_input": {"command": c}})
            o = json.loads(out.getvalue())["hookSpecificOutput"]
            self.assertEqual(o["permissionDecision"], "ask", c)
            self.assertIn("not a live agent", o["permissionDecisionReason"], c)
            self.assertIn("does not lift it", o["permissionDecisionReason"], c)
            used.assert_not_called()

    def test_unreadable_command_naming_a_remote_form_is_gated(self):
        self.assertTrue(self.gated("hc exec --on laptop 'ls"))
        self.assertFalse(self.gated("echo 'unclosed"))


class HostAddress(unittest.TestCase):
    """A host address (the `from` of an <hc> tag) of a connected machine is denied with its name form."""

    def setUp(self):
        p = mock.patch.object(remote_gate, "hc_json", side_effect=fake_hc)
        p.start()
        self.addCleanup(p.stop)

    def test_host_forms_are_misaddressed_with_the_right_address(self):
        for c, right in [("hc send lapt-x/t35 'hi'", "laptop/t35"), ("hc send --if idle LAPT-X/t35 hi", "laptop/t35"),
                         ("hc keys lapt-x/t37 enter", "laptop/t37"), ("hc put lapt-x/t35 notes.md", "laptop/t35"),
                         ("hc kill lapt-x/t36", "laptop/t36"), ("echo x && hc send lapt-x/t35 hi", "laptop/t35")]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.Misaddressed, c)
            self.assertEqual(r.right, right, c)

    def test_name_forms_and_reads_are_not_misaddressed(self):
        for c in ["hc send laptop/t35 hi", "hc read lapt-x/t35", "hc wait lapt-x/t35", "hc send t1 hi",
                  "hc send laptop/t37 x"]:
            self.assertNotIsInstance(remote_gate.reason(c), remote_gate.Misaddressed, c)

    def test_not_connected_keeps_the_host_route(self):
        down = {"machines": [dict(MACHINES["machines"][0], state="unreachable")]}
        with mock.patch.object(remote_gate, "hc_json", side_effect=lambda *a: {"machine": down, "ls": TERMINALS}.get(a[0])):
            self.assertNotIsInstance(remote_gate.reason("hc send lapt-x/t35 hi"), remote_gate.Misaddressed)

    def test_decide_denies_even_with_a_grant(self):
        out = io.StringIO()
        with mock.patch.object(remote_gate, "active_grant", return_value=time.time() + 3600), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            remote_gate.decide({"tool_name": "Bash", "tool_input": {"command": "hc send lapt-x/t35 'review it'"}})
        o = json.loads(out.getvalue())["hookSpecificOutput"]
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertIn("laptop/t35", o["permissionDecisionReason"])


class PublishPort(unittest.TestCase):
    """my-web share and tailscale serve|funnel ask every time, grant or not."""
    ASK = ["my-web share 5173", "my-web share 5173 2h", "python3 -I scripts/my_web.py share 5173", "/any/path/my-web share 5173",
           "my-web.cmd share 5173", "python3 scripts/my_web.py _share 5173 99", "bash -c 'my-web share 5173'",
           "hc run --bg my-web share 5173", "hc run 'my-web share 5173'", "cd x && my-web share 5173", "my-web 2>/dev/null share 5173",
           "for p in 3000 5173; do my-web share $p; done", "echo \"$(my-web share 5173)\"", "timeout 5 my-web share 5173",
           "tailscale 2>/dev/null serve 3000", "tailscale serve 3000 >/tmp/x 2>&1", "hc exec my-web share 5173",
           "ssh laptop 'my-web share 5173'", "ssh laptop \"tailscale serve --bg 3000\"", "python3 -m my_web share 5173",
           'TS="/mnt/c/Program Files/Tailscale/tailscale.exe"; "$TS" serve --tcp=15173 tcp://localhost:5173',
           "TS=/usr/bin/tailscale; $TS serve 3000", "TS=/usr/bin/tailscale; if true; then $TS --socket=/x funnel 1; fi",
           "W=~/.local/bin/my-web; $W share 5173", 'powershell.exe -Command "tailscale serve 3000"', "cmd.exe /c 'tailscale serve 3000'",
           "hc 2>/dev/null run my-web share 5173", "hc run --bg 2>&1 my-web share 5173",
           "powershell.exe -c \"& 'C:/Program Files/Tailscale/tailscale.exe' serve 3000\"",
           "my-web >|/tmp/log share 5173", "tailscale >|x serve 3000", "TS=/usr/bin/tailscale; $TS 2>/dev/null serve 3000",
           "TS=/usr/bin/tailscale; bash -c \"$TS serve 3000\"", "TS=/usr/bin/tailscale; hc run \"$TS serve 3000\"",
           "hc 2>/dev/null run 'my-web share 5173'", 'cmd.exe /c "py -3 -I scripts\\my_web.py share 5173"',
           'powershell.exe -Command "&{tailscale serve 3000}"', "ssh laptop 'C:\\Tools\\tailscale.exe serve 3000'",
           "my-web $x 5173", "m''y-web share 5173", "my-web share 5173 'x",
           "tailscale serve 3000", "tailscale --socket=/x serve 3000", "tailscale --socket /x serve 3000",
           "'/mnt/c/Program Files/Tailscale/Tailscale.EXE' serve --tcp=1 2", "tailscale.exe serve --bg 3000",
           "/mnt/c/Program\\ Files/Tailscale/tailscale.exe serve 3000", "cmd.exe /c tailscale serve 3000",
           "tailscale serve set-config f", "tailscale serve reset", "tailscale funnel 3000", "sudo tailscale serve 3000"]
    FREE = ["my-web status >|/tmp/share", "tailscale status | grep serve", "scp my_web.py elsewhere:share/", 'powershell.exe -Command "tailscale serve status --json"', "ssh elsewhere 'tailscale serve status'", "vite serve x && tailscale status", "TS=/usr/bin/tailscale; $TS serve status --json", "TS=/usr/bin/tailscale; $TS status; $X share", "ssh elsewhere 'my-web status'",
            'powershell.exe -Command "tailscale status"', "echo $TS serve tailscale", "my-web open 5173 --peer share", "hc send t2 Please run my-web share 5173", "my-web status >/tmp/share 2>&1",
            "tailscale serve >/dev/null status --json", "tailscale serve status --json 2>/dev/null | jq .", "my-web status", "my-web open 5173", "my-web open 5173 --peer x", "my-web close", "my-web close 5173", "my-web --help",
            "tailscale status", "tailscale status --json | jq .", "tailscale ping serve", "tailscale ping x",
            "tailscale serve status --json", "tailscale serve --help", "tailscale funnel status", "tailscale.exe serve status",
            "grep 'my-web share' f", "echo my-web share 5173", "git commit -m 'my-web share asks'", "wc -l scripts/my_web.py x",
            "cat scripts/my_web.py", "sed -n 1,5p scripts/my_web.py"]

    def setUp(self):
        p = mock.patch.object(remote_gate, "hc_json", side_effect=fake_hc)
        p.start()
        self.addCleanup(p.stop)

    def test_publishing_asks_and_the_rest_is_free(self):
        for c in self.ASK:
            self.assertIsInstance(remote_gate.reason(c), remote_gate.Publishes, c)
        for c in self.FREE:
            self.assertIsNone(remote_gate.reason(c), c)

    def decision(self, cmd):
        out = io.StringIO()
        with mock.patch.object(remote_gate, "active_grant", return_value=time.time() + 3600), \
                mock.patch.object(remote_gate, "record_use") as used, contextlib.redirect_stdout(out):
            try:
                remote_gate.decide({"tool_name": "Bash", "tool_input": {"command": cmd}})
            except SystemExit:
                pass
        used.assert_not_called()
        return json.loads(out.getvalue())["hookSpecificOutput"] if out.getvalue() else None

    def test_the_grant_does_not_lift_it(self):
        for c in self.ASK:
            o = self.decision(c)
            self.assertIsNotNone(o, c)
            self.assertEqual(o["permissionDecision"], "ask", c)
            self.assertIn("does not lift it", o["permissionDecisionReason"], c)
        for c in self.FREE:
            self.assertIsNone(self.decision(c), c)


class TypedCommands(unittest.TestCase):
    """A `!` or slash command typed into an agent's prompt asks every time, grant or not."""

    def setUp(self):
        p = mock.patch.object(remote_gate, "hc_json", side_effect=fake_hc)
        p.start()
        self.addCleanup(p.stop)

    def typed(self, cmd):
        return isinstance(remote_gate.reason(cmd), remote_gate.TypedCommand)

    def test_bang_and_slash_into_agents_are_typed(self):
        for c in ["hc send t2 '!echo hi'", "hc send t2 ' !x'", "hc send lead '\n\t!x'", 'hc send t2 "!x"',
                  "env -u HC_TERMINAL_ID hc send t2 '!x'", "HC_TERMINAL_ID= hc send t2 '!x'",
                  "hc send --if idle t2 '!x'", "hc send --force --wait t2 '!x'", "hc send laptop/t35 '!x'",
                  "hc send laptop/t36 '!x'", "hc send t9 '!x'",   # unknown terminal
                  "hc send t2 /permissions", "hc send t2 '/config'", "hc send t2 '/ship now'", "hc send t2 /plugin:skill",
                  "hc keys t2 '!'", "hc keys t2 shift+1 l s enter", "hc keys t2 bang", "hc keys laptop/t35 '!' enter",
                  "hc keys t2 slash p enter", "hc keys t2 / p", "echo $(hc send t2 '!x')", "bash -c \"hc send t2 '!x'\"",
                  "hc send t2 hi; hc send t2 '!x'", "hc send t2 '!x' 'more", "hc send t1 hi && hc send t2 '!x'"]:
            self.assertTrue(self.typed(c), c)

    def test_review_gaps_are_typed(self):
        for c in [   # 1: hc behind a shell keyword or a launcher
                  "if true; then hc send t2 '!x'; fi", "for t in t2 t3; do hc send $t '!x'; done",
                  "while true; do hc send t2 '!x'; done", "{ hc send t2 '!x'; }", "! hc send t2 '!x'",
                  "f() { hc send t2 '!x'; }; f", "xargs hc send t2 <<< '!x'", "find . -exec hc send t2 '!x' \\;",
                  "setsid hc send t2 '!x'", "noglob hc send t2 '!x'", "builtin command hc send t2 '!x'",
                  "timeout --signal KILL 5 hc send t2 '!x'", "sudo --user me hc send t2 '!x'",
                  # 2: hc exec|run starting hc
                  "hc exec hc send t2 '!x'", "hc run --bg -- hc send t2 '!x'", "hc exec sh -c \"hc send t2 '!x'\"",
                  # 3: ANSI-C and locale quoting
                  "hc send t2 $'!x'", "hc send t2 $'\\n!x'", "hc send t2 $'\\x21ls'", "hc send t2 $'\\041ls'",
                  'hc send t2 $"!x"', "hc send t2 $'/permissions'",
                  # 4: shell option clusters before -c
                  "bash -lc \"hc send t2 '!x'\"", "zsh -ic \"hc send t2 '!x'\"",
                  # 5: / after keys that empty the prompt
                  "hc keys t2 esc / p e r m i s s i o n s enter", "hc keys t2 ctrl+u / x", "hc keys t2 space /",
                  # 6: Git Bash turns a leading // into /
                  "hc send t2 //permissions",
                  # laptop: sh -c with positional parameters
                  "sh -c 'hc send \"$1\" \"$2\"' sh t63 '!echo hi'", "sh -c 'hc send \"$@\"' sh t2 '!x'",
                  "bash -c 'hc send t2 \"$0\"' '!x'", "sh -c 'hc send ${1} /config' sh t2",
                  # unreadable, own terminal
                  "hc send t2 /config 'x", "hc send $HC_TERMINAL_ID '!x'"]:
            self.assertTrue(self.typed(c), c)
        self.assertIsNotNone(remote_gate.reason("bash -lc 'hc exec --on laptop ls'"))
        self.assertIsNotNone(remote_gate.reason("for i in 1; do hc exec --on laptop ls; done"))

    def test_recheck_gaps_are_typed(self):
        for c in [   # A: a keyword or launcher before sh -c / eval
                  "for t in t2 t3; do bash -lc \"hc send $t '!x'\"; done", "if true; then bash -c \"hc send t2 '!x'\"; fi",
                  "{ sh -c \"hc send t2 '!x'\"; }", "! sh -c \"hc send t2 '!x'\"", "if true; then eval \"hc send t2 '!x'\"; fi",
                  "xargs sh -c 'hc send t2 \"!x\"'", "find . -exec sh -c \"hc send t2 '!x'\" \\;", "setsid bash -c \"hc send t2 '!x'\"",
                  # B: hc run with one quoted shell line
                  "hc run \"hc send t2 '!x'\"", "hc run --bg \"sleep 1; hc send t2 '!x'\"",
                  # C: option letters after c, and --
                  "bash -cx \"hc send t2 '!x'\"", "sh -ce \"hc send t2 '!x'\"", "bash -c -- \"hc send t2 '!x'\""]:
            self.assertTrue(self.typed(c), c)
        for c in ["for i in 1; do ssh laptop ls; done", "if true; then ssh laptop ls; fi",
                  "for i in 1; do bash -c 'hc exec --on laptop ls'; done", "hc run \"hc exec --on laptop ls\""]:
            self.assertIsNotNone(remote_gate.reason(c), c)
        self.assertIsNone(remote_gate.reason("hc run \"cd app && bun test\""))

    def test_same_splitter_as_the_publish_gate(self):   # both gates read the same commands
        for f in ["until {}; do :; done", "if false; then :; else {}; fi", "if false; then :; elif {}; then :; fi",
                  "function f {{ {}; }}; f", "{{ cd x && {}; }}", "zsh -ic '{}'", "sh -c 'sh -c \"{}\"'",
                  "echo x | xargs {}"]:
            c = f.format("hc exec --on laptop ls")
            self.assertIsNotNone(remote_gate.reason(c), c)
        self.assertIsNotNone(remote_gate.reason("echo \\\\#; hc exec --on laptop ls"))   # \\# is no comment
        self.assertIsNotNone(remote_gate.reason("printf x a\\;#b; hc exec --on laptop ls"))   # an escaped ;
        self.assertEqual(remote_gate.words("hc send 'laptop/t#1' 'a\\;#b'"), ["hc", "send", "laptop/t#1", "a\\;#b"])
        self.assertTrue(self.typed("cat <<'EOF' | bash\nhc send t2 '!x'\nEOF"))   # text piped on to a shell
        self.assertFalse(self.typed("echo $'it\\'s' && cat <<'EOF'\nhc send t2 '!x'\nEOF"))   # $'...' read before it
        self.assertIs(remote_gate.command_starts, publish_gate.command_starts)
        self.assertIs(remote_gate.shell_code, publish_gate.shell_code)

    def test_text_heredocs_stay_free(self):   # D: their lines are prose, not commands
        body = "Now hc send t2 '!x' and hc keys t2 / ask every time.\nTested: env -u HC_TERMINAL_ID hc send t63 '!echo hi'"
        for c in [f"git commit -m \"$(cat <<'EOF'\n{body}\nEOF\n)\"", f"gh pr comment 188 --body \"$(cat <<'EOF'\n{body}\nEOF\n)\"",
                  f"cat > brief.md <<'EOF'\n{body}\nEOF", f"fric -t good \"$(cat <<'EOF'\n{body}\nEOF\n)\""]:
            self.assertFalse(self.typed(c), c)
        for c in [f"bash <<'EOF'\n{body}\nEOF", f"cat <<EOF\n$(hc send t2 '!x')\nEOF"]:   # run by a shell
            self.assertTrue(self.typed(c), c)

    def test_review_false_positives_stay_free(self):
        for c in ["hc send t2 'done' > /tmp/x", "hc send t2 $'line1\\nline2'", "hc send t2 $'it\\'s done'",
                  "hc send t2 \"$(cat <<'EOF'\nreport: /ship ok!\nEOF\n)\"", "hc keys t2 down enter", "hc keys t2 y",
                  "hc keys t2 shift+tab", "hc send t2 /CLEAR", "echo hc send t2 '!x'", "git commit -m x hc send t2 '!x'",
                  "grep -rn hc docs", "hc send t2 'issue-186: DONE — /home/x/r.md' 'x"]:
            self.assertFalse(self.typed(c), c)

    def test_hc_is_asked_once_per_run(self):
        with mock.patch.object(remote_gate, "hc_json", side_effect=fake_hc) as h:
            remote_gate.reason("hc send t2 a; hc send t2 b; hc send lead c")
        self.assertEqual([a for a, in [c.args[:1] for c in h.call_args_list]].count("ls"), 1)

    def test_typed_beats_a_grant_liftable_reason(self):
        self.assertTrue(self.typed("hc exec --on laptop ls; hc send t2 '!x'"))
        self.assertIsInstance(remote_gate.reason("hc send t2 '!x'; hc send lapt-x/t35 hi"), remote_gate.Misaddressed)

    def test_ordinary_messages_and_shells_are_not_typed(self):
        for c in ["hc send t2 'issue-186: DONE'", "hc send t2 'see /home/me/y.md'", "hc send t2 /home/me/x.md",
                  "hc send t2 /clear", "hc send t2 '/compact focus on x'", "hc send t2 'hi! there'",
                  "hc keys t2 down enter", "hc keys t2 esc", "hc keys t2 ctrl+c",
                  "echo \"hc send t2 '!x'\"", "gh pr create --body 'hc send t2 !x'", "hc read t2", "hc ls"]:
            self.assertFalse(self.typed(c), c)

    def test_shell_bang_is_a_not_live_agent_reason(self):   # a shell takes `!` as text, but asks anyway
        for c in ["hc send laptop/t37 '!x'", "hc send t1 '!ls'", "hc keys t1 '!'"]:
            self.assertIsInstance(remote_gate.reason(c), remote_gate.NotLiveAgent, c)

    def test_decide_asks_even_with_a_grant(self):
        out = io.StringIO()
        with mock.patch.object(remote_gate, "active_grant", return_value=time.time() + 3600), \
                mock.patch.object(remote_gate, "record_use") as used, \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            remote_gate.decide({"tool_name": "Bash", "tool_input": {"command": "env -u HC_TERMINAL_ID hc send t2 '!ls'"}})
        o = json.loads(out.getvalue())["hookSpecificOutput"]
        self.assertEqual(o["permissionDecision"], "ask")
        self.assertIn("each time", o["permissionDecisionReason"])
        used.assert_not_called()


class ParentOverOneWayLink(unittest.TestCase):
    """a child started with `hc run --on` over a one-way link reports to its parent, which this machine's
    `hc ls` does not list; the send passes when the target is this terminal's own parent (`hc get`)."""

    def setUp(self):
        self.parent = "lapt-host/t15g"
        def hc(*args):
            if args[0] == "get":
                return {"t2": {"address": "t2", "parent": self.parent}}.get(args[1])
            return fake_hc(*args)
        for p in (mock.patch.object(remote_gate, "hc_json", side_effect=hc),
                  mock.patch.dict(os.environ, dict(home_env(self.home()), HC_TERMINAL_ID="t2", CLAUDE_PID=""),
                                  clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def home(self):
        """A temp HOME whose machine name (~/.config/my-herdr/machine-name) is srv: replies start with 'srv · '."""
        d = tempfile.mkdtemp(prefix="remote-gate-home-")
        self.addCleanup(shutil.rmtree, d, True)
        self.conf = os.path.join(d, ".config", "my-herdr")
        os.makedirs(self.conf)
        with open(os.path.join(self.conf, "machine-name"), "w", encoding="utf-8") as f:
            f.write("srv\n")
        return d

    def test_a_send_to_the_own_remote_parent_passes(self):
        for c in ["hc send lapt-host/t15g 'srv · issue-322: DONE'", "hc send LAPT-HOST/t15g 'srv · hi'",
                  "hc send --wait lapt-host/t15g 'srv · hi'", "hc send lapt-host/t15g srv · hi"]:
            self.assertIsNone(remote_gate.reason(c), c)

    def test_other_unlisted_targets_still_ask(self):
        for c in ["hc send lapt-host/t15h hi", "hc send other/t15g hi", "hc send t15g hi", "hc send laptop/t99 hi",
                  "hc send t1 ls", "hc keys lapt-host/t15g enter"]:   # keys: not part of the exception
            self.assertIsInstance(remote_gate.reason(c), remote_gate.NotLiveAgent, c)
        with mock.patch.object(remote_gate, "hc_json", side_effect=lambda *a: {"t2": {"parent": self.parent}}
                               if a[0] == "get" else MACHINES if a[0] == "machine" else None):   # hc ls fails
            self.assertIsInstance(remote_gate.reason("hc send lapt-host/t15g hi"), remote_gate.NotLiveAgent)

    def test_only_single_line_text_to_the_parent_passes(self):
        for c in ["hc send lapt-host/t15g $'a\\nb'", "hc send lapt-host/t15g 'a\nb'", "hc send lapt-host/t15g $'a\\rb'",
                  "hc send lapt-host/t15g $'a\\tb'", "hc send lapt-host/t15g $'\\x1b[2J'", "hc send lapt-host/t15g <<< 'a\nb'",
                  "hc send lapt-host/t15g \"$(cat <<'EOF'\nline1\nline2\nEOF\n)\"", "hc send lapt-host/t15g \"$(cat r.md)\"",
                  "hc send lapt-host/t15g \"$X\"", "hc send lapt-host/t15g '`ls`'", "hc send lapt-host/t15g ok 'a\nb'",
                  "hc send lapt-host/t15g",
                  # one line, but a shell would run more than its first word
                  "hc send lapt-host/t15g 'srv · x: done; rm -rf ~/x'", "hc send lapt-host/t15g 'tests 5 > 3'",
                  "hc send lapt-host/t15g 'a | sh'", "hc send lapt-host/t15g 'a && b'", "hc send lapt-host/t15g 'a & b'",
                  "hc send lapt-host/t15g 'a < f'", "hc send lapt-host/t15g 'a (b)'", "hc send lapt-host/t15g 'a {b}'",
                  "hc send lapt-host/t15g done 'x; y'"]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.NotLiveAgent, c)
        self.assertIn("Only single-line text", remote_gate.reason("hc send lapt-host/t15g $'a\\nb'"))
        self.assertIn("; & | < >", remote_gate.reason("hc send lapt-host/t15g 'a; b'"))
        for c in ["hc send lapt-host/t15g 'srv · issue-322: DONE — PR #9' > /dev/null",
                  "hc send lapt-host/t15g 'srv · issue-322: DONE - PR #5, tests ok: see ~/r.md and *.py? [x]'"]:
            self.assertIsNone(remote_gate.reason(c), c)

    def test_the_reply_must_start_with_this_machines_label(self):
        for c in ["hc send lapt-host/t15g 'rm -rf ~'", "hc send lapt-host/t15g DONE", "hc send lapt-host/t15g 'srv: done'",
                  "hc send lapt-host/t15g 'laptop · x'", "hc send lapt-host/t15g 'srv·x'", "hc send lapt-host/t15g 'SRV · x'",
                  "hc send lapt-host/t15g ' srv · x'", "hc send lapt-host/t15g 'srv - x'", "hc send lapt-host/t15g srv"]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.NotLiveAgent, c)
        self.assertIn("'srv · '", remote_gate.reason("hc send lapt-host/t15g 'rm -rf ~'"))

    def test_fric_machine_is_the_fallback_and_no_name_asks(self):   # no host-name fallback
        os.remove(os.path.join(self.conf, "machine-name"))
        with open(os.path.join(self.conf, "machine"), "w", encoding="utf-8") as f:
            f.write("work\n")
        self.assertIsNone(remote_gate.reason("hc send lapt-host/t15g 'work · x'"))
        self.assertIsInstance(remote_gate.reason("hc send lapt-host/t15g 'srv · x'"), remote_gate.NotLiveAgent)
        os.remove(os.path.join(self.conf, "machine"))
        for c in ["hc send lapt-host/t15g 'work · x'", "hc send lapt-host/t15g 'srv · x'"]:
            r = remote_gate.reason(c)
            self.assertIsInstance(r, remote_gate.NotLiveAgent, c)
            self.assertIn("machine-name", r)

    def test_a_terminal_id_in_parentheses_passes_only_as_a_whole_word(self):
        for c in ["hc send lapt-host/t15g 'srv · impl (t4): DONE — PR #9'", "hc send lapt-host/t15g 'srv · impl (t15g)'",
                  "hc send lapt-host/t15g 'srv · a (t4), b (t10s). ok'", "hc send lapt-host/t15g 'srv · (t999) done'"]:
            self.assertIsNone(remote_gate.reason(c), c)
        for c in ["hc send lapt-host/t15g 'srv · x (t1exax)'", "hc send lapt-host/t15g 'srv · *(exrebootx)'",
                  "hc send lapt-host/t15g 'srv · a (b)'", "hc send lapt-host/t15g 'srv · *(t1e)'",
                  "hc send lapt-host/t15g 'srv · x(t4)*'", "hc send lapt-host/t15g 'srv · *(t4)'",
                  "hc send lapt-host/t15g 'srv · (t4)*'", "hc send lapt-host/t15g 'srv · (t4):x'",
                  "hc send lapt-host/t15g 'srv · x(t4)'", "hc send lapt-host/t15g 'srv · (t4)(t5)'",
                  "hc send lapt-host/t15g 'srv · (T4)'", "hc send lapt-host/t15g 'srv · (t)'",
                  "hc send lapt-host/t15g 'srv · (tx4)'", "hc send lapt-host/t15g 'srv · (t4'",
                  "hc send lapt-host/t15g 'srv · t4)'", "hc send lapt-host/t15g 'srv · (t4) ; rm x'"]:
            self.assertIsInstance(remote_gate.reason(c), remote_gate.NotLiveAgent, c)

    def test_the_name_form_of_the_parent_asks_and_names_the_parent(self):
        r = remote_gate.reason("hc send laptop/t15g hi")
        self.assertIsInstance(r, remote_gate.NotLiveAgent)
        self.assertIn("`lapt-host/t15g`", r)
        self.assertNotIn("parent", remote_gate.reason("hc send lapt-host/t15h hi"))

    def test_typed_commands_into_the_parent_still_ask(self):   # they cannot start with the label
        for c in ["hc send lapt-host/t15g '!ls'", "hc send lapt-host/t15g '!srv · x'", "hc send lapt-host/t15g '/model x'",
                  "hc send lapt-host/t15g ' !srv · x'"]:
            self.assertIsNotNone(remote_gate.reason(c), c)

    def test_a_listed_parent_that_is_not_a_live_agent_still_asks(self):   # the exception is for unlisted parents
        self.parent = "laptop/t37"
        self.assertIsInstance(remote_gate.reason("hc send laptop/t37 hi"), remote_gate.NotLiveAgent)

    def test_without_own_terminal_or_parent_it_asks(self):
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""}):
            self.assertIsInstance(remote_gate.reason("hc send lapt-host/t15g hi"), remote_gate.NotLiveAgent)
        self.parent = None
        self.assertIsInstance(remote_gate.reason("hc send lapt-host/t15g hi"), remote_gate.NotLiveAgent)
        self.parent = "t15g"   # a local parent hc does not list: no exception
        self.assertIsInstance(remote_gate.reason("hc send t15g hi"), remote_gate.NotLiveAgent)


class NoLinkedMachines(unittest.TestCase):
    def test_ssh_is_free_and_remote_hc_still_asks(self):
        with mock.patch.object(remote_gate, "hc_json", return_value=None):
            self.assertIsNone(remote_gate.reason("ssh laptop"))
            self.assertIsNotNone(remote_gate.reason("hc exec --on laptop ls"))
            self.assertIsNotNone(remote_gate.reason("hc send laptop/t35 hi"))   # cannot tell: asks


class Hook(unittest.TestCase):
    """The hook as Claude Code runs it, with an isolated home and no hc on the PATH."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.env = home_env(self.home)
        self.env["PATH"] = os.path.dirname(sys.executable)   # no hc: lookups fail

    def state(self):
        return os.path.join(self.home, ".local", "state", "my-herdr", "publish-grant.json")

    def run_hook(self, cmd, tool="Bash"):
        d = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": self.tmp.name}
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(d), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=15, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else None

    def cli(self, *a):
        r = subprocess.run([sys.executable, "-I", CLI, *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                           env=self.env)
        return r.returncode, r.stdout + r.stderr

    def test_asks_without_grant_and_the_publish_grant_lifts_it(self):
        self.assertEqual(self.run_hook("hc exec --on laptop whoami"), "ask")
        self.assertIsNone(self.run_hook("hc ls"))
        self.assertIsNone(self.run_hook("git status"))
        code, out = self.cli("2h")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.run_hook("hc exec --on laptop whoami"), "allow")
        _, out = self.cli("status")
        self.assertIn("commands on other machines granted until", out)
        self.assertIn("remote", out)   # the use was logged with kind remote
        self.assertIn("hc exec --on laptop whoami", out)
        self.cli("revoke")
        self.assertFalse(os.path.exists(self.state()))
        self.assertEqual(self.run_hook("hc exec --on laptop whoami"), "ask")

    def test_bang_into_an_agent_asks_without_hc(self):
        self.assertEqual(self.run_hook("hc send t2 '!echo hi'"), "ask")   # no hc: the terminal is unknown
        self.assertEqual(self.run_hook("hc send t2 'hello'"), "ask")   # no hc, the target is unknown
        for c in ["h''c send t2 '!x'", "h\\c send t2 '!x'", "\"h\"c send t2 '!x'", "h''c exec --on laptop ls"]:
            self.assertEqual(self.run_hook(c), "ask", c)   # quotes inside the word do not hide hc (E)

    def test_expired_or_too_long_grant_asks(self):
        os.makedirs(os.path.dirname(self.state()))
        now = time.time()
        for frm, until in ((now - 7200, now - 60), (now - 60, now + 13 * 3600)):
            with open(self.state(), "w") as f:
                json.dump({"from": frm, "until": until}, f)
            self.assertEqual(self.run_hook("hc exec --on laptop whoami"), "ask")

    def test_bad_input_asks(self):
        r = subprocess.run([sys.executable, "-I", HOOK], input="nope", capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=10, env=self.env)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertIsNone(self.run_hook("hc exec --on laptop ls", tool="Read"))


if __name__ == "__main__":
    unittest.main()
