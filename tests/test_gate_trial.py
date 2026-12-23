"""scripts/gate_trial.py: random command lines against the publish gate, with a real git and a throwaway remote."""
import os, shutil, subprocess, sys, tempfile, unittest
import _base
from _home import home_env
from _marks import slow
from _platform import posix_only, rmtree

TRIAL = os.path.join(_base.REPO, "scripts", "gate_trial.py")
GATE = "def classify_where(command, cwd):\n    return ({}, cwd)\n"


@slow
@posix_only("gate_trial.py runs its lines with bash and timeout, on Linux and WSL")
class GateTrial(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.temp)

    def run_it(self, *args, script=TRIAL):
        env = {**home_env(self.temp), "TMPDIR": self.temp}
        r = subprocess.run([sys.executable, "-I", script, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=200)
        left = [x for x in os.listdir(self.temp) if x.startswith("gate-trial-")]
        self.assertEqual(left, [], "it leaves its folder behind")
        return r

    def with_gate(self, answer):
        """The script in a checkout whose gate always answers the same."""
        top = tempfile.mkdtemp(dir=self.temp)
        for folder in ("scripts", os.path.join("claude", "hooks")):
            os.makedirs(os.path.join(top, folder))
        with open(os.path.join(top, "claude", "hooks", "publish_gate.py"), "w", encoding="utf-8") as f:
            f.write(GATE.format(answer))
        return shutil.copy(TRIAL, os.path.join(top, "scripts"))

    def test_this_gate_misses_none_and_the_same_one_is_not_weaker(self):
        r = self.run_it("--seed", "5", "--count", "60", "--old", "HEAD")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"\Aseed 5, --count 60: \d+ command lines, [1-9]\d* moved main")
        self.assertRegex(r.stdout, r"this gate: missed 0 of")
        self.assertIn("the old one: missed ", r.stdout)

    def test_a_gate_that_never_asks_is_caught(self):
        r = self.run_it("--seed", "5", "--count", "60", "--show", "2", script=self.with_gate("None"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"this gate: missed ([1-9]\d*) of \1; asked without need 0 of")
        self.assertEqual(sum(x.startswith("  [") for x in r.stdout.splitlines()), 2)

    def test_a_gate_that_always_asks_misses_none_and_asks_without_need(self):
        r = self.run_it("--count", "30", script=self.with_gate("'main'"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"\Aseed \d+, ")
        self.assertRegex(r.stdout, r"missed 0 of \d+; asked without need (\d+) of \1 \(100 %\)")

    def test_what_it_cannot_try_is_not_a_pass(self):
        r = self.run_it("--count", "5", "--old", "no-such-commit")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("no-such-commit", r.stderr)
        r = self.run_it("--count", "5", script=self.with_gate("nothing_like_this"))
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("does not answer", r.stderr)


if __name__ == "__main__":
    unittest.main()
