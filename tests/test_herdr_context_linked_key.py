import json, os, shutil, sys, tempfile, unittest
from _platform import rmtree

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "claude", "hooks"))
import herdr_context as hcx  # noqa: E402

WHY = "cannot reach b: me@192.0.2.2: Permission denied (publickey)."


class TestLinkedKeyLine(unittest.TestCase):
    def line(self, *machines):
        return hcx.linked_key_line(json.dumps({"machines": list(machines)}))

    def test_unreachable_for_a_missing_key(self):
        out = self.line({"name": "b", "state": "unreachable", "why": WHY})
        self.assertIn("`b`", out)
        self.assertIn("ssh-add", out)

    def test_silent_otherwise(self):
        self.assertEqual(self.line({"name": "b", "state": "connected"}), "")
        self.assertEqual(self.line({"name": "b", "state": "unreachable", "why": "connection timed out"}), "")
        self.assertEqual(hcx.linked_key_line(""), "")
        self.assertEqual(hcx.linked_key_line("not json"), "")
        self.assertEqual(hcx.linked_key_line('{"machines": "x"}'), "")


class TestVersionLine(unittest.TestCase):
    def test_joins_changes_with_semicolons_after_the_herdr_prefix(self):
        out = hcx.version_line("herdr-app 0.1.22 available\n\n  hc 0.1.24 installed \n")
        self.assertTrue(out.startswith("herdr: herdr-app 0.1.22 available; hc 0.1.24 installed. "))
        self.assertIn("my-version", out)

    def test_silent_without_changes(self):
        self.assertEqual(hcx.version_line(""), "")
        self.assertEqual(hcx.version_line(" \n\n"), "")
        self.assertEqual(hcx.version_line(None), "")


class TestWindowsPathLine(unittest.TestCase):
    """A core started by ssh leaves WSL terminals without the Windows PATH."""
    BASE = "/home/u/.local/bin:/usr/local/bin:/usr/bin:/bin"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.conf = os.path.join(self.tmp, "wsl.conf")   # not there: WSL's defaults (never this machine's file)

    def line(self, path, **kw):
        return hcx.windows_path_line(path, wslconf=self.conf, **kw)

    def test_warns_in_wsl_without_windows_folders(self):
        out = self.line(self.BASE, interop=True, ssh="192.0.2.2 5000 127.0.0.1 2223")
        self.assertIn("started by ssh", out)
        self.assertIn("hc server restart --fresh", out)
        self.assertIn("docs/guide/two-computers.md", out)
        self.assertNotIn("started by ssh", self.line(self.BASE, interop=True))
        self.assertIn("No Windows PATH", self.line("", interop=True))
        with open(self.conf, "w") as f:
            f.write("[interop]\nappendWindowsPath = true\n# appendWindowsPath=false\n")
        self.assertIn("No Windows PATH", self.line(self.BASE, interop=True))

    def test_silent_with_the_windows_path_or_outside_wsl(self):
        self.assertEqual(self.line(self.BASE + ":/mnt/c/WINDOWS/system32", interop=True, ssh="x"), "")
        self.assertEqual(self.line(self.BASE, interop=False, ssh="x"), "")
        self.assertEqual(self.line(None, interop=False), "")

    def test_silent_when_wsl_leaves_the_windows_path_out_on_purpose(self):
        with open(self.conf, "w") as f:
            f.write("[user]\ndefault=u\n\n[interop]\nenabled = true\nappendWindowsPath = False\n")
        self.assertEqual(self.line(self.BASE, interop=True, ssh="x"), "")


if __name__ == "__main__":
    unittest.main()
