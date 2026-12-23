"""tests/_base.py: when comparing the hooks with the default branch proves something."""
import os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _base import base_commit
from _home import home_env


class BaseCommit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = dict(home_env(os.path.join(self.tmp, "home")), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "claude", "hooks"))
        self.git("init", "-q", "-b", "main", ".")
        self.write("claude/hooks/a.py", "1\n")
        self.commit()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.repo,
                              check=True, timeout=60, stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as f:
            f.write(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def test_a_one_commit_copy_has_nothing_to_compare(self):
        base, why = base_commit(self.repo)
        self.assertIsNone(base)
        self.assertIn("with themselves", why)
        self.write("README.md", "x\n")      # a change elsewhere does not touch the hooks
        self.assertIsNone(base_commit(self.repo)[0])

    def test_edits_not_committed_yet_are_compared(self):
        head = self.git("rev-parse", "HEAD")
        self.write("claude/hooks/b.py", "new\n")
        self.assertEqual(base_commit(self.repo), (head, ""))
        os.remove(os.path.join(self.repo, "claude/hooks/b.py"))
        self.write("claude/hooks/a.py", "2\n")
        self.assertEqual(base_commit(self.repo), (head, ""))

    def test_a_branch_is_compared_with_where_it_left_main(self):
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-qb", "topic")
        self.write("claude/hooks/a.py", "2\n")
        self.commit()
        self.assertEqual(base_commit(self.repo), (head, ""))

    def test_without_a_default_branch_it_says_so(self):
        self.git("branch", "-m", "other")
        base, why = base_commit(self.repo)
        self.assertIsNone(base)
        self.assertIn("no origin/main or main", why)


if __name__ == "__main__":
    unittest.main()
