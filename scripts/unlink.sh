#!/bin/sh
# my-unlink: undoes what scripts/link.sh (scripts/link.ps1 on native Windows) installed from THIS checkout, and gives back what was there before (a link or a
# file of yours that ours replaced). scripts/install.py does it, with the record of what was installed
# (~/.config/my-herdr/installed.json): it checks everything first (a file that cannot be written stops it before anything is
# touched), shows the whole list and does it all or nothing.
#   - links of the herdr app folder, ~/.local/bin and the skills folders; files, copies (.bak) and empty folders of ours;
#   - our hooks, status line and rules in <profile>/settings.json, the my-herdr block of <profile>/CLAUDE.md[[codex]] and Codex's
#     AGENTS.md[[/]], our entry of herdr's + menu, what we set in this checkout's git configuration;
# [[accounts]]  - the shared Claude memory: the second profile gets a folder of its own again, a copy;
# [[/]]  - on WSL, the same in the Windows app folder (link-windows-from-wsl.sh --unlink), skipped when
#     HERDR_APP_HOME is set.
# On native Windows the commands are launchers, and it removes its own: if it stopped half-way, the same is
#   py -3 -I scripts\install.py --unlink
# <profile> is each Claude Code profile link.sh installs into: $CLAUDE_CONFIG_DIR (or ~/.claude)[[accounts]] and, with
# a second Claude account configured, ~/.claude and the second profile[[/]].
# What you changed since, or had before us, stays, and it says so and where: also our block of CLAUDE.md, if you wrote in it.
# Without the record (a computer from before it), only what points into this checkout goes, and the block, with a copy (.bak).
# Your choices, your notes and the copies of a shared memory always stay.
# Anything of another checkout (e.g. an old one whose link.sh just ran) is left alone: its links, its hooks and its block, if
# its text is not the same as ours. What both write alike goes: such a block, and herdr's settings.json if nobody changed it.
# So the rollback is: <old checkout>/scripts/link.sh (on WSL, also its link-windows script), then scripts/unlink.sh of THIS
# checkout (by then the my-unlink of the PATH is the old one's), then the old link.sh once more.
# If removing our hooks would leave a profile without a guard, it stops before
# touching anything, unless --force. --force asks first: a person types the
# code it shows, at a terminal; that code also takes out our deny rules, which stay otherwise.
#
#   my-unlink [--force] [--dry-run]
#     --dry-run  show what would go and write nothing
set -eu
self=$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")
DIR=$(cd "$(dirname "$self")" && pwd)
PY=${MY_HERDR_PYTHON:-python3}
native=0
case "$(uname -s 2>/dev/null)" in MINGW*|MSYS*|CYGWIN*) native=1; DIR=$(cygpath -m "$DIR") ;; esac      # /c/... with a ' in it does not reach Python
# A help without the parts about modules that are not installed ([[module]]…[[/]]; scripts/modules.py, help_text). If that
# fails, everything is shown. The same line in every sh command that has such parts.
parts() { _p=$(cat); printf '%s\n' "$_p" | "${PY:-python3}" -I "$DIR/modules.py" help 2>/dev/null || printf '%s\n' "$_p" | sed 's,\[\[[a-z/]*\]\],,g'; }
dry=0
for a in "$@"; do
  case "$a" in
    --force) ;;
    --dry-run) dry=1 ;;
    -h|--help) sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//' | parts; exit 0 ;;
    *) echo "my-unlink: unknown option: $a (my-unlink --help)" >&2; exit 2 ;;
  esac
done
if [ "$native" = 1 ] && [ -z "${MY_HERDR_PYTHON:-}" ] && command -v py >/dev/null 2>&1; then
  py -3 -I "$DIR/install.py" --unlink "$@" || exit 1      # there python3 is usually the Microsoft Store's, which is none
else
  "$PY" -I "$DIR/install.py" --unlink "$@" || exit 1
fi
[ "$native" = 0 ] || exit 0

# The Windows app folder (WSL with the Windows app): the same, through PowerShell. Not when
# HERDR_APP_HOME is set: that run is about another app folder (a test), never the live Windows one.
if [ -n "${HERDR_APP_HOME:-}" ]; then
  echo "unlink: HERDR_APP_HOME is set: the Windows app folder is left alone"
elif grep -qi microsoft /proc/version 2>/dev/null && command -v powershell.exe >/dev/null 2>&1; then
  if [ "$dry" = 1 ]; then echo "then, in the Windows app folder: scripts/link-windows-from-wsl.sh --unlink"
  else sh "$DIR/link-windows-from-wsl.sh" --unlink || echo "unlink: warning: could not clean the Windows app folder (link-windows-from-wsl.sh --unlink)" >&2; fi
fi
exit 0
