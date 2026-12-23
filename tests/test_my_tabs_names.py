"""resolveName (herdr/mods/my-tabs/names.js) and its twins against tests/fixtures/session-names.json."""
import json, os, shutil, unittest
from test_my_watch import MODS, run_js

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VECTORS = os.path.join(REPO, "tests", "fixtures", "session-names.json")


def vectors():
    with open(VECTORS, encoding="utf-8") as f:
        return json.load(f)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Names(unittest.TestCase):
    def test_names_js(self):
        v = vectors()
        res = run_js("names.js", f"res = {json.dumps([x['t'] for x in v])}.map(resolveName);")
        self.assertEqual(res, [x["name"] for x in v])

    def test_my_watch_twin(self):
        v = vectors()
        res = run_js("main.js", f"res = {json.dumps([x['t'] for x in v])}.map(t => nameOf(t, null));",
                     folder=os.path.join(REPO, "herdr", "mods", "my-watch"))
        self.assertEqual(res, [x["name"] for x in v])

    def test_my_agents_twin(self):
        v = vectors()
        res = run_js("by-machine.js", f"res = {json.dumps([x['t'] for x in v])}.map(resolveName);",
                     folder=os.path.join(REPO, "herdr", "mods", "my-agents"))
        self.assertEqual(res, [x["name"] for x in v])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Owner(unittest.TestCase):
    """ownerUpdates (herdr/mods/my-tabs/name-watch.js): a tab name the user set goes to its lead agent's my.name."""
    def updates(self, spaces, panes, terms):
        # name-watch.js imports LABEL, OWNER and userName from names.js; run_js strips imports, so they are given here.
        with open(os.path.join(MODS, "names.js"), encoding="utf-8") as f:
            shared = "".join(l for l in f if l.startswith(("export const NAME_MAX", "export const userName"))).replace("export ", "")
        return run_js("name-watch.js", 'const LABEL = "my.name", OWNER = "my.name-owner";\n' + shared +
                      f"res = ownerUpdates({json.dumps(spaces)}, {json.dumps(panes)}, {json.dumps(terms)});")

    LEAD = [{"tab": "tb1", "terminal": "t1", "program": {"agent": "claude-code"}},
            {"tab": "tb1", "terminal": "t9", "program": {"name": "zsh"}}]

    def test_user_rename_goes_to_lead_agent_only(self):
        spaces = [{"machine": None, "tabs": [{"id": "tb1", "name": "  Conexión BD ", "named": True}]}]
        terms = [{"address": "t1", "labels": {"my.name": "spec"}}, {"address": "t9", "labels": {}}]
        self.assertEqual(self.updates(spaces, self.LEAD, terms),
                         [{"terminal": "t1", "labels": {"my.name": "Conexión BD", "my.name-owner": "user"}}])

    def test_nothing_when_synced_remote_or_unnamed(self):
        synced = [{"address": "t1", "labels": {"my.name": "x", "my.name-owner": "user"}}]
        self.assertEqual(self.updates([{"machine": None, "tabs": [{"id": "tb1", "name": "x", "named": True}]}], self.LEAD, synced), [])
        self.assertEqual(self.updates([{"machine": "laptop", "tabs": [{"id": "tb1", "name": "y", "named": True}]}], self.LEAD, synced), [])
        self.assertEqual(self.updates([{"machine": None, "tabs": [{"id": "tb1", "name": "1", "named": False}]}], self.LEAD,
                                      [{"address": "t1", "labels": {"my.name": "z"}}]), [])

    def test_cleared_name_drops_the_user_name(self):
        # The user cleared the tab's name: the session goes back to its default name (hc's, its title),
        # not to the name the user just removed.
        terms = [{"address": "t1", "labels": {"my.name": "x", "my.name-owner": "user"}}]
        self.assertEqual(self.updates([{"machine": None, "tabs": [{"id": "tb1", "name": "1", "named": False}]}], self.LEAD, terms),
                         [{"terminal": "t1", "labels": {"my.name": "", "my.name-owner": ""}}])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Retry(unittest.TestCase):
    """name-watch.js pick/settled: a write that fails or does not stick is warned once and dropped."""
    U = {"terminal": "t1", "labels": {"my.name": "Conexión", "my.name-owner": "user"}}

    def steps(self, js):
        return run_js("name-watch.js", 'const LABEL = "my.name", OWNER = "my.name-owner";\n'
                      f"const U = {json.dumps(self.U)}; const st = newSync(); const out = [];\n"
                      "const p = (us, now) => { const r = pick(st, us, now); out.push([r.send.length, r.warn.map(w => w.why)]); return r; };\n"
                      + js + "\nres = out;")

    def test_failure_warns_once_and_stops(self):
        res = self.steps("const r = p([U], 0); p([U], 500);\n"             # in flight: not sent again
                         "out.push(settled(st, r.send[0].key, false, 600));\n"
                         "p([U], 1000); p([U], 9000);")
        self.assertEqual(res, [[1, []], [0, []], "hc label failed", [0, []], [0, []]])

    def test_write_that_does_not_stick(self):
        res = self.steps("const r = p([U], 0); out.push(settled(st, r.send[0].key, true, 100));\n"
                         "p([U], 1100);\n"                                   # the label may lag: grace
                         "p([U], 6000); p([U], 9000);")                     # still there after GRACE_MS: warned once
        self.assertEqual(res, [[1, []], None, [0, []], [0, ["the label did not change"]], [0, []]])

    def test_converged_then_changed_again(self):
        res = self.steps("const r = p([U], 0); settled(st, r.send[0].key, true, 100);\n"
                         "p([], 1100);\n"                                    # it stuck: nothing to do
                         "p([U], 20000);")                                   # the user typed it again later: sent
        self.assertEqual(res, [[1, []], [0, []], [1, []]])
