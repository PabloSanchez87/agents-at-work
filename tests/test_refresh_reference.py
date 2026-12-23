"""scripts/refresh-reference.sh writes the same reference/ on both machines.

On native Windows hc is hc.exe (its help says "Usage: hc.exe ls") and tools may print CRLF. The script runs from a
copy in a fake repo (its REPO is the script's folder) with fake herdr-window, herdr-app and hc and HERDR_APP_HOME
pointing at a fake app folder: never the real window, app or core.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _home import home_env  # noqa: E402
from _platform import SH, executable, rmtree  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Fake hc as native Windows prints it: CRLF everywhere and hc.exe as the program name.
FAKE_HC = r"""#!/bin/sh
case "$1 $2" in
  "--help "*) printf 'hc - terminals\r\n\r\nUsage: hc.exe <command> [options]\r\n\r\nTerminals\r\n  ls                list live terminals\r\n\r\nOptions:\r\n  -h, --help\r\n' ;;
  "--skill "*) printf 'Use hc.exe ls to list.\r\nRun hc.exe.\r\n' ;;
  "--version "*) printf 'hc 0.1.23\r\n' ;;
  "schema "*) printf '{"x": 1}\r\n' ;;
  "ls --help") printf 'List live terminals\r\n\r\nUsage: hc.exe ls [OPTIONS]\r\n' ;;
  *) exit 1 ;;
esac
"""

FAKE_APP = r"""#!/bin/sh
case "$1" in
  commands) printf 'a.cmd\r\n' ;;
  --skill) printf 'app skill\r\n' ;;
  --version) printf 'herdr-app 0.1.21\r\n' ;;
  *) exit 1 ;;
esac
"""


class RefreshReference(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="my-herdr-tests-refref-")
        self.addCleanup(rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        shutil.copy(os.path.join(REPO, "scripts", "refresh-reference.sh"), os.path.join(self.repo, "scripts"))
        executable(os.path.join(self.repo, "scripts", "herdr-window"),
                   '#!/bin/sh\ncase "$1" in which) echo linux ;; *) exit 1 ;; esac\n')
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        executable(os.path.join(self.bin, "hc"), FAKE_HC)
        executable(os.path.join(self.bin, "herdr-app"), FAKE_APP)
        self.app = os.path.join(self.tmp, "app")
        os.makedirs(self.app)
        for f in ("AGENTS.md", "herdr.d.ts", "gpui-kit.d.ts"):
            with open(os.path.join(self.app, f), "w", encoding="utf-8", newline="") as fh:
                fh.write(f"{f} line\r\n")

    def test_output_has_no_cr_and_says_hc_not_hc_exe(self):
        env = home_env(os.path.join(self.tmp, "home"))
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        env["HERDR_APP_HOME"] = self.app
        r = subprocess.run([*SH, os.path.join(self.repo, "scripts", "refresh-reference.sh")], capture_output=True,
                           text=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ref = os.path.join(self.repo, "reference")
        files = {}
        for root, _dirs, names in os.walk(ref):
            for n in names:
                with open(os.path.join(root, n), "rb") as fh:
                    files[os.path.relpath(os.path.join(root, n), ref).replace(os.sep, "/")] = fh.read()
        self.assertIn("herdr-core/help/ls.txt", files)
        for name, data in files.items():
            self.assertNotIn(b"\r", data, name)
            self.assertNotIn(b"hc.exe", data, name)
        self.assertEqual(files["herdr-core/help/ls.txt"], b"List live terminals\n\nUsage: hc ls [OPTIONS]\n")
        self.assertIn(b"Usage: hc <command> [options]\n", files["herdr-core/help.txt"])
        self.assertEqual(files["herdr-core/skill.md"], b"Use hc ls to list.\nRun hc.\n")
        self.assertEqual(files["herdr-app/AGENTS.md"], b"AGENTS.md line\n")
        self.assertTrue(files["VERSIONS.txt"].endswith(b"herdr-app 0.1.21\nhc 0.1.23\n"))


if __name__ == "__main__":
    unittest.main()
