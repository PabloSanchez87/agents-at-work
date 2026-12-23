#!/bin/sh
# Self-test of the Files panel (mod my-files): runs `herdr-window do my-files.selftest`, waits for
# the new result in <appHome>/selftest-my-files.json and summarizes it. Exits 1 if anything fails.
# The command only reaches visible copies of the panel: if none answers, it opens the side panel
# (layout "my"; `layout.select` + `layout.show`, not the toggle) and leaves it open.
#   ./scripts/selftest.sh [seconds to wait, 60 by default]
# Talks to the open window (scripts/herdr-window): the Windows one in WSL mode or the Linux one.
set -eu
HV="$(cd "$(dirname "$0")" && pwd)/herdr-window"
# In a git worktree the user's window runs main's mods, not these: use the worktree's my-try test window (its
# app folder and log), and refuse if it is not running instead of testing the wrong code.
cd "$(dirname "$0")/.."
if [ -z "${HERDR_APP_HOME:-}" ] && [ -z "${HERDR_WINDOW:-}" ]; then
  if try_home=$(sh ./scripts/try.sh home); then
    export HERDR_APP_HOME="$try_home" HERDR_WINDOW=linux HERDR_APP_LOG="${HERDR_APP_LOG:-$try_home/herdr-app.log}"
  elif [ $? -ne 3 ]; then
    exit 1
  fi
fi
WAIT=${1:-60}

"$HV" status >/dev/null 2>&1 || { echo "No herdr window is open." >&2; exit 1; }
# The result goes to that window's appHome(): on the Windows one it is %USERPROFILE%\.config\herdr-app.
if [ "$("$HV" which)" = windows ]; then
  # shellcheck disable=SC2016  # PowerShell code
  APPHOME="$(wslpath "$(powershell.exe -NoProfile -NonInteractive -Command '$env:USERPROFILE' | tr -d '\r')")/.config/herdr-app"
else
  APPHOME=${HERDR_APP_HOME:-$HOME/.config/herdr-app}
fi
OUT=$APPHOME/selftest-my-files.json

# t of the last result (0 if none).
stamp() { python3 -I -c 'import json,sys
try: print(json.load(open(sys.argv[1]))["t"])
except Exception: print(0)' "$OUT"; }

# Waits up to $1 seconds for a result newer than $2.
wait_new() {
  n=0
  while [ "$n" -lt "$(( $1 * 4 ))" ]; do
    [ "$(stamp)" -gt "$2" ] && return 0
    sleep 0.25; n=$((n + 1))
  done
  return 1
}

before=$(stamp)
"$HV" "do" my-files.selftest >/dev/null 2>&1 || true
if ! wait_new 3 "$before"; then
  layout=$("$HV" status | tr -d '\r' | sed -n 's/.*"layout": *"\([^"]*\)".*/\1/p' | head -1)
  [ "$layout" = my ] || { echo "No visible copy of the Files panel and the layout is not \"my\" ($layout): open it and try again." >&2; exit 1; }
  # Open it idempotently (not with my-tabs.files, which is a toggle: if the panel was already
  # open but not answering, it would close it). There is no way to ask whether it was open,
  # so it is left open.
  echo "Opening the Files panel for the test (it stays open)…"
  "$HV" "do" layout.select --stack panel-body --child files >/dev/null 2>&1 || true
  "$HV" "do" layout.show --id panel >/dev/null 2>&1 || true
  sleep 1.5
  # A freshly opened copy can take a moment to handle commands: a few attempts.
  n=0
  until "$HV" "do" my-files.selftest >/dev/null 2>&1; do
    n=$((n + 1)); [ "$n" -ge 5 ] && { echo "✘ The Files panel does not handle my-files.selftest. If you just changed its files, reload first: ./scripts/reload.sh" >&2; exit 1; }
    sleep 1
  done
  wait_new "$WAIT" "$before" || { echo "✘ No result in ${WAIT}s ($OUT). If you just changed its files, reload first: ./scripts/reload.sh" >&2; exit 1; }
else
  wait_new "$WAIT" "$before" || true
fi

python3 -I -c 'import json,sys
d=json.load(open(sys.argv[1])); r=d.get("results") or []
for x in r: print(("  ✔ " if x["ok"] else "  ✘ ")+x["name"]+("" if x["ok"] else " — "+x.get("detail","")))
n=sum(1 for x in r if x["ok"]); print(("✔" if d.get("ok") else "✘")+" selftest: %d/%d ok" % (n, len(r)))
sys.exit(0 if d.get("ok") else 1)' "$OUT"
