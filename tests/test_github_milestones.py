"""Milestone menu of the GitHub panel's Issues header (herdr/mods/github/milestones.js), run with node; without node, skipped."""
import os
import shutil
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(REPO, "herdr", "mods", "github", "milestones.test.mjs")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class MilestoneMenu(unittest.TestCase):
    def test_menu(self):
        out = subprocess.run(["node", TEST], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("milestones: ok", out.stdout)


if __name__ == "__main__":
    unittest.main()
