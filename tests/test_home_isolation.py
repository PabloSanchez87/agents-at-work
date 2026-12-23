"""Guard: no test sets HOME by hand; they use tests/_home.py (HOME and USERPROFILE, see there)."""
import os, re, sys, unittest

from _home import home_env

HERE = os.path.dirname(os.path.abspath(__file__))
# "HOME": x, 'HOME': x, HOME=x (a keyword argument), os.environ["HOME"] = x; not XDG_*_HOME or HERDR_APP_HOME.
SETS_HOME = re.compile(r"""["']HOME["']\s*(?::|\]\s*=(?!=))|(?<![A-Za-z0-9_$:])HOME\s*=(?!=)""")


class HomeIsolation(unittest.TestCase):
    def test_no_test_sets_home_by_hand(self):
        found = []
        for name in sorted(os.listdir(HERE)):
            if not name.endswith(".py") or name in ("_home.py", "test_home_isolation.py"):
                continue
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    code = line.split("#", 1)[0]
                    if SETS_HOME.search(code):
                        found.append(f"tests/{name}:{n}: {line.strip()}")
        self.assertEqual(found, [], "set the home folder with tests/_home.py home_env() (USERPROFILE too):\n"
                         + "\n".join(found))

    def test_the_pattern(self):
        for s in ('{"HOME": h}', "{'HOME': h}", "dict(a, HOME=t)", 'os.environ["HOME"] = h', "HOME = 1"):
            self.assertTrue(SETS_HOME.search(s), s)
        for s in ("XDG_CONFIG_HOME=x", "HERDR_APP_HOME=x", '"XDG_CACHE_HOME": x', "$env:HOME = 'x'",
                  'echo "${HERDR_APP_HOME:-default}"', "a temporary HOME, CLAUDE_CONFIG_DIR", 'e["HOME"] == h'):
            self.assertFalse(SETS_HOME.search(s), s)


class HomeEnvOnWindows(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "SystemDrive and the python3 Store alias are native Windows only")
    def test_a_minimal_base_keeps_what_windows_children_need(self):
        # Without SystemDrive a child made a literal tests/%SystemDrive% folder; without
        # MY_HERDR_PYTHON the scripts ran python3, the Microsoft Store alias.
        env = home_env("h", {"PATH": os.environ["PATH"]})
        for k in ("SystemDrive", "SystemRoot"):
            self.assertEqual(env.get(k), os.environ.get(k), k)
        self.assertEqual(env["MY_HERDR_PYTHON"], sys.executable.replace(os.sep, "/"))
        self.assertEqual(home_env("h", {"MY_HERDR_PYTHON": "fake"})["MY_HERDR_PYTHON"], "fake")


if __name__ == "__main__":
    unittest.main()
