"""Tests of scripts/agent_slots.py: the slots in use against the cap of 4 agents per coordinator.
In-process: main() gets hc's and gh's output as text, as issue.sh and spawn-child.sh pass it.
"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import agent_slots  # noqa: E402


def term(name, state="live", cwd="/w", agent="claude-code"):
    # The shape of the real hc ls --json: no labels; status is a word; "agent" is the program, agent or not.
    t = {"address": "t" + name, "agent": agent, "cwd": cwd, "name": name, "parent": "t1", "state": state,
         "where": name + " / 1"}
    if agent is None:
        del t["agent"]
    return t


class TestSlots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="slots-")
        self.addCleanup(rmtree, self.tmp)
        self.agents = os.path.join(self.tmp, "agents")
        os.makedirs(os.path.join(self.agents, "reviewer"))
        old = agent_slots.AGENTS
        agent_slots.AGENTS = self.agents
        self.addCleanup(setattr, agent_slots, "AGENTS", old)

    def slots(self, terms, prs):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = agent_slots.main([prs], stdin=json.dumps({"terminals": terms}))
        self.assertEqual(rc, 0)
        return out.getvalue().split(), err.getvalue()

    def test_live_children_and_open_prs_one_slot_per_issue(self):
        terms = [term("issue-5"), term("impl-a"),
                 term("codex-a", agent="C:\\tools\\codex.exe"),                     # any agent holds one
                 term("dev-server", agent="python3"), term("tests", agent="bash.exe"),  # not agents: no slot
                 term("try-x", agent=None),
                 term("old", state="finished"),                                    # finished: frees its slot
                 term("reviewer", cwd=os.path.join(self.agents, "reviewer"))]      # --ref / Codex reviewer: exempt
        prs = json.dumps([{"headRefName": "issue-5-fix"}, {"headRefName": "issue-50-other"},
                          {"headRefName": "issue-9-done"}, {"headRefName": "feature"}])
        (used, kids, nprs), err = self.slots(terms, prs)
        self.assertEqual((used, kids, nprs), ("6", "3", "3"))   # issue-5 and its PR hold one slot
        self.assertEqual(err, "")

    def test_not_on_github_and_gh_failed_count_no_prs(self):
        self.assertEqual(self.slots([term("a")], "")[0], ["1", "1", "0"])
        got, err = self.slots([term("a")], "FAILED")
        self.assertEqual(got, ["1", "1", "0"])
        self.assertIn("could not list the open PRs", err)

    def test_hc_without_answer_counts_no_children(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(agent_slots.main(["[]"], stdin=""), 0)
        self.assertEqual(out.getvalue().split(), ["0", "0", "0"])


if __name__ == "__main__":
    unittest.main()
