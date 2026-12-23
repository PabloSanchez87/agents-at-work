"""One-time migration of the old "archivos.*" shared keys to "my-files.*" (herdr/mods/my-files/memory.js,
migrateSharedKeys). Runs memory.js with node, with shared/setShared/localStorage stubbed; skipped without node."""
import json, os, re, shutil, subprocess, tempfile, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-files", "memory.js")
STUB = """const store = globalThis.__store, ls = globalThis.__ls;
const shared = (k) => (k in store ? store[k] : null);
const setShared = (k, v) => { store[k] = v; };
"""


def run(store, body, local_storage=True):
    """Loads memory.js with `store` as the shared values, runs `body` and returns { store, ls, res }."""
    with open(MOD, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    ls = ("const __m = new Map(); globalThis.localStorage = { getItem: (k) => __m.get(k) ?? null,"
          " setItem: (k, v) => { __m.set(k, String(v)); } }; globalThis.__ls = __m;\n") if local_storage else \
         ("globalThis.localStorage = { getItem() { throw new Error('no storage'); }, setItem() { throw new Error('no storage'); } };"
          " globalThis.__ls = new Map(); console.warn = () => {};\n")
    head = f"globalThis.__store = {json.dumps(store)};\n" + ls
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(head + STUB + src + "\nlet res = null;\n" + body +
                    "\nconsole.log(JSON.stringify({ store, ls: Object.fromEntries(globalThis.__ls), res }));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


FAMILIES = {
    "memory": {"entries": {"/a": {"file": "x", "expanded": []}}},
    "tree.popup": True, "tree.side": False, "tree.panel": True,
    "zoom.popup": 1.25, "zoom.panel": 0.9, "zoom.side.tabs": {"t1": 1.5},
    "sidebar.popup": "commits", "sidebar.side": "changes", "sidebar.panel": "commits",
    "sidebar-width.popup.files": 200, "sidebar-width.side.commits": 300,
    "sidebar-width.panel.changes": 250, "sidebar-width.side.narrow": 180,
    "commits.scope": "head", "commits.remotes": False,
}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class MigrateSharedKeys(unittest.TestCase):
    def test_copies_every_family_and_keeps_old_keys(self):
        old = {"archivos." + k: v for k, v in FAMILIES.items()}
        r = run(old, "migrateSharedKeys();")
        for k, v in FAMILIES.items():
            self.assertEqual(r["store"].get("my-files." + k), v, k)
            self.assertEqual(r["store"]["archivos." + k], v, "old key cleared: " + k)
        self.assertIn("shared-keys-migrated", r["ls"])

    def test_false_and_zero_are_copied(self):
        r = run({"archivos.commits.remotes": False, "archivos.tree.side": False, "archivos.sidebar-width.side.files": 0},
                "migrateSharedKeys();")
        self.assertIs(r["store"]["my-files.commits.remotes"], False)
        self.assertIs(r["store"]["my-files.tree.side"], False)
        self.assertEqual(r["store"]["my-files.sidebar-width.side.files"], 0)

    def test_existing_new_key_wins(self):
        r = run({"archivos.zoom.popup": 1.25, "my-files.zoom.popup": 2}, "migrateSharedKeys();")
        self.assertEqual(r["store"]["my-files.zoom.popup"], 2)
        self.assertEqual(r["store"]["archivos.zoom.popup"], 1.25)

    def test_unknown_and_unmigrated_keys_untouched(self):
        r = run({"archivos.open": {"path": "/x", "t": 1}, "archivos.zoom.weird": 3}, "migrateSharedKeys();")
        self.assertNotIn("my-files.open", r["store"])
        self.assertNotIn("my-files.zoom.weird", r["store"])

    def test_second_pass_does_nothing(self):
        # A reset to the default stores null: the old value must not come back on the next start.
        r = run({"archivos.zoom.popup": 1.25},
                "migrateSharedKeys(); setShared('my-files.zoom.popup', null); migrateSharedKeys();"
                " res = shared('my-files.zoom.popup');")
        self.assertIsNone(r["res"])

    def test_memory_reads_the_migrated_key(self):
        r = run({"archivos.memory": FAMILIES["memory"]}, "migrateSharedKeys(); res = recall('/a');")
        self.assertEqual(r["res"], {"file": "x", "expanded": []})

    def test_without_local_storage_migrates_unmarked(self):
        r = run({"archivos.zoom.popup": 1.25, "my-files.tree.side": True, "archivos.tree.side": False},
                "migrateSharedKeys();", local_storage=False)
        self.assertEqual(r["store"]["my-files.zoom.popup"], 1.25)
        self.assertIs(r["store"]["my-files.tree.side"], True)


if __name__ == "__main__":
    unittest.main()
