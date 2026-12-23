"""my-version (scripts/new-version.sh): --status and --pending read the app's notes before installing.

The script runs from a copy in a fake repo (its REPO is the script's folder), with a fake herdr-window there,
a fake hc on the PATH and HERDR_APP_HOME pointing at a fake app folder: never the real window or core.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _home import home_env  # noqa: E402
from _platform import SH, executable, rmtree  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NOTES = """# Herdr changelog

## [0.1.21] - 2026-01-08

### New
- **Tab counts.** Click the count. (#7)
- Fixed the palette for linked mods. (#34)

### Fixed
- **No freeze on macOS.** (#55)
<!-- only macos -->
- **WSL terminals start faster.**
<!-- only windows -->
![a picture](https://example.invalid/x.webp)
- Middle-click pastes on Wayland.
<!-- only linux -->
  with a second line

## [0.1.20] - 2026-01-03

### Fixed
- Old note that must not show.
"""

APORTES = (
    "# repo\tnúmero\ttipo\tfecha\tqué\tal cerrarse\n"
    "herdrdev/herdr-app\t34\tpr\t2026-01-03\tpalette fix\tremove the Ctrl+Shift+J/I shortcuts\n"
    "herdrdev/herdr-core\t7\tissue\t2026-01-06\tcore thing\t—\n"
)


class MyVersion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="my-herdr-tests-version-")
        self.addCleanup(rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        for d in ("scripts", "reference", os.path.join("docs", "aportes")):
            os.makedirs(os.path.join(self.repo, d))
        shutil.copy(os.path.join(REPO, "scripts", "new-version.sh"), os.path.join(self.repo, "scripts"))
        self.app = os.path.join(self.tmp, "app")
        os.makedirs(self.app)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.repo, "docs", "aportes", "aportes.tsv"), "w", encoding="utf-8", newline="\n") as f:
            f.write(APORTES)
        self.arrange(app="0.1.20", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=NOTES)

    def arrange(self, app, core, ref_app, ref_core, other, notes, state="connected"):
        with open(os.path.join(self.repo, "reference", "VERSIONS.txt"), "w", newline="\n") as f:
            f.write(f"Generated: x\nherdr-app {ref_app}\nhc {ref_core}\n")
        executable(os.path.join(self.repo, "scripts", "herdr-window"),
                   (f'#!/bin/sh\ncase "$1" in --version) echo "herdr-app {app}" ;; which) echo linux ;; *) exit 1 ;; esac\n'
                    if app else '#!/bin/sh\nexit 1\n'))
        machines = '{"machines":[{"host":"h","name":"laptop","state":"%s","version":"%s"}]}' % (state, other)
        executable(os.path.join(self.bin, "hc"),
                   f'#!/bin/sh\ncase "$1" in --version) echo "hc {core}" ;; machine) echo \'{machines}\' ;; *) exit 1 ;; esac\n')
        path = os.path.join(self.app, "update-notes-cache.md")
        if notes is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(notes)

    def run_it(self, *args):
        env = home_env(os.path.join(self.tmp, "home"))
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        env["HERDR_APP_HOME"] = self.app
        env["MY_HERDR_PYTHON"] = sys.executable
        r = subprocess.run([*SH, os.path.join(self.repo, "scripts", "new-version.sh"), *args], capture_output=True,
                           text=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_status_reports_a_downloaded_app_version(self):
        self.assertEqual(self.run_it("--status").strip(),
                         "herdr-app 0.1.21 available, not installed (this machine runs 0.1.20)")

    def test_status_reports_app_and_core_apart_once_installed(self):
        self.arrange(app="0.1.21", core="0.1.24", ref_app="0.1.20", ref_core="0.1.23", other="0.1.24", notes=NOTES)
        self.assertEqual(self.run_it("--status").splitlines(),
                         ["herdr-app changed: 0.1.20 → 0.1.21 (installed)", "hc changed: 0.1.23 → 0.1.24 (installed)"])

    def test_status_says_nothing_when_up_to_date(self):
        self.arrange(app="0.1.21", core="0.1.23", ref_app="0.1.21", ref_core="0.1.23", other="0.1.23", notes=NOTES)
        self.assertEqual(self.run_it("--status"), "")

    def test_versions_compare_as_numbers(self):
        self.arrange(app="0.1.21", core="0.1.23", ref_app="0.1.21", ref_core="0.1.23", other="0.1.23",
                   notes="## [0.1.100] - x\n- a note\n\n## [0.1.21] - y\n- old\n")
        self.assertIn("herdr-app 0.1.100 available", self.run_it("--status"))
        self.arrange(app="0.1.100", core="0.1.23", ref_app="0.1.100", ref_core="0.1.23", other="0.1.23",
                   notes="## [0.1.21] - y\n- old\n")
        self.assertEqual(self.run_it("--status"), "")

    def test_pending_groups_notes_by_platform_and_names_our_contributions(self):
        out = self.run_it("--pending")
        self.assertIn("herdr-app 0.1.21 is available and not installed", out)
        win = out.index("Windows only")
        allp = out.index("All platforms:")
        lin = out.index("Linux only")
        self.assertLess(win, allp)
        self.assertLess(allp, lin)
        self.assertIn("[0.1.21 Fixed] **WSL terminals start faster.**", out[win:allp])
        self.assertIn("[0.1.21 New] **Tab counts.**", out[allp:lin])
        self.assertIn("Middle-click pastes on Wayland.\n    with a second line", out[lin:])
        self.assertIn("(1 note for other platforms only, skipped)", out)
        self.assertNotIn("macOS", out)
        self.assertNotIn("example.invalid", out)
        self.assertNotIn("Old note", out)
        # Only herdr-app contributions count: #34 is ours there; #7 is a herdr-core number in our table.
        self.assertIn("✔ #34 (pr, 2026-01-03): palette fix", out)
        self.assertIn("when it closes: remove the Ctrl+Shift+J/I shortcuts", out)
        self.assertNotIn("#7 (", out)
        self.assertIn("Core (herdr-core, hc): here 0.1.23 · reference 0.1.23", out)
        self.assertIn("laptop: 0.1.23 (connected)", out)
        self.assertNotIn("another core", out)

    def test_pending_needs_no_table_of_contributions(self):
        """The public edition has none."""
        os.remove(os.path.join(self.repo, "docs", "aportes", "aportes.tsv"))
        out = self.run_it("--pending")
        self.assertIn("[0.1.21 New] **Tab counts.**", out)
        self.assertNotIn("contributions", out)
        self.assertIn("Core (herdr-core, hc): here 0.1.23", out)

    def test_pending_warns_when_the_cores_differ(self):
        self.arrange(app="0.1.20", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.24", notes=NOTES)
        self.assertIn("⚠ laptop runs another core than this machine (0.1.23 here): the older one is on this machine",
                      self.run_it("--pending"))
        self.arrange(app="0.1.20", core="0.1.24", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=NOTES)
        self.assertIn("the older one is on laptop", self.run_it("--pending"))

    def test_an_unreachable_machine_does_not_warn_about_cores(self):
        self.arrange(app="0.1.20", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.24", notes=NOTES,
                   state="unreachable")
        out = self.run_it("--pending")
        self.assertIn("laptop: 0.1.24 (unreachable)", out)
        self.assertNotIn("another core", out)

    def test_only_the_versions_in_range_and_only_standalone_markers(self):
        notes = ("## [0.1.22] - z\n- Too new.\n\n## [0.1.21] - y\n- Quotes <!-- only windows --> in its text.\n"
                 "  ![shot](https://example.invalid/i.webp)\n- Ours.\n\n## [0.1.19] - x\n- Too old.\n")
        # Installed 0.1.21 over a 0.1.20 reference, with 0.1.22 already downloaded: the full run shows 0.1.21 only.
        self.arrange(app="0.1.21", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=notes)
        out = self.run_it()
        self.assertIn("Quotes <!-- only windows --> in its text.", out[out.index("All platforms:"):])
        self.assertIn("[0.1.21] Ours.", out)
        for gone in ("Too new", "Too old", "example.invalid", "Windows only"):
            self.assertNotIn(gone, out)
        # Before installing 0.1.22: only its notes.
        out = self.run_it("--pending")
        self.assertIn("[0.1.22] Too new.", out)
        self.assertNotIn("Ours.", out)

    def test_crlf_notes_and_a_marker_with_no_note_open(self):
        notes = NOTES.replace("### New\n", "<!-- only macos -->\n### New\n").replace("\n", "\r\n")
        self.arrange(app="0.1.20", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=notes)
        self.assertIn("herdr-app 0.1.21 available", self.run_it("--status"))
        out = self.run_it("--pending")
        self.assertIn("[0.1.21 New] **Tab counts.** Click the count. (#7)\n", out)
        self.assertIn("[0.1.21 Fixed] **WSL terminals start faster.**", out[out.index("Windows only"):out.index("All platforms:")])
        self.assertNotIn("\r", out)

    def test_markers_may_be_indented_or_upper_case(self):
        notes = NOTES.replace("<!-- only windows -->", "  <!-- ONLY Windows -->")
        self.arrange(app="0.1.20", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=notes)
        out = self.run_it("--pending")
        self.assertIn("[0.1.21 Fixed] **WSL terminals start faster.**", out[out.index("Windows only"):out.index("All platforms:")])
        self.assertNotIn("<!--", out)

    def test_pending_with_no_window_cannot_tell(self):
        self.arrange(app="", core="0.1.23", ref_app="0.1.20", ref_core="0.1.23", other="0.1.23", notes=NOTES)
        out = self.run_it("--pending")
        self.assertIn("? Cannot tell whether an app update is waiting", out)
        self.assertNotIn("No app update", out)

    def test_pending_without_an_update_or_notes(self):
        self.arrange(app="0.1.21", core="0.1.23", ref_app="0.1.21", ref_core="0.1.23", other="0.1.23", notes=NOTES)
        self.assertIn("✔ No app update waiting.", self.run_it("--pending"))
        self.arrange(app="0.1.21", core="0.1.23", ref_app="0.1.21", ref_core="0.1.23", other="0.1.23", notes=None)
        self.assertIn("(no local changelog in", self.run_it("--pending"))

    def test_up_to_date_run_points_at_pending(self):
        out = self.run_it()
        self.assertIn("herdr-app 0.1.21 is available, not installed: my-version --pending", out)


if __name__ == "__main__":
    unittest.main()
