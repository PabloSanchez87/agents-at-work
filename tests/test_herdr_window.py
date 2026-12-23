"""herdr-window check with the Windows app's window: it checks the copy in that app's folder, says
which one, and refuses when that copy is not the folder given. powershell.exe, wslpath and herdr-app.exe are
fakes in a temporary folder (C:\\Users\\tester is a temporary folder too): no real window or app folder is reached.
The user "tester" and the mod "changes" put \\t and \\c in every Windows path: dash's echo would mangle them."""
import os
import shutil
import subprocess
import tempfile
import unittest
from _home import home_env
from _platform import SH, executable, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERDR_WINDOW = os.path.join(REPO, "scripts", "herdr-window")
IS_WSL = "microsoft" in (open("/proc/version").read().lower() if os.path.exists("/proc/version") else "")
WIN_USER = "C:\\Users\\tester"
MOD = "changes"
APP_MOD = WIN_USER + "\\.config\\herdr-app\\mods\\" + MOD


@unittest.skipUnless(IS_WSL, "the Windows window is only reached from WSL (herdr-window reads /proc/version)")
class CheckWithTheWindowsWindow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.bin = os.path.join(self.tmp, "bin")
        self.winhome = os.path.join(self.tmp, "winhome")
        self.log = os.path.join(self.tmp, "exe.log")
        self.target = os.path.join(self.tmp, "target")   # what Get-Item says of mods\changes ("" = it does not exist)
        exe_dir = os.path.join(self.winhome, "AppData", "Local", "Programs", "herdr-app")
        for d in (self.bin, exe_dir):
            os.makedirs(d)
        executable(os.path.join(exe_dir, "herdr-app.exe"), f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.log}"\n'
                   '[ "$1" = check ] && printf "check passed: %s\\n" "$2"\nexit 0\n')
        executable(os.path.join(self.bin, "powershell.exe"), f"""#!/bin/sh
case "$*" in
  *LOCALAPPDATA*) printf '%s\\n' '{WIN_USER}\\AppData\\Local' ;;
  *Get-Item*) printf '%s\\r\\n' '{APP_MOD}'; [ -s "{self.target}" ] && printf '%s\\r\\n' "$(cat "{self.target}")" ;;
esac
exit 0
""")
        # C:\Users\tester\… -> the temp winhome; \\wsl.localhost\U\… -> the Linux path.
        executable(os.path.join(self.bin, "wslpath"), f"""#!/bin/sh
[ "$1" = -u ] && shift
case "$1" in
  '{WIN_USER}'*) printf '%s%s\\n' '{self.winhome}' "$(printf '%s' "${{1#'{WIN_USER}'}}" | tr '\\\\' /)" ;;
  '\\\\wsl.localhost\\U'*) printf '%s\\n' "$(printf '%s' "${{1#'\\\\wsl.localhost\\U'}}" | tr '\\\\' /)" ;;
  *) exit 1 ;;
esac
""")
        self.env = home_env(self.tmp, {"PATH": f"{self.bin}:/usr/bin:/bin"})
        self.env.pop("HERDR_APP_HOME", None)
        self.env.pop("HERDR_WINDOW", None)
        self.main_mod = self.mod("main")
        self.wt_mod = self.mod("wt")

    def mod(self, where):
        d = os.path.realpath(os.path.join(self.tmp, where, "herdr", "mods", MOD))
        os.makedirs(d)
        return d

    def links_to(self, path, form="UNC\\wsl.localhost\\U"):
        with open(self.target, "w") as f:
            f.write(form + path.replace("/", "\\") if path else "")

    def check(self, path):
        r = subprocess.run([*SH, HERDR_WINDOW, "check", path], cwd=self.tmp, env=self.env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
        checked = [line for line in (open(self.log).read().splitlines() if os.path.exists(self.log) else [])
                   if line.startswith("check")]
        return r, checked

    def test_the_linked_folder_is_checked_and_named(self):
        for form in ("UNC\\wsl.localhost\\U", "\\\\?\\UNC\\wsl.localhost\\U", "\\\\wsl.localhost\\U"):
            self.links_to(self.main_mod, form)
            r, checked = self.check(self.main_mod)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"checking {APP_MOD} (the Windows window's copy: {self.main_mod})", r.stdout)
            self.assertEqual(checked[-1], f"check {APP_MOD}")

    def test_another_folder_fails_and_checks_nothing(self):
        self.links_to(self.main_mod)
        r, checked = self.check(self.wt_mod)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"loads {APP_MOD} = {self.main_mod}, not {self.wt_mod}; nothing was checked", r.stderr)
        self.assertIn(f"herdr-app check '{self.wt_mod}'", r.stderr)
        self.assertIn("my-try open", r.stderr)
        self.assertEqual(checked, [])

    def test_a_mod_the_windows_app_lacks_says_how_to_link_it(self):
        self.links_to("")
        r, checked = self.check(self.wt_mod)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f'has no mod "{MOD}" ({APP_MOD} does not exist)', r.stderr)
        self.assertIn("scripts/link-windows-from-wsl.sh --add", r.stderr)
        self.assertEqual(checked, [])
        r, _ = self.check(os.path.join(self.tmp, "nope"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("no such folder", r.stderr)

    def test_a_real_folder_in_the_app_is_not_the_given_one(self):
        with open(self.target, "w") as f:
            f.write("-")
        r, checked = self.check(self.wt_mod)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"loads {APP_MOD} = {self.winhome}/.config/herdr-app/mods/{MOD}, not", r.stderr)
        self.assertEqual(checked, [])


    def run_without_windows_path(self, have_system32):
        """herdr-window from a core started by ssh: powershell.exe is not on the PATH, and
        MY_HERDR_WINDOWS_SYSTEM32 is a temp folder holding the fake powershell.exe (or nothing)."""
        system32 = os.path.join(self.tmp, "System32")
        ps_dir = os.path.join(system32, "WindowsPowerShell", "v1.0")
        os.makedirs(ps_dir)
        if have_system32:
            shutil.move(os.path.join(self.bin, "powershell.exe"), os.path.join(ps_dir, "powershell.exe"))
        else:
            os.remove(os.path.join(self.bin, "powershell.exe"))
        env = dict(self.env, MY_HERDR_WINDOWS_SYSTEM32=system32)
        return [subprocess.run([*SH, HERDR_WINDOW, cmd], cwd=self.tmp, env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
                for cmd in ("which", "status")]

    @unittest.skipUnless(os.path.exists("/proc/sys/fs/binfmt_misc/WSLInterop")
                         or os.path.exists("/proc/sys/fs/binfmt_misc/WSLInterop-late"),
                         "herdr-window only adds the Windows folders when WSL interop is on")
    def test_a_session_without_windows_path_still_finds_the_windows_window(self):
        which, status = self.run_without_windows_path(have_system32=True)
        self.assertEqual(which.stdout.strip(), "windows", which.stderr)
        self.assertEqual(status.returncode, 0, status.stderr)

    def test_no_powershell_at_all_says_why_and_how_to_fix_it(self):
        which, status = self.run_without_windows_path(have_system32=False)
        self.assertEqual(which.stdout.strip(), "none")
        self.assertEqual(status.returncode, 1)
        self.assertIn("no herdr window is open", status.stderr)
        self.assertIn("hc server restart --fresh", status.stderr)


if __name__ == "__main__":
    unittest.main()
