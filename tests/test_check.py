"""scripts/check.sh: its summary. tests/run.py, herdr-app, npx and shellcheck are fakes in a temp copy of the
script (no real suite, mod check or tsc runs)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from _home import home_env
from _platform import SH, executable, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        os.makedirs(os.path.join(self.tmp, "scripts"))
        os.makedirs(os.path.join(self.tmp, "tests"))
        os.makedirs(os.path.join(self.tmp, "herdr", "mods", "my-x"))
        shutil.copy(os.path.join(REPO, "scripts", "check.sh"), os.path.join(self.tmp, "scripts", "check.sh"))
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        py = sys.executable.replace("\\", "/")
        executable(os.path.join(self.bin, "python3"), f'#!/bin/sh\nexec "{py}" "$@"\n')
        executable(os.path.join(self.bin, "herdr-app"), "#!/bin/sh\nexit 0\n")
        executable(os.path.join(self.bin, "npx"), "#!/bin/sh\necho no network >&2; exit 1\n")
        executable(os.path.join(self.bin, "shellcheck"), "#!/bin/sh\nexit 0\n")
        self.env = home_env(self.tmp)
        self.env["PATH"] = self.bin + os.pathsep + self.env.get("PATH", "")

    def check(self, summary):
        with open(os.path.join(self.tmp, "tests", "run.py"), "w", encoding="utf-8") as f:
            f.write(f"import sys\nsys.stdout.reconfigure(encoding='utf-8')\nprint({summary!r})\n")
        return subprocess.run([*SH, os.path.join(self.tmp, "scripts", "check.sh")], cwd=self.tmp, env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)

    def test_all_green_only_without_skipped_js_tests(self):
        r = self.check("✔ Python tests: 9 ran, 0 failed, 0 skipped in 1s")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("✔ All green.", r.stdout)

    def test_skipped_js_tests_are_not_green_and_keep_their_count(self):
        r = self.check("⚠ Python tests: 9 ran, 0 failed, 4 skipped in 1s\n  ⚠ 4 JS mod tests SKIPPED: node not found")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("All green", r.stdout)
        self.assertIn("⚠ 4 JS mod tests SKIPPED", r.stdout)
        self.assertIn("not all green", r.stdout)


if __name__ == "__main__":
    unittest.main()
