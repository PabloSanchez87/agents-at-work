"""Tests of scripts/my_queue.py with a simulated agent (no real hc)."""
import importlib.util, os, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestMyQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_CACHE_HOME"] = self.tmp.name
        spec = importlib.util.spec_from_file_location("my_queue", os.path.join(ROOT, "scripts", "my_queue.py"))
        self.c = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.c)

    def tearDown(self):
        os.environ.pop("XDG_CACHE_HOME", None)
        self.tmp.cleanup()

    def test_store(self):
        q = self.c.Queue("t5")
        self.assertEqual(q.path, os.path.join(self.tmp.name, "my-herdr", "queue", "t5.json"))
        self.assertEqual(q.add("one"), 1); self.assertEqual(q.add("two"), 2)
        self.assertEqual(q.items(), ["one", "two"])
        self.assertEqual(q.pop(), "one"); q.push_back("one")
        self.assertEqual(q.items(), ["one", "two"])
        self.assertEqual(q.clear(), 2); self.assertIsNone(q.pop())
        with self.assertRaises(SystemExit):
            self.c.Queue("t5; rm -rf /")

    def test_decide(self):
        d = self.c.decide
        self.assertEqual(d("live", "done"), "send"); self.assertEqual(d("live", "idle"), "send")
        for a in ("working", "blocked", "error", None):
            self.assertEqual(d("live", a), "wait")
        self.assertEqual(d("finished", "done"), "stop"); self.assertEqual(d(None, None), "stop")

    def test_serve_dispatches_in_order_and_does_not_answer_dialogs(self):
        # Simulated agent: blocked for one round, then free; each send puts it to work for one more turn.
        state = {"agent": "blocked", "turn": 1, "sent": []}
        def look(_t):
            return "live", state["agent"], state["turn"]
        class R:  # subprocess result
            returncode, stdout, stderr = 0, "", ""
        def hc(*args, timeout=30):
            if args[0] == "send":
                self.assertNotEqual(state["agent"], "blocked")   # never writes over a dialog
                state["sent"].append(args[2]); state["agent"] = "working"; state["turn"] += 1
            return R()
        rounds = {"n": 0}
        def sleep(_s):
            rounds["n"] += 1
            if state["agent"] == "blocked" and rounds["n"] >= 2: state["agent"] = "done"   # the user answered
            elif state["agent"] == "working": state["agent"] = "done"                       # the turn ended
        self.c.look, self.c.hc = look, hc
        q = self.c.Queue("t7"); q.add("A"); q.add("B")
        self.assertEqual(self.c.serve("t7", sleep=sleep), 0)
        self.assertEqual(state["sent"], ["A", "B"])
        self.assertEqual(q.items(), [])

    def test_serve_stops_if_the_terminal_dies_and_keeps_the_queue(self):
        self.c.look = lambda _t: ("finished", None, 3)
        q = self.c.Queue("t8"); q.add("A")
        self.assertEqual(self.c.serve("t8", sleep=lambda s: None), 1)
        self.assertEqual(q.items(), ["A"])

    def test_wait_uses_hc_wait_with_cap_and_falls_back_to_sleep_if_it_fails(self):
        calls, sleeps = [], []
        class R:
            def __init__(s, rc): s.returncode, s.stdout, s.stderr = rc, "", ""
        # An hc wait that really waits: no extra sleep
        clock = iter([100.0, 130.0, 130.0, 130.0])
        orig = self.c.time.time
        self.c.time.time = lambda: next(clock)
        try:
            self.c.wait("t7", sleep=sleeps.append,
                        run=lambda *a, **k: (calls.append((a, k)), R(0))[1])
        finally:
            self.c.time.time = orig
        self.assertEqual(calls[0][0], ("wait", "t7", "--timeout", str(self.c.CAP)))
        self.assertEqual(sleeps, [])
        # An hc wait that fails, or returns instantly: fallback to sleep (no busy loop)
        self.c.wait("t7", sleep=sleeps.append, run=lambda *a, **k: R(1))
        self.c.wait("t7", sleep=sleeps.append, run=lambda *a, **k: R(0))
        def broken(*a, **k): raise OSError("no hc")
        self.c.wait("t7", sleep=sleeps.append, run=broken)
        self.assertEqual(sleeps, [self.c.POLL] * 3)

    def test_serve_waits_with_hc_wait_and_does_not_poll_every_3_s(self):
        state = {"agent": "working", "sent": [], "turn": 1}
        waits = []
        self.c.look = lambda _t: ("live", state["agent"], state["turn"])
        def waiter(t):
            waits.append(t); state["agent"] = "done"   # hc wait returns: the turn ended
        class R: returncode, stdout, stderr = 0, "", ""
        self.c.hc = lambda *a, **k: (state["sent"].append(a[2]), state.update(turn=2), R())[2]
        q = self.c.Queue("t9"); q.add("A")
        self.assertEqual(self.c.serve("t9", sleep=lambda s: None, waiter=waiter), 0)
        self.assertEqual(waits, ["t9"]); self.assertEqual(state["sent"], ["A"])

    def test_ensure_dispatcher_starts_queue_terminal_with_serve(self):
        runs = []
        class R: returncode, stdout, stderr = 0, "", ""
        self.c.look = lambda _t: (None, None, None)
        self.c.hc = lambda *a, **k: (runs.append(a), R())[1]
        self.assertTrue(self.c.ensure_dispatcher("t4"))
        run = [a for a in runs if a[0] == "run"][0]
        self.assertIn("queue-t4", run); self.assertEqual(run[-2:], ("serve", "t4"))

    def test_lock_without_fcntl_excludes_and_is_released(self):
        path = os.path.join(self.tmp.name, "x.lock")
        with self.c.lock(path, use_fcntl=False):
            self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(path))           # released on exit
        open(path, "w").close(); os.utime(path, (1, 1))   # lock abandoned long ago
        with self.c.lock(path, use_fcntl=False):
            pass
        self.assertFalse(os.path.exists(path))

    def test_queue_works_without_fcntl(self):
        q = self.c.Queue("t6"); q.use_fcntl = False
        q.add("one"); q.add("two")
        self.assertEqual(q.pop(), "one"); self.assertEqual(q.items(), ["two"])
        self.assertFalse(os.path.exists(q.path + ".lock"))


if __name__ == "__main__":
    unittest.main()
