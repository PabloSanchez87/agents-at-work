#!/bin/sh
# Checks the whole repo: Python tests, `herdr-app check` of each linked mod, `tsc` of our own mods
# (my-*) and `shellcheck` of scripts/*.sh (tsc and shellcheck if available; otherwise it says so).
# Summary at the end.
# Exits with 1 if anything fails; skipped JS mod tests (no node) exit 0 but never read "All green". Needs no open window.
#   ./scripts/check.sh
set -u
REPO=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO" || exit 1
failures=0; warnings=0; summary=""
note() { summary="$summary
$1"; }

# 1. Python tests, in parallel with a limit per test (tests/run.py, rules in tests/README.md). It prints a
# summary, the failing tests and the path of the full log.
# A ⚠ summary (JS mod tests skipped: node missing) is no failure, but never "All green": its count stays in sight.
if py_out=$(python3 -I tests/run.py -q 2>&1); then
  note "$(echo "$py_out" | head -1)"
  case "$py_out" in "⚠"*)
    note "$(echo "$py_out" | grep -m1 'SKIPPED' || echo '  ⚠ some JS mod tests were skipped')"; warnings=$((warnings + 1)) ;;
  esac
else
  echo "$py_out"; note "$(echo "$py_out" | grep -m1 'Python tests' || echo '✘ Python tests')"; failures=$((failures + 1))
fi

# 2. herdr-app check of each mod in the repo (the ones link.sh links)
if command -v herdr-app >/dev/null 2>&1; then
  for m in herdr/mods/*/; do
    m=${m%/}
    if out=$(herdr-app check "$m" 2>&1); then
      note "✔ herdr-app check $(basename "$m")"
    else
      echo "$out" | sed "s|^|[$(basename "$m")] |"; note "✘ herdr-app check $(basename "$m")"; failures=$((failures + 1))
    fi
  done
else
  note "✘ herdr-app is not on the PATH: the mods were not checked"; failures=$((failures + 1))
fi

# 3. tsc of our own mods (my-*), against the typings in reference/ (scripts/mods.tsconfig.json).
# Third-party mods (herdr/THIRD_PARTY.md) are not type-checked. Pinned TypeScript through a Linux
# npx (the `tsc` or `npx` on the PATH may be Windows' ones, under /mnt/). --prefer-offline: with the
# exact version cached, npx does not wait on the network.
TSC_VERSION=5.9.3
tsc_run() { npx -y --prefer-offline -p "typescript@$TSC_VERSION" tsc "$@"; }
npx_path=$(command -v npx 2>/dev/null || true)
if [ -z "$npx_path" ]; then
  note "– tsc: npx is not installed: skipped"
elif [ "${npx_path#/mnt/}" != "$npx_path" ]; then
  note "– tsc: the npx on the PATH is Windows' one ($npx_path): skipped (use a Linux node, e.g. nvm)"
elif ! probe=$(tsc_run --version 2>&1); then
  note "– tsc (npx typescript@$TSC_VERSION) is not available: skipped ($(echo "$probe" | grep -m1 . | cut -c1-120))"
else
  tsdir=$(mktemp -d)
  # Native Windows: node does not read Git Bash paths (/c/...); give it C:/... ones.
  root=$REPO; command -v cygpath >/dev/null 2>&1 && root=$(cygpath -m "$REPO")
  trap 'rm -rf "$tsdir"' EXIT
  trap 'exit 130' INT TERM
  for m in herdr/mods/my-*/; do
    m=${m%/}; n=$(basename "$m")
    printf '{"extends":"%s/scripts/mods.tsconfig.json","include":["%s/%s/**/*.js"]}\n' "$root" "$root" "$m" >"$tsdir/$n.json"
    if out=$(tsc_run -p "$tsdir/$n.json" 2>&1); then
      note "✔ tsc $n"
    else
      echo "$out"; note "✘ tsc $n"; failures=$((failures + 1))
    fi
  done
fi

# 4. shellcheck
if command -v shellcheck >/dev/null 2>&1; then
  if shellcheck scripts/*.sh; then note "✔ shellcheck scripts/*.sh"
  else note "✘ shellcheck scripts/*.sh"; failures=$((failures + 1)); fi
else
  note "– shellcheck is not installed: skipped (sudo apt install shellcheck)"
fi

echo; echo "Summary:$summary"
if [ "$failures" = 0 ] && [ "$warnings" = 0 ]; then echo "✔ All green."
elif [ "$failures" = 0 ]; then echo "⚠ No failures, but not all green: JS mod tests were skipped (see the summary)."
else echo "✘ $failures check(s) failed." >&2; exit 1; fi
