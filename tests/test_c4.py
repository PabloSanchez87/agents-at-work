"""The grandchildren summary of the start-up hook."""
import importlib.util, os, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("herdr_context", os.path.join(REPO, "claude", "hooks", "herdr_context.py"))
ctx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctx)


def t(addr, parent, name=None, state="live"):
    return {"address": addr, "parent": parent, "name": name, "state": state}


class Grandchildren(unittest.TestCase):
    def test_no_grandchildren(self):
        ls = [t("h1", "t1")]
        self.assertEqual(ctx.grandchildren_summary(ls, "t1", ls), "")

    def test_count_and_whose(self):
        h = [t("h1", "t1", "one"), t("h2", "t1")]
        ls = h + [t("n1", "h1"), t("n2", "h1"), t("n3", "h2"), t("n4", "h2", state="dead")]
        self.assertEqual(ctx.grandchildren_summary(ls, "t1", h), "3 live grandchildren (2 of one, 1 of h2)")

    def test_singular(self):
        h = [t("h1", "t1")]
        self.assertEqual(ctx.grandchildren_summary(h + [t("n1", "h1")], "t1", h), "1 live grandchild (1 of h1)")


class Feedback(unittest.TestCase):
    def test_old_agentes_csv_deleted(self):
        self.assertFalse(os.path.exists(os.path.join(REPO, "feedback", "personal", "agentes.csv")))


if __name__ == "__main__":
    unittest.main()
