"""tests/run.py: parallel classes, the per-test limit, serial and slow markers, the summary."""
import json, os, shutil, socket, subprocess, sys, tempfile, textwrap, time, unittest
from _home import home_env
from _platform import posix_only, rmtree

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, "run.py")

SAMPLE = '''
import os, time, unittest
from _marks import slow, serial

class Good(unittest.TestCase):
    def test_a(self): pass
    @slow
    def test_slow(self): pass

class Bad(unittest.TestCase):
    def test_fails(self): self.assertEqual(1, 2)
    def test_errors(self): raise RuntimeError("boom")

class Hangs(unittest.TestCase):
    def test_0_fails_first(self): self.fail("before the hang")
    def test_1_ok(self): pass
    def test_2_hangs(self): time.sleep(60)
    def test_3_after(self): pass

class Crashes(unittest.TestCase):
    def test_dies(self): os._exit(7)

@serial
class Alone(unittest.TestCase):
    def test_alone(self): pass
'''


class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        shutil.copy(os.path.join(HERE, "_marks.py"), self.tmp)
        with open(os.path.join(self.tmp, "test_sample.py"), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(SAMPLE))
        self.log = os.path.join(self.tmp, "log.txt")

    def run_it(self, *args):
        # its times file stays in self.tmp; its suite lock too (the home), so it never waits for the run running it
        env = home_env(os.path.join(self.tmp, "home"))
        env.update(TMPDIR=self.tmp, TEMP=self.tmp, TMP=self.tmp)
        return subprocess.run([sys.executable, "-I", RUN, "--top", self.tmp, "--log", self.log, "--limit", "3", *args],
                              env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    def test_summary_failures_and_timeout(self):
        r = self.run_it("--chunk", "10")  # Hangs in one piece: its failure comes before its hang
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        out = r.stdout
        self.assertIn("10 ran, 2 failed, 1 errors, 1 timeouts, 1 crashed, 0 skipped", out)
        self.assertIn("FAIL test_sample.Hangs.test_0_fails_first", out)  # a failure before the hang, same piece
        self.assertIn("CRASH test_sample.Crashes.test_dies (exit 7)", out)
        self.assertIn("FAIL test_sample.Bad.test_fails", out)
        self.assertIn("ERROR test_sample.Bad.test_errors", out)
        self.assertIn("TIMEOUT >3s test_sample.Hangs.test_2_hangs", out)
        with open(self.log, encoding="utf-8") as f:
            log = f.read()
        self.assertIn("boom", log)
        self.assertIn("test_3_after", log)  # the rest of the class ran after the hang
        self.assertIn("test_2_hangs", log)  # and the stack of the hang is in the log
        self.assertIn("full log: " + self.log, out)

    def test_filter_fast_and_green(self):
        r = self.run_it("--fast", "Good", "Alone")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 ran, 0 failed, 0 errors, 0 timeouts, 0 skipped, 1 slow left out", r.stdout)
        self.assertTrue(r.stdout.startswith("✔"), r.stdout)

    def test_a_failing_subtest_is_never_green(self):
        # unittest prints nothing after "test_parts ... " for it, so the tag for the parent was not at the start of a line.
        for i, (wrong, said) in enumerate((("self.fail('no')", "1 failed, 0 errors"), ("1 / 0", "0 failed, 1 errors"))):
            with open(os.path.join(self.tmp, f"test_parts{i}.py"), "w", encoding="utf-8") as f:
                f.write(f"import unittest\nclass Parts(unittest.TestCase):\n    def test_parts(self):\n"
                        f"        with self.subTest(1): {wrong}\n")
            r = self.run_it(f"test_parts{i}")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("1 ran, " + said, r.stdout)
            self.assertIn(f"test_parts{i}.Parts.test_parts\n", r.stdout)

    def test_help_on_a_non_utf8_pipe(self):
        # On native Windows a pipe under -I is the ANSI code page (cp1252), and the usage text has a
        # non-ASCII mark: --help crashed with UnicodeEncodeError. On Linux the pipe is UTF-8 and it always passed.
        r = subprocess.run([sys.executable, "-I", RUN, "--help"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIn(b"tests/run.py", r.stdout)

    def test_no_match(self):
        r = self.run_it("nothing-like-this")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no tests match", r.stdout)


NODE_SAMPLE = '''
import shutil, unittest

@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Js(unittest.TestCase):
    def test_node(self): print("NODE=" + shutil.which("node"))

class Other(unittest.TestCase):
    @unittest.skip("not here")
    def test_other(self): pass
    @unittest.skip("the fake node is a sh script; on native Windows node.exe is on PATH")
    def test_names_node(self): pass  # names node, but node is not missing: not counted
'''

OTHER_SAMPLE = '''
import unittest

class Other(unittest.TestCase):
    @unittest.skip("the fake node is a sh script; on native Windows node.exe is on PATH")
    def test_names_node(self): pass

@unittest.skipUnless(False, "node or sh is not installed")
class JsSh(unittest.TestCase):
    def test_js_sh(self): pass
'''


class Node(unittest.TestCase):
    """run.py finds node in nvm's places and says loudly when JS mod tests skip for lack of it."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.top, self.home, self.empty = (os.path.join(self.tmp, x) for x in ("top", "home", "empty"))
        for d in (self.top, self.home, self.empty):
            os.makedirs(d)
        with open(os.path.join(self.top, "test_js.py"), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(NODE_SAMPLE))
        self.log = os.path.join(self.tmp, "log.txt")

    def write(self, name, text):
        with open(os.path.join(self.top, name), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(text))

    def run_it(self):
        env = home_env(self.home)
        env.pop("NVM_BIN", None)
        env.update(PATH=self.empty, TMPDIR=self.tmp, TEMP=self.tmp, TMP=self.tmp)  # no node on PATH
        return subprocess.run([sys.executable, "-I", RUN, "--top", self.top, "--log", self.log, "--limit", "30"],
                              env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=120)

    def test_missing_node_is_not_green(self):
        self.write("test_other.py", OTHER_SAMPLE)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("⚠"), r.stdout)
        self.assertIn("5 skipped", r.stdout)
        self.assertIn("⚠ 2 JS mod tests SKIPPED: node not found", r.stdout)  # the other skips are not counted

    def test_skip_naming_node_for_another_reason_stays_green(self):
        self.write("test_js.py", OTHER_SAMPLE.split("@unittest.skipUnless")[0])  # Other only
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("✔"), r.stdout)
        self.assertIn("1 skipped", r.stdout)
        self.assertNotIn("SKIPPED", r.stdout)

    @posix_only("the fake node is a sh script; on native Windows node.exe is on PATH")
    def test_node_from_nvm(self):
        old, new = (os.path.join(self.home, ".nvm", "versions", "node", v, "bin") for v in ("v9.1.0", "v10.0.0"))
        for d in (old, new):
            os.makedirs(d)
            node = os.path.join(d, "node")
            with open(node, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(node, 0o755)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("✔"), r.stdout)  # Other.test_names_node names node: still green
        self.assertNotIn("SKIPPED", r.stdout)
        with open(self.log, encoding="utf-8") as f:
            self.assertIn("NODE=" + os.path.join(new, "node"), f.read())  # the newest version, not v9


HOLD_SAMPLE = '''
import os, time, unittest

class Hold(unittest.TestCase):
    def test_hold(self):  # holds the run until the test creates the release file
        for _ in range(600):
            if os.path.exists({release!r}):
                return
            time.sleep(0.1)
        self.fail("never released")
'''


class SuiteLock(unittest.TestCase):
    """One run.py at a time per machine: a second run waits; a lock left by a dead run is taken."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.top, self.home = os.path.join(self.tmp, "top"), os.path.join(self.tmp, "home")
        os.makedirs(self.top)
        self.release = os.path.join(self.tmp, "release")
        with open(os.path.join(self.top, "test_hold.py"), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(HOLD_SAMPLE).format(release=self.release))
        self.lock = os.path.join(self.home, ".cache", "my-herdr", "tests.lock")
        self.env = home_env(self.home)
        self.env.update(TMPDIR=self.tmp, TEMP=self.tmp, TMP=self.tmp)

    def start(self, name):
        out = open(os.path.join(self.tmp, name + ".out"), "w", encoding="utf-8")
        self.addCleanup(out.close)
        p = subprocess.Popen([sys.executable, "-I", RUN, "--top", self.top, "--log", os.path.join(self.tmp, name + ".log"),
                              "--limit", "90"], env=self.env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait(timeout=30)))
        return p

    def read(self, path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def wait_for(self, check, what):
        for _ in range(600):
            if check():
                return
            time.sleep(0.1)
        self.fail("timed out waiting for " + what)

    def test_second_run_waits_for_the_first(self):
        a = self.start("a")
        self.wait_for(lambda: f'"pid": {a.pid}' in self.read(self.lock), "the first run to take the lock")
        b = self.start("b")
        self.wait_for(lambda: "suite lock held by pid" in self.read(os.path.join(self.tmp, "b.out")), "the second run to wait")
        self.assertIsNone(a.poll())
        with open(self.release, "w"):
            pass
        self.assertEqual(a.wait(timeout=120), 0, self.read(os.path.join(self.tmp, "a.out")))
        self.assertEqual(b.wait(timeout=120), 0, self.read(os.path.join(self.tmp, "b.out")))
        out_b = self.read(os.path.join(self.tmp, "b.out"))
        self.assertIn(f"suite lock held by pid {a.pid} on {socket.gethostname()}", out_b)
        self.assertIn("suite lock taken", out_b)
        self.assertNotIn("suite lock", self.read(os.path.join(self.tmp, "a.out")))

    def test_stale_lock_is_taken_over(self):
        dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
        dead.wait(timeout=30)
        os.makedirs(os.path.dirname(self.lock))
        with open(self.lock, "w", encoding="utf-8") as f:
            json.dump({"pid": dead.pid, "host": socket.gethostname(), "started": 1, "args": []}, f)
        with open(self.release, "w"):
            pass
        r = subprocess.run([sys.executable, "-I", RUN, "--top", self.top, "--log", os.path.join(self.tmp, "log"), "--limit", "90"],
                           env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("suite lock", r.stdout)  # never waited
        held = json.loads(self.read(self.lock))
        self.assertNotEqual(held["pid"], dead.pid)
        self.assertEqual(held["host"], socket.gethostname())


if __name__ == "__main__":
    unittest.main()
