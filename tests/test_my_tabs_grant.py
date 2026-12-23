"""The publish grant box (herdr/mods/my-tabs/grant.js) of the bottom bar. Run with node,
stripping the imports; without node, skipped. The state file is fake, under a temporary home: never the real grant."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from _home import home_env
from _platform import SH

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-tabs", "grant.js")
STUB = "const exec = async () => ({}), appWindow = () => ({});\n"


def run_js(body):
    with open(MOD, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(STUB + src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class GrantPill(unittest.TestCase):
    NOW = 1_780_000_000   # epoch seconds

    def until(self, text, now=NOW):
        return run_js(f"res = grantUntil({json.dumps(text)}, {now * 1000});")

    def test_validity_like_active_grant(self):
        n = self.NOW
        self.assertEqual(self.until(json.dumps({"from": n - 60, "until": n + 3600})), n + 3600)
        for bad in (json.dumps({"from": n - 7200, "until": n - 1}),            # expired
                    json.dumps({"from": n + 60, "until": n + 3600}),            # not started
                    json.dumps({"from": n - 60, "until": n + 13 * 3600}),       # longer than 12 h
                    json.dumps({"until": n + 3600}), "[]", "null", "", "not json", '{"from": "x", "until": 1}'):
            self.assertIsNone(self.until(bad), bad)

    def test_box_only_while_active(self):
        n = self.NOW
        self.assertIsNone(run_js("res = grantBox({ grantUntil: null });"))
        self.assertIsNone(run_js(f"res = grantBox({{ grantUntil: {n} }}, {n * 1000});"))   # just expired
        d = run_js("const a = new Date(2026, 11, 5, 22, 0).getTime(); res = grantBox({ grantUntil: a / 1000 + 3600 }, a);")
        self.assertEqual((d["id"], d["kind"]), ("grant", "grant"))
        col = d["columns"][0]
        (only,) = col["rows"]                                           # one row: only the end time ("23:11")
        self.assertRegex(only["txt"], r"^\d\d:\d\d")
        self.assertTrue(only["pct"] is None and only["tone"] == "working")
        self.assertIn("my-grant revoke", col["tooltip"])
        self.assertIn(only["txt"], col["tooltip"])

    def test_box_another_day_uses_two_rows(self):
        col = run_js("const a = new Date(2026, 11, 5, 22, 0).getTime(); "
                     "res = grantBox({ grantUntil: a / 1000 + 3 * 3600 }, a);")["columns"][0]
        self.assertEqual([r["txt"] for r in col["rows"]], ["01:00", "tomorrow"])
        self.assertTrue(all(r["pct"] is None and r["tone"] == "working" for r in col["rows"]))
        self.assertIn("01:00 tomorrow", col["tooltip"])

    def test_end_text_today_and_tomorrow(self):
        r = run_js("const a = new Date(2026, 11, 5, 22, 0).getTime(); "
                   "res = [endText(a / 1000 + 3600, a), endText(a / 1000 + 3 * 3600, a)];")
        self.assertEqual(r, ["23:00", "01:00 tomorrow"])

    def read_script(self):
        with open(MOD, encoding="utf-8") as f:
            src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.mjs")
            with open(p, "w", encoding="utf-8") as f:
                f.write(STUB + src + "\nprocess.stdout.write(READ);\n")
            return subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=True).stdout

    @unittest.skipUnless(shutil.which("sh"), "sh is not installed")
    def test_read_probe(self):
        script = self.read_script()
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            env = home_env(home)   # without XDG_STATE_HOME: the fake home's ~/.local/state
            state = os.path.join(home, ".local", "state", "my-herdr")
            run = lambda: subprocess.run([*SH, "-c", script], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=10)
            self.assertEqual((run().returncode, run().stdout), (0, ""))   # no file: nothing, no failure
            os.makedirs(state)
            text = json.dumps({"from": time.time(), "until": time.time() + 60})
            with open(os.path.join(state, "publish-grant.json"), "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual(run().stdout, text)
            if hasattr(os, "symlink") and sys.platform != "win32":   # a link is not a grant
                os.replace(os.path.join(state, "publish-grant.json"), os.path.join(state, "real.json"))
                os.symlink(os.path.join(state, "real.json"), os.path.join(state, "publish-grant.json"))
                self.assertEqual(run().stdout, "")
            env["XDG_STATE_HOME"] = os.path.join(tmp, "elsewhere")   # XDG_STATE_HOME wins, like grant_file()
            self.assertEqual(run().stdout, "")


if __name__ == "__main__":
    unittest.main()
