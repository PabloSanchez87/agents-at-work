"""Pure fit logic of the bottom bar (herdr/mods/my-status/fit.js), run with node; without node, skipped."""
import os
import shutil
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(REPO, "herdr", "mods", "my-status", "fit.test.mjs")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Fit(unittest.TestCase):
    def test_fit(self):
        out = subprocess.run(["node", TEST], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("fit: ok", out.stdout)


if __name__ == "__main__":
    unittest.main()
