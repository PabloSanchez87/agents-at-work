"""Tests of scripts/codex_notice.py (end-of-turn notices for a Codex child) with a simulated hc, in-process."""
import importlib.util, os, unittest
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class R:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


class FakeHc:
    """hc get returns the next state of a script; read returns the screen; send is recorded."""
    def __init__(self, states, screen="", send_rc=0):
        self.states, self.screen, self.send_rc, self.sent = list(states), screen, send_rc, []

    def __call__(self, *args, timeout=30):
        if args[0] == "get":
            if not self.states:
                return R('{"state": "finished"}')
            state, agent, turn = self.states.pop(0)
            return R('{"state": "%s", "status": {"state": "%s"}, "turn": %d}' % (state, agent, turn))
        if args[0] == "read":
            return R(self.screen)
        if args[0] == "send":
            self.sent.append((args[1], args[2]))
            return R("", self.send_rc)
        return R("", 1)


class TestCodexNotice(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("codex_notice", os.path.join(ROOT, "scripts", "codex_notice.py"))
        self.n = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.n)

    def serve(self, hc):
        return self.n.serve("t7", "t1", "review-x", run=hc, waiter=lambda c, p: False)

    def test_report_end_is_recorded_in_reports_csv(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            csv = os.path.join(d, "decision-log.csv")
            env = {"MY_HERDR_DECISION_LOG_CSV": csv, "XDG_CONFIG_HOME": d}
            with mock.patch.dict(os.environ, env):
                os.environ.pop("MY_HERDR_NO_DECISION_LOG", None)
                self.serve(FakeHc([("live", "working", 1), ("live", "done", 1)], screen="REPORT-BEGIN\nok\nREPORT-END\n"))
                self.serve(FakeHc([("live", "working", 1), ("live", "done", 1)], screen="REPORT-BEGIN\nstill"))
                brief = "answer between a line REPORT-BEGIN and a line REPORT-END.\n• no markers in the answer\n"
                self.serve(FakeHc([("live", "working", 1), ("live", "done", 1)], screen=brief))
            with open(os.path.join(d, "reports.csv"), encoding="ascii") as f:
                self.assertEqual([l[20:] for l in f.read().splitlines()], ["t7,report-end"])

    def test_one_line_per_turn_and_none_at_start_up(self):
        hc = FakeHc([("live", "idle", 0), ("live", "working", 1), ("live", "done", 1), ("live", "done", 1),
                     ("live", "working", 2), ("live", "idle", 2)], screen="REPORT-BEGIN\nok\nREPORT-END\n")
        self.assertEqual(self.serve(hc), 0)
        self.assertEqual(hc.sent, [
            ("t1", "review-x: turn 1 done, REPORT-END seen; read it with hc read t7 --lines 400"),
            ("t1", "review-x: turn 2 done, REPORT-END seen; read it with hc read t7 --lines 400")])

    def test_report_end_only_after_the_last_report_begin(self):
        seen = self.n.report_seen
        self.assertTrue(seen("brief names REPORT-BEGIN and REPORT-END\n• REPORT-BEGIN\n  x\n  REPORT-END\n"))
        self.assertFalse(seen("REPORT-BEGIN\nold\nREPORT-END\n• REPORT-BEGIN\n  still writing"))
        self.assertFalse(seen("no markers"))
        hc = FakeHc([("live", "done", 1)], screen="REPORT-BEGIN\nhalf")
        self.serve(hc)
        self.assertEqual(hc.sent, [("t1", "review-x: turn 1 done; read it with hc read t7 --lines 400")])

    def test_blocked_or_error_sends_nothing_and_a_failed_send_is_not_retried(self):
        hc = FakeHc([("live", "blocked", 1), ("live", "error", 1)])
        self.serve(hc)
        self.assertEqual(hc.sent, [])
        hc = FakeHc([("live", "done", 1), ("live", "done", 1)], send_rc=1)
        self.serve(hc)
        self.assertEqual(len(hc.sent), 1)

    def test_it_stops_when_the_child_is_gone(self):
        self.assertEqual(self.serve(FakeHc([("finished", "done", 3)])), 0)
        gone = lambda *a, **k: R('{"error": "no such terminal"}')
        self.assertEqual(self.n.serve("t7", "t1", "x", run=gone, waiter=lambda c, p: False), 0)

    def test_wait_never_busy_loops(self):
        slept = []
        # hc wait returns at once (the child is already stopped): sleep the pause instead.
        self.assertFalse(self.n.wait("t7", 5, run=lambda *a, **k: R(), sleep=slept.append, clock=lambda: 100.0))
        # hc wait fails: sleep too.
        self.assertFalse(self.n.wait("t7", 3, run=lambda *a, **k: R("", 1), sleep=slept.append, clock=iter([0.0, 50.0]).__next__))
        # hc wait really waited: no sleep.
        self.assertTrue(self.n.wait("t7", 3, run=lambda *a, **k: R(), sleep=slept.append, clock=iter([0.0, 50.0]).__next__))
        self.assertEqual(slept, [5, 3])

    def test_an_idle_child_is_looked_at_less_and_less(self):
        pauses = []
        def waiter(c, p):
            pauses.append(p)
            return len(pauses) == 6   # the sixth wait really waits (the child worked): back to the first pause
        hc = FakeHc([("live", "idle", 1)] * 8)
        self.n.serve("t7", "t1", "x", run=hc, waiter=waiter)
        self.assertEqual(pauses, [3, 6, 12, 24, 30, 30, 3, 6])

    def test_usage(self):
        self.assertEqual(self.n.main([]), 2)
        self.assertEqual(self.n.main(["t7", "t1"]), 2)
        self.assertEqual(self.n.main(["t7", "t1", "bad name; rm"]), 2)


if __name__ == "__main__":
    unittest.main()
