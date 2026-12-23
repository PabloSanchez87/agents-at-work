"""The my-commands picker (herdr/mods/my-commands): its list is every command the installers put on the
PATH, and its pure logic (commands.js) passes its node test."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from _home import home_env
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import modules  # noqa: E402
MOD = os.path.join(REPO, "herdr", "mods", "my-commands")


def read(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def installed(windows):
    """The commands the installers put on the PATH (scripts/modules.tsv), with every module on."""
    return {r.name for r in modules.here(modules.load(), windows) if r.kind == "command"}


class List(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commands = json.loads(read(os.path.join(MOD, "commands.json")))["commands"]
        cls.names = [c["name"] for c in cls.commands]

    def test_every_command_installed_is_listed_and_only_those(self):
        self.assertEqual(len(self.names), len(set(self.names)), "a command listed twice")
        self.assertEqual(set(self.names), installed(windows=False))
        self.assertEqual({c["name"] for c in self.commands if not c.get("posix_only")}, installed(windows=True))

    def test_the_installers_read_the_manifest(self):
        for name, how in (("install.py", r"modules\.here\(chosen\.rows"), ("link.sh", r"scripts/install\.py"), ("link.ps1", r"scripts\\install\.py")):
            text = read(os.path.join(REPO, "scripts", name))
            self.assertRegex(text, how, name)
            self.assertNotIn("spawn-child.sh", text, name)      # no list of its own

    def test_module_as_in_the_manifest(self):
        with open(os.path.join(REPO, "scripts", "modules.tsv"), encoding="utf-8") as f:
            rows = [line.rstrip("\r\n").split("\t") for line in f if not line.startswith("#")]
        want = {r[2]: r[0] for r in rows if r[1:2] == ["command"]}
        self.assertEqual({c["name"]: c.get("module") for c in self.commands}, want)

    def test_entries(self):
        for c in self.commands:
            self.assertTrue(c.get("about", "").strip(), c["name"])
            self.assertTrue(c.get("forms"), c["name"])
            for f in c["forms"]:
                self.assertTrue(f.get("about", "").strip(), f)
                # Every form runs that command, and nothing else can follow on the same line.
                self.assertTrue(f["cmd"] == c["name"] or f["cmd"].startswith(c["name"] + " "), f)
                self.assertNotRegex(f["cmd"], r"[;&|\x60$<>\n\r]", f)

    def test_shell_only(self):
        # Forms that need a terminal of their own (a TTY, an interactive program): never pasted into an agent.
        marked = {f["cmd"] for c in self.commands for f in c["forms"] if f.get("shell_only")}
        self.assertEqual(marked, {"fric --review", "fric --push", "my-claude {second}", "my-claude {main}", "my-update", "my-update --back"})
        self.assertNotIn("my-unlink", [f["cmd"] for c in self.commands for f in c["forms"]])

    def test_user_only(self):
        # The commands only the user runs (the publish gate denies them to agents) carry the "you only" mark.
        marked = {c["name"] for c in self.commands if c.get("user_only")}
        self.assertEqual(marked, {"my-grant", "my-orchestrator"})


class Wiring(unittest.TestCase):
    def test_key_palette_and_button(self):
        keys = json.loads(read(os.path.join(REPO, "herdr", "config", "keys.json")))
        self.assertEqual(keys["layout:my"].get("ctrl-shift-h"), "mod.open:my-commands")
        for name, section in keys.items():
            self.assertIsInstance(section, dict, f"keys.json: {name} is not an object")
            self.assertEqual([k for k, v in section.items() if k == "ctrl-shift-h" and v != "mod.open:my-commands"], [])
        palette = json.loads(read(os.path.join(REPO, "herdr", "mods", "my-tabs", "mod.json")))["palette"]
        self.assertIn({"title": "Commands…", "command": "mod.open", "args": {"name": "my-commands"}},
                      [{k: p[k] for k in ("title", "command", "args") if k in p} for p in palette])
        self.assertIn('run("mod.open", { name: "my-commands" })', read(os.path.join(REPO, "herdr", "mods", "my-spaces", "sound.js")))

    def test_paste_handed_to_my_tabs(self):
        # The dialog's own timers die with it: my-tabs (always in the layout) pastes and restores the clipboard.
        main = read(os.path.join(MOD, "main.js"))
        self.assertIn('setShared("my-commands.paste"', main)
        self.assertIn('run("my-tabs.paste-command")', main)
        self.assertNotIn("terminal.paste", main)
        self.assertIn('c === "paste-command"', read(os.path.join(REPO, "herdr", "mods", "my-tabs", "main.js")))
        self.assertIn('PICKED = "my-commands.paste"', read(os.path.join(REPO, "herdr", "mods", "my-tabs", "bang.js")))

    def test_footer_slots_fit_two_buttons(self):
        # sound.js: two 26 px buttons; side by side 26 + 2 + 26 + 8 (right padding) wide, stacked 26 + 4 + 26 tall.
        def find(node, id_):
            if node.get("id") == id_:
                return node
            for child in node.get("children") or []:
                found = find(child, id_)
                if found:
                    return found
        layout = json.loads(read(os.path.join(REPO, "herdr", "layouts", "my.json")))
        root = layout.get("root", layout)
        side, rail = find(root, "sidebar-sound"), find(root, "sidebar-sound-rail")
        self.assertGreaterEqual(side["size"]["px"], 26 + 2 + 26 + 8)
        self.assertGreaterEqual(rail["size"]["px"], 26 + 4 + 26)
        # Stacking follows the block's measured width: only the rail stacks, with margin on both sides (a SIDE block
        # a few px narrower from rounding or display scale stacked into the 46 px row on Windows).
        m = re.search(r"STACK_BELOW = (\d+)", read(os.path.join(REPO, "herdr", "mods", "my-spaces", "sound.js")))
        self.assertIsNotNone(m)
        stack_below, rail_width = int(m.group(1)), find(root, "sidebar")["min"]
        self.assertGreater(stack_below, rail_width + 4)
        self.assertLessEqual(stack_below, side["size"]["px"] * 0.85)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Logic(unittest.TestCase):
    def test_commands_js(self):
        home = tempfile.mkdtemp()
        self.addCleanup(rmtree, home)
        env = home_env(home)
        env.pop("NODE_OPTIONS", None)   # could preload a local module
        out = subprocess.run(["node", os.path.join(MOD, "commands.test.mjs")], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", env=env, cwd=home, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("commands: ok", out.stdout)


if __name__ == "__main__":
    unittest.main()
