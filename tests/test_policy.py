"""Guard for the test policy (tests/README.md): every subprocess a test starts has a time limit, so a stuck
child fails its test instead of hanging the run."""
import ast, os, re, shutil, subprocess, sys, tempfile, unittest
import _home

HERE = os.path.dirname(os.path.abspath(__file__))
# subprocess functions that take timeout= (Popen does not: see popen_without_wait).
TIMED = {"run", "call", "check_call", "check_output"}


def _test_files():
    for name in sorted(os.listdir(HERE)):
        if name.endswith(".py"):
            path = os.path.join(HERE, name)
            with open(path, encoding="utf-8") as f:
                yield name, ast.parse(f.read(), path)


def _is_subprocess(call, names):
    f = call.func
    return isinstance(f, ast.Attribute) and f.attr in names and isinstance(f.value, ast.Name) and f.value.id == "subprocess"


def _has_timeout(call):
    return any(k.arg == "timeout" or k.arg is None for k in call.keywords)  # k.arg None: **kwargs, checked by the caller


def calls_without_timeout(tree, name):
    """subprocess.run/call/check_call/check_output without timeout=, as 'tests/<name>:<line>'."""
    return [f"tests/{name}:{n.lineno}" for n in ast.walk(tree)
            if isinstance(n, ast.Call) and _is_subprocess(n, TIMED) and not _has_timeout(n)]


def popen_without_wait(tree, name):
    """subprocess.Popen in a function that never waits with a limit (communicate/wait(timeout=...))."""
    found = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        popens = [c for c in calls if _is_subprocess(c, {"Popen"})]
        waits = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr in ("communicate", "wait")
                 and _has_timeout(c)]
        if popens and not waits:
            found += [f"tests/{name}:{c.lineno}" for c in popens]
    return sorted(set(found))


class Policy(unittest.TestCase):
    def test_nothing_agents_read_forces_a_language(self):
        # The language is the person's choice, in their own global file.
        found = []
        for top in ("claude", "scripts"):
            for folder, _, files in os.walk(os.path.join(os.path.dirname(HERE), top)):
                for name in files:
                    path = os.path.join(folder, name)
                    if not name.endswith((".md", ".py", ".sh", ".ps1", ".json")) or name in ("migrate-english.py", "public_tree.py"):
                        continue
                    with open(path, encoding="utf-8") as f:
                        found += [f"{path}:{n}" for n, line in enumerate(f, 1)
                                  if re.search(r"\b(?:reply|answers?|respond|note)\b.{0,25}\bin Spanish\b|\(in Spanish", line, re.I)]
        self.assertEqual(found, [])

    def test_importing_a_program_writes_nothing(self):
        # A test that imported scripts/claude-settings.py rewrote the person's settings: what a program does
        # belongs in main(). Each one is imported in a home of its own, which must stay empty.
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        root = os.path.dirname(HERE)
        files = [os.path.join(root, *folder, n) for folder in (("scripts",), ("claude", "hooks"), ("claude",))
                 for n in sorted(os.listdir(os.path.join(root, *folder))) if n.endswith(".py")]
        code = ("import importlib.util, os, sys\nsys.dont_write_bytecode = True\nfor p in sys.argv[2:]:\n"
                "    sys.path[:0] = [os.path.dirname(p)]\n"
                "    s = importlib.util.spec_from_file_location('imported', p)\n"
                "    try:\n        s.loader.exec_module(importlib.util.module_from_spec(s))\n"
                "    except (ImportError, AttributeError) as e:\n        print('not here:', p, e)   # another platform's\n"
                "    if os.listdir(sys.argv[1]):\n        sys.exit(p + ' wrote ' + str(os.listdir(sys.argv[1])))\n")
        env = _home.home_env(home)
        env["CLAUDE_CONFIG_DIR"] = os.path.join(home, "profile")
        r = subprocess.run([sys.executable, "-I", "-c", code, home, *files], env=env, cwd=home, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertLessEqual(r.stdout.count("not here:"), 1, r.stdout)      # web_windows.py on Linux

    def test_every_subprocess_has_a_timeout(self):
        found = [x for name, tree in _test_files() for x in calls_without_timeout(tree, name)]
        self.assertEqual(found, [], "give every subprocess call in tests a timeout= (tests/README.md):\n" + "\n".join(found))

    def test_every_popen_is_waited_with_a_timeout(self):
        found = [x for name, tree in _test_files() for x in popen_without_wait(tree, name)]
        self.assertEqual(found, [], "wait for each Popen with communicate(timeout=...) or wait(timeout=...) in the same "
                         "function (tests/README.md):\n" + "\n".join(found))

    def test_the_checks(self):
        bad = ast.parse("import subprocess\nsubprocess.run(['x'])\nsubprocess.check_output(['x'], text=True)\n"
                        "def f():\n    p = subprocess.Popen(['x'])\n    p.wait()\n")
        self.assertEqual(calls_without_timeout(bad, "t.py"), ["tests/t.py:2", "tests/t.py:3"])
        self.assertEqual(popen_without_wait(bad, "t.py"), ["tests/t.py:5"])
        good = ast.parse("import subprocess\nsubprocess.run(['x'], timeout=5)\ns = 'subprocess.run([1])'\n"
                         "def f():\n    p = subprocess.Popen(['x'])\n    p.communicate(timeout=5)\n")
        self.assertEqual(calls_without_timeout(good, "t.py"), [])
        self.assertEqual(popen_without_wait(good, "t.py"), [])


if __name__ == "__main__":
    unittest.main()
