"""tests/_platform.py: which Git Bash folders go first on PATH, from where git.exe or sh.exe was found."""
import os, shutil, stat, tempfile, unittest
from _platform import _git_bash_dirs, rmtree


class TestGitBashDirs(unittest.TestCase):
    def setUp(self):
        self.git = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.git)
        for d in ("cmd", "bin", os.path.join("usr", "bin"), os.path.join("mingw64", "bin"),
                  os.path.join("mingw32", "bin")):
            os.makedirs(os.path.join(self.git, d))
        self.want = [os.path.join(self.git, "mingw64", "bin"), os.path.join(self.git, "usr", "bin")]

    def test_every_layout_leads_to_the_git_folder(self):
        for found in (os.path.join("cmd", "git.exe"), os.path.join("bin", "sh.exe"),
                      os.path.join("usr", "bin", "sh.exe"), os.path.join("mingw64", "bin", "git.exe"),
                      os.path.join("mingw32", "bin", "git.exe")):
            with self.subTest(found=found):
                path = _git_bash_dirs(os.path.join(self.git, found), "x")
                self.assertEqual(path.split(os.pathsep), self.want + ["x"])

    def test_the_folder_that_git_uses_since_2_56(self):
        os.rename(os.path.join(self.git, "mingw64"), os.path.join(self.git, "ucrt64"))
        want = [os.path.join(self.git, "ucrt64", "bin"), os.path.join(self.git, "usr", "bin"), "x"]
        for found in (os.path.join("cmd", "git.exe"), os.path.join("ucrt64", "bin", "git.exe")):
            self.assertEqual(_git_bash_dirs(os.path.join(self.git, found), "x").split(os.pathsep), want)

    def test_nothing_to_add_when_both_are_on_path(self):
        found = os.path.join(self.git, "mingw64", "bin", "git.exe")
        self.assertIsNone(_git_bash_dirs(found, os.pathsep.join(self.want)))

    def test_only_existing_folders_are_added(self):
        shutil.rmtree(os.path.join(self.git, "mingw64"))
        path = _git_bash_dirs(os.path.join(self.git, "cmd", "git.exe"), "x")
        self.assertEqual(path.split(os.pathsep), [os.path.join(self.git, "usr", "bin"), "x"])


class TestRmtree(unittest.TestCase):
    """Git objects are read-only, and on native Windows shutil.rmtree(path, True) left them behind."""

    def test_removes_read_only_files_and_ignores_a_missing_folder(self):
        tmp = tempfile.mkdtemp(prefix="rmtree-")
        self.addCleanup(shutil.rmtree, tmp, True)
        objects = os.path.join(tmp, "repo", ".git", "objects", "ab")
        os.makedirs(objects)
        obj = os.path.join(objects, "cdef")
        with open(obj, "w") as f:
            f.write("x")
        os.chmod(obj, stat.S_IREAD)
        rmtree(tmp)
        self.assertFalse(os.path.exists(tmp))
        rmtree(tmp)  # already gone: no error


if __name__ == "__main__":
    unittest.main()
