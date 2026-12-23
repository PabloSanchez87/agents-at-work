"""A nested Claude Code session (a `claude -p` run from an agent's Bash) does not take the outer session's herdr
identity: claude/hooks/hc_common.py nested() / own_terminal(), used by herdr_context, peer_links
and visible_agents; shared_checkout keeps the raw HC_TERMINAL_ID (it protects the other sessions).

nested() reads /proc/<CLAUDE_PID>/environ on Linux (real child processes stand in for Claude Code) and walks
the process tree on native Windows (claude_above, tested here with a fake tree)."""
import json, os, subprocess, sys, tempfile, unittest
from _home import home_env
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "claude", "hooks")
sys.path.insert(0, HOOKS)
import hc_common  # noqa: E402
import visible_agents  # noqa: E402

HAS_PROC = os.path.isfile(f"/proc/{os.getpid()}/environ")


class ClaudeAbove(unittest.TestCase):
    TREE = {50: (40, "claude.exe"), 40: (30, "bash.exe"), 30: (20, "claude.exe"), 20: (10, "herdr-core.exe"),
            10: (0, "explorer.exe"), 70: (20, "claude.exe"), 80: (80, "loop.exe")}

    def test_a_claude_among_the_ancestors_is_nested(self):
        self.assertTrue(hc_common.claude_above(50, self.TREE))

    def test_a_claude_started_by_herdr_is_not(self):
        self.assertFalse(hc_common.claude_above(30, self.TREE))
        self.assertFalse(hc_common.claude_above(70, self.TREE))

    def test_unknown_pid_and_cycles_are_not(self):
        self.assertFalse(hc_common.claude_above(99, self.TREE))
        self.assertFalse(hc_common.claude_above(80, self.TREE))
        self.assertFalse(hc_common.claude_above(1, {1: (2, "a"), 2: (1, "b")}))


class Nested(unittest.TestCase):
    # A stand-in for a Claude Code process: a Python started with (or without) CLAUDECODE in its environment
    # that hands its own pid as CLAUDE_PID, as Claude Code does for its hooks.
    PROBE = ("import json, os, sys; sys.path.insert(0, sys.argv[1]); import hc_common, visible_agents; "
             "e = {'HC_TERMINAL_ID': 't1', 'CLAUDE_PID': str(os.getpid())}; "
             "ev = {'tool_name': 'Agent', 'tool_input': {'subagent_type': 'general-purpose'}}; "
             "print(json.dumps([hc_common.nested(e), hc_common.own_terminal(e), "
             "visible_agents.decide(ev, e, lambda *a: {'address': 't1'}) is not None]))")

    def probe(self, **extra):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        env.update(extra)
        r = subprocess.run([sys.executable, "-I", "-c", self.PROBE, HOOKS], env=env, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_unknown_means_not_nested(self):
        for env in ({}, {"CLAUDE_PID": ""}, {"CLAUDE_PID": "x1"}, {"CLAUDE_PID": "999999999"}):
            with self.subTest(env=env):
                self.assertFalse(hc_common.nested(env))
        self.assertEqual(hc_common.own_terminal({"HC_TERMINAL_ID": "t1"}), "t1")
        self.assertIsNone(hc_common.own_terminal({}))

    @unittest.skipUnless(HAS_PROC, "nested() reads /proc/<pid>/environ (Linux/WSL); native Windows walks the process tree")
    def test_a_claude_started_with_claudecode_in_its_environment_is_nested(self):
        # Nested: no terminal of its own, and visible_agents never asks (the outer session's user is not its).
        self.assertEqual(self.probe(CLAUDECODE="1"), [True, None, False])
        self.assertEqual(self.probe(), [False, "t1", True])

    @unittest.skipUnless(HAS_PROC, "nested() reads /proc/<pid>/environ (Linux/WSL); native Windows walks the process tree")
    def test_shared_checkout_still_asks_in_a_nested_session(self):
        # The guard protects the other sessions in the checkout: a nested claude -p is judged as the outer one.
        probe = ("import io, json, os, sys; sys.path.insert(0, sys.argv[1]); import hc_common, shared_checkout as s; "
                 "os.environ.update(HC_TERMINAL_ID='t1', CLAUDE_PID=str(os.getpid())); "
                 "s.head_moves = lambda cmd, cwd: [cwd]; "
                 "s.peers = lambda folder, me: [{'address': 't2', 'name': 'other'}] if me == 't1' else []; "
                 "out = io.StringIO(); sys.stdout, real = out, sys.stdout; "
                 "\ntry:\n    s.decide({'tool_name': 'Bash', 'tool_input': {'command': 'git switch x'}, 'cwd': os.getcwd()})"
                 "\nexcept SystemExit:\n    pass\n"
                 "sys.stdout = real; print(json.dumps([hc_common.nested(), out.getvalue()]))")
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        env["CLAUDECODE"] = "1"
        r = subprocess.run([sys.executable, "-I", "-c", probe, HOOKS], env=env, capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        is_nested, said = json.loads(r.stdout)
        self.assertTrue(is_nested)
        self.assertIn('"ask"', said)

    @unittest.skipUnless(HAS_PROC, "nested() reads /proc/<pid>/environ (Linux/WSL); native Windows walks the process tree")
    def test_start_up_hook_is_silent_in_a_nested_session(self):
        home = tempfile.mkdtemp()
        self.addCleanup(rmtree, home)
        env = home_env(home)
        env.update(HC_TERMINAL_ID="t1", CLAUDECODE="1", PATH=home)   # no hc reachable
        run_hook = ("import os, subprocess, sys; e = dict(os.environ, CLAUDE_PID=str(os.getpid())); "
                    "sys.exit(subprocess.run([sys.executable, '-I', sys.argv[1]], env=e, timeout=60, "
                    "input=b'{\"hook_event_name\": \"SessionStart\", \"source\": \"startup\"}').returncode)")
        r = subprocess.run([sys.executable, "-I", "-c", run_hook, os.path.join(HOOKS, "herdr_context.py")],
                           env=env, capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

if __name__ == "__main__":
    unittest.main()
