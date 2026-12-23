"""What a guard, or my-grant, leaves written is read by the ones of another version, both ways: my-update changes them while sessions
are open, and brings the ones of before back. A format that a version does not know makes it ask; it never lets a command through.
The other version is the last released one that this commit comes from or, without one, the commit where this branch began."""
import io, json, os, subprocess, sys, tarfile, tempfile, unittest
import _base
from _home import home_env
from _platform import rmtree

ASKED = {"publish_gate.py": "gh pr merge 3", "remote_gate.py": "hc exec --on laptop whoami"}
# (from, until) is the format of today.
UNKNOWN = ('{"v": 2, "grants": [{"from": 0, "until": 99999999999}]}', '{"from": "today", "until": "tomorrow"}', '{"from": null, "until": true}', "[]", "yes", "")


def other_version():
    """(its commit, its name), or (None, why not)."""
    tag = (_base.git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "HEAD^") or "").strip()
    base = tag or (_base.git("merge-base", "HEAD", "origin/main") or _base.git("merge-base", "HEAD", "main") or "").strip()
    return (base, tag or "the commit where this branch began") if base else (None, "no version and no main to compare with (a shallow clone)")


class BothWays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        commit, cls.name = other_version()
        if not commit:
            raise unittest.SkipTest(cls.name)
        cls.temp = os.path.realpath(tempfile.mkdtemp())
        cls.addClassCleanup(rmtree, cls.temp)
        r = subprocess.run(["git", "-C", _base.REPO, "archive", commit, "claude", "scripts"], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise AssertionError(r.stderr)
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
            tar.extractall(os.path.join(cls.temp, "other"))
        cls.tops = {"this": _base.REPO, "other": os.path.join(cls.temp, "other")}

    def setUp(self):
        self.home = tempfile.mkdtemp(dir=self.temp)
        self.env = home_env(self.home)
        self.env["PATH"] = os.path.dirname(sys.executable)      # no hc
        self.state = os.path.join(self.home, ".local", "state", "my-herdr", "publish-grant.json")

    def run_it(self, top, *program, what=None):
        r = subprocess.run([sys.executable, "-I", os.path.join(self.tops[top], *program[0].split("/")), *program[1:]], env=self.env, capture_output=True,
                           timeout=60, input=(json.dumps(what) if what else "").encode())
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.decode("utf-8", "replace")

    def answers(self, top):
        """{guard: what that version says of a command that a grant lets through}."""
        out = {}
        for guard, command in ASKED.items():
            said = self.run_it(top, "claude/hooks/" + guard, what={"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.home})
            out[guard] = json.loads(said)["hookSpecificOutput"]["permissionDecision"] if said.strip() else "nothing"
        return out

    def test_each_one_reads_what_the_other_left(self):
        asks, allows = dict.fromkeys(ASKED, "ask"), dict.fromkeys(ASKED, "allow")
        for writer, reader in (("this", "other"), ("other", "this")):
            with self.subTest(writer=writer, reader=reader, other=self.name):
                self.assertEqual(self.answers(reader), asks)
                self.run_it(writer, "scripts/my_grant.py", "1h")
                self.assertEqual(self.answers(writer), allows)      # and it writes that it was used
                self.assertEqual(self.answers(reader), allows)
                said = self.run_it(reader, "scripts/my_grant.py", "status")
                self.assertIn("granted until", said)
                self.assertEqual(said.count(ASKED["publish_gate.py"]), 2, said)
                self.run_it(reader, "scripts/my_grant.py", "revoke")
                self.assertEqual(self.answers(writer), asks)
                os.unlink(os.path.join(os.path.dirname(self.state), "grant-uses.log"))

    def test_a_format_that_it_does_not_know_makes_it_ask(self):
        os.makedirs(os.path.dirname(self.state))
        for text in UNKNOWN:
            with open(self.state, "w", encoding="utf-8") as f:
                f.write(text)
            for top in self.tops:
                self.assertEqual(self.answers(top), dict.fromkeys(ASKED, "ask"), (text, top, self.name))


if __name__ == "__main__":
    unittest.main()
