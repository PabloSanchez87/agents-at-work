#!/bin/sh
# What we have contributed to other repos (herdr and third-party mods) and its current state on GitHub.
# Data: docs/aportes/aportes.tsv (one line per contribution; added by hand when publishing; its column
# values stay as the user writes them).
#   ./scripts/contributions.sh
set -eu
REPO=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
[ -f "$REPO/docs/aportes/aportes.tsv" ] || { echo "contributions: there is no docs/aportes/aportes.tsv, so nothing to show"; exit 0; }
command -v gh >/dev/null 2>&1 || { echo "contributions: gh is missing" >&2; exit 2; }
grep -v '^#' "$REPO/docs/aportes/aportes.tsv" | while IFS='	' read -r repo num kind date what after; do
  [ -n "$num" ] || continue
  case "$kind" in
    pr|seguimos-pr) st=$(gh pr view "$num" -R "$repo" --json state,reviewDecision -q '.state + (if .reviewDecision then " · " + .reviewDecision else "" end)' 2>/dev/null || echo "?") ;;
    *)  st=$(gh issue view "$num" -R "$repo" --json state,comments -q '.state + " · " + (.comments|length|tostring) + " comments"' 2>/dev/null || echo "?") ;;
  esac
  printf '%-10s #%-5s %-24s %s\n    %s\n' "$kind" "$num" "$st" "$date" "$what"
  [ "$after" = "—" ] || [ -z "$after" ] || printf '    when it closes: %s\n' "$after"
done
