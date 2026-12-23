#!/bin/sh
# Copies into reference/ the herdr API documentation of the installed versions.
# The app rewrites its guide and the .d.ts files on every start, so run it again
# after updating herdr. It is the material EGM's goldfish use to check that a
# design is feasible.
# Each command's output is written to a temp file and only replaces the previous
# file if the command succeeded; if it fails, the previous one is kept and a warning is printed.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
# The reference app is the open window's (herdr-window): on WSL with the Windows app, its folder
# (%USERPROFILE%\.config\herdr-app) and its executable, which may be ahead of the Linux one.
HV="$REPO/scripts/herdr-window"
if [ -z "${HERDR_APP_HOME:-}" ] && [ "$("$HV" which 2>/dev/null)" = windows ]; then
  # shellcheck disable=SC2016  # PowerShell code
  APP="$(wslpath "$(powershell.exe -NoProfile -NonInteractive -Command '$env:USERPROFILE' | tr -d '\r')")/.config/herdr-app"
  HA() { "$HV" "$@" | tr -d '\r'; }
else
  APP=${HERDR_APP_HOME:-"$HOME/.config/herdr-app"}
  HA() { herdr-app "$@"; }
fi
A="$REPO/reference/herdr-app"; C="$REPO/reference/herdr-core"
mkdir -p "$A" "$C/help"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
failures=0

# norm: the same bytes on both machines: no CR, and "hc" where native Windows prints "hc.exe".
norm() { tr -d '\r' | sed 's/\(^\|[^A-Za-z0-9_.-]\)hc\.exe\([^A-Za-z0-9_]\|$\)/\1hc\2/g'; }

# gen <dest> <command…>: runs the command and moves its output (normalized) to dest only if it succeeds.
gen() {
  dest=$1; shift
  if "$@" > "$TMP/raw" 2>&1; then
    norm < "$TMP/raw" > "$TMP/out" && mv "$TMP/out" "$dest"
  else
    echo "refresh-reference: '$*' failed; keeping $dest" >&2
    failures=$((failures + 1))
  fi
}

for f in AGENTS.md herdr.d.ts gpui-kit.d.ts; do
  if tr -d '\r' < "$APP/$f" > "$TMP/out"; then mv "$TMP/out" "$A/$f"
  else echo "refresh-reference: could not copy $APP/$f; keeping the previous one" >&2; failures=$((failures + 1)); fi
done
gen "$A/commands.txt" HA commands
gen "$A/skill.md" HA --skill

gen "$C/skill.md" hc --skill
gen "$C/help.txt" hc --help
gen "$C/schema.openrpc.json" hc schema

# Help of each hc subcommand: the list comes from the commands section of `hc --help`
# (lines indented 2 spaces with a lowercase word; it stops at "Options:").
subs=$(sed -n '/^Terminals/,/^Options:/p' "$C/help.txt" | sed -n 's/^  \([a-z][a-z-]*\)\( .*\)\{0,1\}$/\1/p' | sort -u)
for s in $subs; do
  gen "$C/help/$s.txt" hc "$s" --help
done

{
  echo "Generated: $(date -u +%Y-%m-%dT%H:%MZ)"
  # shellcheck disable=SC2005  # echo keeps the line even with no output
  echo "$(HA --version 2>&1 | head -1)"
  # shellcheck disable=SC2005  # echo keeps the line even with no output
  echo "$(hc --version 2>&1 | head -1)"
} | norm > "$TMP/v" && mv "$TMP/v" "$REPO/reference/VERSIONS.txt"
cat "$REPO/reference/VERSIONS.txt"
[ "$failures" = 0 ] || { echo "refresh-reference: $failures command(s) failed (see above)" >&2; exit 1; }
