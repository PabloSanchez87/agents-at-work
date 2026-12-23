"""herdr/mods/my-agents/by-machine.js: the "by machine" view's grouping."""
import json, os, shutil, unittest
from test_my_watch import run_js
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(REPO, "herdr", "mods", "my-agents")


def by_machine(rows, own="desktop"):
    return run_js("by-machine.js", f"res = byMachine({json.dumps(rows)}, {json.dumps(own)});", folder=FOLDER)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ByMachine(unittest.TestCase):
    def test_groups_and_order(self):
        rows = [
            {"address": "t1", "parent": None, "status": "idle", "name": "conexion", "tab_index": 1},
            {"address": "t2", "parent": None, "status": "working", "name": "spec", "tab_index": 2},
            {"address": "t3", "parent": "t1", "status": "blocked", "name": "reviewer", "tab_index": 1},
            {"address": "t4", "parent": "t3", "status": "idle", "name": "nieto", "tab_index": 1},
            {"address": "laptop/t37", "parent": None, "status": "working", "name": "conexion", "tab_index": 1},
            {"address": "t9", "parent": "t99", "status": "idle", "name": "orphan", "tab_index": 9}]
        res = by_machine(rows)
        self.assertEqual([g["machine"] for g in res], ["desktop", "laptop"])
        self.assertEqual([s["row"]["address"] for s in res[0]["sessions"]], ["t1", "t2", "t9"])
        self.assertEqual(res[0]["sessions"][0]["kids"][0]["row"]["address"], "t3")
        self.assertEqual(res[0]["sessions"][0]["kids"][0]["kids"][0]["row"]["address"], "t4")
        self.assertTrue(res[0]["sessions"][0]["hot"])           # a blocked child lifts its parent
        self.assertFalse(res[0]["sessions"][1]["hot"])

    def test_remote_children_and_machine_order(self):
        # Remote parents come mapped ("laptop/t35") or bare ("t35", as the core reported them): both nest.
        rows = [
            {"address": "vps/t2", "parent": None, "status": "idle", "name": "srv", "tab_index": 5},
            {"address": "laptop/t35", "parent": None, "status": "idle", "name": "conexion", "tab_index": 3},
            {"address": "laptop/t40", "parent": "laptop/t35", "status": "working", "name": "a", "tab_index": 4},
            {"address": "laptop/t41", "parent": "t35", "status": "error", "name": "b", "tab_index": 4}]
        res = by_machine(rows)
        self.assertEqual([g["machine"] for g in res], ["laptop", "vps"])   # no local rows: no own section
        top = res[0]["sessions"]
        self.assertEqual([s["row"]["address"] for s in top], ["laptop/t35"])
        self.assertEqual([k["row"]["address"] for k in top[0]["kids"]], ["laptop/t40", "laptop/t41"])
        self.assertTrue(top[0]["hot"])                           # error counts as blocked

    def test_ties_by_tab_then_address_and_icons(self):
        rows = [{"address": a, "parent": None, "status": "idle", "name": a, "tab_index": i}
                for a, i in (("t5", 2), ("t3", 1), ("t2", 2))]
        ties, empty, icons = run_js("by-machine.js", f"res = [byMachine({json.dumps(rows)}, 'desktop'), byMachine([], 'x'), ICON];",
                                    folder=FOLDER)
        self.assertEqual([s["row"]["address"] for s in ties[0]["sessions"]], ["t3", "t2", "t5"])
        self.assertEqual(empty, [])
        self.assertEqual(icons, {"working": "●", "idle": "○", "done": "○", "blocked": "⚠", "error": "⚠"})


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Rows(unittest.TestCase):
    def test_agents_plus_paneless_children(self):
        agents = [{"address": "t1", "status": "working", "title": "✳ Claude", "pane_name": None},
                  {"address": "laptop/t35", "status": "idle", "title": "x", "pane_name": None}]
        terms = [{"address": "t1", "state": "live", "status": "working", "labels": {"my.name": "spec"}},
                 {"address": "t3", "state": "live", "status": "error", "parent": "t1", "name": "reviewer"},
                 {"address": "t4", "state": "finished", "status": "idle", "parent": "t1"},     # finished: out
                 {"address": "t5", "state": "live", "parent": "t1"},                           # no status (a shell): out
                 {"address": "laptop/t36", "state": "live", "status": "done", "parent": "laptop/t35", "title": "⠋ fix"},
                 {"address": "laptop/t35", "state": "live", "status": "idle"}]
        res = run_js("by-machine.js", f"res = rowsOf({json.dumps(agents)}, {json.dumps(terms)})"
                     ".map(r => [r.address, r.parent, r.status, r.tab_index, r.name, !!r.agent]);", folder=FOLDER)
        self.assertEqual(res, [["t1", None, "working", 0, "spec", True],
                               ["laptop/t35", None, "idle", 1, "x", True],
                               ["t3", "t1", "error", 2, "reviewer", False],
                               ["laptop/t36", "laptop/t35", "done", 3, "fix", False]])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class FoldsAndRail(unittest.TestCase):
    # t1 (pane) → t3 (pane) and t4 (no pane); t2 (pane); laptop/t35 (pane).
    ROWS = [
        {"address": "t1", "parent": None, "status": "idle", "tab_index": 0, "agent": {"address": "t1"}},
        {"address": "t3", "parent": "t1", "status": "idle", "tab_index": 1, "agent": {"address": "t3"}},
        {"address": "t2", "parent": None, "status": "idle", "tab_index": 2, "agent": {"address": "t2"}},
        {"address": "laptop/t35", "parent": None, "status": "idle", "tab_index": 3, "agent": {"address": "laptop/t35"}},
        {"address": "t4", "parent": "t1", "status": "idle", "tab_index": 4, "agent": None}]

    def test_folds_hide_in_the_wide_panel_only(self):
        js = (f"const g = byMachine({json.dumps(self.ROWS)}, 'desktop');\n"
              "const wide = (f) => sectionsOf(g, new Set(f)).map(s => [s.id, s.local, s.items.map(i => [i.n.row.address, i.depth, i.lines.join('')])]);\n"
              "const rail = railOf(g).map(s => [s.id, s.rows.map(r => [r.agent.address, r.number])]);\n"
              "res = [wide([]), wide(['mach-local']), wide(['t1']), orderOf(g), rail];")
        open_, machine_folded, t1_folded, order, rail = run_js("by-machine.js", js, folder=FOLDER)
        self.assertEqual(open_, [["mach-local", True, [["t1", 0, ""], ["t3", 1, "├"], ["t4", 1, "└"], ["t2", 0, ""]]],
                                 ["mach-laptop", False, [["laptop/t35", 0, ""]]]])
        self.assertEqual(machine_folded[0][2], [])
        self.assertEqual([i[0] for i in t1_folded[0][2]], ["t1", "t2"])
        # agent.select follows orderOf; the rail ignores folds and numbers the pane rows in that order.
        self.assertEqual(order, ["t1", "t3", "t4", "t2", "laptop/t35"])
        self.assertEqual(rail, [["mach-local", [["t1", 1], ["t3", 2], ["t2", 3]]], ["mach-laptop", [["laptop/t35", 4]]]])

    def test_rail_leaves_out_a_machine_without_panes_here(self):
        rows = [{"address": "t1", "parent": None, "status": "idle", "tab_index": 0, "agent": {"address": "t1"}},
                {"address": "vps/t2", "parent": None, "status": "working", "tab_index": 1, "agent": None}]
        res = run_js("by-machine.js", f"res = railOf(byMachine({json.dumps(rows)}, 'desktop')).map(s => s.id);", folder=FOLDER)
        self.assertEqual(res, ["mach-local"])
