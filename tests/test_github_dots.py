"""Silent GitHub dots (herdr/mods/my-tabs/github.js: latestOf, dotOf, seenMark, buttonDot, prune, slugOf,
readSeen), the panel's copies of dotOf and readSeen (mods/github/main.js) and the panel's URL filter
(mods/github/ui.js: openableUrl). Run with node,
stripping the imports; without node, skipped."""
import datetime as dt, json, os, re, shutil, subprocess, tempfile, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-tabs", "github.js")
PANEL = os.path.join(REPO, "herdr", "mods", "github", "main.js")
UI = os.path.join(REPO, "herdr", "mods", "github", "ui.js")
STUB = "const exec = 0, focused = 0, panes = 0, spaces = 0, shared = () => null, setShared = 0, appWindow = 0;\n"
# shared/setShared over an in-memory store, to check the key migration.
STORE_STUB = ("const exec = 0, focused = 0, panes = 0, spaces = 0, appWindow = 0;\n"
              "const store = {}; const shared = (k) => store[k] ?? null; const setShared = (k, v) => { store[k] = v; };\n")


def run_js(path, body, stub=STUB):
    with open(path, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(stub + src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


functions = lambda body: run_js(MOD, body)
T = lambda h: f"2026-12-04T{h}:00:00Z"
MS = lambda h: int(dt.datetime(2026, 12, 4, int(h), tzinfo=dt.timezone.utc).timestamp() * 1000)
run = lambda wf, h, c, st="completed": {"workflowName": wf, "status": st, "conclusion": c, "updatedAt": T(h)}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Dots(unittest.TestCase):
    def test_latest(self):
        r = functions(f"res = latestOf({json.dumps([{'updatedAt': T('08')}, {'updatedAt': T('10')}])}, [], "
                      f"{json.dumps([run('CI', '11', '', 'in_progress'), run('CI', '09', 'failure'), run('CI', '07', 'success')])});")
        self.assertEqual((r["issues"], r["prs"], r["actions"], r["failed"]), (MS("10"), None, MS("09"), True))

    def test_p2_2_counts_when_it_finished(self):
        # created at 08, finished (failed) at 10; the tab was looked at at 09: red
        r = functions(f"const u = latestOf([], [], {json.dumps([run('CI', '10', 'failure')])}); res = dotOf(u, {{actions: {MS('09')}}}, 'actions');")
        self.assertEqual(r, "red")

    def test_p3_3_several_workflows(self):
        # CI fails at 10 and lint passes at 11: still red, with the failure's time
        r = functions(f"res = latestOf(null, null, {json.dumps([run('CI', '10', 'failure'), run('lint', '11', 'success')])});")
        self.assertEqual((r["failed"], r["actions"]), (True, MS("10")))
        r = functions(f"res = latestOf(null, null, {json.dumps([run('CI', '09', 'failure'), run('CI', '10', 'success')])});")
        self.assertEqual((r["failed"], r["actions"]), (False, MS("10")))                 # CI got fixed

    def test_p3_5_a_failed_call_keeps_the_previous(self):
        previous = {"issues": 5, "prs": 6, "actions": 7, "failed": True}
        r = functions(f"res = latestOf(null, [{{updatedAt: '{T('10')}'}}], null, {json.dumps(previous)});")
        self.assertEqual((r["issues"], r["prs"], r["actions"], r["failed"]), (5, MS("10"), 7, True))

    def test_dots(self):
        cases = [
            ({"issues": 200, "prs": 50, "actions": 300, "failed": True}, {"issues": 100, "prs": 100, "actions": 250},
             {"issues": "new", "prs": None, "actions": "red"}),
            ({"issues": 200, "prs": 50, "actions": 300, "failed": False}, {"issues": 300, "prs": 100, "actions": 250},
             {"issues": None, "prs": None, "actions": None}),
            ({"issues": 200}, None, {"issues": None, "prs": None, "actions": None}),
        ]
        for u, v, expected in cases:
            r = functions(f"res = Object.fromEntries(['issues', 'prs', 'actions'].map((t) => [t, dotOf({json.dumps(u)}, {json.dumps(v)}, t)]));")
            self.assertEqual(r, expected, (u, v))

    def test_p2_4_mark_with_clock_behind(self):
        # what is there is ahead of the local clock: the mark covers it and a single write clears the dot
        u = {"issues": 5000, "prs": None, "actions": 7000, "failed": True}
        r = functions(f"const v = seenMark({json.dumps(u)}, 1000); res = [v, dotOf({json.dumps(u)}, v, 'issues'), dotOf({json.dumps(u)}, v, 'actions')];")
        self.assertEqual(r, [{"issues": 5000, "prs": 1000, "actions": 7000}, None, None])

    def test_button_dot(self):
        u = {"r": {"issues": 9, "prs": 1, "actions": 9, "failed": True}}
        v = {"r": {"issues": 1, "prs": 1, "actions": 1}}
        self.assertEqual(functions(f"res = [buttonDot('r', {json.dumps(u)}, {json.dumps(v)}), buttonDot(null, {{}}, {{}}),"
                                   f" buttonDot('r', {{r: {{issues: 9, failed: false}}}}, {json.dumps(v)})];"), ["red", None, "new"])

    def test_p3_8_prune(self):
        r = functions("res = prune({a: {at: 1}, b: {at: 999 * 864e5}}, {a: {}, b: {}}, 1000 * 864e5);")
        self.assertEqual((sorted(r["latest"]), sorted(r["seen"])), (["b"], ["b"]))
        self.assertIsNone(functions("res = prune({b: {at: 999}}, {}, 1000);"))

    def test_slug(self):
        r = functions("res = ['git@github.com:a/b.git', 'https://github.com/a/b', 'ssh://git@github.com/a/b.git', 'https://github.com/a/b/',"
                      " 'https://github.com/a/b.js', 'https://gitlab.com/a/b'].map(slugOf);")
        self.assertEqual(r, ["a/b", "a/b", "a/b", "a/b", "a/b.js", None])

    def test_the_panel_copies_are_equal(self):
        with open(MOD, encoding="utf-8") as a, open(PANEL, encoding="utf-8") as b:
            mod, panel = a.read(), b.read()
        for name in ("dotOf", "readSeen"):
            body = lambda src: re.search(rf"export function {name}\(.*?\n}}\n", src, re.S).group(0)
            self.assertEqual(body(mod), body(panel), name)
        # the constants the copies depend on
        const = lambda src, k: re.search(rf"\b{k} = (\"[^\"]+\")", src).group(1)
        for k in ("LATEST", "SEEN", "OLD_SEEN"):
            self.assertEqual(const(mod, k), const(panel, k), k)

    def test_the_panel_copy_migrates_the_same(self):
        old = {"a/b": {"issues": 1}}
        with open(PANEL, encoding="utf-8") as f:
            src = f.read()
        fn = re.search(r"export const LATEST.*?\nexport function readSeen\(.*?\n}\n", src, re.S).group(0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.mjs")
            with open(p, "w", encoding="utf-8") as f:
                f.write(STORE_STUB + fn + f"store['github.vistos'] = {json.dumps(old)}; const r = readSeen();"
                        " console.log(JSON.stringify([r, store['my-github.seen'], store['github.vistos']]));\n")
            out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [old, old, old])

    def test_seen_key_migration_copies_and_keeps_the_old_key(self):
        old = {"a/b": {"issues": 1, "prs": 2, "actions": 3}}
        r = run_js(MOD, f"store['github.vistos'] = {json.dumps(old)}; const first = readSeen();"
                        " store['github.vistos'] = {changed: true}; const second = readSeen();"
                        " res = [first, second, store['my-github.seen'], store['github.vistos']];", STORE_STUB)
        self.assertEqual(r, [old, old, old, {"changed": True}])   # copied once, the new key wins, the old one stays
        self.assertIsNone(run_js(MOD, "res = readSeen(); if ('my-github.seen' in store) res = 'written';", STORE_STUB))

    def test_openable_url(self):
        stub = "const exec = 0, div = 0, svg = 0, v_flex = 0, h_flex = 0, theme = 0;\n"
        cases = {"https://github.com/a/b/issues/1": "https://github.com/a/b/issues/1", "http://x.org/?a=1&b=2": "http://x.org/?a=1&b=2",
                 "file:///etc/passwd": None, "javascript:alert(1)": None, "/home/u/data/x.png": None,
                 "https://x.org/a b": None, 'https://x.org/"q': None, "https://x.org/\nrm": None, "https://x.org/a|b": None}
        for url, expected in cases.items():
            self.assertEqual(run_js(UI, f"res = openableUrl({json.dumps(url)});", stub), expected, url)
        self.assertIsNone(run_js(UI, "res = openableUrl(null);", stub))


if __name__ == "__main__":
    unittest.main()
