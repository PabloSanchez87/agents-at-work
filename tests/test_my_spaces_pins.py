"""Pure pin logic of my-spaces (herdr/mods/my-spaces/pins.js), run with node; without node, skipped."""
import os
import shutil
import subprocess
import tempfile
import unittest

from _home import home_env
from _platform import SH, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(REPO, "herdr", "mods", "my-spaces", "pins.test.mjs")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Pins(unittest.TestCase):
    def test_pins(self):
        out = subprocess.run(["node", TEST], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pins: ok", out.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class StartFolder(unittest.TestCase):
    """START_FOLDER_SH (pins.js): the folder in ~/.config/my-herdr/start-folder for new spaces."""

    @classmethod
    def setUpClass(cls):
        url = "file:///" + os.path.join(os.path.dirname(TEST), "pins.js").replace("\\", "/").lstrip("/")
        out = subprocess.run(["node", "--input-type=module", "-e",
                              f"import {{ START_FOLDER_SH }} from {url!r}; process.stdout.write(START_FOLDER_SH);"],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert out.returncode == 0, out.stderr
        cls.script = out.stdout

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)
        self.work = os.path.join(self.home, "work dir")
        os.makedirs(self.work)

    def read(self, data=None, config=None):
        conf = config or os.path.join(self.home, ".config")
        if data is not None:
            os.makedirs(os.path.join(conf, "my-herdr"), exist_ok=True)
            with open(os.path.join(conf, "my-herdr", "start-folder"), "wb") as f:
                f.write(data)
        env = home_env(self.home)
        if config:
            env["XDG_CONFIG_HOME"] = config
        out = subprocess.run([*SH, "-c", self.script], stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=60)
        return out.stdout.decode("utf-8")

    def test_no_file(self):
        self.assertEqual(self.read(), "")

    def test_first_line_trimmed(self):
        self.assertEqual(self.read(("\n  " + self.work + "  \nother\n").encode()), self.work)

    def test_bom_and_crlf(self):
        self.assertEqual(self.read(b"\xef\xbb\xbf" + self.work.encode() + b"\r\n"), self.work)

    def test_xdg_config_home(self):
        self.assertEqual(self.read((self.work + "\n").encode(), os.path.join(self.home, "xdg")), self.work)

    def test_not_a_folder(self):
        self.assertEqual(self.read((self.work + "-missing\n").encode()), "")


if __name__ == "__main__":
    unittest.main()
