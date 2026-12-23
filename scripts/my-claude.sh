#!/bin/sh
# my-claude: runs Claude Code with one account's profile (herdr's + menu uses it for the second account).
#   my-claude <account> [claude args…]
#     <main>  the default profile (~/.claude: CLAUDE_CONFIG_DIR is unset)
#     <second>  the second profile, the folder in ~/.config/my-herdr/second-profile (CLAUDE_CONFIG_DIR)
# "main" and "second" always work too; the names are yours to choose: scripts/preferences.py set account.main <name>
# (or account.second).
# It refuses (exit 2) an unknown account, the second one without a second profile, a profile folder that does not
# exist[[guards]], and a profile without the secrets-guard and publish-gate hooks or, on native Windows, the PowerShell deny
# rule (run scripts/link.sh, or scripts/link.ps1 on native Windows)[[/]]. Then it
# replaces itself with `claude <args>` (claude.exe under Git Bash). POSIX sh (also Git Bash on Windows);
# Python from $MY_HERDR_PYTHON, else the first of python3 and python that runs.
set -eu
self=$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")
ACCT="$(cd "$(dirname "$self")" && pwd)/claude_account.py"
# Git Bash gives a program of Windows a path with ' ; or [ as it is, /c/...: C:/... it can open.
case "$ACCT" in *[\'\;\[]*) ACCT=$(cygpath -m "$ACCT" 2>/dev/null || printf '%s' "$ACCT") ;; esac
die() { echo "my-claude: $*" >&2; exit 2; }

# A Python that really runs (on Windows, python3 may be the Store's placeholder that only prints a hint).
PY=${MY_HERDR_PYTHON:-}
if [ -z "$PY" ]; then
  for c in python3 python; do
    if "$c" -c 'import sys' >/dev/null 2>&1; then PY=$c; break; fi
  done
fi
# A help without the parts about modules that are not installed ([[module]]…[[/]]; scripts/modules.py, help_text). If that
# fails, everything is shown. The same line in every sh command that has such parts.
parts() { _p=$(cat); printf '%s\n' "$_p" | "${PY:-python3}" -I "${ACCT%/*}/modules.py" help 2>/dev/null || printf '%s\n' "$_p" | sed 's,\[\[[a-z/]*\]\],,g'; }
usage() { # this file's header, with the accounts' names on this computer
  names=$([ -n "$PY" ] && "$PY" -I "$ACCT" names) || names="main|second"
  sed -n '2,/^set -eu/p' "$self" | sed "\$d; s/^# \{0,1\}//; s/<main>/${names%|*}/; s/<second>/${names#*|}/" | parts
}
case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  "") usage >&2; exit 2 ;;
esac
account=$1; shift
[ -n "$PY" ] || die "no working python3 or python on the PATH (or set MY_HERDR_PYTHON)"

# The account's identifier, label and folder (an unknown account or no second profile: the helper says why).
got=$("$PY" -I "$ACCT" account "$account") || exit 2
line() { printf '%s\n' "$got" | sed -n "$1p" | tr -d '\r'; }
id=$(line 1); label=$(line 2); dir=$(line 3)
[ -d "$dir" ] || {
  [ "$id" = main ] && die "the default Claude profile $dir does not exist: run claude once and /login"
  die "the second Claude profile $dir does not exist: mkdir -p it, run scripts/link.sh (it installs my-herdr's hooks there), then my-claude $label and /login"
}
"$PY" -I "$ACCT" guarded "$dir" || die "the Claude profile $dir ($label) is not protected by my-herdr's hooks and rules: run scripts/link.sh (scripts/link.ps1 on native Windows) in a terminal first"

if [ "$id" = main ]; then
  unset CLAUDE_CONFIG_DIR
else
  CLAUDE_CONFIG_DIR=$dir; export CLAUDE_CONFIG_DIR
fi
exec claude "$@"
