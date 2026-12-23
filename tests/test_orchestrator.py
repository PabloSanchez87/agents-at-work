"""The orchestrator command (scripts/my_orchestrator.py), with a patched hc and a
temporary HOME: never run against the real hc (it would mark a real session)."""
import io, os, shutil, sys, tempfile, unittest
from _platform import rmtree
from unittest import mock

from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import my_orchestrator as mo  # noqa: E402
import my_name  # noqa: E402


def shown(text):
    """text as my_name.say prints it to a captured stream here: ASCII fallbacks on native Windows."""
    return text.replace(" · ", " - ").replace("★", "*") if os.name == "nt" else text


class Command(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)
        conf = os.path.join(self.home, ".config", "my-herdr")
        os.makedirs(conf)
        with open(os.path.join(conf, "machine-name"), "w") as f:
            f.write("desktop\n")
        env = home_env(self.home)
        env["HC_TERMINAL_ID"] = "t1"
        e = mock.patch.dict(os.environ, env, clear=True)
        e.start(); self.addCleanup(e.stop)
        # The shapes of the real hc (0.1.23): `hc get --json` has labels, parent and status.app but no "agent";
        # `hc ls --json` rows have "agent" but no labels.
        self.terms = {"t1": {"address": "t1", "agent": "claude-code", "state": "live", "labels": {"my.name": "boss"}},
                      "t2": {"address": "t2", "agent": "zsh", "state": "live", "labels": {}},
                      "t3": {"address": "t3", "agent": "codex", "state": "live", "labels": {}},
                      "t4": {"address": "t4", "agent": "claude-code", "state": "finished", "labels": {}},
                      "t6": {"address": "t6", "agent": "claude-code", "state": "live", "labels": {}, "parent": "t1"},
                      "laptop/t5": {"address": "laptop/t5", "agent": "claude-code", "state": "live", "labels": {}}}
        self.writes = []

        def get(t):
            x = self.terms[t]
            return {"address": t, "state": x["state"], "labels": x["labels"], "parent": x.get("parent"),
                    "status": {"app": x["agent"], "state": "idle"} if x["agent"] in ("claude-code", "codex") else None,
                    "foreground": {"name": x["agent"]}}

        def row(x):
            return {k: v for k, v in x.items() if k != "labels"}

        def fake(*args):
            if args[0] == "get":
                return get(args[1]) if args[1] in self.terms else None
            if args == ("ls",):
                return {"terminals": [row(t) for t in self.terms.values() if t["state"] == "live"]}
            if args[:2] == ("ls", "--label"):
                k, v = args[2].split("=", 1)
                return {"terminals": [row(t) for t in self.terms.values() if t["labels"].get(k) == v]}
            return None

        def label(t, kv):
            self.writes.append((t, kv))
            for k, v in kv.items():
                if v:
                    self.terms[t]["labels"][k] = v
                else:
                    self.terms[t]["labels"].pop(k, None)
            return True
        for name, f in (("hc_json", fake), ("hc_label", label)):
            p = mock.patch.object(my_name, name, side_effect=f)
            p.start(); self.addCleanup(p.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = mo.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_marks_this_session_and_shows_it(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.writes, [("t1", {"my.orchestrator": "1"})])
        self.assertIn(shown("★ Orchestrator: desktop · boss (t1)"), out)
        self.assertIn("Remove: ! my-orchestrator --clear", out)
        code, out = self.run_cli("--show")
        self.assertEqual((code, out), (0, shown("★ desktop · boss (t1)\n")))

    def test_marks_another_terminal_of_this_machine(self):
        self.terms["t7"] = dict(self.terms["t1"], address="t7", labels={})
        self.assertEqual(self.run_cli("t7")[0], 0)
        self.assertEqual(self.writes, [("t7", {"my.orchestrator": "1"})])

    def test_agent_from_the_ls_row_or_the_status_app(self):
        # `hc get` has no "agent"; with no ls row, status.app still tells Claude Code
        real = my_name.hc_json.side_effect
        with mock.patch.object(my_name, "hc_json", side_effect=lambda *a: None if a == ("ls",) else real(*a)):
            self.assertEqual(self.run_cli()[0], 0)
            self.assertEqual(self.run_cli("t3")[0], 1)                     # status.app codex
        self.assertEqual(len(self.writes), 1)

    def test_refuses_and_marks_nothing(self):
        for argv, why in ((["t2"], "does not run Claude Code"), (["t3"], "does not run Claude Code"),
                          (["t4"], "not live"), (["t9"], "no terminal t9"), (["t6"], "a child of t1"),
                          (["laptop/t5"], "on another machine"), (["--clear", "laptop/t5"], "on another machine")):
            code, out = self.run_cli(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertIn(why, out, argv)
            self.assertIn("Nothing", out, argv)
        del os.environ["HC_TERMINAL_ID"]
        code, out = self.run_cli()
        self.assertIn("not inside herdr", out)
        self.assertEqual(self.writes, [])

    def test_clear(self):
        self.terms["t1"]["labels"]["my.orchestrator"] = "1"
        code, out = self.run_cli("--clear")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.writes, [("t1", {"my.orchestrator": ""})])
        self.assertIn("Orchestrator removed", out)
        code, out = self.run_cli("--clear", "t1")
        self.assertIn("is not an orchestrator", out)
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.run_cli("--show"), (0, "No orchestrator.\n"))

    def test_show_skips_labels_without_an_agent_and_bad_usage(self):
        self.terms["t2"]["labels"]["my.orchestrator"] = "1"
        self.assertEqual(self.run_cli("--show"), (0, "No orchestrator.\n"))
        for argv in (["--bogus"], ["t1", "t2"], ["--clear", "t1", "t2"], ["--show", "t1"]):
            self.assertEqual(self.run_cli(*argv)[0], 2, argv)
        self.assertEqual(self.writes, [])
        with mock.patch.object(my_name, "hc_json", return_value=None):
            self.assertEqual(self.run_cli("--show")[0], 3)

    def test_ascii_when_captured_on_windows(self):
        out = mock.Mock(isatty=mock.Mock(return_value=False))
        with mock.patch.object(my_name.os, "name", "nt"), mock.patch.object(my_name.sys, "stdout", out):
            my_name.say("★ desktop · boss (t1)")
        self.assertEqual(out.write.call_args_list[0].args[0], "* desktop - boss (t1)")


if __name__ == "__main__":
    unittest.main()
