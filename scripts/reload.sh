#!/bin/sh
# Reloads the mods' code in the open app and shows the new errors.
# The mods are symlinked and herdr does not notice changes inside linked folders (tested on
# WSL). Switching to another layout and back makes it reload the layout's mods.
#
# Then it shows:
#   - the errors of `herdr-app status` (files or mods that do not load);
#   - the new ERROR/WARN lines of the app log (~/.cache/herdr-app.log, or $HERDR_APP_LOG)
#     written since the reload, without the harmless "reload stranded…" warnings.
# Exits with 1 if there are errors, so an agent does not take the change as good.
#   ./scripts/reload.sh [seconds to wait, 3 by default]
set -eu
HV="$(cd "$(dirname "$0")" && pwd)/herdr-window"   # the open window: Windows (WSL mode) or Linux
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
LOG=${HERDR_APP_LOG:-$HOME/.cache/herdr-app.log}
WAIT=${1:-3}

current=$("$HV" status | tr -d '\r' | sed -n 's/.*"layout": *"\([^"]*\)".*/\1/p' | head -1)
[ -n "$current" ] || { echo "No herdr window is open." >&2; exit 1; }
start=0; [ -f "$LOG" ] && start=$(wc -c < "$LOG")

# Layout to jump to and back: main or terminals are not assumed to exist.
# Candidates: the usual ones and the files in the app's layouts/; each is tried until one switches.
APPDIR=${HERDR_APP_HOME:-"$HOME/.config/herdr-app"}
# shellcheck disable=SC2012  # layout names are plain
cand="main terminals $(ls "$APPDIR/layouts" 2>/dev/null | sed -n 's/\.json$//p' | tr '\n' ' ')"
switched=""
for c in $cand; do
  [ "$c" != "$current" ] || continue
  if "$HV" "do" layout.switch --name "$c" >/dev/null 2>&1; then switched=$c; break; fi
done
[ -n "$switched" ] || { echo "No other layout to switch to for reloading (tried: $cand); the window stays on '$current'." >&2; exit 1; }
sleep 1
back=0
for _ in 1 2 3; do
  if "$HV" "do" layout.switch --name "$current" >/dev/null 2>&1; then back=1; break; fi
  sleep 1
done
if [ "$back" = 0 ]; then
  now=$("$HV" status 2>/dev/null | tr -d '\r' | sed -n 's/.*"layout": *"\([^"]*\)".*/\1/p' | head -1)
  echo "✘ Could not go back to the layout '$current': the window stayed on '${now:-$switched}'. Go back with: herdr-window do layout.switch --name $current" >&2
  exit 1
fi
echo "Reloaded: $current ($("$HV" which))"
sleep "$WAIT"

failed=0
errs=$("$HV" status | tr -d '\r' | python3 -I -c 'import json,sys; e=json.load(sys.stdin).get("errors") or []; print("\n".join(map(str,e)))' 2>/dev/null || true)
if [ -n "$errs" ]; then echo "✘ herdr-app status:"; echo "$errs" | sed 's/^/  /'; failed=1; fi

if [ "$("$HV" which)" = windows ]; then
  echo "(Windows window: its log is not in WSL; only herdr-app status is checked.)"
elif [ -f "$LOG" ]; then
  new=$(tail -c +"$((start + 1))" "$LOG" | sed "s/$(printf '\033')\[[0-9;]*m//g" \
    | grep -E ' (ERROR|WARN) ' | grep -v 'reload stranded script tasks' || true)
  if [ -n "$new" ]; then
    echo "App log since the reload ($LOG):"
    # Repeated errors are grouped; the text is shown without the date.
    echo "$new" | cut -d' ' -f2- | sort | uniq -c | sort -rn | head -20 | cut -c1-220 | sed 's/^/  /'
    echo "$new" | grep -q ' ERROR ' && failed=1
  fi
else
  echo "(No log at $LOG: open herdr with the \"Herdr (WSL)\" icon or with nohup to get one.)"
fi
# shellcheck disable=SC2015  # intended: any failure takes the error branch, which exits
[ "$failed" = 0 ] && echo "✔ No new errors." || { echo "✘ There are errors: review them before taking the change as good." >&2; exit 1; }
