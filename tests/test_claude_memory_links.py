"""scripts/claude_memory.py links, in-process, on the host's own kind of link: a symlink on Linux/WSL, a
directory junction on native Windows. The profiles are temporary folders patched into
claude_account: the real ones are never touched (on Windows a temporary HOME would not be enough, since
Python reads USERPROFILE there).
"""
import contextlib, io, os, subprocess, sys, tempfile, unittest
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import claude_account  # noqa: E402
import claude_memory as m  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:   # LF, as Claude Code writes them
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestMemoryLinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="memlinks-")
        self.addCleanup(self.cleanup)
        self.work = os.path.join(self.tmp, "work")
        self.personal = os.path.join(self.tmp, "personal")
        os.makedirs(self.work); os.makedirs(self.personal)
        self.repo = os.path.join(self.tmp, "my repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True, capture_output=True, timeout=60)
        self.share = True
        saved = (claude_account.WORK, claude_account.second_profile, claude_account.share_memory, claude_account.labels)
        claude_account.WORK = self.work
        claude_account.second_profile = lambda: self.personal
        claude_account.share_memory = lambda: self.share
        claude_account.labels = lambda: {"main": "work", "second": "personal"}
        self.addCleanup(lambda: setattr(claude_account, "WORK", saved[0]) or
                        setattr(claude_account, "second_profile", saved[1]) or
                        setattr(claude_account, "share_memory", saved[2]) or
                        setattr(claude_account, "labels", saved[3]))
        self.src, self.dst = m.folders(self.repo)

    def cleanup(self):
        # Remove links first (never through them), then the rest.
        for d, dirs, _ in os.walk(self.tmp, topdown=True):
            for n in list(dirs):
                p = os.path.join(d, n)
                if m.is_link(p):
                    m.remove_link(p); dirs.remove(n)
        import shutil
        rmtree(self.tmp)

    def run_link(self, fn=m.link):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = fn(self.repo)
        return code, out.getvalue()

    def test_key_is_inside_both_profiles(self):
        self.assertTrue(self.src.startswith(os.path.join(self.work, "projects")))
        self.assertTrue(self.dst.startswith(os.path.join(self.personal, "projects")))
        self.assertEqual(os.path.basename(self.src), "memory")
        self.assertNotIn(" ", os.path.basename(os.path.dirname(self.src)))

    def test_a_checkout_in_a_folder_with_an_accent(self):
        """git writes its path in UTF-8, whatever the code page of Windows."""
        repo = os.path.join(self.tmp, "niño")
        subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True, timeout=60)
        code = "import os, sys; sys.path.insert(0, sys.argv[1]); import claude_memory as m; " \
               "sys.exit(os.path.realpath(m.main_checkout(sys.argv[2])) != os.path.realpath(sys.argv[2]))"
        r = subprocess.run([sys.executable, "-I", "-X", "utf8=0", "-c", code, os.path.join(REPO, "scripts"), repo], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=60)       # as the launchers of native Windows start it
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_link_merges_and_writes_go_to_the_source(self):
        write(os.path.join(self.src, "a.md"), "work a")
        write(os.path.join(self.dst, "b.md"), "personal b")
        code, out = self.run_link()
        self.assertEqual(code, 0, out)
        self.assertTrue(m.is_link(self.dst), out)
        self.assertTrue(m.points_to(self.dst, self.src))
        if os.name == "nt":
            self.assertTrue(m.is_junction(self.dst), "on Windows the link must be a junction")
        self.assertEqual(read(os.path.join(self.src, "b.md")), "personal b")   # merged
        write(os.path.join(self.dst, "c.md"), "through the link")
        self.assertEqual(read(os.path.join(self.src, "c.md")), "through the link")
        backups = [n for n in os.listdir(os.path.dirname(self.dst)) if n.startswith("memory.bak-")]
        self.assertEqual(len(backups), 1)   # the personal folder is kept, not deleted

    def test_second_run_is_a_no_op(self):
        self.run_link()
        code, out = self.run_link()
        self.assertEqual(code, 0)
        self.assertNotIn("linked:", out)
        self.assertNotIn("WARNING", out)

    def test_link_target_has_no_windows_prefix(self):
        self.run_link()
        t = m.link_target(self.dst)
        self.assertFalse(t.startswith("\\\\?\\"), t)
        self.assertTrue(m.same_path(t, self.src), t)

    def test_unshare_without_marker_keeps_the_source_and_copies_it(self):
        write(os.path.join(self.src, "a.md"), "work a")
        self.run_link()
        self.share = False
        code, out = self.run_link()
        self.assertEqual(code, 0, out)
        self.assertIn("unsharing", out)
        self.assertFalse(m.is_link(self.dst))
        self.assertEqual(read(os.path.join(self.dst, "a.md")), "work a")   # a copy
        self.assertEqual(read(os.path.join(self.src, "a.md")), "work a")   # the source is intact

    def test_unlink_command(self):
        write(os.path.join(self.src, "a.md"), "work a")
        self.run_link()
        code, out = self.run_link(m.unlink)
        self.assertEqual(code, 0, out)
        self.assertFalse(m.is_link(self.dst))
        self.assertTrue(os.path.isfile(os.path.join(self.src, "a.md")))

    def test_a_link_elsewhere_is_left_alone(self):
        other = os.path.join(self.tmp, "other"); os.makedirs(other)
        os.makedirs(os.path.dirname(self.dst))
        m.make_link(other, self.dst)
        code, out = self.run_link()
        self.assertEqual(code, 0)
        self.assertIn("leaving it alone", out)
        self.assertTrue(m.points_to(self.dst, other))

    def test_remove_link_never_empties_the_target(self):
        write(os.path.join(self.src, "a.md"), "keep me")
        os.makedirs(os.path.dirname(self.dst))
        m.make_link(self.src, self.dst)
        m.remove_link(self.dst)
        self.assertFalse(os.path.lexists(self.dst))
        self.assertEqual(read(os.path.join(self.src, "a.md")), "keep me")

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to move a folder with an open file")
    def test_open_file_in_personal_memory_changes_nothing(self):
        write(os.path.join(self.src, "MEMORY.md"), "- [a](a.md)\n")
        write(os.path.join(self.dst, "MEMORY.md"), "- [b](b.md)\n")
        with open(os.path.join(self.dst, "MEMORY.md"), encoding="utf-8"):
            for _ in range(2):   # retrying does not pile up backups either
                code, out = self.run_link()
                self.assertEqual(code, 1, out)
                self.assertIn("Nothing was changed", out)
        self.assertFalse(m.is_link(self.dst))
        self.assertEqual(read(os.path.join(self.src, "MEMORY.md")), "- [a](a.md)\n")
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.src))), ["memory"])   # no memory.bak-*
        code, out = self.run_link()   # closed: now it links
        self.assertEqual(code, 0, out)
        self.assertTrue(m.points_to(self.dst, self.src))

    def test_conflict_keeps_both_versions_and_the_index_lines(self):
        a, b = os.path.join(self.src, "MEMORY.md"), os.path.join(self.dst, "MEMORY.md")
        write(a, "- [a](a.md)\n"); write(b, "- [b](b.md)\n")
        os.utime(a, (1, 1))   # personal is newer: it wins
        code, out = self.run_link()
        self.assertEqual(code, 0, out)
        text = read(a)
        self.assertIn("- [b](b.md)", text); self.assertIn("- [a](a.md)", text)   # no pointer lost
        self.assertNotIn("\r", open(a, "rb").read().decode())
        self.assertTrue(os.path.isfile(os.path.join(self.src, "MEMORY.from-work.md")))

    def test_failed_link_puts_the_personal_folder_back(self):
        write(os.path.join(self.dst, "b.md"), "personal b")
        real = m.make_link
        m.make_link = lambda s, d: (_ for _ in ()).throw(OSError("boom"))
        self.addCleanup(setattr, m, "make_link", real)
        with self.assertRaises(OSError):
            self.run_link()
        self.assertFalse(m.is_link(self.dst))
        self.assertEqual(read(os.path.join(self.dst, "b.md")), "personal b")
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.dst)) if n.startswith("memory.bak-")], [])

    def test_dangling_link_gets_its_source_back(self):
        write(os.path.join(self.src, "a.md"), "work a")
        self.run_link()
        import shutil
        shutil.rmtree(self.src)
        code, out = self.run_link()
        self.assertEqual(code, 0)
        self.assertIn("was missing", out)
        self.assertTrue(os.path.isdir(self.src))
        self.assertTrue(m.points_to(self.dst, self.src))

    def test_failed_unshare_keeps_the_link_and_can_be_retried(self):
        write(os.path.join(self.src, "a.md"), "work a")
        self.run_link()
        self.share = False
        import shutil
        real = shutil.copytree
        def broken(s, d, **kw):
            os.makedirs(d); raise OSError("disk full")
        shutil.copytree = broken
        try:
            with self.assertRaises(OSError):
                self.run_link()
        finally:
            shutil.copytree = real
        self.assertTrue(m.points_to(self.dst, self.src))   # still shared, nothing lost
        code, out = self.run_link()   # retry works and cleans the partial copy
        self.assertEqual(code, 0, out)
        self.assertFalse(m.is_link(self.dst))
        self.assertEqual(read(os.path.join(self.dst, "a.md")), "work a")
        self.assertFalse(os.path.lexists(self.dst + ".unsharing"))

    def test_projects_folder_already_shared_makes_no_loop(self):
        os.makedirs(os.path.dirname(self.src))
        os.rmdir(os.path.join(self.personal)) if not os.listdir(self.personal) else None
        os.makedirs(self.personal, exist_ok=True)
        m.make_link(os.path.join(self.work, "projects"), os.path.join(self.personal, "projects"))
        code, out = self.run_link()
        self.assertEqual(code, 0)
        self.assertIn("leaving it alone", out)
        self.assertFalse(m.is_link(self.src))


class TestStatic(unittest.TestCase):
    def test_no_windows_opt_out_left(self):
        t = read(os.path.join(REPO, "scripts", "claude_memory.py"))
        self.assertNotIn("ignored on native Windows", t)


if __name__ == "__main__":
    unittest.main()
