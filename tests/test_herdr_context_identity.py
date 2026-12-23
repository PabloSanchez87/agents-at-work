"""The identity line of the start-up context (claude/hooks/herdr_context.py identity_line)."""
import os, sys, unittest
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import herdr_context  # noqa: E402

TAIL = " Name sessions to the user by their label (`my-name --show <t>`), never a bare address."


class Identity(unittest.TestCase):
    def test_named(self):
        me = {"address": "t8f", "labels": {"my.name": "conexion"}}
        self.assertEqual(herdr_context.identity_line(me, None, "desktop"), "You are `desktop · conexion` (t8f)." + TAIL)

    def test_unnamed_main(self):
        line = herdr_context.identity_line({"address": "t8f", "title": "✳ x", "labels": {}}, None, "desktop")
        self.assertTrue(line.startswith("You are `desktop · x` (t8f)."), line)
        self.assertIn("No name of your own yet", line)
        self.assertIn("my-name <name>", line)

    def test_child(self):
        me = {"address": "t9", "name": "reviewer", "parent": "t8f", "labels": {}}
        parent = {"address": "t8f", "labels": {"my.name": "conexion"}}
        self.assertTrue(herdr_context.identity_line(me, parent, "desktop").startswith("You are `desktop · reviewer ← conexion` (t9)."))

    def test_child_of_a_finished_parent(self):
        me = {"address": "t9", "name": "reviewer", "parent": "t8f", "labels": {}}
        self.assertTrue(herdr_context.identity_line(me, None, "desktop").startswith("You are `desktop · reviewer ← (t8f)` (t9)."))


if __name__ == "__main__":
    unittest.main()
