"""The rules the start-up context gives main sessions only (claude/hooks/herdr_context.py),
and what it leaves out when a module is not installed."""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from _platform import rmtree
from unittest import mock
from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import herdr_context  # noqa: E402


class MainRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)

    def context(self, me):
        """main()'s output with hc answering only `hc get` (me) and nothing else."""
        fake = lambda *a: json.dumps(me) if a[:2] == ("hc", "get") else ""   # noqa: E731
        env = {**home_env(self.tmp), "HC_TERMINAL_ID": "t1", "MY_HERDR_NO_AGENT_LOG": "1"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(herdr_context, "run", fake), \
                contextlib.redirect_stdout(out):
            self.assertEqual(herdr_context.main(), 0)
        return out.getvalue()

    def test_main_session_gets_the_rules(self):
        text = self.context({"address": "t1", "labels": {"my.name": "x"}})
        self.assertTrue(text.startswith("This session runs inside herdr (terminal t1)."), text)
        for rule in (herdr_context.SPAWN_RULE, herdr_context.LABEL_RULE):
            self.assertIn(rule, text)
        self.assertIn("spawn-child", text)
        self.assertLess(len(text), 2000)

    def test_child_does_not(self):
        text = self.context({"address": "t1", "parent": "t0", "labels": {}})
        for rule in (herdr_context.SPAWN_RULE, herdr_context.LABEL_RULE):
            self.assertNotIn(rule, text)
        self.assertIn("CHILD agent of t0", text)

    def test_a_module_that_is_not_installed_is_not_named(self):
        import retro, shared_checkout
        conf = os.path.join(self.tmp, ".config", "my-herdr")
        os.makedirs(conf)
        with open(os.path.join(conf, "machine"), "w", encoding="utf-8") as f:
            f.write("box")
        key = json.dumps({"machines": [{"name": "far", "state": "error", "why": "Permission denied (publickey)"}]})
        me = {"address": "t1", "labels": {"my.name": "x"}}
        here = herdr_context.feedback_here()._replace(mode="local", push="off", problem="")

        def fake(*a):
            return {"get": json.dumps(me), "machine": key}.get(a[1], "") if a[0] == "hc" else \
                "herdr-app 9 is available" if a[-1] == "--status" else ""

        def context():
            env = {**home_env(self.tmp), "HC_TERMINAL_ID": "t1", "MY_HERDR_NO_AGENT_LOG": "1"}
            out = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(herdr_context, "run", fake), \
                    mock.patch.object(herdr_context, "feedback_here", lambda: here), \
                    mock.patch.object(herdr_context, "retro_notice_today", lambda child, notice: notice), \
                    mock.patch.object(retro, "notice", lambda: "see my-retro"), \
                    mock.patch.object(shared_checkout, "shared_line", lambda *a: "the shared-checkout hook asks"), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(herdr_context.main(), 0)
            return out.getvalue()
        marks = {"parallel": "spawn-child", "guards": "shared-checkout", "feedback": "fric machine", "machines": "ssh-add",
                 "versions": "my-version"}
        everything = context()      # no file: all of it
        for text in (*marks.values(), "my-retro"):
            self.assertIn(text, everything)
        for module, text in marks.items():
            with self.subTest(module):
                with open(os.path.join(conf, "modules"), "w", encoding="utf-8") as f:
                    f.write("".join(f"{m}={'off' if m == module else 'on'}\n" for m in marks))
                now = context()
                self.assertNotIn(text, now)
                self.assertEqual("my-retro" in now, module != "feedback")
                for other in set(marks) - {module}:
                    self.assertIn(marks[other], now)


if __name__ == "__main__":
    unittest.main()
