"""link.sh on a machine with a systemd user manager: a herdr core started by a user unit gives what it
launches the manager's PATH, so link.sh writes ~/.config/environment.d/10-my-herdr-path.conf (once) when that PATH
lacks ~/.local/bin, links ~/.nvm/current when nvm has no such link, and warns about a ~/.bashrc that returns for
non-interactive shells before it puts ~/.local/bin on PATH. systemctl is a fake; HOME is temporary.
"""
import os, unittest

from test_scripts_a3 import LinkBase, executable, read, write

SYS_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin"
DEBIAN_BASHRC = """# ~/.bashrc: executed by bash(1) for non-login shells.

# If not running interactively, don't do anything
case $- in
    *i*) ;;
      *) return;;
esac

export PATH="$HOME/.local/bin:$PATH"
"""


class TestLinkUserPath(LinkBase):
    def setUp(self):
        super().setUp()
        self.envf = os.path.join(self.home, ".config", "environment.d", "10-my-herdr-path.conf")
        self.manager(SYS_PATH)

    def manager(self, path):
        """The user manager's environment as systemctl --user show-environment prints it."""
        executable(os.path.join(self.bin, "systemctl"), f"""#!/bin/sh
[ "$*" = "--user show-environment" ] || exit 1
printf 'LANG=C.UTF-8\\nPATH=%s\\nSHELL=/bin/bash\\n' '{path}'
""")

    def link(self):
        r = self.run_script("link.sh", "--add")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_no_user_manager_writes_nothing(self):
        executable(os.path.join(self.bin, "systemctl"), "#!/bin/sh\nexit 1\n")
        write(os.path.join(self.home, ".bashrc"), DEBIAN_BASHRC)
        r = self.link()
        self.assertFalse(os.path.lexists(self.envf))
        self.assertNotIn(".bashrc", r.stderr)

    def test_writes_the_path_once_and_never_overwrites(self):
        r = self.link()
        self.assertIn(f"wrote: {self.envf}", r.stdout)
        lines = [l for l in read(self.envf).splitlines() if not l.startswith("#")]
        self.assertEqual(lines, [f"PATH={self.lbin}:$PATH"])   # no nvm here; environment.d expands $PATH
        write(self.envf, "PATH=mine\n")
        r = self.link()
        self.assertNotIn("wrote:", r.stdout)
        self.assertEqual(read(self.envf), "PATH=mine\n")

    def test_nothing_when_the_manager_already_has_local_bin(self):
        for path in (f"{self.lbin}:{SYS_PATH}", f"{SYS_PATH}:{self.lbin}/"):
            self.manager(path)
            r = self.link()
            self.assertFalse(os.path.lexists(self.envf), path)
            self.assertNotIn("environment.d", r.stdout + r.stderr)

    def test_nvm_current_linked_to_the_newest_and_on_the_path(self):
        dirs = self.fake_nvm("v18.20.4", "v22.18.0")
        current = os.path.join(self.home, ".nvm", "current")
        r = self.link()
        self.assertEqual(os.readlink(current), os.path.dirname(dirs["v22.18.0"]))
        self.assertIn(f"linked: {current}", r.stdout)
        self.assertIn(f"PATH={self.lbin}:{current}/bin:$PATH", read(self.envf))

    def test_nvm_current_of_the_user_is_kept(self):
        dirs = self.fake_nvm("v18.20.4", "v22.18.0")
        current = os.path.join(self.home, ".nvm", "current")
        os.symlink(os.path.dirname(dirs["v18.20.4"]), current)
        r = self.link()
        self.assertEqual(os.readlink(current), os.path.dirname(dirs["v18.20.4"]))
        self.assertNotIn(f"linked: {current}", r.stdout)
        self.assertIn(f"{current}/bin", read(self.envf))

    def test_nvm_without_node_warns(self):
        os.makedirs(os.path.join(self.home, ".nvm"))
        r = self.link()
        self.assertIn(".nvm/current: user services will not find node", r.stderr)
        self.assertTrue(os.path.exists(self.envf))

    def test_bashrc_cut_before_local_bin_is_warned(self):
        bashrc = os.path.join(self.home, ".bashrc")
        warn = "~/.bashrc returns for non-interactive shells"
        cases = {
            DEBIAN_BASHRC: True,
            "[ -z \"$PS1\" ] && return\nexport PATH=$HOME/.local/bin:$PATH\n": True,
            "[[ $- != *i* ]] && return\nPATH=~/.local/bin:$PATH\n": True,
            "case $- in *i*) ;; *) return;; esac\n": True,   # no PATH export at all
            'export PATH="$HOME/.local/bin:$PATH"\n' + DEBIAN_BASHRC: False,
            '# export PATH="$HOME/.local/bin:$PATH"\n' + DEBIAN_BASHRC: True,   # a comment does not count
            "alias ll='ls -l'\nexport PATH=$HOME/.local/bin:$PATH\n": False,   # no cut
        }
        for text, warned in cases.items():
            write(bashrc, text)
            r = self.link()
            self.assertEqual(warn in r.stderr, warned, text)


if __name__ == "__main__":
    unittest.main()
