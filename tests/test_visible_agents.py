"""claude/hooks/visible_agents.py: asks before a hidden subagent inside herdr.

Logic in-process with hc faked (a sh fake of hc is not found by Windows Python's subprocess); one end-to-end run
of the real hook outside herdr checks the launcher and the silent exit."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from _platform import rmtree
from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "claude", "hooks", "visible_agents.py")
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import visible_agents as va  # noqa: E402

MAIN = lambda *a: {"address": "t1"}                      # noqa: E731
CHILD = lambda *a: {"address": "t2", "parent": "t1"}     # noqa: E731
DOWN = lambda *a: None                                   # noqa: E731
IN = {"HC_TERMINAL_ID": "t1"}


def ev(**ti):
    return {"tool_name": "Agent", "tool_input": {"description": "x", "prompt": "y", **ti}}


def asks(out):
    return bool(out) and out["hookSpecificOutput"]["permissionDecision"] == "ask"


class Decide(unittest.TestCase):
    def test_main_session_asks_for_agents_the_user_may_want_to_see(self):
        for ti in [{"subagent_type": "general-purpose"}, {"subagent_type": "Plan"}, {"subagent_type": "claude"},
                   {"subagent_type": "egm:reviewer"}, {}, {"subagent_type": ""}]:
            with self.subTest(ti=ti):
                self.assertTrue(asks(va.decide(ev(**ti), IN, MAIN)))

    def test_missing_type_is_general_purpose(self):
        why = va.decide(ev(), IN, MAIN)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("general-purpose", why)
        self.assertIn("spawn-child", why)
        self.assertIn("'visible'", why)

    def test_lookup_types_pass_unless_a_model_is_chosen(self):
        for k in va.LOOKUP:
            with self.subTest(k=k):
                self.assertIsNone(va.decide(ev(subagent_type=k), IN, MAIN))
        out = va.decide(ev(subagent_type="Explore", model="fable"), IN, MAIN)
        self.assertTrue(asks(out))
        self.assertIn("model fable", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_background_is_named(self):
        out = va.decide(ev(subagent_type="general-purpose", run_in_background=True), IN, MAIN)
        self.assertIn("background", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_old_tool_name_task(self):
        self.assertTrue(asks(va.decide({"tool_name": "Task", "tool_input": {}}, IN, MAIN)))

    def test_silent_outside_herdr_in_children_and_for_other_tools(self):
        self.assertIsNone(va.decide(ev(), {}, MAIN))
        self.assertIsNone(va.decide(ev(), IN, CHILD))
        self.assertIsNone(va.decide({"tool_name": "Bash", "tool_input": {"command": "ls"}}, IN, MAIN))

    def test_hc_down_counts_as_main_session(self):
        self.assertTrue(asks(va.decide(ev(), IN, DOWN)))


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)

    def run_hook(self, event, env):
        return subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(event), env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=30)

    def test_outside_herdr_silent(self):
        env = {k: v for k, v in home_env(self.tmp).items() if k != "HC_TERMINAL_ID"}
        r = self.run_hook(ev(), env)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_inside_herdr_without_hc_asks(self):
        env = {**home_env(self.tmp), "HC_TERMINAL_ID": "t1", "PATH": self.tmp}   # no hc on PATH
        r = self.run_hook(ev(subagent_type="general-purpose"), env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")
        r = self.run_hook({"tool_name": "Agent"}, env)    # no tool_input at all
        self.assertTrue(asks(json.loads(r.stdout)))


if __name__ == "__main__":
    unittest.main()
